# SPDX-License-Identifier: GPL-2.0-or-later
"""One on-demand Qt player for the current public slide and both video surfaces."""

from PySide6.QtCore import QObject, Property, QRectF, Qt, QUrl, Signal, Slot
from PySide6.QtQuick import QQuickPaintedItem, QSGRendererInterface


class Playback(QObject):
    clipsChanged = Signal()
    stateChanged = Signal()
    progressChanged = Signal()
    frameChanged = Signal()
    failed = Signal(str)

    def __init__(self, session):
        super().__init__(session)
        self.renderer = session.renderer
        self._clips = []
        self._index = self._pending = -1
        self._muted = False
        self.job = self.player = self.sink = None
        self.frame = self.image = None
        self.loading = False
        session.pageChanged.connect(self.turn)
        session.replacing.connect(self.stop)
        self.renderer.mediaReady.connect(self._prepared)

    @Slot()
    def turn(self):
        self.stop()
        clips = self.renderer.pages.media_regions(self.parent().page, self.renderer.media)
        if not self.parent().blanked:
            self._pending = self._trigger(clips)
        if self._clips != clips:
            self._clips = clips
            self.clipsChanged.emit()

    @staticmethod
    def _trigger(clips):
        # There is one player. Honor only the first eligible clip in annotation order.
        return next((i for i, clip in enumerate(clips) if clip.get('embedded')
                     and clip.get('trigger') in ('PO', 'PV')), -1)

    @Slot(result=bool)
    def offersAutoplay(self):
        """Only offer the opt-in for decks with a trigger on a public slide."""
        if not self.renderer.media:
            return False
        pages = self.renderer.pages
        for page, clips in self.renderer.media.items():
            if self._trigger(clips) < 0:
                continue
            slide = pages.logical(page)
            if slide is not None and self._trigger(pages.media_regions(slide, self.renderer.media)) >= 0:
                return True
        return False

    @Slot(int)
    def presented(self, page):
        """Called only after projection consent and matching frames in both windows."""
        if self._pending >= 0 and page == self.parent().page and not self.parent().blanked:
            self.select(self._pending)

    @Property('QVariantList', notify=clipsChanged)
    def clips(self):
        return self._clips

    @Property(int, notify=stateChanged)
    def index(self):
        return self._index

    @Property(bool, notify=stateChanged)
    def playing(self):
        return self.player is not None and self.player.isPlaying()

    @Property(bool, notify=stateChanged)
    def ready(self):
        return self.player is not None and not self.loading

    @Property(bool, notify=stateChanged)
    def video(self):
        return self.frame is not None

    @Property(bool, notify=stateChanged)
    def muted(self):
        return self._muted

    @muted.setter
    def muted(self, value):
        self._muted = value
        if self.player and self.player.audioOutput():
            self.player.audioOutput().setMuted(value)
        self.stateChanged.emit()

    @Property(bool, notify=stateChanged)
    def seekable(self):
        return self.ready and self.player.isSeekable()

    @Property(float, notify=progressChanged)
    def position(self):
        return max(0, self.player.position() - self.start) if self.player else 0

    @Property(float, notify=progressChanged)
    def duration(self):
        if not self.player:
            return 0
        length = max(0, self.player.duration() - self.start)
        return min(length, self.length) if self.length else length

    @Slot(float)
    def seek(self, ms):
        if self.seekable:
            self.player.setPosition(self.start + int(max(0, min(self.duration, ms))))

    @Slot(int)
    def select(self, index):
        if self.parent().blanked or not 0 <= index < len(self._clips):
            return
        if index == self.index:
            self.toggle()
            return
        self.stop()
        clip = self._clips[index]
        self.job = self.renderer.request_media(clip)
        if self.job is None:
            self.failed.emit(self.tr('The document is being updated or playback is unavailable. Try again later.'))
            return
        self._index = index
        self.start, self.length, self.loops = clip['start'], clip['duration'], clip['loops']
        self.loading = True
        self.stateChanged.emit()

    @Slot(object, str)
    def _prepared(self, job, path):
        if job is not self.job or not self.loading or self.player is not None:
            return
        if not path:
            self.stop()
            self.failed.emit(self.tr('Cannot read the media. Check the file location and format.'))
            return
        # Keep ordinary decks independent of multimedia plugins and audio devices.
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
        except ImportError:
            self.stop()
            self.failed.emit(self.tr('Install Qt Multimedia to play media.'))
            return
        self.player = player = QMediaPlayer(self)
        self.sink = QVideoSink(player)
        player.setVideoSink(self.sink)
        if not self._clips[self.index].get('animation'):
            audio = QAudioOutput(player)
            audio.setMuted(self._muted)
            player.setAudioOutput(audio)
        if not (self.start or self.length):
            player.setLoops(self.loops)
        self.sink.videoFrameChanged.connect(self._frame)
        player.mediaStatusChanged.connect(self._status, Qt.QueuedConnection)
        player.errorOccurred.connect(self._error, Qt.QueuedConnection)
        player.playbackStateChanged.connect(self.stateChanged)
        player.seekableChanged.connect(self.stateChanged)
        player.positionChanged.connect(self._position, Qt.QueuedConnection)
        player.durationChanged.connect(self.progressChanged)
        player.setSource(QUrl.fromLocalFile(path))

    @Slot()
    def _status(self):
        player = self.player
        if player is None or self.sender() is not player:
            return
        status = player.mediaStatus()
        if self.loading and status == player.MediaStatus.LoadedMedia:
            if self.start and (not player.isSeekable() or self.start >= player.duration()):
                self._error()
                return
            self.loading = False
            if self.start:
                player.setPosition(self.start)
            player.play()
            self.stateChanged.emit()
            self.progressChanged.emit()
        elif status == player.MediaStatus.EndOfMedia:
            self._end()
        elif status == player.MediaStatus.InvalidMedia:
            self._error()

    @Slot()
    def _position(self):
        if self.player is None or self.sender() is not self.player:
            return
        if self.length and self.position >= self.length:
            self._end()
        else:
            self.progressChanged.emit()

    def _end(self):
        # Never let a queued segment boundary undo a pause or blank operation.
        if self.player.playbackState() == self.player.PlaybackState.PausedState:
            return
        if (self.start or self.length) and self.loops != 1 and self.seekable and not self.parent().blanked:
            if self.loops > 1:
                self.loops -= 1
            self.player.setPosition(self.start)
            self.player.play()
        else:
            self.stop()

    @Slot()
    def _error(self):
        if self.player is not None and self.sender() is self.player:
            self.stop()
            self.failed.emit(self.tr('Cannot play this clip. The file may be damaged or a codec may be missing.'))

    @Slot(QObject, QObject)
    def attach(self, output, window):
        # Each receiver is owned by its QML layer. Qt disconnects it on unload,
        # even if the audience is hidden and reopened while playback is paused.
        if window.rendererInterface().graphicsApi() == QSGRendererInterface.Software:
            SoftwareVideo(output, self)
        else:
            target = VideoTarget(output, self)
            window.sceneGraphInvalidated.connect(target.restore, Qt.QueuedConnection)

    @Slot()
    def _frame(self):
        if self.sink is None or self.sender() is not self.sink:
            return
        frame = self.sink.videoFrame()
        previous = self.video
        self.frame = frame if frame.isValid() else None
        self.image = None
        if self.video != previous:
            self.stateChanged.emit()
        elif self.video:
            self.frameChanged.emit()

    @Slot()
    def toggle(self):
        if self.ready and not self.parent().blanked:
            if self.playing:
                self.player.pause()
            else:
                self.player.play()

    @Slot()
    def suspend(self):
        self._pending = -1
        if self.loading:
            self.stop()
        elif self.player:
            self.player.pause()

    @Slot()
    def stop(self):
        # A manual selection, failed attempt or stop consumes this visit's trigger.
        self._pending = -1
        if self._index < 0:
            return
        self._index = -1
        self.loading = False
        player, self.player = self.player, None
        self.sink = None
        self.frame = self.image = None
        if player:
            if player.audioOutput():
                player.audioOutput().setMuted(True)
            player.stop()
            player.setSource(QUrl())
            player.deleteLater()
        self.renderer.cancel_media(self.job)
        self.job = None
        self.stateChanged.emit()
        self.progressChanged.emit()


class VideoTarget(QObject):
    """Forward shared video frames without reading GPU textures back into Python."""

    def __init__(self, output, playback):
        super().__init__(output)
        self.playback = playback
        self.sink = output.property('videoSink')
        playback.frameChanged.connect(self.present)
        self.present()

    @Slot()
    def present(self):
        if self.playback.video:
            self.sink.setVideoFrame(self.playback.frame)

    @Slot()
    def restore(self):
        # Minimized or unexposed windows can lose their scene graph while paused.
        # Re-submit the same frame after clearing the sink's equality check.
        from PySide6.QtMultimedia import QVideoFrame
        self.sink.setVideoFrame(QVideoFrame())
        self.present()


class SoftwareVideo(QQuickPaintedItem):
    """VideoOutput requires a graphics backend. Share one conversion in software mode."""

    def __init__(self, output, playback):
        super().__init__(output)
        self.playback = playback
        output.widthChanged.connect(self.resize)
        output.heightChanged.connect(self.resize)
        playback.frameChanged.connect(self.present)
        self.resize()
        self.present()

    @Slot()
    def resize(self):
        self.setSize(self.parentItem().size())

    @Slot()
    def present(self):
        if self.playback.video:
            if self.playback.image is None:
                self.playback.image = self.playback.frame.toImage()
            self.update()

    def paint(self, painter):
        image = self.playback.image
        if image is not None and not image.isNull():
            target = QRectF(image.rect())
            target.setSize(target.size().scaled(self.size(), Qt.KeepAspectRatio))
            target.moveCenter(self.boundingRect().center())
            painter.drawImage(target, image)
