"""Exercise real command-line clients without touching the user's presenter."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from tests import SAMPLES
from tests.pdf_fixtures import presenter_pdf


ROOT = Path(__file__).resolve().parents[1]

# Observe state in the test process only. Production IPC never exposes drafts or slide data.
PRESENTER = '''
import json, logging, os, sys
from pathlib import Path
from PySide6.QtCore import QTimer, QObject
from pympressqt import __main__, qt

qt.util.get_portable_config = lambda: None
original = qt.load

def create(argv, factory=qt.create_application):
    from PySide6.QtGui import QFileOpenEvent
    app = factory(argv)
    if 'PYMPRESSQT_TEST_OPEN' in os.environ:
        app.sendEvent(app, QFileOpenEvent(os.environ['PYMPRESSQT_TEST_OPEN']))
    return app

qt.create_application = create

def observe(engine, *args, **kwargs):
    window = original(engine, *args, **kwargs)
    session = engine.session
    audience = window.findChild(QObject, 'audience')
    report = Path(os.environ['REPORT'])
    opened = False
    def update():
        nonlocal opened
        if window.property('ready') and not opened and 'PYMPRESSQT_TEST_PROJECT' in os.environ:
            opened = True
            engine.displays.project(engine.displays.target, False)
        state = dict(log=logging.getLogger().level, page=session.page, count=window.property('count'),
                     blank=session.blanked, paused=session.paused, talk=session.talkTime, sidebar=session.sidebar,
                     ready=window.property('ready'), source=session.source.toLocalFile(), audience=audience.isVisible(),
                     mode=window.property('notesMode'), generation=engine.renderer.generation)
        with report.open('a', encoding='utf8') as f:
            f.write(json.dumps(state) + '\\n')
    engine.probe = QTimer(engine, interval=50)
    engine.probe.timeout.connect(update)
    engine.probe.start()
    return window

qt.load = observe
sys.exit(__main__.main())
'''


class RemoteTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.report = self.root / 'report.jsonl'
        self.pdf = self.root / 'presentation.pdf'
        self.pdf.write_bytes(presenter_pdf())
        self.env = dict(os.environ, APPDATA=directory.name, XDG_CONFIG_HOME=directory.name,
                        LOCALAPPDATA=directory.name, XDG_CACHE_HOME=directory.name,
                        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', REPORT=str(self.report))
        if sys.platform == 'darwin':
            self.env['HOME'] = directory.name

    def client(self, *args, success=True):
        result = subprocess.run([sys.executable, '-B', '-m', 'pympressqt', *args], env=self.env, cwd=ROOT,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=25)
        self.assertEqual(result.returncode, 0 if success else 2, result.stdout)
        return result.stdout

    def start(self, *args):
        self.server = subprocess.Popen([sys.executable, '-B', '-c', PRESENTER, *args], cwd=ROOT,
                                       env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(self.stop, self.server)

    def stop(self, server):
        if server.poll() is None:
            server.kill()
        if not server.stdout.closed:
            server.communicate(timeout=10)

    def wait(self, **expected):
        deadline = time.monotonic() + 20
        state = None
        while time.monotonic() < deadline:
            if self.server.poll() is not None:
                self.fail(self.server.communicate()[0])
            if self.report.exists():
                lines = self.report.read_text('utf8').splitlines(keepends=True)
                if lines and lines[-1].endswith('\n'):
                    state = json.loads(lines[-1])
                    if all(state[k] == value for k, value in expected.items()):
                        return state
            time.sleep(0.05)
        self.fail((expected, state))

    def test_empty_startup_then_open(self):
        self.start()
        self.wait(ready=False, count=0, source='', audience=False)
        self.assertIn(b'No PDF is open', self.client('--next', success=False))
        self.client(str(self.pdf))
        self.wait(ready=True, count=6, page=0, audience=False)
        self.client('--quit')
        self.assertEqual(self.server.wait(timeout=10), 0)

    def test_file_open_before_presenter_exists(self):
        deck = self.root / SAMPLES['file_with_hash']
        self.pdf.rename(deck)
        self.env['PYMPRESSQT_TEST_OPEN'] = str(deck)
        self.start()
        state = self.wait(ready=True, count=6, page=0, audience=False)
        self.assertEqual(Path(state['source']), deck)
        self.client('--quit')
        self.assertEqual(self.server.wait(timeout=10), 0)

    def test_round_trip(self):
        self.assertIn(b'No running', self.client('--next', success=False))
        self.env['PYMPRESSQT_TEST_PROJECT'] = '1'
        self.start(str(self.pdf), '--next', '-t', '1:30')
        self.wait(count=6, page=1, talk=90, sidebar=False, audience=True)
        # An explicitly selected backend must never be ignored or forwarded as a control.
        error = self.client('--renderer', 'qt', '--next', success=False)
        self.assertIn(b'Use --new-instance', error)
        self.client('-b', '--pause', '--last', '-p', '--sidebar')
        self.wait(page=4, paused=False, blank=True, sidebar=True, audience=True)
        # A pure control client must not need a GUI platform plugin or fonts.
        with patch.dict(self.env, QT_QPA_PLATFORM='no-gui'):
            self.client('--first', '-r', '-t0', '--blank', '--log=info')
        self.wait(page=0, talk=0, paused=True, blank=False, log=20)
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(self.client, ['--next', '-n', '-n']))
        self.wait(page=3, count=6)
        self.client('-Nodd')
        self.wait(mode='ODD', count=3, page=1, audience=False)
        other = self.root / SAMPLES['file_with_spaces']
        shutil.copyfile(self.pdf, other)
        self.client(str(other), '--parallel', '--next', '--pause', '--blank')
        old = self.wait(ready=True, count=6, page=1, paused=False, blank=True, audience=False, sidebar=False)
        self.client(str(other))
        self.wait(generation=old['generation'] + 1, page=1, paused=False, blank=True)
        self.client('--sidebar')
        self.wait(sidebar=True)
        self.client('--quit')
        output = self.server.communicate(timeout=10)[0]
        self.assertEqual(self.server.returncode, 0, output)
        self.assertNotIn(b'Traceback', output)
        self.assertNotIn(b'FT_New_Face', output)
        self.assertNotIn(b'libpyside: addMetaMethod', output)
        self.report.unlink()
        self.start()
        self.wait(sidebar=True, ready=False, source='', count=0, paused=True, blank=False, talk=0, page=0)
        self.client('-q')
        self.assertEqual(self.server.wait(timeout=10), 0)

    def test_simultaneous_start(self):
        self.start('--parallel')
        one = self.server
        self.start('--parallel')
        two = self.server
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and all(p.poll() is None for p in (one, two)):
            time.sleep(0.05)
        primary = [p for p in (one, two) if p.poll() is None]
        self.assertEqual(len(primary), 1)
        self.server = primary[0]
        other = two if self.server is one else one
        output = other.communicate(timeout=10)[0]
        self.assertEqual(other.returncode, 0, output)
        self.wait(ready=False, count=0, page=0, sidebar=False)
        self.client(str(self.pdf))
        self.wait(ready=True, count=6, page=0)
        self.client('-n')
        self.wait(page=1)
        self.client('--quit')
        self.assertEqual(self.server.wait(timeout=10), 0)

    def test_connection_timeouts(self):
        from PySide6.QtCore import QCoreApplication, QEvent, qInstallMessageHandler
        from PySide6.QtNetwork import QLocalSocket
        from PySide6.QtTest import QTest
        from pympressqt import remote

        app = QCoreApplication.instance() or QCoreApplication([])
        server = remote.Instance(self.root)
        self.assertTrue(server.claim())
        received, messages, clients = [], [], []
        previous = qInstallMessageHandler(lambda kind, context, text: messages.append(text))
        try:
            server.serve(received.append)
            with patch.object(remote, 'TIMEOUT', 200):
                # Interleave complete commands with unfinished lines. Each timeout
                # must abort its own connection, even when several are pending.
                for payload in (b'{', b'{}\n', b'{', b'{}\n'):
                    client = QLocalSocket()
                    client.connectToServer(server.name)
                    self.assertTrue(client.waitForConnected(1000))
                    client.write(payload)
                    client.flush()
                    clients.append(client)
                    QTest.qWait(5)
                deadline = time.monotonic() + 3
                while any(c.state() != QLocalSocket.UnconnectedState for c in clients) and time.monotonic() < deadline:
                    QTest.qWait(10)
                app.sendPostedEvents(None, QEvent.DeferredDelete)
                self.assertEqual(received, [{}, {}])
                self.assertTrue(all(c.state() == QLocalSocket.UnconnectedState for c in clients))
                self.assertFalse(server.findChildren(QLocalSocket))
        finally:
            server.release()
            qInstallMessageHandler(previous)
        self.assertFalse([msg for msg in messages if 'addMetaMethod' in msg or 'No Wrapper found' in msg])

    def test_validate(self):
        from pympressqt.remote import validate
        for bad in [[], None, {'actions': 'pause'}, {'actions': ['quit', 'prev']}, {'actions': ['unknown']},
                    {'notes': 'even'}, {'talk_time': -1}, {'talk_time': True}, {'sidebar': 1}, {'pdf': 'relative'},
                    {'log': 'trace'}, {'direct': True}, {'poppler_dir': 'x'}, {'renderer': 'qt'},
                    {'actions': ['next'] * 129}]:
            with self.assertRaises(ValueError, msg=bad):
                validate(bad)
