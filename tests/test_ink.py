"""Presenter-only gestures, shared coordinates and reversible session ink."""

import unittest

from pympressqt.pages import PdfPage
from pympressqt.render.scheduler import Frame


class ZoomFrameTests(unittest.TestCase):
    def test_normal_and_bounded_refinements(self):
        frame = Frame(2, 7, 960, 540)
        self.assertIs(frame.magnified(1), frame)
        self.assertEqual(frame.magnified(2), Frame(2, 7, 1920, 1080))
        for crop in (PdfPage.FULL, PdfPage.LEFT, PdfPage.BOTTOM):
            for w, h in ((1920, 1080), (1400, 1600), (1200, 80)):
                original = Frame(3, 2, w, h, int(crop))
                enlarged = original.magnified(8)
                self.assertTrue(enlarged.covers(original))
                _, _, width, height = crop.viewport(enlarged.width, enlarged.height, guard=1)
                self.assertLessEqual(max(width, height), 8192)
                self.assertLessEqual(width * height, 16 * 1024**2)
        huge = Frame(1, 0, 8192, 4096)
        self.assertIs(huge.magnified(8), huge)


class InkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import QCoreApplication
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        from pympressqt.session import Session
        from tests.pdf_fixtures import make_renderer
        self.session = Session(None, make_renderer())
        self.session.renderer.publish(3)
        self.ink = self.session.ink

    def draw(self, pen=5, erase=False):
        self.ink.choose(pen)
        self.ink.begin(.2, .3, erase)
        self.ink.extend(.8, .3)
        self.ink.finish()

    def test_clear_undo_redo_and_branch(self):
        ink = self.ink
        self.draw(0)
        self.assertFalse(ink.canUndo)
        self.draw(1)
        self.draw(5, True)
        self.assertEqual([s.color.alpha() for s in ink.sheet.strokes], [128, 0])
        self.assertEqual(ink.pen, 5)
        ink.clear()
        ink.clear()
        self.assertFalse(ink.marked)
        ink.step(False)
        self.assertTrue(ink.canRedo and ink.marked)
        ink.step(True)
        self.assertFalse(ink.marked or ink.canRedo)
        ink.step(False)
        ink.step(False)
        self.draw(7)
        self.assertFalse(ink.canRedo or self.session.dirty)
        self.assertEqual(len(ink.sheet.strokes), 2)

    def test_turn_finishes_stroke_without_spilling_onto_next_page(self):
        self.session.config.exit_ink = False
        ink = self.ink
        ink.choose(5)
        ink.begin(.5, .5, False)
        self.session.gotoPage(1)
        ink.extend(.7, .8)
        ink.finish()
        self.assertTrue(ink.active)
        self.assertFalse(ink.marked)
        self.session.gotoPage(0)
        self.assertTrue(ink.marked)
        self.assertTrue(ink.sheet.strokes[0].path.isEmpty())
        ink.step(False)
        self.session.gotoPage(2)
        self.assertFalse(ink.canRedo)
        self.session.gotoPage(0)
        self.assertTrue(ink.canRedo)
        ink.reset()
        self.assertFalse(ink.active or ink.canRedo or ink.sheets)

    def test_storage_modes_and_notes_isolation(self):
        ink = self.ink
        for mode, same_label, other_label, remembered in (
                ('single-page', False, False, False), ('per-page', False, False, True),
                ('per-label', True, False, True), ('global', True, True, True)):
            with self.subTest(mode=mode):
                ink.reset()
                self.session.config.ink_mode = mode
                ink.turn(0, 'A', PdfPage.LEFT)
                self.draw()
                ink.turn(1, 'A', PdfPage.LEFT)
                self.assertFalse(ink.active)
                self.assertEqual(ink.marked, same_label)
                ink.turn(2, 'B', PdfPage.LEFT)
                self.assertEqual(ink.marked, other_label)
                ink.turn(0, 'A', PdfPage.RIGHT)
                self.assertFalse(ink.marked)
                ink.turn(0, 'A', PdfPage.LEFT)
                self.assertEqual(ink.marked, remembered)

    def test_zoom_inverse_clamp_nested_and_restore(self):
        from PySide6.QtCore import QPointF, QRectF
        ink = self.ink
        self.session.laser = True
        self.session.trigger('zoom')
        self.assertFalse(self.session.laser)
        ink.zoomBox(1.1, .6, .5, .4)
        self.assertEqual(ink.view, QRectF(.5, .25, .5, .5))
        ink.choose(6)
        ink.begin(.5, .5, False)
        ink.finish()
        self.assertEqual(ink.sheet.strokes[-1].last, QPointF(.75, .5))
        self.assertAlmostEqual(ink.sheet.strokes[-1].width, ink.thickness / 1800)
        ink.selectZoom()
        ink.zoomBox(.9, .45, 1, .55)
        self.assertEqual(ink.view.right(), 1)
        self.assertAlmostEqual(ink.view.width(), 1 / 8)
        ink.selectZoom()
        ink.selectZoom()
        self.assertTrue(ink.active and not ink.selecting)
        self.session.gotoPage(1)
        self.assertEqual(ink.view, QRectF(0, 0, 1, 1))
        self.assertFalse(ink.active or ink.marked)

    def test_presets_and_laser_are_exclusive(self):
        ink = self.ink
        self.session.trigger('highlight-use-pen::1')
        self.assertFalse(ink.active)
        self.session.trigger('highlight')
        ink.thickness = -1
        self.assertEqual(ink.thickness, 1)
        self.session.trigger('highlight-use-pen::3')
        ink.thickness = 101
        self.assertEqual(ink.thickness, 100)
        self.session.trigger('highlight-use-pen::eraser')
        self.assertEqual((ink.pen, ink.thickness), (0, 90))
        self.session.laser = True
        self.assertFalse(ink.active or ink.selecting)
        self.session.trigger('highlight')
        self.assertFalse(self.session.laser)
        self.assertEqual((ink.pen, ink.thickness), (3, 100))

    def test_color_fallback_and_transparency(self):
        from pympressqt.ink import _color
        self.assertEqual(_color('rgba(255, 0, 100, .5)').getRgb(), (255, 0, 100, 128))
        for value in ('rgba(255,0,12,0)', 'rgb(500,12,1)', 'invalid', 'transparent'):
            self.assertEqual(_color(value, '#336699').name(), '#336699')
