# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real PDF worker, Qt player and both Quick surfaces with silent media."""

import argparse
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import pikepdf as pdf
from PIL import Image
from PySide6.QtCore import QEvent, QEventLoop, QObject, QPointF, Qt, QTimer, QUrl, SIGNAL
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest

if not sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pympressqt.qt import create_application, load, renderer_options


def make_deck(root, codec):
    """The left half switches from green to blue at four seconds."""
    movie = root / 'movie.mp4'
    subprocess.run([
        'ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=0x25a846:s=640x360:r=25:d=8',
        '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=stereo', '-t', '8', '-vf',
        "drawbox=x=320:y=0:w=320:h=360:color=0x285bca:t=fill,"
        "drawbox=x=0:y=0:w=320:h=360:color=0x285bca:t=fill:enable='gte(t,4)'",
        '-c:v', codec, '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(movie),
    ], check=True)
    D, N = pdf.Dictionary, pdf.Name
    path = root / 'test.pdf'
    with pdf.new() as doc:
        def page(*annotations):
            obj = doc.add_blank_page(page_size=(960, 540)).obj
            obj.Annots = [doc.make_indirect(a) for a in annotations]

        rect = [96, 54, 864, 486]
        spec = D(F='clip.mp4', EF=D(F=doc.make_stream(movie.read_bytes())))
        clip = D(S=N.MCD, D=spec, CT='video/mp4')
        page(D(Subtype=N.Screen, Rect=rect, A=D(S=N.Rendition, OP=0, R=D(S=N.MR, C=clip))))
        sound = doc.make_stream(bytes(8000 * 3), R=8000, B=8, E=N.Signed)
        page(D(Subtype=N.Sound, Rect=[40, 120, 290, 400], Sound=sound),
             D(Subtype=N.Movie, Rect=[350, 120, 600, 400], Movie=D(F='missing.mp4')),
             D(Subtype=N.Movie, Rect=[660, 120, 910, 400], Movie=D(F='broken.mp4')))
        page(D(Subtype=N.Movie, Rect=rect, Movie=D(F=movie.name),
               A=D(Start=[2, 1], Duration=[1, 1], Mode=N.Repeat)))
        gif = BytesIO()
        frames = [Image.new('RGB', (160, 90), color) for color in ('#25a846', '#285bca')]
        frames[0].save(gif, format='GIF', save_all=True, append_images=frames[1:], duration=900)
        spec = D(F='frames.gif', EF=D(F=doc.make_stream(gif.getvalue())))
        rendition = D(C=D(D=spec, CT='image/gif'), P=D(MH=D(RC=0)))
        page(D(Subtype=N.Screen, Rect=rect, AA=D(PV=D(S=N.Rendition, OP=0, R=rendition))))
        page(D(Subtype=N.Screen, Rect=rect, AA=D(PO=D(S=N.Sound, Sound=sound, Repeat=True))))
        doc.save(path)
    (root / 'broken.mp4').write_bytes(b'broken')
    return path


class Placement(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show and isinstance(obj, QQuickWindow):
            obj.setPosition(-12000, -12000)
        return False


def check(window, engine, path, native):
    session = engine.session
    media = session.media
    errors = []
    media.failed.connect(errors.append)

    def find(name):
        obj = window.findChild(QObject, name)
        assert obj is not None, name
        return obj

    def settle(ms):
        # Run the native event loop, including audio backend callbacks on other threads.
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def wait(condition):
        for _ in range(400):
            if condition():
                return
            settle(20)
        raise AssertionError((session.page, media.index, media.playing, media.position, errors, engine.renderer.error))

    def click(name, fraction=.5):
        item = find(name)
        pos = item.mapToScene(QPointF(item.width() * fraction, item.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, pos=pos)
        settle(90)

    audience, current, output = find('audience'), find('current'), find('output')

    def project(autoplay=False):
        click('outputButton')
        assert find('mediaTriggers').isVisible() and not find('mediaTriggers').property('checked')
        if autoplay:
            click('mediaTriggers', .05)
            assert find('mediaTriggers').property('checked')
        click('disclosureAccept')
        wait(lambda: output.property('ready'))

    def receivers():
        return media.receivers(SIGNAL('frameChanged()'))

    def verify(expected, x=.3):
        # Off-desktop Direct3D windows release their graph on grabWindow().
        # Let queued scene restoration run between any two grabs of one window.
        settle(120)
        for view, win in ((current, window), (output, audience)):
            paper = view.property('surface')
            pos = paper.mapToScene(QPointF(paper.width() * x, paper.height() / 2))
            image = win.grabWindow()
            color = image.pixelColor((pos * image.devicePixelRatio()).toPoint())
            rgb = (color.red(), color.green(), color.blue())
            assert max(abs(a - b) for a, b in zip(rgb, expected)) < 12, (view.objectName(), rgb, expected)

    green, blue = (37, 168, 70), (40, 91, 202)
    window.resize(1200, 750)
    wait(lambda: current.property('ready'))
    project()
    assert 'PySide6.QtMultimedia' not in sys.modules
    assert not media.playing and len(media.clips) == 1
    click('current')
    wait(lambda: media.playing and media.video and receivers() == 2)
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    assert media.player.hasAudio() and len(media.findChildren(QAudioOutput)) == 1
    assert len(media.findChildren(QMediaPlayer)) == 1
    temp = Path(media.player.source().toLocalFile())
    assert temp.is_file() and temp.parent != path.parent
    original = session.preferences()
    player = media.player
    values = dict(original, sidebar=True, panes={**original['panes'], 'sidebar-notes': 'left', 'previews': 4})
    assert session.applyPreferences(values)
    settle(220)
    assert media.player is player and media.playing and receivers() == 2 and find('current') is current
    assert session.applyPreferences(original)
    assert media.player is player and media.playing and receivers() == 2
    verify(green)
    verify(blue, .7)
    click('mediaToggle')
    assert not media.playing
    verify(green)
    verify(green)
    click('mediaMute')
    assert media.player.audioOutput().isMuted()
    click('mediaSeek', .75)
    wait(lambda: 5400 < media.position < 6700 and media.video and media.frame.startTime() > 4000000)
    verify(blue)
    slider = find('mediaSeek')
    start = slider.mapToScene(QPointF(.75 * slider.width(), slider.height() / 2)).toPoint()
    end = slider.mapToScene(QPointF(.25 * slider.width(), slider.height() / 2)).toPoint()
    QTest.mousePress(window, Qt.LeftButton, pos=start)
    QTest.mouseMove(window, (start + end) / 2, 10)
    QTest.mouseMove(window, end, 10)
    settle(100)
    assert media.position > 5400
    QTest.mouseRelease(window, Qt.LeftButton, pos=end)
    wait(lambda: 1300 < media.position < 2600 and media.video and media.frame.startTime() < 4000000)
    verify(green)
    print('Single player, silent track, lazy loading, pause, mute, seeking and both surfaces OK')

    for _ in range(3):
        click('mediaToggle')
        click('blankButton')
        wait(lambda: not media.playing and receivers() == 1)
        assert audience.grabWindow().pixelColor(100, 100).name() == '#000000'
        click('blankButton')
        wait(lambda: receivers() == 2 and output.property('ready'))
        assert not media.playing
        verify(green)
    click('mediaToggle')
    click('outputButton')
    wait(lambda: not media.playing and receivers() == 1)
    project()
    verify(green)
    if not native:
        click('mediaToggle')
        wait(lambda: media.playing and receivers() == 2)
        screen = audience.screen()
        engine.displays._remove(screen)
        wait(lambda: not media.playing and receivers() == 1 and not audience.isVisible())
        engine.displays._add(screen)
        settle(200)
        assert not media.playing and not audience.isVisible() and not engine.displays.target
        engine.displays.choice = engine.displays.screens[0]['key']
        project()
        assert not media.playing
        print('Simulated disconnect pauses playback and reconnection never resumes it OK')
    session.sidebar = True
    window.resize(760, 490)
    settle(300)
    verify(green)
    session.sidebar = False
    assert find('mediaSeek').width() > 60
    verify(green)
    ink = session.ink
    ink.selectZoom()
    ink.zoomBox(.1, .3, .5, .7)
    verify(green, .8)
    ink.choose(5)
    ink.thickness = 25
    ink.begin(.3, .5, False)
    ink.extend(.7, .5, 1)
    ink.finish()
    verify((239, 41, 41), .5)
    ink.stop()
    ink.restore()
    click('mediaToggle')
    session.gotoPage(1)
    wait(lambda: media.index == -1 and not temp.exists() and current.property('ready') and receivers() == 0)
    print('Blanking, window recreation, narrow layouts, zoom, ink and page cleanup OK')

    if not native:
        window.requestActivate()
        wait(window.isActive)
        QTest.keyClick(window, Qt.Key_M)
    else:
        session.trigger('media-toggle')
    wait(lambda: media.playing)
    assert not media.video and media.muted and media.player.hasAudio()
    audio = Path(media.player.source().toLocalFile())
    assert media.seekable
    media.seek(media.duration - 250)
    wait(lambda: media.index == -1 and not audio.exists())
    for index in (1, 2):
        media.select(index)
        wait(lambda: media.index == -1)
        assert len(errors) == index and find('playbackError').property('visible'), errors
    session.gotoPage(2)
    wait(lambda: current.property('ready'))
    media.select(0)
    wait(lambda: media.playing and media.video)
    assert media.duration == 1000 and media.player.position() >= 2000
    settle(1450)
    assert media.playing and 2000 <= media.player.position() < 3100
    if native:
        click('mediaStop')
    else:
        QTest.keyClick(window, Qt.Key_Escape)
    wait(lambda: media.index == -1)
    assert (path.parent / 'movie.mp4').exists()
    print('Sound, end of media, missing and invalid files, external Movie segment and repeat OK')

    session.gotoPage(3)
    wait(lambda: current.property('ready') and output.property('ready'))
    settle(100)
    assert media.index == -1  # No implicit consent, even during projection.
    click('outputButton')
    session.gotoPage(2)
    wait(lambda: current.property('ready'))
    project(autoplay=True)
    settle(150)
    assert media.index == -1  # The GIF is only in the upcoming preview.
    session.gotoPage(3)
    wait(lambda: media.playing and media.video and receivers() == 2)
    assert media.clips[0]['animation'] and not find('mediaMute').isVisible()
    temp = Path(media.player.source().toLocalFile())
    assert temp.suffix == '.gif' and media.player.audioOutput() is None
    verify(green)
    wait(lambda: media.video and media.frame.startTime() >= 900000)
    verify(blue)
    wait(lambda: media.video and media.frame.startTime() == 0)
    click('mediaToggle')
    assert not media.playing
    verify(green)
    session.blanked = True
    settle(100)
    session.blanked = False
    wait(lambda: output.property('ready'))
    settle(150)
    assert not media.playing
    media.stop()
    wait(lambda: not temp.exists())
    session.gotoPage(4)
    wait(lambda: media.playing)
    assert media.player.hasAudio() and not media.video
    click('outputButton')
    wait(lambda: not media.playing)
    project()
    assert not media.playing
    session.gotoPage(3)
    wait(lambda: current.property('ready') and output.property('ready'))
    settle(150)
    assert media.index == -1
    media.select(0)
    wait(lambda: media.playing and media.video)
    media.stop()
    # Grant on the current slide rather than navigating into it. A hot reload
    # with unchanged layout preserves the window but must revoke this grant.
    click('outputButton')
    session.gotoPage(4)
    wait(lambda: current.property('ready'))
    project(autoplay=True)
    wait(lambda: media.playing)
    previous = engine.renderer.generation
    engine.renderer.reload()
    wait(lambda: engine.renderer.generation > previous and current.property('ready') and output.property('ready'))
    assert audience.isVisible() and not window.property('allowMediaTriggers')
    session.gotoPage(3)
    wait(lambda: current.property('ready') and output.property('ready'))
    settle(100)
    assert media.index == -1
    print('GIF pixels, repeat, projection opt-in, preview isolation, pause and permission reset on hide/reload OK')

    session.gotoPage(0)
    wait(lambda: current.property('ready') and not engine.renderer.busy and not engine.renderer.scheduler.waiting)
    media.select(0)
    engine.renderer._dispatch()
    assert engine.renderer.busy[1] is media.job
    cancelled = Path(media.job.directory.path())
    session.gotoPage(1)
    assert (cancelled / 'cancel').exists()
    wait(lambda: not engine.renderer.busy and current.property('ready'))
    assert media.index == -1 and len(errors) == 2 and not cancelled.exists()
    session.gotoPage(0)
    for file in (path, path.with_name('copy.pdf')):
        media.select(0)
        wait(lambda: media.playing and media.video)
        temp = Path(media.player.source().toLocalFile())
        previous = engine.renderer.generation
        session.open(QUrl.fromLocalFile(str(file)))
        wait(lambda: engine.renderer.generation > previous and current.property('ready') and not temp.exists())
        assert media.index == -1
    media.select(0)
    wait(lambda: media.playing)
    temp = Path(media.player.source().toLocalFile())
    window.close()
    wait(lambda: not temp.exists() and not engine.renderer.process.processId())
    assert not media.playing and len(errors) == 2
    print('Cancelled requests, reload, replace and close cleanup OK')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', action='store_true')
    parser.add_argument('--codec', default='mpeg4')
    renderer_options(parser)
    args = parser.parse_args()
    if not args.native:
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
        os.environ['QT_QUICK_BACKEND'] = 'software'
    app = create_application([])
    placement = Placement()
    if args.native:
        app.installEventFilter(placement)
    with TemporaryDirectory() as folder:
        path = make_deck(Path(folder), args.codec)
        path.with_name('copy.pdf').write_bytes(path.read_bytes())
        engine = QQmlApplicationEngine()
        errors = []
        engine.warnings.connect(lambda warnings: errors.extend(w.toString() for w in warnings))
        window = load(engine, path, renderer=args.renderer)
        print(app.platformName(), window.rendererInterface().graphicsApi(), window.devicePixelRatio(), args.codec)
        try:
            check(window, engine, path, args.native)
            assert not errors, errors
        finally:
            window.close()
            app.processEvents()


if __name__ == '__main__':
    main()
