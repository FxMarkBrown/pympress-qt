"""Qt bridge for a single asynchronous PDF worker and a synchronous image-only provider."""

from collections import Counter
from dataclasses import dataclass
import json
import logging
import sys
from pathlib import Path
from time import perf_counter_ns

from PySide6.QtCore import (QCoreApplication, QFileSystemWatcher, QObject, Property, QT_TRANSLATE_NOOP, QProcess,
                            QSizeF, QTemporaryDir, QTimer, Signal, Slot)
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider

from pympressqt.files import file_stamp
from pympressqt.pages import PageMap
from .memory import SharedSlot
from .scheduler import Frame, Scheduler

logger = logging.getLogger(__name__)


class DocumentWatch(QObject):
    """Track one PDF by name, including deletion and atomic replacement by an editor."""

    changed = Signal()
    path = observer = None

    def start(self, path):
        self.stop()
        self.path = path
        self.directory = str(Path(path).parent)
        if sys.platform == 'win32':
            self._watch_windows()
        else:
            self.observer = QFileSystemWatcher(self)
            self.observer.fileChanged.connect(self._changed)
            self.observer.directoryChanged.connect(self._changed)
            if not self.observer.addPath(self.directory):
                logger.warning('Cannot watch the PDF directory for replacements')
        self.stamp = self._stamp()
        self._arm_file()

    def _watch_windows(self):
        # Watching the file itself on Windows can block an editor's atomic rename.
        # Watch the directory handle instead, including same-size writes. Qt owns
        # the event delivery; no polling or Python observer thread is needed.
        from PySide6.QtCore import QWinEventNotifier
        from shiboken6 import VoidPtr
        from pympressqt.files import DirectoryChanges

        try:
            self.notifications = DirectoryChanges(self.directory)
        except OSError:
            logger.warning('Cannot watch the PDF directory', exc_info=True)
            return
        self.observer = QWinEventNotifier()
        self.observer.setParent(self)
        self.observer.activated.connect(self._notified)
        # PySide expects a void pointer here despite the generated integer stub.
        self.observer.setHandle(VoidPtr(self.notifications.handle))
        self.observer.setEnabled(True)

    @Slot()
    def _notified(self):
        if self.sender() is not self.observer:
            return
        if not self.notifications.rearm():
            self._disconnect()
            logger.warning('Lost the PDF directory watch')
        self._changed(self.directory)

    def _disconnect(self):
        if self.observer is None:
            return
        if sys.platform == 'win32':
            self.observer.setEnabled(False)
            self.notifications.close()
        else:
            paths = self.observer.files() + self.observer.directories()
            if paths:
                self.observer.removePaths(paths)
        self.observer.deleteLater()
        self.observer = None

    def stop(self):
        self.path = None
        self._disconnect()

    def _stamp(self):
        try:
            return file_stamp(self.path)
        except OSError:
            return None  # An editor may hold an exclusive lock during export.

    def _arm_file(self):
        if sys.platform != 'win32' and self.stamp is not None and self.path not in self.observer.files():
            if not self.observer.addPath(self.path):
                logger.warning('Cannot watch the PDF for in-place writes')

    @Slot(str)
    def _changed(self, path):
        if not self.path or path not in (self.path, self.directory):
            return
        previous, self.stamp = self.stamp, self._stamp()
        if sys.platform != 'win32' and previous and self.stamp and previous[:2] != self.stamp[:2]:
            if self.path in self.observer.files():
                self.observer.removePath(self.path)
        self._arm_file()
        # Launch Services can update Finder metadata just after opening a PDF.
        # Ignore ctime-only notifications here, not in the save conflict checks.
        if sys.platform == 'darwin' and previous and self.stamp and previous[:4] == self.stamp[:4]:
            return
        if path == self.path or self.stamp != previous:
            self.changed.emit()


class Images(QQuickImageProvider):
    """Only synchronous cache reads here. QML never waits for PDF rasterization."""

    def __init__(self, scheduler):
        super().__init__(QQuickImageProvider.Image)
        self.scheduler = scheduler

    def requestImage(self, name, size, requested_size):
        key = Frame(*map(int, name.split('/')))
        image = self.scheduler.cache.get(key)
        if image is None:
            return QImage()
        size.setWidth(image.width())
        size.setHeight(image.height())
        return QImage(image)


@dataclass
class MediaRequest:
    page: int
    ordinal: int
    directory: QTemporaryDir


class RenderService(QObject):
    documentChanged = Signal()
    delivered = Signal(int, str)
    reloading = Signal(bool)
    reloaded = Signal()
    statusChanged = Signal()
    snapshotChanged = Signal()
    externalChange = Signal()
    saveFinished = Signal(str, str)
    mediaReady = Signal(object, str)

    def __init__(self, engine, process, budget=384 * 1024**2):
        super().__init__(engine)
        self.scheduler = Scheduler(budget)
        self.provider = Images(self.scheduler)
        engine.addImageProvider('frames', self.provider)
        self.stats = Counter()
        self.generation = self.source_id = 0
        self.watch = DocumentWatch(self)
        self.debounce = QTimer(self, singleShot=True, interval=300)
        self.debounce.timeout.connect(self._watch_reload)
        self.watch.changed.connect(self.debounce.start)
        self.backup = SharedSlot(self)
        self._clear_document()
        self.stopping = False
        self.serial = self.view_id = 0
        self.busy = None
        self.closed = False
        self.memory = SharedSlot(self)
        self.process = process
        process.setParent(self)
        self.process.readyReadStandardOutput.connect(self._receive)
        self.process.errorOccurred.connect(self._process_error)
        self.process.finished.connect(self._finished)
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self._dispatch)
        self.idle_delay = QTimer(self, singleShot=True, interval=80)
        self.idle_delay.timeout.connect(self._dispatch)
        self.watchdog = QTimer(self, singleShot=True, interval=30000)
        self.watchdog.timeout.connect(
            lambda: self._fail(QT_TRANSLATE_NOOP('RenderService', 'PDF rendering timed out.')))

    def _clear_document(self):
        self.pages = PageMap([], [])
        self.manual_mode = self.detected_mode = None
        self.revision = self.original_revision = self.saved_stamp = None
        self._release_backup()
        self.protected = False
        self.save_job = None
        self.pending_open = self.backend_ready = self.restarted = False
        self.message = ''
        self._viewports = {}
        self._lookahead = []
        self.comments = {}
        self.links = {}
        self.media = {}
        self.media_job = None
        self.outline = []

    @Property('QVariantList', notify=documentChanged)
    def bookmarks(self):
        return self.pages.bookmarks(self.outline)

    @Slot(int, bool, result='QVariantList')
    def linkRegions(self, page, notes):
        return self.pages.link_regions(page, self.links, notes)

    @Property(int, notify=documentChanged)
    def pageCount(self):
        return len(self.pages)

    @property
    def opening(self):
        return self.pending_open or (self.busy is not None and self.busy[1] is None)

    @Property(str, notify=statusChanged)
    def error(self):
        return QCoreApplication.translate('RenderService', self.message) if self.message else ''

    @Property(str, notify=documentChanged)
    def notesMode(self):
        return self.pages.mode.name

    @Slot(int, bool, result=QSizeF)
    def pagePointSize(self, page, notes=False):
        size = self.pages.size(page, notes)
        return QSizeF(*size) if size else QSizeF()

    def _invalidate(self):
        self.generation += 1
        self.idle_delay.stop()
        self.scheduler.clear()
        self.media_job = None
        self._viewports.clear()
        self._lookahead = []

    def set_notes_mode(self, mode):
        self.manual_mode = mode
        if self.pages and mode != self.pages.mode:
            self.reloading.emit(True)
            self._invalidate()
            self.pages = self.pages.with_mode(mode)
            self.documentChanged.emit()
            self.reloaded.emit()

    def open(self, url, notes=None):
        if self.closed:
            return
        path = url.toLocalFile()
        if not path:
            self._close_document()
            return
        if path == self.watch.path:
            self.reload()
            return
        self._watch(path)
        self._invalidate()
        self._clear_document()
        self.manual_mode = notes
        self.snapshotChanged.emit()
        self.documentChanged.emit()
        self.statusChanged.emit()
        self._queue_open()

    def _watch(self, path):
        self.source_id += 1
        self.debounce.stop()
        self.watch.start(path)

    def _release_backup(self):
        self.preserve_pending = self.recovering = False
        self.backup_size = 0
        self.backup.release()

    def preserve(self):
        if not self.backup.isAttached() and self.backend_ready:
            self.preserve_pending = True
            self._dispatch()

    def _watch_reload(self):
        if self.saved_stamp is not None:
            try:
                if file_stamp(self.watch.path) == self.saved_stamp:
                    return  # Notification for our own atomic save.
            except OSError:
                pass
        if self.protected or self.save_job:
            self.externalChange.emit()
        else:
            self._queue_open()

    def save(self, path, changes):
        if self.closed or not self.backend_ready or self.opening or self.save_job:
            raise ValueError('PDF is busy')
        same_file = Path(path).resolve() == Path(self.watch.path).resolve()
        self.save_job = dict(save=path, changes=changes, stamp=file_stamp(path),
                             revision=self.revision if same_file else None)
        self._dispatch()

    def _saved(self, reply):
        path = self.save_job['save']
        in_place = self.save_job['revision'] is not None
        self.save_job = None
        if 'error' in reply:
            error = reply['error'] or 'failed'
            if error == 'conflict' and not in_place:
                error = 'destination changed'
            self.saveFinished.emit(path, error)
            return
        self.revision = reply['revision']
        self.saved_stamp = reply['stamp']
        if Path(path) != Path(self.watch.path):
            self._watch(path)
        self.message = ''
        self.statusChanged.emit()
        self.saveFinished.emit(path, '')

    def reload(self):
        self.debounce.stop()
        self.restarted = False
        self._queue_open()

    def _queue_open(self):
        if self.closed or not self.watch.path:
            return
        self.pending_open = True
        self.recovering = False
        self._dispatch()

    def _record_open(self, reply):
        self.stats['open_round_trip_ns'] = perf_counter_ns() - self._open_started
        for phase in ('open_ns', 'read_ns', 'import_ns', 'prepare_ns', 'load_ns', 'metadata_ns'):
            self.stats[phase] = reply[phase]
        if 'ready_ns' in reply:
            # The two processes share a monotonic clock. Boot includes Python and
            # frozen runtime hooks before the worker module starts importing.
            boot = reply['entry_ns'] - self.process.launch_ns
            setup = reply['ready_ns'] - reply['entry_ns']
            self.stats['boot_ns'], self.stats['setup_ns'] = boot, setup
            logger.debug('PDF backend: %s, Qt loaded: %s', reply['backend'], reply['qt_loaded'])
            logger.debug('Worker startup: boot %.1f ms, engine setup %.1f ms; ready %+.1f ms vs open request',
                         boot / 1e6, setup / 1e6, (reply['ready_ns'] - self._open_started) / 1e6)
        logger.debug('PDF open round trip %.1f ms; worker open %.1f ms including snapshot %.1f ms',
                     self.stats['open_round_trip_ns'] / 1e6, reply['open_ns'] / 1e6, reply['prepare_ns'] / 1e6)
        logger.debug('PDF stages: read %.1f ms, import %.1f ms, filter and hash %.1f ms, '
                     'load %.1f ms, metadata %.1f ms',
                     reply['read_ns'] / 1e6, reply['import_ns'] / 1e6, (reply['prepare_ns'] - reply['import_ns']) / 1e6,
                     reply['load_ns'] / 1e6, reply['metadata_ns'] / 1e6)

    def _opened(self, reply):
        if self.recovering:
            self.recovering = False
            # The editor still references the initial annotation ordinals, even
            # after a save. Never rebase them onto a different on-disk document.
            self.backend_ready = reply.get('revision') == self.original_revision
            if self.backend_ready:
                self.message = ''
                self.preserve()
            else:
                self.message = QT_TRANSLATE_NOOP(
                    'RenderService', 'Cannot recover the original PDF. Copy your unsaved comments before continuing.')
                self.externalChange.emit()
            self.statusChanged.emit()
            return
        if 'error' in reply:
            if reply.get('module') == 'pikepdf':
                self.message = QT_TRANSLATE_NOOP('RenderService', 'pikepdf is missing. Reinstall PympressQt.')
            elif self.backend_ready:
                self.message = QT_TRANSLATE_NOOP('RenderService', 'Reload failed. Keeping the previous version.')
            else:
                self.message = QT_TRANSLATE_NOOP(
                    'RenderService', 'Cannot read the PDF. Check that it is valid and unencrypted.')
            self.statusChanged.emit()
            return

        self._record_open(reply)
        pages = PageMap(reply['labels'], reply['sizes'])
        detected = pages.guess_notes()
        pages = pages.with_mode(detected if self.manual_mode is None else self.manual_mode)
        comments = {int(page): texts for page, texts in reply['comments'].items()}
        links = {int(page): regions for page, regions in reply['links'].items()}
        replacing = bool(self.pages)
        if replacing:
            # Label pairing or a new appendix boundary can turn notes into public
            # slides without changing the name of the detected layout.
            changed = (pages.mode != self.pages.mode or detected != self.detected_mode or
                       pages.mapping != self.pages.mapping)
            self.reloading.emit(changed)
            self._invalidate()
        self._release_backup()
        self.detected_mode = detected
        self.backup_size = reply['source_size']
        self.revision = self.original_revision = reply['revision']
        self.saved_stamp = None
        self.comments, self.links, self.outline = comments, links, reply['outline']
        self.media = {int(page): clips for page, clips in reply.get('media', {}).items()}
        self.pages = pages
        self.backend_ready = True
        self.message = ''
        self.snapshotChanged.emit()
        self.documentChanged.emit()
        self.statusChanged.emit()
        if replacing:
            self.reloaded.emit()

    @Slot(result=int)
    def subscribe(self):
        self.view_id += 1
        return self.view_id

    @Slot(int)
    def release(self, view):
        self.scheduler.waiting.pop(view, None)
        if self._viewports.pop(view, None) is not None:
            self._plan_frames()

    def set_lookahead(self, pages):
        """Replace speculative work even when only the autoplay range changes."""
        self._lookahead = pages
        self._plan_frames()

    def _plan_frames(self):
        # Fit each logical slide to live windows at normal zoom. A single large
        # raster can serve both screens, but a notes crop is always independent.
        frames = []
        for page in self._lookahead:
            targets = {}
            for width, height, notes in self._viewports.values():
                frame = self._fit(page, width, height, notes)
                if frame and (notes not in targets or frame.cost > targets[notes].cost):
                    targets[notes] = frame
            for notes in (False, True):
                if notes in targets:
                    frames.append(targets[notes])
        self.scheduler.predict(frames)
        # The worker cannot interrupt a raster. Give rapid turns and window
        # resizes a short head start over work that no visible pane needs.
        if self.scheduler.predictions:
            self.idle_delay.start()
        else:
            self.idle_delay.stop()

    def _fit(self, page, width, height, notes=False):
        paper = self.pages.size(page, notes)
        if paper is None:
            return None
        scale = min(width / paper[0], height / paper[1])
        return Frame(self.generation, self.pages.physical(page, notes), max(1, round(paper[0] * scale)),
                     max(1, round(paper[1] * scale)), int(self.pages.region(notes)))

    @Slot(int, int, int, int, int, bool, float)
    def request(self, view, page, width, height, priority, notes=False, zoom=1):
        if self.closed or min(width, height) < 1:
            self.release(view)
            return
        frame = self._fit(page, width, height, notes)
        if frame is None:
            self.release(view)
            return
        frame = frame.magnified(zoom)
        self.stats['requests'] += 1
        if frame.cost > self.scheduler.budget:
            self.release(view)
            self.delivered.emit(view, '')
            return
        # Track the audience, current slide, PDF notes and primary preview only.
        viewport = width, height, notes
        if priority <= 2 and self._viewports.get(view) != viewport:
            self._viewports[view] = viewport
            self._plan_frames()
        hit = self.scheduler.request(view, frame, priority)
        if hit:
            self.stats['hits'] += 1
            self.delivered.emit(view, self._url(hit))
        # Let all changes to page, visibility and viewport in this event coalesce.
        if self.busy is None:
            self.timer.start()

    @staticmethod
    def _url(frame):
        return 'image://frames/' + '/'.join(map(str, frame))

    def request_media(self, clip):
        if self.closed or self.opening or not self.backend_ready:
            return None
        # A pending job and its player share ownership. A late reply keeps the
        # directory alive only until the worker has closed its file handle.
        job = MediaRequest(clip['page'], clip['ordinal'], QTemporaryDir())
        if not job.directory.isValid():
            return None
        self.media_job = job
        self.timer.start()
        return job

    def cancel_media(self, job):
        if self.media_job is job:
            self.media_job = None
        elif self.busy and self.busy[1] is job:
            # The worker cannot read another command until extraction finishes.
            # Let it yield between blocks so a page turn can take priority.
            try:
                Path(job.directory.path(), 'cancel').touch()
            except OSError:
                pass  # The late reply is still ignored by the session.

    def _dispatch(self):
        if self.closed or self.stopping or self.busy is not None:
            return
        frame = None
        if self.preserve_pending and self.backend_ready:
            self.preserve_pending = False
            if not self.backup.allocate(self.backup_size, read_only=True):
                self.stats['backup_failures'] += 1
                self.timer.start()
                return
            command = {'preserve': self.backup.name}
            frame = 'preserve'
        elif self.save_job:
            command = self.save_job
            frame = 'save'
        elif self.pending_open:
            self._open_started = perf_counter_ns()
            command = {'open': self.watch.path, 'reload': bool(self.pages)}
            if self.recovering and self.backup.isAttached():
                command['backup'] = [self.backup.name, self.backup_size]
            self.pending_open = False
            if self.process.state() == QProcess.NotRunning:
                self.process.launch_ns = perf_counter_ns()
                self.process.start()
        elif not self.backend_ready:
            return
        elif self.media_job and not self.scheduler.waiting:
            frame, self.media_job = self.media_job, None
            command = {'media': [frame.page, frame.ordinal, frame.directory.path(), self.watch.path]}
        elif not self.scheduler.waiting and self.idle_delay.isActive():
            return
        else:
            frame = self.scheduler.next_frame()
            if frame is None:
                return
            if self.memory.size() < frame.cost and not self.memory.allocate(frame.cost):
                self._fail(QT_TRANSLATE_NOOP('RenderService', 'Cannot allocate the rendering buffer.'))
                return
            command = {'key': frame, 'slot': self.memory.name}
            self.stats['renders'] += 1
            self._frame_started = perf_counter_ns()
        self.serial += 1
        # A layout change invalidates pixels but cannot cancel an open already
        # committed by the worker. Only a different source supersedes that reply.
        self.busy = (self.source_id, frame)
        command['serial'] = self.serial
        self.watchdog.start()
        if self.process.write((json.dumps(command) + '\n').encode('ascii')) < 0:
            self._fail(QT_TRANSLATE_NOOP('RenderService', 'Cannot send the rendering request.'))

    def _receive(self):
        while self.process.canReadLine():
            line = bytes(self.process.readLine())
            if self.closed or self.stopping:
                continue
            try:
                self._complete(json.loads(line))
            except (ValueError, TypeError, KeyError, RuntimeError) as error:
                logger.warning('Invalid rendering result: %s', error)
                self._fail(QT_TRANSLATE_NOOP('RenderService', 'Invalid rendering result.'))

    def _read_image(self, frame, reply):
        if (tuple(reply['key']) != frame or reply['slot'] != self.memory.name or
                reply['bytes'] != frame.cost or frame.cost > self.memory.size()):
            raise ValueError('Mismatched pixel buffer')
        for phase in ('render_ns', 'cpu_ns', 'publish_ns'):
            self.stats[phase] += reply[phase]
        # Copy before the next dispatch. The Qt scene graph may still use
        # an earlier frame long after a new page replaces this slot.
        copying = perf_counter_ns()
        image = self.scheduler.reserve(frame)
        if image is None:
            image = QImage(self.memory.constData(), frame.width, frame.height,
                           frame.width * 4, QImage.Format_ARGB32).copy()
        else:
            # Images.requestImage returns a QImage value, not this wrapper. The
            # writable bits() call detaches if a live view still holds its pixels.
            image.bits()[:] = self.memory.constData()[:frame.cost]
            self.stats['recycled'] += 1
        if image.isNull():
            raise RuntimeError('Pixel copy failed')
        done = perf_counter_ns()
        self.stats['copy_ns'] += done - copying
        self.stats['frame_ns'] += done - self._frame_started
        logger.debug('Received PDF frame %dx%d in %.2f ms raster time; page %d, CPU %.2f ms, '
                     'publish %.2f ms, copy %.2f ms, round trip %.2f ms', frame.width, frame.height,
                     reply['render_ns'] / 1e6, frame.page + 1, reply['cpu_ns'] / 1e6,
                     reply['publish_ns'] / 1e6, (done - copying) / 1e6, (done - self._frame_started) / 1e6)
        return image

    def _complete(self, reply):
        if self.busy is None or reply['serial'] != self.serial:
            raise ValueError('Unexpected worker reply')
        source_id, frame = self.busy
        self.watchdog.stop()
        self.busy = None
        if source_id != self.source_id:
            self.stats['discarded'] += 1
        elif isinstance(frame, MediaRequest):
            self.mediaReady.emit(frame, reply.get('path', ''))
        elif frame == 'save':
            self._saved(reply)
        elif frame == 'preserve':
            if reply.get('backup') != self.backup.name:
                self.backup.release()
                self.stats['backup_failures'] += 1
        elif frame is not None and frame.generation != self.generation:
            self.stats['discarded'] += 1
        elif frame is None:
            self._opened(reply)
        else:
            image = None
            if not self.scheduler.needed(frame):
                self.stats['discarded'] += 1
                self.timer.start()
                return
            if 'error' not in reply:
                image = self._read_image(frame, reply)
            else:
                self.stats['failures'] += 1
            views = self.scheduler.complete(frame, image)
            self.stats['merged'] += max(0, len(views) - 1)
            for view in views:
                self.delivered.emit(view, self._url(frame) if image is not None else '')
        self.timer.start()

    def _process_error(self, error):
        # Crashed is followed by finished. Only handle it once after the process exits.
        if error != QProcess.Crashed:
            self._fail(QT_TRANSLATE_NOOP('RenderService', 'The rendering process is unavailable.'))

    def _finished(self, code, status):
        self._fail(QT_TRANSLATE_NOOP('RenderService', 'The rendering process exited.'))

    def _stop_worker(self):
        self.stopping = True
        self.timer.stop()
        self.idle_delay.stop()
        self.watchdog.stop()
        running = self.busy[1] if self.busy else None
        self.busy = None
        self.backend_ready = False
        if self.process.state() != QProcess.NotRunning:
            if self.closed:
                self.process.closeWriteChannel()
            if not self.closed or not self.process.waitForFinished(500):
                self.process.kill()
                self.process.waitForFinished(1000)
        # An empty presenter never starts the worker; a finished one may still have buffered replies.
        if self.process.isReadable():
            self.process.readAllStandardOutput()
        if isinstance(running, MediaRequest):
            self.mediaReady.emit(running, '')
        if self.media_job:
            job, self.media_job = self.media_job, None
            self.mediaReady.emit(job, '')
        self.memory.release()
        if running == 'preserve':
            # The worker may have stopped after writing only part of the PDF.
            self.backup.release()
        self.stopping = False

    def _fail(self, message):
        if self.closed or self.stopping or not self.watch.path:
            return
        self._stop_worker()
        if self.save_job:
            self._saved({'error': 'failed'})
        self.pending_open = not self.restarted
        self.recovering = self.pending_open and (self.protected or self.backup.isAttached())
        if self.pending_open:
            self.restarted = True
            self.stats['restarts'] += 1
            self.message = QT_TRANSLATE_NOOP('RenderService', 'Restarting the rendering process…')
            self.timer.start()
        else:
            self.message = message
        self.statusChanged.emit()

    def _close_document(self):
        self.watch.stop()
        self.debounce.stop()
        self._stop_worker()
        self._invalidate()
        self._clear_document()
        self.snapshotChanged.emit()
        self.documentChanged.emit()
        self.statusChanged.emit()

    @Slot()
    def close(self):
        if not self.closed:
            self.closed = True
            self._close_document()
