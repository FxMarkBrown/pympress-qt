# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise Qt Quick on two virtual screens; inject removal notifications in both orders."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QWindow
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.offscreen import create_offscreen, find_item
from tests.pdf_fixtures import presenter_pdf
from pympressqt.config import QtConfig
from pympressqt.displays import AUTO, LAST
from pympressqt.qt import load


def check(app, window, engine):
    displays, session, renderer = engine.displays, engine.session, engine.renderer
    desk, projector = app.screens()
    assert desk.devicePixelRatio() == 1 and projector.devicePixelRatio() == 1.75
    local, remote = [item['key'] for item in displays.screens]
    assert displays.screens[0]['label'] != displays.screens[1]['label']
    assert '(presenter)' in displays.screens[0]['label']

    def find(name):
        return find_item(window, name)

    def wait(predicate):
        for _ in range(400):
            if predicate():
                return
            QTest.qWait(20)
        raise AssertionError((window.geometry(), audience.geometry(), displays.screens, renderer.error))

    def press(target, key):
        target.requestActivate()
        QTest.qWait(30)
        QTest.keyClick(target, key)
        QTest.qWait(60)

    def click(name):
        item = find(name)
        pos = item.mapToScene(item.boundingRect().center()).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, pos=pos)
        QTest.qWait(80)

    def settings():
        window.requestActivate()
        click('preferencesButton')
        click('settingsTab1')
        return find('screenChoice')

    # A smaller request can reuse a full-screen raster without another render.
    requests = renderer.scheduler.request = Mock(wraps=renderer.scheduler.request)

    def pixels(width, height):
        def ready():
            frames = [frame for (_, frame, priority), _ in requests.call_args_list if priority == 0]
            return (output.property('ready') and frames and (frames[-1].width, frames[-1].height) == (width, height)
                    and any(frame.covers(frames[-1]) for frame in renderer.scheduler.cache))
        wait(ready)
        assert audience.grabWindow().size() == QSize(width, height)

    audience, output, prompt = find('audience'), find('output'), find('disclosure')
    wait(lambda: find('current').property('ready'))

    def toggle_output():
        window.showOutput()
        if prompt.property('visible') and prompt.property('canAccept'):
            wait(lambda: prompt.property('opened'))
            click('disclosureAccept')

    presenter = window.geometry()
    assert presenter.size() == QSize(1200, 700)
    assert not audience.isVisible() and displays.choice == AUTO and displays.target == remote
    generation = renderer.generation
    session.editNote('private note')
    press(window, Qt.Key_F11)
    wait(lambda: prompt.property('opened'))
    assert not audience.isVisible()
    click('disclosureAccept')
    assert audience.screen() == projector and audience.visibility() == QWindow.FullScreen
    pixels(2560, 1440)
    press(audience, Qt.Key_Escape)
    assert audience.visibility() == QWindow.Windowed
    pixels(1680, 945)
    press(audience, Qt.Key_Escape)
    assert not audience.isVisible()
    toggle_output()
    pixels(1680, 945)
    print('First F11 on the 175% projector, physical PDF pixels and both Escape actions OK')

    audience.setGeometry(-2440, 230, 850, 510)
    QTest.qWait(200)
    original = audience.geometry()
    for _ in range(12):
        toggle_output()
        assert not audience.isVisible()
        toggle_output()
        QTest.qWait(20)
        assert audience.geometry() == original, (original, audience.geometry())
    for _ in range(12):
        displays.toggleFull()
        QTest.qWait(20)
        displays.toggleFull()
        QTest.qWait(20)
        # Native full screen restoration can round a fractional position once.
        assert audience.size() == original.size()
        assert (audience.position() - original.topLeft()).manhattanLength() <= 1
    restored = audience.geometry()
    assert window.geometry() == presenter
    print('Negative origin, twelve hide/show and twelve full-screen cycles without drift OK')

    choice = settings()
    assert choice.property('currentIndex') == 0
    choice.forceActiveFocus()
    press(window, Qt.Key_Down)
    assert find('preferences').property('screenKey') == LAST
    click('preferencesCancel')
    assert displays.choice == AUTO
    choice = settings()
    assert choice.property('currentIndex') == 0
    choice.forceActiveFocus()
    press(window, Qt.Key_Down)
    press(window, Qt.Key_Down)
    click('preferencesAccept')
    assert displays.choice == local and audience.screen() == projector
    toggle_output()
    toggle_output()
    assert audience.screen() == desk
    pixels(960, 540)
    audience.setGeometry(140, 110, 960, 540)
    QTest.qWait(60)
    toggle_output()
    displays.choice = LAST
    toggle_output()
    assert audience.geometry().getRect() == (140, 110, 960, 540)
    toggle_output()
    displays.choice = AUTO
    toggle_output()
    QTest.qWait(150)
    assert audience.screen() == projector and audience.size() == restored.size()
    assert (audience.position() - restored.topLeft()).manhattanLength() <= 1
    for _ in range(5):
        for key in (local, remote):
            toggle_output()
            displays.choice = key
            toggle_output()
            QTest.qWait(30)
        assert (audience.position() - restored.topLeft()).manhattanLength() <= 1
    displays.choice = AUTO
    assert renderer.generation == generation and session.note == 'private note'
    assert window.geometry() == presenter
    print('Settings cancel/apply, deferred routing, per-screen placement and notes OK')

    assert session.startAutoplay(0, 1, 10000, True)
    output_view = next(view for (view, _, priority), _ in reversed(requests.call_args_list) if priority == 0)
    displays._remove(projector)
    assert not audience.isVisible() and not session.autoplay and not output.property('ready')
    wait(lambda: output_view not in renderer._viewports and not renderer.scheduler.predictions)
    assert displays.target == AUTO and window.visibility() == QWindow.Windowed
    toggle_output()
    wait(lambda: prompt.property('opened'))
    assert not prompt.property('canAccept') and find('disclosureDisplay').property('currentIndex') == -1
    displays._add(projector)
    QTest.qWait(180)
    assert not prompt.property('opened') and not audience.isVisible()
    replacement = displays.screens[1]['key']
    assert replacement != remote and displays.target == AUTO
    displays.project(remote, True)
    assert not audience.isVisible()
    settings()
    click('preferencesAccept')
    assert displays.target == AUTO
    press(window, Qt.Key_F11)
    wait(lambda: prompt.property('opened'))
    assert prompt.property('fullscreen') and not prompt.property('canAccept')
    click('disclosureDisplay')
    press(window, Qt.Key_End)
    press(window, Qt.Key_Return)
    assert prompt.property('targetKey') == replacement and prompt.property('canAccept')
    click('disclosureAccept')
    assert audience.visibility() == QWindow.FullScreen and audience.screen() == projector
    pixels(2560, 1440)
    print('Disconnect stops autoplay, rejects stale IDs and requires an explicit choice after reconnection OK')

    # Simulate a platform that migrates the window before reporting the unplug.
    displays._output_changed(desk)
    assert not audience.isVisible() and displays.target == AUTO
    displays._remove(projector)
    assert settings().property('currentIndex') == -1
    displays._add(projector)
    QTest.qWait(160)
    assert find('screenChoice').property('currentIndex') == -1
    click('preferencesCancel')
    assert not audience.isVisible() and displays.target == AUTO
    displays.choice = AUTO
    toggle_output()
    wait(lambda: output.property('ready'))
    displays._desk_changed(projector)
    assert not audience.isVisible() and window.visibility() == QWindow.Minimized
    displays._remove(desk)
    assert displays.target == AUTO and session.note == 'private note'
    previous = session.config.window_placement
    displays.rememberPresenter()
    assert session.config.window_placement == previous
    displays._add(desk)
    window.showNormal()
    QTest.qWait(180)
    window.setGeometry(115, 124, 980, 640)
    QTest.qWait(80)
    assert window.close()
    assert session.config.window_placement[:2] == (980, 640)
    print('Migration before unplug, protected presenter, invalidated settings selection and close placement OK')


def main():
    # Disjoint virtual geometries and different effective DPRs.
    app = create_offscreen(dict(name='Panel', width=1920, height=1080, logicalDpi=96, logicalBaseDpi=96),
                           dict(name='Projector', x=-2560, y=120, width=2560, height=1440,
                                logicalDpi=168, logicalBaseDpi=96))
    engine = QQmlApplicationEngine()
    errors = []
    engine.warnings.connect(lambda messages: errors.extend(m.toString() for m in messages))
    config = QtConfig()
    config.language = 'en'
    config.window_placement = 1200, 700, .25, .5
    with TemporaryDirectory() as folder:
        path = Path(folder) / 'projection.pdf'
        path.write_bytes(presenter_pdf())
        window = load(engine, path, config=config)
        try:
            check(app, window, engine)
            assert not errors, errors
        finally:
            window.close()
            app.processEvents()


if __name__ == '__main__':
    main()
