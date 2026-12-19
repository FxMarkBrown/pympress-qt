"""Run the presenter interactions without opening a desktop window on Windows."""

import argparse
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copyfile

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QUrl
from PySide6.QtGui import (QFileOpenEvent, QFont, QFontDatabase, QGuiApplication, QInputDevice, QPointingDevice,
                           QRawFont, QTabletEvent, QWindow)
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

# Import the installed package before adding the checkout for fixtures. The worker
# starts in the same package's parent, not in the checkout.
if '--installed' in sys.argv[1:]:
    from importlib.util import find_spec
    import pympressqt

    assert Path(pympressqt.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()), pympressqt.__file__
    for name in ('gi', 'cairo', 'watchdog', 'pympress', 'pympressqt.render.poppler'):
        assert find_spec(name) is None, f'Unexpected package in the isolated environment: {name}'
    share = Path(pympressqt.__file__).parent / 'share'
    assert not list(share.rglob('*.pdf'))
    assert not (share / 'xml').exists() and not (share / 'css').exists()
    assert not (share / 'qml/DirectPdf.qml').exists()
    assert not list((share / 'locale').glob('*/LC_MESSAGES'))
    print('Testing installed package:', pympressqt.__file__)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pympressqt.config import QtConfig
from pympressqt.qt import SHARE, _apply, load, renderer_options
from tests.offscreen import create_offscreen, find_item
from pympressqt.render.scheduler import Frame, Scheduler
from tests.pdf_fixtures import interactive_pdf, make_pdf, presenter_pdf
from pympressqt.pages import PdfPage
from tests import SAMPLES


def check_icons():
    """The installed fallback must cover every icon, even on a host with Segoe."""
    folder = SHARE / 'qml'
    font = QRawFont(str(folder / 'FluentIcons.ttf'), 16)
    assert font.isValid() and font.familyName() == 'PympressQtIcons'
    codes = {int(code, 16) for item in folder.glob('*.qml')
             for code in re.findall(r'\\u([eEfF][0-9a-fA-F]{3})', item.read_text('utf8'))}
    assert codes and all(font.supportsCharacter(code) for code in codes)
    if not {'Segoe Fluent Icons', 'Segoe MDL2 Assets'}.intersection(QFontDatabase.families()):
        assert QRawFont.fromFont(QFont(font.familyName())).familyName() == font.familyName()
    print(f'Fluent icon coverage OK ({len(codes)} glyphs)')


def check_scheduler():
    first = Frame(1, 0, 100, 100)
    second = Frame(1, 1, 100, 100)
    third = Frame(1, 2, 100, 100)
    small = Frame(1, 0, 50, 50)
    queue = Scheduler(2 * first.cost)
    queue.request(1, second, 2)
    queue.request(2, small, 1)
    queue.request(3, first, 0)
    assert queue.next_frame() == first
    assert set(queue.complete(first, object())) == {2, 3}
    assert queue.request(2, small, 1) == first
    assert queue.next_frame() == second
    queue.request(1, third, 2)
    assert not queue.needed(second)
    assert not queue.complete(second, object()) and second not in queue.cache
    queue.complete(third, object())
    assert queue.lookup(small) == first
    queue.predict([second])
    queue.complete(second, object())
    assert list(queue.cache) == [first, second] and queue.bytes == queue.budget
    assert queue.lookup(first._replace(generation=2)) is None
    assert queue.lookup(first._replace(crop=PdfPage.RIGHT)) is None
    queue.clear()
    for page in range(1000):
        queue.request(1, first._replace(page=page), 0)
    assert len(queue.waiting) == 1 and queue.next_frame().page == 999
    print('Priority, shared resolutions, superseded results, byte LRU and generations OK')


def check(window, renderer, pdf_path):
    def find(name):
        return find_item(window, name)

    def expect(obj, prop, expected):
        for _ in range(250):
            if obj.property(prop) == expected:
                return
            QTest.qWait(20)
        raise AssertionError((obj.objectName(), prop, obj.property(prop), expected))

    def wait_for(predicate, title):
        for _ in range(500):
            if predicate():
                return
            QTest.qWait(20)
        raise AssertionError((title, renderer.error, renderer.busy, renderer.watch.path, renderer.generation))

    def wait_for_rasters():
        wait_for(lambda: renderer.busy is None and renderer.scheduler.next_frame() is None, 'frame queue')

    def press(key, modifiers=Qt.NoModifier):
        QTest.keyClick(window, key, modifiers)
        QTest.qWait(40)

    def center(name):
        obj = find(name)
        return obj.mapToScene(obj.boundingRect().center()).toPoint()

    def sync_layout():
        # Run a software frame before measuring geometry. A fixed delay does not
        # guarantee that Qt Quick has repositioned rows and list delegates.
        QGuiApplication.processEvents()  # Deliver pending window resizes first.
        window.grabWindow()

    def click(name):
        sync_layout()
        QTest.mouseClick(window, Qt.LeftButton, pos=center(name))
        QTest.qWait(70)

    def drag(start, end, button=Qt.LeftButton, modifiers=Qt.NoModifier):
        QTest.mousePress(window, button, modifiers, pos=start)
        for n in range(1, 9):
            QTest.mouseMove(window, start + (end - start) * (n / 8), 5)
        QTest.mouseRelease(window, button, modifiers, pos=end)
        QTest.qWait(65)

    def tablet(tip, points):
        device = QPointingDevice('Test pen', 700 + tip.value, QInputDevice.DeviceType.Stylus, tip,
                                 QInputDevice.Capability.Position | QInputDevice.Capability.Pressure,
                                 1, 3, parent=window)
        for index, (pos, pressure) in enumerate(points):
            if index == 0:
                kind, button, buttons = QEvent.TabletPress, Qt.LeftButton, Qt.LeftButton
            elif index == len(points) - 1:
                kind, button, buttons = QEvent.TabletRelease, Qt.LeftButton, Qt.NoButton
            else:
                kind, button, buttons = QEvent.TabletMove, Qt.NoButton, Qt.LeftButton
            event = QTabletEvent(kind, device, pos, window.mapToGlobal(pos), pressure,
                                 0, 0, 0, 0, 0, Qt.NoModifier, button, buttons)
            QGuiApplication.sendEvent(window, event)
            QTest.qWait(15)

    def check_layout(sidebar):
        expect(window, 'sidebar', sidebar)
        expect(find('parallelButton'), 'selected', not sidebar)
        expect(find('sidebarButton'), 'selected', sidebar)
        sync_layout()
        left, timer, right = (find(name) for name in ('leftTools', 'timerTools', 'rightTools'))
        bounds = [(row.x(), row.x() + row.width()) for row in (left, timer, right)]
        assert bounds[0][1] < bounds[1][0] and bounds[1][1] < bounds[2][0], (window.width(), bounds)
        current, upcoming, panel = (find(name) for name in ('current', 'next', 'panel'))
        tools = find('textTools')
        assert panel.height() >= 125 and tools.x() >= 0, (window.size(), panel.size(), tools.x(), tools.width())
        if sidebar:
            assert current.width() > upcoming.width() and panel.width() == upcoming.width()
        else:
            assert abs(current.width() - upcoming.width()) <= 1
            assert current.height() == upcoming.height()
            assert panel.width() >= current.width() + upcoming.width()

    window.resize(1440, 900)
    window.requestActivate()
    QTest.qWait(450)
    expect(window, 'ready', False)
    expect(window, 'count', 0)
    expect(find('emptyState'), 'visible', True)
    expect(find('emptyOpen'), 'enabled', True)
    assert window.title() == 'PympressQt' and not renderer.process.processId()
    assert find('emptyTitle').property('text') == 'Open a PDF presentation to begin.'
    assert not find('outputButton').property('enabled')
    app = QGuiApplication.instance()
    app.sendEvent(app, QFileOpenEvent(QUrl('https://example.org/talk.pdf')))
    app.sendEvent(app, QFileOpenEvent(str(pdf_path.parent)))
    assert not renderer.process.processId() and window.property('session').source.isEmpty()
    app.sendEvent(app, QFileOpenEvent(str(pdf_path)))
    expect(window, 'count', 6)
    expect(find('current'), 'ready', True)
    expect(find('next'), 'ready', True)
    expect(window, 'typing', False)
    check_layout(False)
    session = window.property('session')
    # Check before the test fixtures themselves import pikepdf.
    worker_only = {'PySide6.QtPdf', 'pypdfium2', 'pikepdf', 'pympressqt.render.worker', 'pympressqt.pdf_snapshot'}
    assert not worker_only.intersection(sys.modules), worker_only.intersection(sys.modules)
    assert renderer.process.processId() and renderer.backend_ready
    deferred = ('preferences', 'overview', 'jump', 'webLink', 'estimateDialog', 'timingReport', 'autoplayDialog',
                'commentEditor', 'unsaved', 'commentError', 'inkSettings', 'mediaToggle', 'timerMenu', 'modeMenu',
                'savePdfDialog', 'openPdfDialog')
    for name in deferred:
        assert window.findChild(QObject, name) is None, name
    print('Presenter ready without constructing unopened tools OK')

    def change_language(language):
        press(Qt.Key_Comma, Qt.ControlModifier)
        expect(settings, 'opened', True)
        expect(window, 'fileCommands', False)
        find('languageChoice').setProperty('currentIndex', session.config.languages.index(language))
        click('preferencesAccept')
        expect(settings, 'visible', False)
        assert session.config.language == language

    initial = session.preferences()
    click('preferencesButton')
    settings = find('preferences')
    expect(settings, 'opened', True)
    click('paperChoice')
    click('settingsTab3')
    find('layoutChoice').setProperty('currentIndex', 1)
    click('settingsTab1')
    find('cacheChoice').setProperty('currentIndex', 0)
    click('exitInkChoice')
    click('settingsTab2')
    expect(find('shortcutList'), 'count', len(session.keys))

    def edit_next(value, valid):
        click('key-next-page')
        expect(find('key-next-page'), 'activeFocus', True)
        press(Qt.Key_A, Qt.ControlModifier)
        QGuiApplication.clipboard().setText(value)
        press(Qt.Key_V, Qt.ControlModifier)
        expect(find('key-next-page'), 'text', value)
        expect(find('preferencesAccept'), 'enabled', valid)
        assert bool(settings.property('shortcutError')) != valid

    edit_next('Left', False)
    edit_next('Esc', False)
    edit_next('F8', True)
    click('preferencesExtra')
    expect(find('key-next-page'), 'text', initial['defaults']['next-page'])
    edit_next('F8', True)
    click('preferencesCancel')
    assert session.preferences() == initial
    press(Qt.Key_Comma, Qt.ControlModifier)
    expect(find('layoutChoice'), 'currentIndex', 0)
    click('settingsTab1')
    expect(find('cacheChoice'), 'currentIndex', initial['cacheSizes'].index(initial['cacheMiB']))
    expect(find('exitInkChoice'), 'checked', initial['exitInk'])
    click('settingsTab2')
    expect(find('key-next-page'), 'text', initial['keys']['next-page'])
    edit_next('F8', True)
    listing = find('shortcutList')
    listing.positionViewAtEnd()
    sync_layout()
    expect(find('key-preferences'), 'text', 'Ctrl+,')
    listing.positionViewAtBeginning()
    sync_layout()
    expect(find('key-next-page'), 'text', 'F8')
    click('settingsTab0')
    click('settingsTab2')
    expect(find('key-next-page'), 'text', 'F8')
    click('preferencesAccept')
    press(Qt.Key_Right)
    expect(window, 'page', 0)
    press(Qt.Key_F8)
    expect(window, 'page', 1)
    press(Qt.Key_Left)
    click('preferencesButton')
    click('settingsTab2')
    edit_next(initial['keys']['next-page'], True)
    click('preferencesAccept')
    assert session.preferences() == initial
    click('preferencesButton')
    find('notesSize').setProperty('value', 32)
    click('paperChoice')
    click('settingsTab3')
    find('layoutChoice').setProperty('currentIndex', 1)
    click('settingsTab1')
    find('inkChoice').setProperty('currentIndex', 3)
    find('cacheChoice').setProperty('currentIndex', 0)
    click('exitInkChoice')
    click('preferencesAccept')
    check_layout(True)
    assert session.preferences() == dict(initial, sidebar=True, noteSize=32, paper=True, exitInk=False,
                                         inkMode='global', cacheMiB=128)
    assert renderer.scheduler.budget == initial['cacheMiB'] * 1024**2
    assert session.applyPreferences(initial)
    QTest.qWait(80)
    check_layout(False)
    print('Settings draft, conflicts, reset, cancellation and live shortcut rebinding OK')

    dialogs = {}
    for language in ('en', 'zh_CN'):
        change_language(language)
        english = language == 'en'
        assert (settings.property('title') == 'Settings') == english
        assert (find('preferencesAccept').property('text') == 'Apply') == english
        assert find('notes').property('text') == ''
        assert (find('notes').property('placeholderText') == 'Click to add notes') == english
        assert session.shortcutError({'a': 'Esc'}).startswith('Invalid') == english
        for save in (False, True):
            if save:
                session.save(True)
            else:
                window.dispatch('pick-file')
            dialog = find('savePdfDialog' if save else 'openPdfDialog')
            assert dialog is dialogs.setdefault(save, dialog)
            expect(dialog, 'visible', True)
            expect(window, 'fileCommands', False)
            assert (dialog.property('title') == ('Save PDF as' if save else 'Open presentation')) == english
            dialog.reject()
            expect(window, 'fileCommands', True)
            assert not session.blocked and not session.dirty
            window.requestActivate()
            QTest.qWait(60)
        for width, height in ((760, 490), (820, 560), (1050, 685), (1180, 720), (1920, 1080), (1440, 900)):
            window.resize(width, height)
            QTest.qWait(70)
            check_layout(False)
            click('sidebarButton')
            check_layout(True)
            press(Qt.Key_B)
            check_layout(True)
            press(Qt.Key_B)
            click('parallelButton')
    print('English and Simplified Chinese labels, empty speaker notes, errors and dual-layout geometry OK')

    def layout_settings():
        click('preferencesButton')
        click('settingsTab3')
        expect(find('layoutChoice'), 'visible', True)

    def choose(name, index):
        click(name)
        press(Qt.Key_Home)
        for _ in range(index):
            press(Qt.Key_Down)
        press(Qt.Key_Return)

    def move_handle(name, dx, dy):
        start = center(name)
        target = start + QPoint(dx, dy)
        drag(start, target)
        error = center(name) - target
        assert abs(error.x() if dx else error.y()) <= 1, (name, start, target, center(name))

    profile = session.preferences()
    current, editor = find('current'), find('notes')
    with TemporaryDirectory() as folder:
        session.config.legacy = Path(folder) / 'pympress.ini'
        source = (b'[presenter]\nnext_slide_count = 4\n[layout]\nhighlight = {}\n'
                  b'notes = {"orientation":"horizontal","children":["notes",'
                  b'{"orientation":"vertical","children":["current","next"]}]}')
        session.config.legacy.write_bytes(source)
        for action in ('Cancel', 'Accept'):
            layout_settings()
            expect(find('layoutWarning'), 'visible', True)
            choose('importChoice', 1)
            expect(find('layoutChoice'), 'currentIndex', 1)
            expect(find('positionChoice'), 'currentIndex', 2)
            expect(find('previewChoice'), 'currentIndex', 3)
            assert session.preferences() == profile
            click('preferences' + action)
        assert session.config.legacy.read_bytes() == source
        session.config.legacy = None
    assert session.sidebar and session.panes['sidebar-notes'] == 'left'
    assert find('panel').x() == 0 and center('current').x() > center('panel').x()
    assert center('current').y() < center('next').y()
    move_handle('grip', 65, 0)
    move_handle('rowGrip', 0, 45)
    for i, name in enumerate(('next', 'preview1', 'preview2', 'preview3')):
        item = find(name)
        expect(item, 'page', i + 1)
        expect(item, 'ready', True)
        assert item.property('priority') > current.property('priority')
        assert not item.property('interactive') and not item.property('media') and not item.property('ink')
    imported = session.panes
    press(Qt.Key_V)
    layout_settings()
    choose('positionChoice', 1)
    choose('previewChoice', 2)
    click('preferencesAccept')
    assert center('current').y() > center('panel').y()
    move_handle('grip', 50, 0)
    move_handle('rowGrip', 0, 55)
    assert session.panes['parallel-width'] > .5 and session.panes['parallel-height'] > 0
    assert session.panes['stack-width'] == imported['stack-width'] and session.panes['previews'] == 3
    assert find('current') is current and find('notes') is editor
    click('preview2')
    expect(window, 'page', 3)
    assert session.previewPages == [4, 5]
    press(Qt.Key_Home)
    for sidebar, positions in ((False, ['top', 'bottom']), (True, ['top', 'bottom', 'left', 'right'])):
        for position in positions:
            values = session.preferences()
            values['panes']['sidebar-notes' if sidebar else 'parallel-notes'] = position
            for limit in (0, 1):
                for key, bounds in session.config.pane_ratios.items():
                    values['panes'][key] = bounds[1 + limit]
                window.resize(760, 490)
                assert session.applyPreferences(dict(values, sidebar=sidebar))
                sync_layout()
                for name in ('current', 'next', 'preview1', 'preview2', 'panel'):
                    item = find(name)
                    rect = item.mapRectToScene(item.boundingRect())
                    assert rect.width() > 0 and rect.height() > 0 and rect.left() >= 0 and rect.top() >= 0
                    assert rect.right() <= window.width() and rect.bottom() <= window.height(), (
                        name, rect, window.size())
                tools = find('textTools')
                assert tools.x() >= 0 and current.width() >= 340, (
                    sidebar, position, limit, current.size(), find('panel').size(), tools.x(), tools.width())
    window.resize(1440, 900)
    QTest.qWait(180)
    layout_settings()
    expect(find('importChoice'), 'visible', False)
    click('preferencesExtra')
    expect(find('previewChoice'), 'currentIndex', 0)
    expect(find('layoutChoice'), 'currentIndex', 0)
    click('preferencesAccept')
    assert session.preferences() == profile
    assert renderer.scheduler.peak <= renderer.scheduler.budget
    check_layout(False)
    print('Opt-in GTK import, two-axis resize, previews, extreme splits, narrow windows and reset OK')
    find('sidebarButton').forceActiveFocus(Qt.TabFocusReason)
    expect(find('sidebarButton'), 'visualFocus', True)
    press(Qt.Key_Space)
    check_layout(True)
    expect(window, 'page', 0)
    press(Qt.Key_Escape)
    press(Qt.Key_Space)
    expect(window, 'page', 1)
    origin = center('grip')
    destination = origin - QPoint(120, 0)
    QTest.mousePress(window, Qt.LeftButton, pos=origin)
    QTest.mouseMove(window, destination)
    QTest.mouseRelease(window, Qt.LeftButton, pos=destination)
    assert abs(center('grip').x() - destination.x()) <= 1
    split = window.property('split')
    click('parallelButton')
    click('paperButton')
    expect(window, 'lightPanel', True)
    press(Qt.Key_V)
    expect(window, 'lightPanel', False)
    expect(window, 'split', split)
    press(Qt.Key_V)
    expect(window, 'lightPanel', True)
    click('paperButton')
    press(Qt.Key_Home)
    print('Geometry, layout controls, keyboard focus, splitter and notes theme OK')
    assert find('blankButton').property('hint').endswith('Ctrl+F8')
    press(Qt.Key_F8, Qt.ControlModifier)
    expect(window, 'blanked', True)
    press(Qt.Key_B)
    expect(window, 'blanked', False)
    print('Custom GTK accelerator, Qt shortcut and tooltip agree')
    press(Qt.Key_Right)
    expect(window, 'page', 1)
    press(Qt.Key_Left)
    press(Qt.Key_V)
    expect(window, 'sidebar', True)
    press(Qt.Key_V)
    expect(window, 'sidebar', False)
    press(Qt.Key_G)
    expect(find('jump'), 'opened', True)
    press(Qt.Key_2)
    press(Qt.Key_0)
    expect(find('jumpAccept'), 'enabled', False)
    press(Qt.Key_Return)
    expect(find('jump'), 'opened', True)
    expect(window, 'page', 0)
    press(Qt.Key_A, Qt.ControlModifier)
    press(Qt.Key_4)
    press(Qt.Key_Return)
    expect(window, 'page', 3)
    press(Qt.Key_D)
    expect(find('overview'), 'opened', True)
    tile = find('thumbnail3')
    for _ in range(250):
        if tile.property('item') is not None:
            break
        QTest.qWait(20)
    thumbnail = tile.property('item')
    assert thumbnail is not None and thumbnail.property('page') == 3
    expect(thumbnail, 'ready', True)
    press(Qt.Key_Right)
    press(Qt.Key_Return)
    expect(window, 'page', 4)
    press(Qt.Key_End)
    expect(find('next'), 'valid', False)
    press(Qt.Key_Home)
    expect(window, 'page', 0)
    press(Qt.Key_P)
    expect(window, 'paused', False)
    expect(window, 'overtime', True)
    assert find('elapsedTime').property('color').name() == '#ffbf75'
    press(Qt.Key_R)
    expect(window, 'overtime', False)
    expect(window, 'seconds', 0)
    expect(window, 'paused', True)
    print('Navigation, layout, jump, overview, timer OK')
    assert not renderer.bookmarks
    window.gotoPage(2)
    expect(find('current'), 'ready', True)
    expect(find('commentsButton'), 'visible', True)
    click('current')
    expect(window, 'page', 2)  # No link on a plain slide.
    press(Qt.Key_Home)
    expect(find('current'), 'ready', True)
    click('editButton')
    expect(window, 'typing', True)
    press(Qt.Key_A, Qt.ControlModifier)
    QGuiApplication.clipboard().setText(SAMPLES['draft'])
    press(Qt.Key_V, Qt.ControlModifier)
    press(Qt.Key_B)
    press(Qt.Key_F8, Qt.ControlModifier)
    expect(window, 'blanked', False)
    press(Qt.Key_Escape)
    expect(window, 'typing', False)
    expect(window, 'blanked', False)
    expect(find('notes'), 'text', SAMPLES['draft'] + 'b')
    press(Qt.Key_Right)
    assert SAMPLES['draft'] not in find('notes').property('text')
    press(Qt.Key_Left)
    expect(find('notes'), 'text', SAMPLES['draft'] + 'b')
    print('Chinese notes and editor shortcuts OK')
    click('outputButton')
    expect(find('disclosure'), 'opened', True)
    click('disclosureAccept')
    audience, output = find('audience'), find('output')
    expect(audience, 'visible', True)
    expect(output, 'ready', True)
    assert audience.findChild(QObject, 'notes') is None
    window.requestActivate()
    QTest.qWait(100)
    first_frame = audience.grabWindow()
    press(Qt.Key_P)
    change_language('en')
    expect(find('notes'), 'text', SAMPLES['draft'] + 'b')
    expect(window, 'paused', False)
    assert audience.grabWindow() == first_frame
    change_language('zh_CN')
    press(Qt.Key_V)
    expect(window, 'paused', False)
    expect(find('notes'), 'text', SAMPLES['draft'] + 'b')
    press(Qt.Key_D)
    press(Qt.Key_Right)
    expect(find('tiles'), 'currentIndex', 1)
    expect(output, 'page', 0)
    assert audience.grabWindow() == first_frame
    press(Qt.Key_Escape)
    expect(find('overview'), 'opened', False)
    expect(window, 'page', 0)
    press(Qt.Key_V)
    press(Qt.Key_R)
    expect(find('current'), 'ready', True)
    assert audience.grabWindow() == first_frame
    print('Layout switch and overview cancellation preserve the audience frame OK')
    press(Qt.Key_T)
    expect(find('estimateDialog'), 'opened', True)
    assert not window.property('fileCommands')
    for name in ('timingReport', 'autoplayDialog'):
        assert window.findChild(QObject, name) is None, name
    find('talkDuration').setProperty('text', '10:30')
    press(Qt.Key_Return)
    expect(window, 'talkTime', 630)
    click('timerButton')
    expect(find('timerMenu'), 'visible', True)
    click('autoplayCommand')
    expect(find('autoplayDialog'), 'opened', True)
    expect(window, 'fileCommands', False)
    find('autoFirst').setProperty('text', '2')
    find('autoLast').setProperty('text', '2')
    expect(find('autoplayDialogAccept'), 'enabled', False)
    find('autoLast').setProperty('text', '3')
    find('autoInterval').setProperty('text', '0.01')
    expect(find('autoplayDialogAccept'), 'enabled', False)
    find('autoInterval').setProperty('text', '0.65')
    expect(find('autoplayDialogAccept'), 'enabled', True)
    assert audience.grabWindow() == first_frame
    click('autoplayDialogAccept')
    expect(window, 'autoplay', True)
    expect(window, 'page', 1)
    expect(window, 'paused', False)
    expect(window, 'page', 2)
    expect(find('next'), 'page', 1)
    press(Qt.Key_P)
    expect(window, 'paused', True)
    QTest.qWait(730)
    expect(window, 'page', 2)
    press(Qt.Key_P)
    expect(window, 'page', 1)
    press(Qt.Key_B)
    expect(window, 'holdSlides', True)
    QTest.qWait(730)
    expect(window, 'page', 1)
    press(Qt.Key_B)
    expect(output, 'ready', True)
    click('preferencesButton')
    expect(window, 'holdSlides', True)
    QTest.qWait(730)
    expect(window, 'page', 1)
    press(Qt.Key_Escape)
    expect(settings, 'visible', False)
    click('editButton')
    expect(window, 'typing', True)
    QTest.qWait(730)
    expect(window, 'page', 1)
    press(Qt.Key_Escape)
    expect(window, 'typing', False)
    expect(window, 'page', 2)
    press(Qt.Key_Escape)
    expect(window, 'autoplay', False)
    expect(window, 'paused', False)
    expect(find('next'), 'page', 3)
    press(Qt.Key_R)
    expect(output, 'ready', True)
    before_report = audience.grabWindow()
    # Closing a menu while editing should return to notes, not enable slide shortcuts.
    click('editButton')
    expect(find('notes'), 'activeFocus', True)
    click('timerButton')
    expect(find('timerMenu'), 'opened', True)
    press(Qt.Key_Escape)
    expect(find('timerMenu'), 'visible', False)
    expect(find('notes'), 'activeFocus', True)
    # Keep a non-modal popup alive across the end of editing. This reproduces the
    # stale focus restoration without relying on platform-specific hover delays.
    feedback = find('editFeedback')
    feedback.show('Focus check', 10000)
    expect(feedback, 'visible', True)
    press(Qt.Key_Escape)
    expect(window, 'fileCommands', True)
    press(Qt.Key_T, Qt.ControlModifier)
    expect(find('timingReport'), 'opened', True)
    expect(find('reportRows'), 'activeFocus', True)
    assert find('reportRows').property('count') >= 2
    assert audience.findChild(QObject, 'timingReport') is None and audience.grabWindow() == before_report
    assert session.timingReport()['visits'] >= 4
    press(Qt.Key_Escape)
    # Shortcuts remain disabled until the modal report finishes its exit transition.
    expect(find('timingReport'), 'visible', False)
    expect(window, 'fileCommands', True)
    assert not find('notes').property('activeFocus')
    feedback.hide()
    press(Qt.Key_P, Qt.ControlModifier | Qt.ShiftModifier)
    expect(find('autoplayDialog'), 'opened', True)
    find('autoFirst').setProperty('text', '1')
    find('autoLast').setProperty('text', '2')
    find('autoInterval').setProperty('text', '0.3')
    click('autoLoop')
    click('autoplayDialogAccept')
    expect(window, 'autoplay', True)
    expect(window, 'page', 1)
    expect(find('next'), 'valid', False)
    expect(window, 'autoplay', False)
    expect(window, 'paused', True)
    assert session.timingReport()['visits'] == 2
    press(Qt.Key_R)
    press(Qt.Key_Home)
    session.talkTime = 1
    expect(output, 'ready', True)
    expect(find('current'), 'ready', True)
    assert audience.grabWindow() == first_frame
    print('Autoplay range, loop preview, pause, blank, editing, end, estimate and private timing report OK')
    press(Qt.Key_L)
    QTest.mouseMove(window, center('current'))
    QTest.qWait(75)
    expect(output, 'laser', True)
    press(Qt.Key_L)
    expect(output, 'laser', False)
    press(Qt.Key_B)
    expect(output, 'visible', False)
    expect(find('blankButton'), 'highlighted', True)
    press(Qt.Key_V)
    expect(window, 'blanked', True)
    press(Qt.Key_Right)
    assert audience.grabWindow().pixelColor(480, 270).name() == '#000000'
    press(Qt.Key_B)
    expect(output, 'ready', True)
    expect(output, 'page', 1)
    QTest.qWait(240)
    assert audience.grabWindow().pixelColor(85, 105).lightness() > 150
    window.requestActivate()
    expect(window, 'active', True)
    ink = window.property('session').ink
    click('inkButton')
    expect(ink, 'active', True)
    click('inkSettingsButton')
    expect(find('inkSettings'), 'opened', True)
    press(Qt.Key_B)
    expect(window, 'blanked', False)
    press(Qt.Key_Escape)
    expect(find('inkSettings'), 'visible', False)
    expect(ink, 'active', True)
    press(Qt.Key_6)
    expect(ink, 'pen', 6)
    midpoint = center('current')
    drag(midpoint - QPoint(80, 0), midpoint + QPoint(80, 0))
    expect(ink, 'marked', True)
    change_language('en')
    original = session.preferences()
    ink_frame = audience.grabWindow()
    values = dict(original, sidebar=True, panes={**original['panes'], 'sidebar-notes': 'right', 'previews': 4})
    assert session.applyPreferences(values)
    expect(find('preview3'), 'ready', True)
    QTest.qWait(220)
    assert find('current') is current and audience.grabWindow() == ink_frame
    assert session.applyPreferences(original)
    QTest.qWait(200)
    expect(ink, 'marked', True)
    expect(ink, 'active', True)
    assert window.grabWindow().pixelColor(midpoint).name() == '#0060ff'
    assert audience.grabWindow().pixelColor(480, 270).name() == '#0060ff'
    press(Qt.Key_Delete)
    expect(ink, 'marked', False)
    press(Qt.Key_5)
    press(Qt.Key_Escape)
    expect(ink, 'active', False)
    print('Drawing, projection, popup focus and pen shortcuts OK')
    print('Audience, laser, blanking and restored pixels OK')
    with TemporaryDirectory() as directory:
        other = Path(directory) / SAMPLES['second_file']
        copyfile(pdf_path, other)
        window.openPdf(QUrl.fromLocalFile(str(other)))
        expect(audience, 'visible', False)
        expect(window, 'page', 0)
        expect(find('notes'), 'text', '')
        expect(find('current'), 'ready', True)
        click('outputButton')
        expect(find('disclosure'), 'opened', True)
        expect(audience, 'visible', False)
        expect(find('disclosureCancel'), 'activeFocus', True)
        expect(find('mediaTriggers'), 'visible', False)
        press(Qt.Key_Return)
        expect(find('disclosure'), 'opened', False)
        expect(audience, 'visible', False)
        click('outputButton')
        press(Qt.Key_Escape)
        expect(audience, 'visible', False)
        press(Qt.Key_F11)
        expect(find('disclosure'), 'opened', True)
        expect(audience, 'visible', False)
        click('disclosureAccept')
        expect(audience, 'visible', True)
        expect(output, 'ready', True)
        assert audience.visibility() == QWindow.FullScreen
        press(Qt.Key_F11)
        assert audience.visibility() == QWindow.Windowed
        window.openPdf(QUrl.fromLocalFile(str(pdf_path)))
        expect(audience, 'visible', False)
        expect(find('current'), 'ready', True)
        QTest.qWait(350)
    print('File switch, per-file notes and projection confirmation OK')
    click('outputButton')
    click('disclosureAccept')
    expect(output, 'ready', True)
    expect(output, 'presented', 0)
    first_frame = audience.grabWindow()
    # Hold the audience in the same state as a pending frame, longer than a slide interval.
    output.setProperty('refreshing', True)
    assert session.startAutoplay(0, 1, 350, True)
    expect(window, 'holdSlides', True)
    QTest.qWait(500)
    assert window.property('page') == 0 and not session._advance_timer.isActive()
    output.setProperty('refreshing', False)
    expect(window, 'holdSlides', False)
    expect(window, 'page', 1)
    assert renderer._lookahead == [0]
    session.stopAutoplay()
    session.reset_time()
    window.gotoPage(0)
    expect(output, 'ready', True)
    assert renderer._lookahead == [1, 2, 3, 4]
    print('Slow audience frame holds the interval and output prefetch wraps inside the loop OK')
    # Force a miss even if this six-slide deck has already been fully warmed.
    wait_for_rasters()
    renderer.scheduler.clear()
    window.gotoPage(4)
    expect(output, 'holding', True)
    expect(output, 'ready', False)
    expect(output, 'presented', 0)
    assert audience.grabWindow() == first_frame
    window.property('session').setProperty('blanked', True)
    expect(output, 'presented', -1)
    window.gotoPage(3)
    window.property('session').setProperty('blanked', False)
    assert not output.property('holding')
    expect(output, 'presented', 3)
    assert audience.grabWindow() != first_frame
    print('Cold jump holds only the preceding safe page, black clears it OK')

    with TemporaryDirectory() as directory:
        path = Path(directory) / SAMPLES['test_file']
        path.write_bytes(b'not a PDF')
        url = QUrl.fromLocalFile(str(path))
        window.openPdf(url)
        expect(audience, 'visible', False)
        for _ in range(250):
            if renderer.error:
                break
            QTest.qWait(20)
        assert renderer.error and not window.property('ready')
        assert renderer.error == renderer.message
        change_language('zh_CN')
        assert renderer.error and renderer.error != renderer.message
        copyfile(pdf_path, path)
        window.openPdf(url)
        expect(find('current'), 'ready', True)
        path.unlink()  # Both backends must release the input file after snapshotting it.
        generation = renderer.generation
        # Submit a real job, then switch documents before processing its reply.
        window.gotoPage(5)
        renderer._dispatch()
        assert renderer.busy is not None
        discarded = renderer.stats['discarded']
        window.openPdf(QUrl.fromLocalFile(str(pdf_path)))
        expect(find('current'), 'ready', True)
        assert renderer.generation > generation and renderer.stats['discarded'] > discarded
        assert all(k.generation == renderer.generation for k in renderer.scheduler.cache)

    def verify_panel(name, color):
        item = find(name)
        expect(item, 'ready', True)
        QTest.qWait(50)
        pixel = window.grabWindow().pixelColor(center(name)).name()
        assert pixel == color, (name, pixel, color)

    def verify_output(color):
        click('outputButton')
        click('disclosureAccept')
        expect(output, 'ready', True)
        QTest.qWait(50)
        shot = audience.grabWindow()
        actual = shot.pixelColor(shot.width() // 2, shot.height() // 2).name()
        assert actual == color, (actual, color)

    with TemporaryDirectory() as directory:
        def open_test(name, streams, mode, count, **metadata):
            path = Path(directory) / (name + '.pdf')
            path.write_bytes(make_pdf(streams, **metadata))
            window.openPdf(QUrl.fromLocalFile(str(path)))
            expect(find('current'), 'ready', True)
            expect(window, 'notesMode', mode)
            expect(window, 'count', count)
            expect(audience, 'visible', False)

        red, green, blue = '#ff0000', '#00ff00', '#0000ff'
        left_red = b'1 0 0 rg 0 0 960 540 re f 0 1 0 rg 960 0 960 540 re f'
        top_red = b'1 0 0 rg 0 540 960 540 re f 0 1 0 rg 0 0 960 540 re f'
        left_blue = b'0 0 1 rg 0 0 960 540 re f 1 1 0 rg 960 0 960 540 re f'
        open_test('lookahead', [left_red, left_blue] * 10, 'RIGHT', 20, sizes=[(1920, 540)] * 20)
        wait_for_rasters()
        panes = [find(name) for name in ('current', 'next', 'embeddedNotes')]
        assert {key.page for key in renderer.scheduler.cache} == set(range(5))
        # Three rapid turns without a single event-loop iteration, even without a projector.
        for page in (1, 2, 3):
            window.gotoPage(page)
            assert all(item.property('ready') for item in panes)
            assert [item.property('presented') for item in panes] == [page, page + 1, page]
        before = window.grabWindow()
        window.gotoPage(16)
        assert all(item.property('holding') and not item.property('ready') for item in panes)
        pending = window.grabWindow()
        for item in panes:
            point = center(item.objectName())
            assert pending.pixelColor(point) == before.pixelColor(point)
        verify_panel('current', red)
        verify_panel('next', blue)
        verify_panel('embeddedNotes', green)
        print('Single-screen lookahead, rapid turns and cold jump without clearing slides or notes OK')

        for name, stream, size, initial, flipped in (
                ('horizontal', left_red, (1920, 540), 'RIGHT', 'LEFT'),
                ('vertical', top_red, (960, 1080), 'BOTTOM', 'TOP')):
            open_test(name, [stream], initial, 1, sizes=[size])
            verify_panel('current', red)
            verify_panel('embeddedNotes', green)
            panel = find('panel')
            regular_panel = panel.mapRectToScene(panel.boundingRect())
            click('focusPdfNotesButton')
            expect(find('focusPdfNotesButton'), 'selected', True)
            focused_panel = panel.mapRectToScene(panel.boundingRect())
            assert focused_panel.width() > regular_panel.width() * 1.45
            assert focused_panel.height() > regular_panel.height() * 1.75, (regular_panel, focused_panel)
            initial_width = session.panes['focus-width']
            for ratio in (.42, .78, initial_width):
                session.resizePane('focus-width', ratio)
                notes_box = panel.mapRectToScene(panel.boundingRect())
                current_box = current.mapRectToScene(current.boundingRect())
                next_box = find('next').mapRectToScene(find('next').boundingRect())
                assert notes_box.right() < current_box.left() == next_box.left()
                assert current_box.right() == next_box.right() == window.width() - window.property('margin')
                assert current_box.bottom() < next_box.top()
            click('focusPdfNotesButton')
            expect(find('focusPdfNotesButton'), 'selected', False)
            restored_panel = panel.mapRectToScene(panel.boundingRect())
            assert restored_panel.size() == regular_panel.size()
            verify_output(red)
            # Include the very first and last pixels. A shifted crop can leak a
            # single column from the notes even though both center colors match.
            for key, image in renderer.scheduler.cache.items():
                expected = red if key.crop == PdfPage[flipped] else green
                for x in (0, key.width - 1):
                    for y in (0, key.height - 1):
                        assert image.pixelColor(x, y).name() == expected, (key, x, y, expected)
            window.requestActivate()
            QTest.qWait(50)
            click('modeButton')
            expect(find('modeMenu'), 'opened', True)
            # Repeater delegates live under the popup's visual parent.
            stack = [window.contentItem()]
            while stack:
                item = stack.pop()
                if item.objectName() == 'mode' + flipped:
                    QTest.mouseClick(window, Qt.LeftButton, pos=item.mapToScene(item.boundingRect().center()).toPoint())
                    break
                stack.extend(item.childItems())
            expect(window, 'notesMode', flipped)
            expect(audience, 'visible', False)
            expect(output, 'presented', -1)
            verify_panel('current', green)
            verify_panel('embeddedNotes', red)
            verify_output(green)
            click('editButton')
            expect(window, 'draft', True)
            expect(find('embeddedNotes'), 'valid', False)
            click('editButton')
            verify_panel('embeddedNotes', red)
            assert audience.isVisible()
        print('Four half-page layouts, edge pixels, mode menu, separate drafts and output reset OK')

        colors = [b'1 0 0', b'0 1 0', b'0 0 1', b'1 0 1', b'1 1 0']
        streams = [color + b' rg 0 0 960 960 re f' for color in colors]
        open_test('paired', streams, 'NONE', 5)
        wait_for_rasters()
        renderer.scheduler.clear()
        window.gotoPage(2)
        renderer._dispatch()
        assert renderer.busy is not None
        discarded = renderer.stats['discarded']
        window.selectMode('ODD')
        expect(window, 'page', 1)
        expect(window, 'count', 3)
        verify_panel('current', blue)
        verify_panel('embeddedNotes', '#ff00ff')
        window.requestActivate()
        expect(window, 'active', True)
        click('editButton')
        expect(find('notes'), 'activeFocus', True)
        press(Qt.Key_X)
        click('editButton')
        verify_panel('embeddedNotes', '#ff00ff')
        verify_panel('next', '#ffff00')
        assert renderer.stats['discarded'] > discarded
        assert all(k.generation == renderer.generation for k in renderer.scheduler.cache)
        verify_output(blue)
        press(Qt.Key_D)
        expect(find('tiles'), 'count', 3)
        press(Qt.Key_Escape)
        window.gotoPage(2)
        verify_panel('current', '#ffff00')
        expect(find('embeddedNotes'), 'valid', False)
        expect(output, 'presented', 2)
        window.selectMode('NONE')
        expect(window, 'page', 4)
        expect(window, 'count', 5)
        expect(audience, 'visible', False)
        expect(find('notes'), 'text', '')
        window.gotoPage(2)
        expect(find('notes'), 'text', 'x')
        window.gotoPage(4)
        window.selectMode('AFTER')
        expect(window, 'page', 1)
        verify_panel('current', green)
        verify_panel('embeddedNotes', '#ffff00')
        open_test('after', streams[:4], 'AFTER', 2, sizes=[(960, 540)] * 2 + [(540, 960)] * 2)
        verify_panel('current', red)
        verify_panel('embeddedNotes', blue)
        open_test('labels', streams, 'MAP', 3, labels=['A', 'notes:A', 'A', 'notes:A', 'B'])
        verify_panel('current', red)
        verify_panel('embeddedNotes', green)
        verify_output(red)
        frame = audience.grabWindow()
        before = session.preferences()
        custom = dict(before, sidebar=True, panes={**before['panes'], 'sidebar-notes': 'left', 'previews': 4})
        assert session.applyPreferences(custom)
        verify_panel('embeddedNotes', green)
        verify_panel('next', blue)
        verify_panel('preview1', '#ffff00')
        assert session.previewPages == [1, 2] and audience.grabWindow() == frame
        assert session.applyPreferences(before)
        window.gotoPage(1)
        verify_panel('current', blue)
        verify_panel('embeddedNotes', '#ff00ff')
        window.gotoPage(2)
        expect(find('embeddedNotes'), 'valid', False)
        print('Interleaving, stale mode result, overview, odd tail, appendix and duplicate labels OK')

        path = Path(directory) / 'interactive.pdf'
        original = interactive_pdf()
        path.write_bytes(original)
        window.openPdf(QUrl.fromLocalFile(str(path)))
        expect(window, 'notesMode', 'MAP')
        expect(window, 'count', 2)
        verify_panel('current', '#ffffff')
        verify_panel('embeddedNotes', '#ffff00')
        verify_output('#ffffff')
        window.requestActivate()
        expect(window, 'active', True)
        shot = audience.grabWindow()
        for x, y, color in ((0.12, 0.12, green), (0.09, 0.85, '#ffffff'), (0.80, 0.85, '#ffffff')):
            pixel = shot.pixelColor(round(x * shot.width()), round(y * shot.height())).name()
            assert pixel == color, (x, y, pixel, color)
        assert not output.property('interactive') and not find('next').property('interactive')
        expect(find('commentsButton'), 'visible', True)
        click('commentsButton')
        expect(window, 'showComments', True)
        expect(find('commentText'), 'text', SAMPLES['speaker_comment'] + '\n\nsecond comment\n\npopup\n\npaired notes')
        expect(find('embeddedNotes'), 'valid', False)
        window.resize(760, 490)
        click('sidebarButton')
        check_layout(True)
        click('parallelButton')
        window.resize(1440, 900)
        click('commentsButton')
        expect(window, 'showComments', False)
        verify_panel('embeddedNotes', '#ffff00')
        assert audience.grabWindow() == shot
        print('Private comments, paired notes, retained shape and audience pixels OK')

        expect(window, 'laser', False)
        press(Qt.Key_L)
        expect(window, 'laser', True)
        click('current')
        expect(window, 'page', 0)
        press(Qt.Key_L)
        click('current')
        expect(window, 'page', 1)
        expect(find('commentsButton'), 'visible', True)
        expect(window, 'pageComments', '')
        verify_panel('current', blue)
        click('current')
        expect(window, 'page', 0)
        verify_panel('embeddedNotes', '#ffff00')
        click('embeddedNotes')
        expect(window, 'page', 1)
        press(Qt.Key_Home)
        verify_panel('current', '#ffffff')
        current = find('current')
        paper_width = min(current.width(), current.height() * current.property('ratio'))
        point = center('current') + QPoint(round(paper_width / 4), 0)
        QTest.mouseClick(window, Qt.LeftButton, pos=point)
        expect(find('webLink'), 'opened', True)
        expect(find('webLink'), 'address', 'https://example.org/talk')
        expect(find('webLinkCancel'), 'activeFocus', True)
        press(Qt.Key_Return)
        expect(find('webLink'), 'opened', False)
        expect(window, 'page', 0)
        assert audience.grabWindow() == shot
        print('Named, internal and web links, laser exclusion and default cancellation OK')

        # The center of this page is a link. A pen tap must never activate it.
        QTest.qWait(300)
        before = renderer.stats['renders'], renderer.generation
        mid = center('current')
        press(Qt.Key_H)
        click('current')
        expect(window, 'page', 0)
        verify_panel('current', '#ef2929')
        assert audience.grabWindow().pixelColor(480, 270).name() == '#ef2929'
        drag(mid - QPoint(0, 30), mid + QPoint(0, 30), modifiers=Qt.ControlModifier)
        verify_panel('current', '#ffffff')
        press(Qt.Key_Z, Qt.ControlModifier)
        verify_panel('current', '#ef2929')
        press(Qt.Key_Y, Qt.ControlModifier)
        verify_panel('current', '#ffffff')
        press(Qt.Key_Z, Qt.ControlModifier)
        drag(mid, mid + QPoint(45, 0), Qt.RightButton)
        verify_panel('current', '#ffffff')
        click('markerButton')
        drag(mid - QPoint(65, 0), mid + QPoint(65, 0))
        tinted = audience.grabWindow().pixelColor(480, 270)
        assert tinted.red() == tinted.green() == 255 and 126 <= tinted.blue() <= 128, tinted
        click('clearInkButton')
        assert audience.grabWindow() == shot
        click('undoInkButton')
        assert audience.grabWindow().pixelColor(480, 270) == tinted
        click('redoInkButton')
        assert audience.grabWindow() == shot
        assert before == (renderer.stats['renders'], renderer.generation)
        assert not window.property('session').dirty
        press(Qt.Key_5)
        # Coalesce a pen tap and a layout change in one frame, in both orders.
        # A partial update must not clip the old ink out of the resized layer.
        ink.begin(.5, .5, False)
        ink.finish()
        session.sidebar = True
        verify_panel('current', '#ef2929')
        session.sidebar = False
        ink.begin(.25, .5, False)
        ink.finish()
        verify_panel('current', '#ef2929')
        assert audience.grabWindow().pixelColor(240, 270).name() == '#ef2929'
        press(Qt.Key_Delete)
        verify_panel('current', '#ffffff')
        click('current')
        press(Qt.Key_V)
        verify_panel('current', '#ef2929')
        press(Qt.Key_V)
        press(Qt.Key_B)
        assert audience.grabWindow().pixelColor(480, 270).name() == '#000000'
        press(Qt.Key_B)
        expect(output, 'ready', True)
        assert audience.grabWindow().pixelColor(480, 270).name() == '#ef2929'
        press(Qt.Key_Right)
        expect(ink, 'active', False)
        verify_panel('current', blue)
        press(Qt.Key_Left)
        verify_panel('current', '#ef2929')
        print('Tap, erasers, marker, reversible clear, no PDF redraw and page recall OK')

        # A green square in the top-left corner becomes the center of the viewport.
        paper_height = paper_width / current.property('ratio')
        origin = mid - QPoint(round(paper_width / 2), round(paper_height / 2))
        before_zoom = audience.grabWindow()
        click('zoomButton')
        expect(ink, 'selecting', True)
        QTest.mousePress(window, Qt.LeftButton, pos=origin + QPoint(1, 1))
        end = origin + QPoint(round(paper_width / 4), round(paper_height / 4))
        QTest.mouseMove(window, end, 30)
        QTest.qWait(70)
        assert audience.grabWindow() == before_zoom
        QTest.mouseRelease(window, Qt.LeftButton, pos=end)
        assert 3.9 < current.property('zoom') < 4.2
        verify_panel('current', green)
        assert audience.grabWindow().pixelColor(480, 270).name() == green
        for _ in range(250):
            if any(frame.width >= 3600 and frame.page == 0 for frame in renderer.scheduler.cache):
                break
            QTest.qWait(20)
        else:
            raise AssertionError('No high resolution frame after zoom')
        press(Qt.Key_H)
        click('inkSettingsButton')
        click('inkWidth')
        assert 45 <= ink.thickness <= 55
        press(Qt.Key_Escape)
        click('current')
        verify_panel('current', '#ef2929')
        press(Qt.Key_U)
        expect(output, 'zoom', 1)
        assert audience.grabWindow().pixelColor(120, 68).name() == '#ef2929'
        press(Qt.Key_Delete)
        tablet(QPointingDevice.PointerType.Pen, [(mid - QPoint(120, 0), .2), (mid, .6),
                                                 (mid + QPoint(120, 0), 1.), (mid + QPoint(120, 0), 0.)])
        verify_panel('current', '#ef2929')
        drawing = window.grabWindow()
        assert drawing.pixelColor(mid + QPoint(-95, 11)).name() == '#ffffff'
        assert drawing.pixelColor(mid + QPoint(95, 11)).name() == '#ef2929'
        tablet(QPointingDevice.PointerType.Eraser, [(mid, 1.), (mid, 0.)])
        verify_panel('current', '#ffffff')
        assert audience.grabWindow().pixelColor(480, 270).name() == '#ffffff'
        assert ink.pen == 5
        press(Qt.Key_Delete)
        print('Tablet pressure and eraser tip OK')
        press(Qt.Key_H)
        press(Qt.Key_Z)
        drag(mid + QPoint(1, -round(paper_height / 4)), mid + QPoint(round(paper_width / 2) - 1,
                                                                     round(paper_height / 4)))
        click('current')
        expect(find('webLink'), 'opened', True)
        press(Qt.Key_Escape)
        press(Qt.Key_Escape)
        expect(output, 'zoom', 1)
        expect(window, 'page', 0)
        print('Private zoom selection, sharper raster, inverse links and ink coordinates OK')

        def open_bookmarks():
            press(Qt.Key_D)
            expect(find('overview'), 'opened', True)
            expect(window, 'active', True)
            expect(find('bookmarksButton'), 'visible', True)
            click('bookmarksButton')
            expect(find('outline'), 'count', 3)
            expect(find('outline'), 'visible', True)
            expect(find('outline'), 'activeFocus', True)

        open_bookmarks()
        press(Qt.Key_Down)
        expect(find('outline'), 'currentIndex', 1)
        expect(find('tiles'), 'currentIndex', 1)
        expect(output, 'presented', 0)
        assert audience.grabWindow() == shot
        press(Qt.Key_Escape)
        expect(window, 'page', 0)
        open_bookmarks()
        press(Qt.Key_Down)
        press(Qt.Key_Return)
        expect(find('overview'), 'opened', False)
        expect(window, 'page', 1)
        expect(output, 'presented', 1)
        window.selectMode('NONE')
        expect(audience, 'visible', False)
        assert [entry['slide'] for entry in renderer.bookmarks] == [0, 3, 2]
        window.gotoPage(0)
        verify_panel('current', '#ffffff')
        assert 'paired notes' not in window.property('pageComments')
        click('current')
        expect(window, 'page', 3)
        assert path.read_bytes() == original
        open_test('clean', streams, 'NONE', 5)
        expect(window, 'pageComments', '')
        assert not renderer.bookmarks and not renderer.links and not renderer.comments
        print('Outline navigation, cancellation, remapping, unchanged source and clean document swap OK')

        def wait_reload(previous):
            wait_for(lambda: renderer.generation > previous and not renderer.error, 'reload')
            expect(find('current'), 'ready', True)
            assert all(k.generation == renderer.generation for k in renderer.scheduler.cache)

        def output_color(color):
            expect(output, 'ready', True)
            QTest.qWait(60)
            shot = audience.grabWindow()
            actual = shot.pixelColor(shot.width() // 2, shot.height() // 2).name()
            assert actual == color, (actual, color)

        window.requestActivate()
        expect(window, 'active', True)
        open_test('live', streams, 'NONE', 5, labels=['Intro', 'Build', 'Build', 'End', 'Q'])
        path = Path(directory) / 'live.pdf'
        url = QUrl.fromLocalFile(str(path))
        press(Qt.Key_G, Qt.ControlModifier)
        expect(find('jump'), 'opened', True)
        find('target').setProperty('text', 'build')
        press(Qt.Key_Return)
        expect(window, 'page', 2)
        press(Qt.Key_Left, Qt.AltModifier)
        expect(window, 'page', 0)
        press(Qt.Key_Right, Qt.AltModifier)
        expect(window, 'page', 2)
        click('notes')
        press(Qt.Key_Z)
        press(Qt.Key_Escape)
        expect(find('notes'), 'text', 'z')
        press(Qt.Key_P)
        verify_output(blue)
        previous = renderer.generation
        path.write_bytes(b'partial PDF')
        wait_for(lambda: renderer.error, 'invalid replacement')
        assert renderer.generation == previous and renderer.backend_ready
        expect(find('reloadNotice'), 'visible', True)
        output_color(blue)
        wait_for_rasters()
        renderer.scheduler.clear()
        window.gotoPage(4)
        output_color('#ffff00')  # Uncached page still comes from the live worker document.
        window.gotoPage(2)
        path.write_bytes(make_pdf(streams)[:-6])
        QTest.qWait(500)
        assert renderer.generation == previous
        output_color(blue)
        for data in (b'%PDF-', b'under construction', make_pdf(streams[2:] + streams[:2])):
            path.write_bytes(data)
            QTest.qWait(45)
        wait_reload(previous)
        output_color('#ffff00')
        verify_panel('current', '#ffff00')
        verify_panel('next', red)
        expect(find('notes'), 'text', 'z')
        expect(window, 'paused', False)
        expect(find('reloadNotice'), 'visible', False)
        assert renderer.generation == previous + 1
        print('Label lookup, history, invalid and burst writes, live pixels, notes and timer OK')

        previous = renderer.generation
        path.write_bytes(make_pdf(streams, sizes=[(800, 600)] * 5))
        wait_reload(previous)
        output_color(blue)
        for view in (find('current'), find('next'), output):
            assert abs(view.property('ratio') - 4 / 3) < 0.001, view.objectName()
        assert audience.grabWindow().pixelColor(12, 270).name() == '#000000'
        print('Same page count and new aspect ratio refresh both windows OK')

        window.property('session').setProperty('blanked', True)
        previous = renderer.generation
        replacement = path.with_suffix('.tmp')
        replacement.write_bytes(make_pdf(streams[:2]))
        replacement.replace(path)
        wait_reload(previous)
        expect(window, 'count', 2)
        expect(window, 'page', 1)
        expect(window, 'blanked', True)
        expect(output, 'presented', -1)
        window.property('session').setProperty('blanked', False)
        output_color(green)
        previous = renderer.generation
        path.unlink()
        wait_for(lambda: renderer.error, 'deletion')
        output_color(green)
        path.write_bytes(make_pdf([left_red], sizes=[(1920, 540)]))
        wait_reload(previous)
        expect(window, 'notesMode', 'RIGHT')
        expect(audience, 'visible', False)
        expect(output, 'presented', -1)
        verify_panel('embeddedNotes', green)
        verify_panel('current', red)
        previous = renderer.generation
        window.openPdf(url)
        assert renderer.busy is not None
        window.selectMode('LEFT')
        wait_reload(previous + 1)
        expect(window, 'notesMode', 'LEFT')
        verify_panel('current', green)
        verify_output(green)
        previous = renderer.generation
        path.write_bytes(make_pdf([left_red.replace(b'0 1 0 rg', b'0 0 1 rg')], sizes=[(1920, 540)]))
        wait_reload(previous)
        expect(window, 'notesMode', 'LEFT')
        output_color(blue)
        print('Atomic replacement, shorter document, deletion, rediscovery and mode change during reload OK')

        previous = renderer.generation
        old_pid = renderer.process.processId()
        renderer.process.kill()
        wait_reload(previous)
        assert renderer.process.processId() and renderer.process.processId() != old_pid
        output_color(blue)
        expect(window, 'paused', False)
        renderer.process.kill()
        wait_for(lambda: not renderer.process.processId() and renderer.error, 'limited restart')
        QTest.qWait(400)
        assert not renderer.process.processId() and renderer.stats['restarts'] == 1
        previous = renderer.generation
        window.requestActivate()
        expect(window, 'active', True)
        press(Qt.Key_R, Qt.ControlModifier)
        wait_reload(previous)
        output_color(blue)
        expect(window, 'paused', False)
        renderer.reload()
        window.openPdf(QUrl.fromLocalFile(str(Path(directory) / 'clean.pdf')))
        expect(find('current'), 'ready', True)
        expect(window, 'count', 5)
        expect(window, 'page', 0)
        expect(audience, 'visible', False)
        previous = renderer.generation
        path.write_bytes(make_pdf(streams[:1]))
        QTest.qWait(600)
        assert renderer.generation == previous
        press(Qt.Key_W, Qt.ControlModifier)
        expect(window, 'ready', False)
        assert not renderer.process.processId() and not renderer.memory.isAttached()
        assert not renderer.watch.observer and not renderer.watch.path
        assert not renderer.debounce.isActive() and not renderer.scheduler.cache
        assert not renderer.pages and not renderer.links and not renderer.comments
        expect(find('emptyState'), 'visible', True)
        click('emptyOpen')
        dialog = find('openPdfDialog')
        expect(dialog, 'visible', True)
        dialog.reject()
        expect(window, 'fileCommands', True)
        assert not renderer.process.processId()
        window.openPdf(QUrl.fromLocalFile(str(pdf_path)))
        expect(find('current'), 'ready', True)
        print('Bounded crash recovery, manual reload, superseded open, watch removal and document close OK')

        open_test('remap', streams, 'MAP', 3, labels=['A', 'notes:A', 'B', 'notes:B', 'C'])
        verify_output(red)
        previous = renderer.generation
        path = Path(directory) / 'remap.pdf'
        path.write_bytes(make_pdf(streams, labels=['A', 'notes:A', 'B', 'C', 'D']))
        wait_reload(previous)
        expect(window, 'notesMode', 'MAP')
        expect(window, 'count', 4)
        expect(audience, 'visible', False)
        expect(output, 'presented', -1)
        print('Changed label pairing requires fresh projection confirmation OK')
        renderer.reload()
        assert renderer.busy is not None
        window.closePdf()
        expect(window, 'ready', False)
        assert renderer.busy is None and not renderer.process.processId() and not renderer.memory.isAttached()
        assert not renderer.debounce.isActive() and not renderer.watchdog.isActive()
        window.openPdf(QUrl.fromLocalFile(str(pdf_path)))
        expect(find('current'), 'ready', True)
        expect(window, 'count', 6)
        print('Close during reload and restart without stale output OK')

        from pympressqt.pdf_snapshot import prepare_pdf
        session = window.property('session')

        save_errors = []
        session.editError.connect(lambda message, retry: save_errors.append(message))

        def finished():
            wait_for(lambda: not session.saving, 'save completion')
            assert not session.dirty and not session.externalChange and not renderer.error, (
                session.dirty, session.externalChange, renderer.error, save_errors)
            QTest.qWait(500)  # Include the debounce interval for our own save notification.
            assert not session.externalChange and not renderer.opening

        def apply_text(text):
            expect(find('commentEditor'), 'opened', True)
            find('commentInput').forceActiveFocus()
            press(Qt.Key_A, Qt.ControlModifier)
            QGuiApplication.clipboard().setText(text)
            press(Qt.Key_V, Qt.ControlModifier)
            expect(find('commentInput'), 'text', text)
            click('commentEditorAccept')
            expect(find('commentEditor'), 'visible', False)
            assert session.dirty and not session.blocked

        def activate_presenter():
            window.requestActivate()
            expect(window, 'active', True)

        open_test('edit', streams, 'NONE', 5)
        path = Path(directory) / 'edit.pdf'
        original = path.read_bytes()
        session.editNote('draft stays local')
        verify_output(red)
        activate_presenter()
        wait_for(lambda: renderer.busy is None, 'settled before editing')
        previous, renders = renderer.generation, renderer.stats['renders']
        image = audience.grabWindow()
        click('commentsButton')
        expect(find('commentInput'), 'activeFocus', True)
        press(Qt.Key_B)
        press(Qt.Key_P)
        assert not session.blanked and session.paused
        text = SAMPLES['private_comment']
        apply_text(text)
        expect(window, 'pageComments', text)
        change_language('en')
        expect(window, 'pageComments', text)
        assert session.note == 'draft stays local' and session.dirty
        assert renderer.stats['renders'] == renders and renderer.generation == previous
        assert audience.grabWindow() == image
        expect(find('saveComments'), 'visible', True)
        assert window.title().startswith('* ') and path.read_bytes() == original
        for request in ({'actions': ['quit']}, {'pdf': str(pdf_path)}):
            try:
                _apply(window, session, request)
            except ValueError:
                continue
            raise AssertionError('Remote command would discard unsaved edits')
        press(Qt.Key_Z, Qt.ControlModifier)
        assert not session.dirty and session.canRedo and not session.comments
        press(Qt.Key_Y, Qt.ControlModifier)
        assert session.dirty and session.comments[0]['text'] == text
        press(Qt.Key_S, Qt.ControlModifier)
        finished()
        assert prepare_pdf(path.read_bytes())[1]['comments'] == {0: [text]}
        assert session.note == 'draft stays local' and renderer.backup.isAttached()
        assert audience.grabWindow() == image and renderer.generation == previous
        assert renderer.stats['renders'] == renders
        press(Qt.Key_Z, Qt.ControlModifier)
        assert session.dirty and not session.comments
        click('saveComments')
        finished()
        assert not prepare_pdf(path.read_bytes())[1]['comments']
        press(Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
        expect(window, 'pageComments', text)
        assert session.dirty
        window.gotoPage(1)
        output_color(green)
        image = audience.grabWindow()
        press(Qt.Key_Z, Qt.ControlModifier)
        expect(find('editFeedback'), 'visible', True)
        assert not session.dirty and session.page == 1 and audience.grabWindow() == image
        press(Qt.Key_Y, Qt.ControlModifier)
        assert session.dirty and session.page == 1 and audience.grabWindow() == image
        print('Editor focus, input, undo/redo across saves and slides, stable output, cache and private drafts OK')

        press(Qt.Key_W, Qt.ControlModifier)
        expect(find('unsavedCancel'), 'activeFocus', True)
        press(Qt.Key_Escape)
        assert session.dirty and not session.blocked and window.property('ready')
        # A Finder request is interactive, unlike a remote CLI command. It must
        # ask before replacing the edited PDF and retain its target until confirmed.
        app.sendEvent(app, QFileOpenEvent(QUrl.fromLocalFile(str(pdf_path))))
        expect(find('unsaved'), 'opened', True)
        assert session.dirty and Path(session.source.toLocalFile()) == path
        click('unsavedExtra')
        expect(find('current'), 'ready', True)
        assert Path(session.source.toLocalFile()) == pdf_path
        assert not session.dirty and not renderer.backup.isAttached()
        assert not prepare_pdf(path.read_bytes())[1]['comments']

        path = Path(directory) / 'paired.pdf'
        path.write_bytes(interactive_pdf())
        window.openPdf(QUrl.fromLocalFile(str(path)))
        expect(find('current'), 'ready', True)
        click('commentsButton')
        click('editButton')
        apply_text(SAMPLES['edited_body'])
        click('editButton')
        expect(find('commentSelection'), 'enabled', True)
        find('commentSelection').forceActiveFocus()
        press(Qt.Key_Down)
        expect(find('commentInput'), 'text', 'second comment')
        click('commentEditorExtra')
        assert len(session.comments) == 3
        press(Qt.Key_Z, Qt.ControlModifier)
        assert len(session.comments) == 4
        click('editButton')
        find('commentSelection').forceActiveFocus()
        press(Qt.Key_End)
        expect(find('commentSelection'), 'currentIndex', 5)
        apply_text(SAMPLES['added_note'])
        assert session.comments[-1] == dict(page=1, index=1, notes=True, text=SAMPLES['added_note'])
        session.selectMode('NONE')
        assert session.dirty and session.comments[0]['text'] == SAMPLES['edited_body']
        session.selectMode('MAP')
        assert session.comments[-1]['text'] == SAMPLES['added_note']
        verify_output('#ffffff')
        activate_presenter()
        previous = renderer.generation
        external = bytes(make_pdf(streams[:2]))
        path.write_bytes(external)
        wait_for(lambda: session.externalChange, 'protected external change')
        assert renderer.generation == previous and session.dirty and renderer.backup.isAttached()
        pid = renderer.process.processId()
        renderer.process.kill()
        wait_for(lambda: renderer.backend_ready and renderer.process.processId() not in (0, pid), 'edit recovery')
        assert session.externalChange and session.dirty and renderer.generation == previous
        output_color('#ffffff')
        session.saveTo(session.source)
        wait_for(lambda: window.findChild(QObject, 'commentError') is not None, 'deferred save failure dialog')
        expect(find('commentError'), 'opened', True)
        click('commentErrorCancel')
        assert path.read_bytes() == external and session.dirty
        copy = Path(directory) / SAMPLES['copy_file']
        session.saveTo(QUrl.fromLocalFile(str(copy)))
        finished()
        assert Path(renderer.watch.path) == copy and Path(session.source.toLocalFile()) == copy
        assert path.read_bytes() == external and renderer.generation == previous
        expect(audience, 'visible', False)
        expected = {0: [SAMPLES['edited_body'], 'second comment', 'popup'], 1: ['paired notes', SAMPLES['added_note']]}
        assert prepare_pdf(copy.read_bytes())[1]['comments'] == expected
        assert session.canUndo
        print('Paired comments, selection, delete, remap, conflict, crash recovery and Save As OK')

        press(Qt.Key_Z, Qt.ControlModifier)
        assert session.dirty and len(session.comments) == 4
        assert not window.close()
        expect(find('unsaved'), 'opened', True)
        click('unsavedAccept')
        expect(window, 'visible', False)
        assert not renderer.backup.isAttached() and not renderer.memory.isAttached()
        assert prepare_pdf(copy.read_bytes())[1]['comments'][1] == ['paired notes']
        print('Cancel close, discard on open and save on exit OK')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--installed', action='store_true', help='Test the installed wheel in a clean Qt-only venv')
    renderer_options(parser)
    args = parser.parse_args()
    check_scheduler()
    app = create_offscreen()
    engine = QQmlApplicationEngine()
    errors = []
    engine.warnings.connect(lambda messages: errors.extend(m.toString() for m in messages))
    config = QtConfig()
    config.language = 'en'
    config.shortcuts['blank-screen'] = '<Control>F8 B'
    with TemporaryDirectory() as directory:
        pdf_path = Path(directory) / 'presentation.pdf'
        pdf_path.write_bytes(presenter_pdf())
        try:
            window = load(engine, renderer=args.renderer, talk_time=1, config=config)
        except RuntimeError as exc:
            raise RuntimeError('\n'.join(errors) or str(exc)) from exc
        try:
            check_icons()
            check(window, engine.renderer, pdf_path)
            assert not errors, errors
            if args.installed:
                legacy = {'gi', 'cairo', 'watchdog', 'pympressqt.app', 'pympressqt.document', 'pympressqt.ui'}
                assert not legacy.intersection(sys.modules), legacy.intersection(sys.modules)
        finally:
            engine.renderer.close()
            window.close()
            app.processEvents()
            assert not engine.renderer.memory.isAttached()
            assert not engine.renderer.process.processId()


if __name__ == '__main__':
    main()
