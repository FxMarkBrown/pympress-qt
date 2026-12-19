"""Present PDF slides with private speaker notes on a separate display."""

import argparse
import logging
import os
from pathlib import Path
import sys
from time import perf_counter

_STARTED = perf_counter()

from PySide6.QtCore import QCoreApplication, QEvent, QLibraryInfo, QLocale, QObject, Qt, QTimer, QTranslator, QUrl

from pympressqt import __version__, util
from pympressqt.config import QtConfig, profile_path
from pympressqt.pages import PdfPage
from pympressqt.remote import ACTIONS, LEVELS, Instance, validate
from pympressqt.render import available_renderers, create_worker
from pympressqt.talk_time import parse_talk_time

SHARE = util.SHARE

logger = logging.getLogger(__name__)
_IMPORTED = perf_counter()


def _startup_mark(phase, start, end=None):
    """Measure individual phases without including time spent in the bootloader."""
    end = end if end is not None else perf_counter()
    logger.debug('Startup +%.1f ms: %s %.1f ms', (end - _STARTED) * 1000, phase, (end - start) * 1000)


def create_application(argv):
    """Use the native font database on desktop and a small explicit set in Windows offscreen tests."""
    from PySide6.QtGui import QGuiApplication

    # Keep QtGui out of control-only CLI invocations. Override event() on the
    # application itself, not a global filter on every event in the QML scene.
    class PresenterApplication(QGuiApplication):
        presenter = None
        pending_pdf = None

        def event(self, event):
            if event.type() == QEvent.FileOpen:
                url = event.url()
                path = Path(url.toLocalFile())
                if url.isLocalFile() and path.is_absolute() and path.is_file():
                    # Finder can send the document before the QML window exists.
                    if self.presenter is None:
                        self.pending_pdf = url
                    else:
                        self.presenter.openPdf(url)
                        _activate(self.presenter)
                    return True
            return super().event(event)

    if sys.platform != 'win32' or os.getenv('QT_QPA_PLATFORM') != 'offscreen':
        return PresenterApplication(argv)
    fonts = Path(os.environ['WINDIR']) / 'Fonts'
    if Path(os.getenv('QT_QPA_FONTDIR', fonts)) != fonts:
        return PresenterApplication(argv)

    # The offscreen FreeType plugin tries every .ttf in the directory, including
    # system files that are not font faces. Give it an empty search directory.
    from tempfile import TemporaryDirectory
    from PySide6.QtGui import QFontDatabase
    previous = os.getenv('QT_QPA_FONTDIR')
    with TemporaryDirectory() as directory:
        os.environ['QT_QPA_FONTDIR'] = directory
        try:
            app = PresenterApplication(argv)
            for name in ('msyh.ttc', 'msyhbd.ttc', 'segoeui.ttf', 'segoeuil.ttf', 'SegUIVar.ttf',
                         'SegoeIcons.ttf', 'segmdl2.ttf'):
                if (fonts / name).is_file():
                    QFontDatabase.addApplicationFont(str(fonts / name))
            QFontDatabase.families()  # Finish lazy discovery before restoring the environment.
        finally:
            if previous is None:
                os.environ.pop('QT_QPA_FONTDIR', None)
            else:
                os.environ['QT_QPA_FONTDIR'] = previous
    return app


def ui_language(preference, system=None):
    """Use English for unsupported locales, including Traditional Chinese."""
    if preference != 'system':
        return preference
    system = system or QLocale.system()
    # On Windows the display language and regional number format can differ.
    preferred = system.uiLanguages()
    locale = QLocale(preferred[0]) if preferred else system
    if locale.language() == QLocale.Chinese and locale.script() == QLocale.SimplifiedHanScript:
        return 'zh_CN'
    return 'en'


def set_language(engine, preference):
    """Keep the installed translator alive and refresh bindings without rebuilding the scene."""
    app = QCoreApplication.instance()
    language = ui_language(preference)
    for old in getattr(engine, 'translators', ()):
        app.removeTranslator(old)
        old.deleteLater()
    engine.translators = []
    if language != 'en':
        translator = QTranslator(engine)
        if translator.load(str(SHARE / 'locale' / f'pympressqt_{language}.qm')):
            # Translate built-in dialog buttons as well. Application messages take precedence.
            folder = Path(QLibraryInfo.path(QLibraryInfo.TranslationsPath))
            for module in ('qtbase', 'qtdeclarative'):
                controls = QTranslator(engine)
                if controls.load(str(folder / f'{module}_{language}.qm')):
                    engine.translators.append(controls)
                else:
                    controls.deleteLater()
            engine.translators.append(translator)
        else:
            logger.warning('Missing Qt translation for %s; using English', language)
            translator.deleteLater()
            language = 'en'
    for translator in engine.translators:
        app.installTranslator(translator)
    engine.setUiLanguage(language.replace('_', '-'))
    engine.retranslate()
    if hasattr(engine, 'displays'):
        engine.displays.changed.emit()
    if engine.renderer.error:
        engine.renderer.statusChanged.emit()


def load(engine, path=None, *, sidebar=None, notes=None, talk_time=0, config=None, worker=None, renderer=None):
    """Attach one isolated renderer to both windows; the CLI can start it before importing Qt Quick."""
    if worker is not None and renderer is not None:
        raise ValueError('Cannot select a renderer for an existing worker')
    phase = perf_counter()
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuickControls2 import QQuickStyle

    # Match the Windows title bar to the dark stage without changing desktop settings.
    if QGuiApplication.platformName() == 'windows':
        QGuiApplication.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    QQuickStyle.setStyle('Basic')
    if getattr(sys, 'frozen', False) and sys.platform == 'win32':
        from PySide6.QtCore import QResource
        from PySide6.QtQml import QQmlComponent
        if not QResource.registerResource(str(SHARE / 'presenter.rcc')):
            raise RuntimeError('Unable to load the presenter resources')
        presenter_url = QUrl('qrc:/pympressqt/qml/Presenter.qml')
        # Warm the engine's component cache during Python imports and session setup.
        # Only engine.load() instantiates the window, after the properties are ready.
        preload = QQmlComponent(engine)
        preload.loadUrl(presenter_url, QQmlComponent.Asynchronous)
    else:
        presenter_url = QUrl.fromLocalFile(str(SHARE / 'qml/Presenter.qml'))
    _startup_mark('QML preparation', phase)

    phase = perf_counter()
    from pympressqt.displays import Displays
    from pympressqt.render.service import RenderService
    from pympressqt.session import Session
    _startup_mark('presenter imports', phase)

    phase = perf_counter()
    config = config or QtConfig()
    if worker is None:
        worker = create_worker(renderer=renderer)
    engine.renderer = RenderService(engine, worker, config.cache_mib * 1024**2)
    app = QGuiApplication.instance()
    app.aboutToQuit.connect(engine.renderer.close)
    set_language(engine, config.language)
    engine.session = Session(engine, engine.renderer, config, talk_time)
    engine.session.languageChanged.connect(lambda language: set_language(engine, language))
    if sidebar is not None:
        engine.session.sidebar = sidebar
    _startup_mark('session', phase)
    phase = perf_counter()
    # Overlap worker startup and PDF parsing with loading the QML scene.
    if path is not None:
        engine.session.open(QUrl.fromLocalFile(str(path.resolve())), notes)
    engine.displays = Displays(engine, config)
    engine.setInitialProperties({
        'displays': engine.displays,
        'renderer': engine.renderer,
        'session': engine.session,
    })
    _startup_mark('open request', phase)
    phase = perf_counter()
    engine.load(presenter_url)
    _startup_mark('QML scene', phase)
    if not engine.rootObjects():
        engine.renderer.close()
        raise RuntimeError('Unable to load Presenter.qml')
    presenter = engine.rootObjects()[0]
    phase = perf_counter()
    engine.displays.attach(presenter, presenter.findChild(QObject, 'audience'))
    app.presenter = presenter
    if getattr(app, 'pending_pdf', None) is not None:
        if path is None:
            engine.session.open(app.pending_pdf, notes)
        app.pending_pdf = None
    _startup_mark('display setup', phase)
    return presenter


def renderer_options(parser):
    choices = available_renderers()
    parser.add_argument('--renderer', choices=choices,
                        help=f'Select the isolated PDF renderer for this presenter (default: {choices[0]})')


def _set_log(level):
    logging.basicConfig(filename=util.get_log_path(), level=level)
    logging.getLogger().setLevel(level)


def _activate(window):
    if window.visibility() == window.Visibility.Minimized:
        window.showNormal()
    window.requestActivate()


def _apply(window, session, request):
    if session.blocked and request:
        raise ValueError('Finish the current edit or save in the presenter first')
    if session.dirty and ('pdf' in request or 'quit' in request.get('actions', [])):
        raise ValueError('Save or discard the PDF comments in the presenter first')
    if 'log' in request:
        _set_log(request['log'])
    if 'pdf' in request:
        notes = PdfPage.from_option(request['notes']) if 'notes' in request else None
        session.open(QUrl.fromLocalFile(request['pdf']), notes)
    elif 'notes' in request:
        session.selectMode(request['notes'])
    if 'talk_time' in request:
        session.talkTime = request['talk_time']
    if 'sidebar' in request:
        session.sidebar = request['sidebar']
    if 'actions' in request:
        if request['actions'] == ['quit']:
            # Finish the reply before the last window closes the event loop.
            QTimer.singleShot(0, window.close)
        else:
            session.control([ACTIONS[command][1] for command in request['actions']])
    if not request or 'pdf' in request:
        _activate(window)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='pympressqt', description=__doc__, allow_abbrev=False)
    parser.add_argument('pdf', type=Path, nargs='?')
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument('--sidebar', dest='sidebar', action='store_true', default=None, help='Use the sidebar layout')
    layout.add_argument('--parallel', dest='sidebar', action='store_false', help='Show slides side by side')
    parser.add_argument('-N', '--notes', type=PdfPage.from_option, metavar='POSITION',
                        help='Override notes for this PDF (none, left, right, top, bottom, after, odd, prefix)')
    parser.add_argument('-t', '--talk-time', type=parse_talk_time, metavar='MM[:SS]',
                        help='Highlight the timer when the estimated duration is reached')
    parser.add_argument('--log', type=str.upper, choices=LEVELS)
    parser.add_argument('--new-instance', action='store_true',
                        help='Independent window without remote control or preference writes')
    renderer_options(parser)
    for name, (letter, action) in ACTIONS.items():
        parser.add_argument('-' + letter, '--' + name, action='append_const', const=name, dest='actions',
                            help=action.replace('-', ' ').capitalize())
    parser.add_argument('-v', '--version', action='version', version='PympressQt ' + __version__)
    # Accept shortcuts created during the Qt transition without advertising a frontend switch.
    parser.add_argument('--qt', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    request = {key: value for key, value in vars(args).items()
               if key in ('sidebar', 'talk_time', 'actions', 'log') and value is not None}
    if args.notes is not None:
        request['notes'] = args.notes.name
    if args.pdf:
        request['pdf'] = str(args.pdf.resolve())
    try:
        validate(request)
    except (ValueError, OSError) as error:
        parser.error(str(error))

    phase = perf_counter()
    # A control-only invocation never opens a window or needs the platform font database.
    control_only = bool(args.actions) and not args.pdf
    app = QCoreApplication([sys.argv[0]]) if control_only else create_application([sys.argv[0]])
    app_ready = perf_counter()
    app.setApplicationName('PympressQt')
    app.setApplicationVersion(__version__)
    profile = profile_path()
    instance = None
    if not args.new_instance:
        instance = Instance(profile)
        try:
            if not instance.claim():
                if args.renderer:
                    parser.error('Use --new-instance to select another renderer while presenting.')
                # Launch Services may have started the bundle while the CLI
                # already owns this profile. Collect the initial Apple event.
                if sys.platform == 'darwin' and not control_only and not args.pdf:
                    app.processEvents()
                    if app.pending_pdf is not None:
                        request['pdf'] = app.pending_pdf.toLocalFile()
                instance.forward(request)
                return 0
        except (OSError, ValueError) as error:
            parser.error(str(error))
    worker = None
    try:
        if control_only:
            parser.error('No running Qt presenter. Open a PDF before sending controls.')
        if args.log:
            _set_log(args.log)
        _startup_mark('imports', _STARTED, _IMPORTED)
        _startup_mark('application', phase, app_ready)
        _startup_mark('instance', app_ready)
        # Only a local presenter needs a worker. Overlap its imports with loading
        # the icon, preferences and Qt Quick modules.
        phase = perf_counter()
        worker = create_worker(renderer=args.renderer, start=args.pdf is not None)
        _startup_mark('worker setup', phase)
        phase = perf_counter()
        from PySide6.QtGui import QIcon
        from PySide6.QtQml import QQmlApplicationEngine
        app.setDesktopFileName('io.github.pympressqt')
        app.setWindowIcon(QIcon(str(SHARE / 'pixmaps/pympressqt.png')))
        engine = QQmlApplicationEngine()
        config = QtConfig.user(profile)
        _startup_mark('engine and profile', phase)
        if instance:
            app.aboutToQuit.connect(config.save)
        window = load(engine, args.pdf, sidebar=args.sidebar, notes=args.notes,
                      talk_time=args.talk_time or 0, config=config, worker=worker)
        worker = None  # RenderService now owns the child.
        if args.actions:
            _apply(window, engine.session, {'actions': args.actions})
        if instance:
            instance.serve(lambda message: _apply(window, engine.session, message))
        return app.exec()
    finally:
        if worker is not None:  # Failure before the GUI could take ownership.
            worker.kill()
            worker.waitForFinished(1000)
        if instance:
            instance.release()


if __name__ == '__main__':
    sys.exit(main())
