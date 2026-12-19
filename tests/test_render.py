# SPDX-License-Identifier: GPL-2.0-or-later
"""Frame transfer, cache eviction and ownership of live slide pixels."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from pympressqt.render import available_renderers, frozen_worker_path, create_worker
from pympressqt.render.memory import SharedSlot
from pympressqt.render.scheduler import Frame, Scheduler


class RendererSelectionTests(unittest.TestCase):
    def test_windows_prefers_pdfium_only_when_available(self):
        with patch.object(sys, 'platform', 'win32'), patch.object(sys, 'frozen', False, create=True), \
                patch('pympressqt.render.find_spec') as find:
            find.return_value = None
            self.assertEqual(available_renderers(), ('qt',))
            find.assert_called_once_with('pypdfium2')
            find.return_value = object()
            self.assertEqual(available_renderers(), ('pdfium', 'qt'))
        with patch.object(sys, 'platform', 'linux'):
            self.assertEqual(available_renderers(), ('qt',))

    def test_frozen_worker_name_matches_each_platform(self):
        directory = Path('bundle')
        self.assertEqual(frozen_worker_path(directory, 'qt', 'win32'), directory / 'PympressQt-cli.exe')
        self.assertEqual(frozen_worker_path(directory, 'qt', 'linux'), directory / 'PympressQt-cli')
        self.assertEqual(frozen_worker_path(directory, 'qt', 'darwin'), directory / 'PympressQt-cli')
        self.assertEqual(frozen_worker_path(directory, 'pdfium', 'win32'), directory / 'PympressQt-render.exe')

    def test_invalid_renderer_does_not_start_a_process(self):
        with patch('PySide6.QtCore.QProcess') as process:
            for name in ('poppler', '', 'unused/dll/path'):
                with self.assertRaises(ValueError):
                    create_worker(renderer=name)
            process.assert_not_called()

    def test_worker_rejects_paths_and_unknown_flags(self):
        from pympressqt.render import worker
        for args in (['unused/dll/path'], ['--unknown'], ['--pdfium', 'extra']):
            with patch.object(sys, 'argv', ['worker', *args]), patch.object(worker, 'serve') as serve:
                self.assertEqual(worker.main(), 2)
                serve.assert_not_called()

    def test_bundle_requires_both_worker_and_library(self):
        with TemporaryDirectory() as folder, patch.object(sys, 'platform', 'win32'), \
                patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, 'executable', str(Path(folder) / 'PympressQt.exe')):
            worker = Path(folder) / 'PympressQt-render.exe'
            dll = Path(folder) / 'runtime/pypdfium2_raw/pdfium.dll'
            worker.touch()
            self.assertEqual(available_renderers(), ('qt',))
            dll.parent.mkdir(parents=True)
            dll.touch()
            self.assertEqual(available_renderers(), ('pdfium', 'qt'))
            worker.unlink()
            self.assertEqual(available_renderers(), ('qt',))


class ReservationTests(unittest.TestCase):
    def test_lookahead_counts_hits_and_stops_at_half_the_budget(self):
        frames = [Frame(1, page, 3840, 2160) for page in range(5)]
        scheduler = Scheduler(128 * 1024**2)
        scheduler.request(1, frames[0], 0)
        scheduler.predict(frames[1:])
        self.assertEqual(scheduler.next_frame(), frames[0])
        scheduler.complete(frames[0], object())
        for frame in frames[1:3]:
            self.assertEqual(scheduler.next_frame(), frame)
            self.assertEqual(scheduler.complete(frame, object()), [])
            scheduler.predict(frames[1:])
        self.assertIsNone(scheduler.next_frame())
        self.assertEqual(list(scheduler.cache), frames[:3])
        scheduler.clear()
        scheduler.predict([Frame(1, 1, 7680, 4320)])
        self.assertIsNone(scheduler.next_frame())

    def test_lookahead_merges_previews_and_drops_stale_or_failed_work(self):
        near, far, jump = [Frame(1, page, 1280, 720) for page in (1, 2, 50)]
        scheduler = Scheduler(8 * near.cost)
        scheduler.predict([near, far])
        scheduler.request(1, near._replace(width=320, height=180), 2)
        self.assertEqual(scheduler.next_frame(), near)
        self.assertEqual(scheduler.complete(near, object()), [1])
        self.assertEqual(scheduler.next_frame(), far)
        scheduler.predict([jump])
        self.assertFalse(scheduler.needed(far))
        scheduler.complete(far, object())
        self.assertNotIn(far, scheduler.cache)
        self.assertEqual(scheduler.next_frame(), jump)
        scheduler.complete(jump, None)
        self.assertIsNone(scheduler.next_frame())
        self.assertNotIn(jump, scheduler.cache)
        scheduler.predict([far])
        scheduler.clear()
        self.assertFalse(scheduler.needed(far))

    def test_recycle_only_matching_evictions_in_lru_order(self):
        first = Frame(1, 0, 64, 32)
        rotated = Frame(1, 1, 32, 64)
        third = first._replace(page=2)
        scheduler = Scheduler(first.cost * 2)
        images = [object(), object()]
        for frame, image in zip((first, rotated), images):
            scheduler.request(1, frame, 1)
            scheduler.complete(frame, image)
        self.assertEqual(scheduler.lookup(first), first)
        self.assertIsNone(scheduler.reserve(third))  # Equal cost, different dimensions.
        self.assertEqual(list(scheduler.cache), [first])
        self.assertIsNone(scheduler.reserve(third))  # There is already room.
        scheduler.request(1, third, 1)
        scheduler.complete(third, object())
        self.assertIs(scheduler.reserve(first._replace(page=3)), images[0])
        self.assertEqual(scheduler.bytes, third.cost)
        with self.assertRaises(ValueError):
            scheduler.reserve(Frame(1, 4, 128, 128))
        self.assertEqual(list(scheduler.cache), [third])


class TransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import QCoreApplication
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        from pympressqt.render.worker import FrameWriter

        def paint(page, width, height, region, pixels):
            pixels[:] = (0xff000000 | page).to_bytes(4, sys.byteorder) * (width * height)
            return 0

        self.doc = Mock()
        self.doc.page_count.return_value = 4
        self.doc.render_into.side_effect = paint
        self.frame = Frame(1, 1, 64, 32)
        self.writer = FrameWriter()
        self.addCleanup(self.writer.close)

    def slot(self, size):
        slot = SharedSlot()
        self.assertTrue(slot.allocate(size), slot.errorString())
        self.addCleanup(slot.release)
        return slot

    def test_half_page_never_publishes_the_adjacent_row_or_column(self):
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QImage
        from pympressqt.pages import PdfPage
        from pympressqt.render.qtpdf import QtDocument
        from tests.pdf_fixtures import split_pdf

        data = split_pdf()
        docs = [QtDocument(data)]
        if sys.platform == 'win32':
            from pympressqt.render.pdfium import PdfiumDocument
            docs.append(PdfiumDocument(data))
        for doc in docs:
            self.addCleanup(doc.close)
        for i, side in enumerate((PdfPage.LEFT, PdfPage.TOP, PdfPage.TOP)):
            # A rotated, offset crop box used to leak a whole green row at exactly 960 px.
            for width in (960, 961):
                size = QSize(width, width if i == 2 else round(width * 9 / 16))
                expected = QImage(size, QImage.Format_ARGB32)
                for crop, color in ((side, 0xffff0000), (side.complement(), 0xff00ff00)):
                    expected.fill(color)
                    for doc in docs:
                        with self.subTest(engine=type(doc).__name__, page=i, size=size, crop=crop):
                            image = QImage(size, QImage.Format_ARGB32)
                            doc.render_into(i, width, size.height(), crop, image.bits())
                            self.assertEqual(image, expected)

    def test_reuse_resize_and_recover_from_missing_slot(self):
        frame = self.frame
        old = self.slot(frame.cost)
        mapping = None
        for page in (1, 2):
            result = self.writer.render(self.doc, frame._replace(page=page), old.name)
            self.assertEqual(result['bytes'], frame.cost)
            self.assertGreaterEqual(result['publish_ns'], 0)
            if mapping is not None:
                self.assertIs(mapping, self.writer.memory)
            mapping = self.writer.memory
        saved = bytes(old.constData()[:frame.cost])
        larger = frame._replace(page=3, width=256)
        with self.assertRaises(ValueError):
            self.writer.render(self.doc, larger, old.name)
        self.assertEqual(self.doc.render_into.call_count, 2)
        with self.assertRaises(OSError):
            self.writer.render(self.doc, larger, uuid4().hex)
        self.assertIsNone(self.writer.memory)
        new = self.slot(larger.cost)
        self.writer.render(self.doc, larger, new.name)
        self.assertEqual(bytes(old.constData()[:frame.cost]), saved)
        self.assertNotEqual(bytes(new.constData()[:frame.cost]), saved)
        self.assertEqual(self.writer.memory.name, new.name)

    def test_release_retires_the_shared_name(self):
        from pympressqt.render.worker import SharedMemory
        slot = self.slot(self.frame.cost)
        name = slot.name
        slot.release()
        with self.assertRaises(OSError):
            SharedMemory(name)

    def test_reject_invalid_request_before_touching_the_slot(self):
        for frame in (self.frame._replace(page=-1), self.frame._replace(page=4),
                      self.frame._replace(width=0), self.frame._replace(crop=8)):
            with self.assertRaises(ValueError):
                self.writer.render(self.doc, frame, 'missing')
        self.assertIsNone(self.writer.memory)
        self.doc.render_into.assert_not_called()

    @unittest.skipUnless(sys.platform == 'win32', 'requires Windows PDFium')
    def test_pdfium_reuse_clears_old_pixels_and_releases_views(self):
        from pympressqt.render.pdfium import PdfiumDocument
        from tests.pdf_fixtures import make_pdf
        doc = PdfiumDocument(bytes(make_pdf([b'1 0 0 rg 0 0 960 540 re f', b''])))
        self.addCleanup(doc.close)
        frame = self.frame
        slot = self.slot(frame.cost)
        self.writer.render(doc, frame._replace(page=0), slot.name)
        self.assertEqual(bytes(slot.constData()[:frame.cost]), b'\x00\x00\xff\xff' * (frame.cost // 4))
        self.writer.render(doc, frame, slot.name)
        self.assertEqual(bytes(slot.constData()[:frame.cost]), bytes(frame.cost))
        self.writer.close()  # Fails if native bitmap storage still holds an exported view.

    def test_empty_presenter_does_not_read_an_unstarted_worker(self):
        from PySide6.QtCore import QProcess
        from PySide6.QtQml import QQmlEngine
        from pympressqt.render.service import RenderService

        self.engine = QQmlEngine()
        service = RenderService(self.engine, QProcess())
        with patch.object(service.process, 'readAllStandardOutput') as drain:
            service.close()
            drain.assert_not_called()

    def test_live_viewports_share_lookahead_and_map_notes_independently(self):
        from PySide6.QtCore import QProcess
        from PySide6.QtQml import QQmlEngine
        from pympressqt.pages import PageMap, PdfPage
        from pympressqt.render.service import RenderService

        self.engine = QQmlEngine()
        service = RenderService(self.engine, QProcess())
        self.addCleanup(service.close)
        service.pages = PageMap(list('ABCDE'), [(960, 540)] * 4 + [(540, 960)], PdfPage.ODD)
        service.set_lookahead([1, 2])
        service.request(1, 0, 640, 360, 1, zoom=3)
        service.request(2, 0, 320, 180, 1, notes=True)
        service.request(3, 0, 1920, 1080, 0)
        service.request(4, 0, 3840, 2160, 6)  # Never plan at overview tile sizes.
        notes = Frame(0, 3, 320, 180)
        self.assertEqual(service.scheduler.predictions,
                         [Frame(0, 2, 1920, 1080), notes, Frame(0, 4, 608, 1080)])
        service.release(3)
        self.assertEqual(service.scheduler.predictions,
                         [Frame(0, 2, 640, 360), notes, Frame(0, 4, 202, 360)])
        service.release(2)
        self.assertEqual([frame.page for frame in service.scheduler.predictions], [2, 4])
        service.release(1)
        self.assertFalse(service.scheduler.predictions)

    def test_recovery_requires_a_complete_backup(self):
        from PySide6.QtCore import QProcess
        from PySide6.QtQml import QQmlEngine
        from pympressqt.render.service import RenderService

        self.engine = QQmlEngine()
        service = RenderService(self.engine, QProcess())
        self.addCleanup(service.close)
        service.backup_size = 5 * 1024**2
        for outcome in ('interrupted', 'failed', 'complete'):
            with self.subTest(outcome=outcome), patch.object(service.process, 'write', return_value=1):
                service.backend_ready = True
                service.preserve()
                self.assertTrue(service.backup.isAttached(), service.backup.errorString())
                if outcome != 'interrupted':
                    reply = {'backup': service.backup.name} if outcome == 'complete' else {'error': 'failed'}
                    service._complete(dict(serial=service.serial, **reply))
                service._stop_worker()
                self.assertEqual(service.backup.isAttached(), outcome == 'complete')

    def test_recycling_cannot_overwrite_the_visible_image(self):
        from PySide6.QtCore import QProcess, QSize
        from PySide6.QtQml import QQmlEngine
        from pympressqt.render.service import RenderService
        self.engine = QQmlEngine()
        service = RenderService(self.engine, QProcess(), budget=self.frame.cost)
        self.assertTrue(service.memory.allocate(self.frame.cost))
        self.addCleanup(service.memory.release)
        live = []
        for page in (1, 2, 3):
            frame = self.frame._replace(page=page)
            service.scheduler.request(1, frame, 0)
            service._frame_started = perf_counter_ns()
            reply = self.writer.render(self.doc, frame, service.memory.name)
            image = service._read_image(frame, reply)
            service.scheduler.complete(frame, image)
            live.append(service.provider.requestImage('/'.join(map(str, frame)), QSize(), QSize()))
            self.assertEqual(service.scheduler.bytes, frame.cost)
            self.assertEqual([im.pixel(0, 0) for im in live], [0xff000000 | i for i in range(1, page + 1)])
        self.assertEqual(service.stats['recycled'], 2)
        self.assertEqual(len({im.cacheKey() for im in live}), 3)

    def test_workers_filter_before_render_and_keep_snapshot_on_failed_reload(self):
        for backend in available_renderers():
            with self.subTest(backend=backend):
                self.check_worker(backend)

    def check_worker(self, backend):
        import json
        import subprocess
        from tests.pdf_fixtures import interactive_pdf

        with TemporaryDirectory() as directory:
            path = Path(directory, 'deck.pdf')
            original = interactive_pdf()
            path.write_bytes(original)
            # A Full HD frame exceeds the default macOS System V segment limit.
            frame = Frame(1, 0, 1920, 1080)
            slot = self.slot(frame.cost)
            backup = SharedSlot()
            self.assertTrue(backup.allocate(len(original), read_only=True), backup.errorString())
            self.addCleanup(backup.release)
            commands = [dict(open=str(path), reload=False), dict(open=str(path.with_suffix('.missing')), reload=True),
                        dict(key=frame, slot=slot.name), dict(preserve=backup.name)]
            data = ''.join(json.dumps(dict(command, serial=i)) + '\n' for i, command in enumerate(commands))
            args = ['--pdfium'] if backend == 'pdfium' else []
            proc = subprocess.run([sys.executable, '-B', '-m', 'pympressqt.render.worker', *args],
                                  cwd=Path(__file__).resolve().parents[1], input=data.encode(),
                                  capture_output=True, timeout=30, check=True)
            self.assertFalse(proc.stderr, proc.stderr)
            opened, failed, rendered, saved = map(json.loads, proc.stdout.splitlines())
            self.assertEqual(opened['source_size'], len(original))
            self.assertEqual(saved['backup'], backup.name)
            self.assertEqual(bytes(backup.constData()[:len(original)]), original)
            self.assertEqual(opened['qt_loaded'], backend == 'qt')
            self.assertEqual(opened['backend'], backend)
            self.assertEqual(opened['labels'], ['A', 'notes:A', 'B', 'notes:B'])
            self.assertEqual(len(opened['comments']['0']), 3)
            self.assertIn('error', failed)
            self.assertEqual(rendered['key'], list(frame))
            for x, y, expected in [(960, 540, b'\xff' * 4), (200, 160, b'\x00\xff\x00\xff')]:
                offset = (y * frame.width + x) * 4
                self.assertEqual(bytes(slot.constData()[offset:offset + 4]), expected)
            self.assertEqual(path.read_bytes(), original)
