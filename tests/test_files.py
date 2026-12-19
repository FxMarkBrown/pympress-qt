"""Exercise local paths and real replacement of watched files."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests import SAMPLES
from pympressqt.files import open_pdf


class FileTests(unittest.TestCase):
    def test_rename_while_reading(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'talk.pdf'
            path.write_bytes(b'original')
            with open_pdf(path) as source:
                path.rename(path.with_suffix('.bak'))
                path.write_bytes(b'updated')
                self.assertEqual(source.read(), b'original')
            self.assertEqual(path.read_bytes(), b'updated')

    def test_finder_metadata_does_not_reload_the_pdf(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QSignalSpy
        from pympressqt.render.service import DocumentWatch

        app = QCoreApplication.instance() or QCoreApplication([])
        watch = DocumentWatch(app)
        watch.path, watch.directory = '/slides/talk.pdf', '/slides'
        watch.stamp = [1, 2, 300, 10, 10]
        changed = QSignalSpy(watch.changed)
        with patch('sys.platform', 'darwin'), patch.object(watch, '_arm_file'), patch.object(watch, '_stamp') as stamp:
            stamp.return_value = [1, 2, 300, 10, 11]
            watch._changed(watch.directory)
            watch._changed(watch.path)
            self.assertEqual(changed.count(), 0)
            stamp.return_value = [1, 2, 300, 12, 12]
            watch._changed(watch.path)
            self.assertEqual(changed.count(), 1)

    def test_qt_watch_rearms_and_ignores_neighbors(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QSignalSpy, QTest
        from pympressqt.render.service import DocumentWatch

        app = QCoreApplication.instance() or QCoreApplication([])
        watch = DocumentWatch(app)
        changed = QSignalSpy(watch.changed)

        def expect_change(action):
            action()
            self.assertTrue(changed.wait(3000))
            QTest.qWait(80)

        with TemporaryDirectory() as temp:
            path = Path(temp) / SAMPLES['file_with_hash']
            other = path.with_suffix('.tmp')
            path.write_bytes(b'first')
            try:
                watch.start(str(path))
                other.write_bytes(b'unrelated')
                QTest.qWait(200)
                self.assertEqual(changed.count(), 0)
                expect_change(lambda: other.replace(path))
                expect_change(lambda: path.write_bytes(b'updated'))

                def overwrite():
                    with path.open('r+b') as stream:
                        stream.write(b'changed')

                expect_change(overwrite)
                for n in range(150):
                    other.write_bytes(b'next' * 4096 + bytes([n]))
                    other.replace(path)
                    QTest.qWait(5)
                QTest.qWait(150)
                self.assertEqual(path.read_bytes()[-1], 149)
                expect_change(path.unlink)
                expect_change(lambda: path.write_bytes(b'reborn'))
                expect_change(lambda: path.write_bytes(b'updated again'))
                other.write_bytes(b'new PDF')
                watch.start(str(other))
                count = changed.count()
                path.unlink()
                QTest.qWait(200)
                self.assertEqual(changed.count(), count)
                expect_change(lambda: other.write_bytes(b'last'))
            finally:
                watch.stop()
            self.assertFalse(watch.observer or watch.path)
