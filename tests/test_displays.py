# SPDX-License-Identifier: GPL-2.0-or-later
"""Logical window coordinates and conservative display routing, without a GUI event loop."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QMargins, QRect, QSize, Qt

from pympressqt.displays import AUTO, Displays, automatic, placement, restore


class DisplayTests(unittest.TestCase):
    def test_roundtrip_negative_origin_and_taskbar(self):
        area = QRect(-2552, 152, 1447, 743)
        rect = QRect(-2439, 230, 850, 510)
        restored = rect
        for _ in range(20):
            restored = restore(placement(restored, area), area, QSize())
        self.assertEqual(restored, rect)
        other = QRect(40, 32, 1880, 1000)
        self.assertEqual(restore(placement(rect, area), other, QSize()), QRect(235, 196, 850, 510))

    def test_clip_and_shrink_to_new_work_area(self):
        area = QRect(12, -770, 1280, 720)
        self.assertEqual(placement(QRect(-800, 1000, 960, 540), area), (960, 540, 0., 1.))
        self.assertEqual(restore((960, 540, 1., 1.), area, QSize()), QRect(332, -590, 960, 540))
        self.assertEqual(restore((1920, 1080, .5, .5), area, QSize()), area)
        self.assertEqual(restore((1800, 900, .5, .5), area, QSize()), QRect(12, -730, 1280, 640))
        self.assertEqual(restore((200, 100, .5, .5), area, QSize(760, 490)), QRect(272, -655, 760, 490))
        self.assertEqual(placement(area, area), (1280, 720, .5, .5))

    def test_same_model_names_are_not_screen_identities(self):
        desk, projector = Mock(), Mock()
        for screen in (desk, projector):
            screen.name.return_value = screen.model.return_value = 'Panel'
        displays = Displays(None, None)
        displays.presenter = Mock()
        displays.presenter.screen.return_value = desk
        displays._add(desk)
        displays._add(projector)
        displays._add(projector)
        first, second = displays.screens
        self.assertNotEqual(first['key'], second['key'])
        self.assertNotEqual(first['label'], second['label'])
        displays.choice = second['key']
        self.assertEqual(displays.target, second['key'])

    def test_native_window_substitution_stays_hidden(self):
        desk, projector = Mock(), Mock()
        projector.availableGeometry.return_value = QRect(1920, 0, 1920, 1080)
        displays = Displays(None, None)
        window = displays.audience = Mock()
        window.isVisible.return_value = False
        window.frameMargins.return_value = QMargins()
        window.minimumSize.return_value = QSize()
        window.windowState.return_value = Qt.WindowNoState
        window.screen.return_value = projector
        window.create.side_effect = lambda: setattr(window.screen, 'return_value', desk)
        displays._screens = {1: desk, 2: projector}
        displays._default_position = 960, 540, .5, .5
        with patch('pympressqt.displays.QGuiApplication') as app:
            app.screens.return_value = [desk, projector]
            displays.project(2, True)
        window.showFullScreen.assert_not_called()
        window.setVisible.assert_not_called()
        self.assertEqual(displays.target, AUTO)

    def test_automatic_never_guesses_between_outputs(self):
        def display(*rect):
            return SimpleNamespace(geometry=lambda: QRect(*rect))

        desk = display(0, 0, 1920, 1080)
        left = display(-2560, 120, 1463, 823)
        right = display(1920, 0, 1920, 1080)
        self.assertEqual(automatic({}, 1), AUTO)
        self.assertEqual(automatic({1: desk, 2: display(0, 0, 0, 0)}, 1), AUTO)
        self.assertEqual(automatic({1: desk}, 1), 1)
        self.assertEqual(automatic({1: desk, 3: left}, 1), 3)
        self.assertEqual(automatic({1: desk, 3: left}, 3), 1)
        self.assertEqual(automatic({1: desk, 3: left}, 2), AUTO)
        self.assertEqual(automatic({1: desk, 3: left, 4: right}, 1), AUTO)
        self.assertEqual(automatic({1: desk, 3: desk}, 1), AUTO)
        self.assertEqual(automatic({1: desk, 3: display(-10, -10, 1280, 720)}, 1), AUTO)
