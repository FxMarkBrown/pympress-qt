"""Profiles and imports do not need a running GUI."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests import SAMPLES
from pympressqt import util
from pympressqt.config import QtConfig


class ProfileTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'pympress-qt.ini'
        self.legacy = self.path.with_name('pympress.ini')

    def test_windows_bundle_profile_is_opt_in_beside_the_executable(self):
        executable = self.path.with_name('PympressQt.exe')
        marker = executable.with_name('pympress.conf')
        with patch.object(sys, 'executable', str(executable)), patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, '_MEIPASS', str(executable.parent / 'runtime'), create=True), \
                patch('pympressqt.util.get_user_config', return_value=self.path.parent / 'roaming/pympress.ini'):
            self.assertEqual(QtConfig.user().path.parent.name, 'roaming')
            marker.touch()
            profile = QtConfig.user()
            self.assertEqual(profile.path, self.path)
            profile.save()
            self.assertTrue(self.path.is_file())
            self.assertEqual(marker.read_bytes(), b'')

    def test_active_profile_does_not_follow_a_changed_portable_marker(self):
        self.legacy.write_bytes(b'[shortcuts]\nnext-page = F7\n')
        with patch('pympressqt.config.profile_path', side_effect=AssertionError('profile was already selected')):
            config = QtConfig.user(self.legacy)
            config.save()
        self.assertEqual(config.path, self.path)
        self.assertEqual(config.shortcuts['next-page'], 'F7')
        self.assertEqual(self.legacy.read_bytes(), b'[shortcuts]\nnext-page = F7\n')

    def test_import_once(self):
        old = b'[shortcuts]\nnext-page = <ctrl>j\npick-file = o\nreset-timer =\n[layout]\nplain = {}\n'
        self.legacy.write_bytes(old)
        with patch('pympressqt.config.profile_path', return_value=self.legacy):
            config = QtConfig.user()
        self.assertEqual(config.path, self.path)
        self.assertEqual(config.shortcuts['next-page'], '<ctrl>j')
        self.assertEqual(config.shortcuts['reset-timer'], '')
        self.assertEqual(config.shortcuts['pick-file'], 'Ctrl+O O')
        self.assertFalse(config.sidebar)
        config.sidebar, config.paper, config.note_size, config.split = True, True, 30, 0.61
        config.save()
        self.assertEqual(self.legacy.read_bytes(), old)
        self.assertNotIn('[layout]', self.path.read_text('utf8'))
        self.legacy.write_text('[shortcuts]\nnext-page = m', 'utf8')
        saved = QtConfig(self.path, self.legacy)
        self.assertEqual(saved.shortcuts, config.shortcuts)
        self.assertEqual((saved.sidebar, saved.paper, saved.note_size, saved.split), (True, True, 30, 0.61))

    def test_preserve_future_settings_and_live_edits(self):
        self.path.write_text('[other]\nvalue = 50%\n[presenter]\ncustom = ' + SAMPLES['config_value'] + '\n', 'utf8')
        profile = QtConfig(self.path)
        with self.path.open('a', encoding='utf8') as stream:
            stream.write('[shortcuts]\nblank-screen = Ctrl+F8\n')
        profile.save()
        saved = QtConfig(self.path)
        self.assertEqual(saved.shortcuts['blank-screen'], 'Ctrl+F8')
        self.assertEqual(saved.data['presenter']['custom'], SAMPLES['config_value'])
        self.assertEqual(saved.data['other']['value'], '50%')

    def test_preferences_roundtrip_and_incremental_shortcut_writes(self):
        self.path.write_bytes(b'[shortcuts]\nnext-page = F7\nfirst-page = F8\n')
        config = QtConfig(self.path)
        self.assertEqual((config.language, config.cache_mib), ('system', 384))
        config.language, config.cache_mib = 'zh_CN', 768
        config.update_shortcuts({'next-page': 'F9', 'preferences': ''})
        self.path.write_bytes(b'[shortcuts]\nfirst-page = F10\nfuture-command = F12\n')
        config.save()
        saved = QtConfig(self.path)
        self.assertEqual((saved.language, saved.cache_mib), ('zh_CN', 768))
        self.assertEqual(saved.shortcuts['next-page'], 'F9')
        self.assertEqual(saved.shortcuts['preferences'], '')
        self.assertEqual(saved.shortcuts['first-page'], 'F10')
        self.assertEqual(saved.data['shortcuts']['future-command'], 'F12')
        self.path.write_bytes(b'[presenter]\nlanguage = unknown\ncache-mib = 99999\n')
        invalid = QtConfig(self.path)
        self.assertEqual((invalid.language, invalid.cache_mib), ('system', 384))

    def test_ink_defaults_legacy_import_validation_and_roundtrip(self):
        fresh = QtConfig(self.path)
        self.assertEqual((fresh.ink_mode, fresh.pen, fresh.exit_ink), ('per-page', 5, True))
        self.legacy.write_bytes(b'[highlight]\nmode = per-label\nactive_pen = 8\npage_change_exits = off\n'
                                b'width_1 = nan\nwidth_2 = 800\nwidth_eraser = 0\ncolor_8 = #339966\n'
                                b'[shortcuts]\nhighlight-use-pen::8 = <ctrl>8\n')
        profile = QtConfig(self.path, self.legacy)
        self.assertEqual((profile.ink_mode, profile.pen, profile.exit_ink), ('per-label', 8, False))
        self.assertEqual(profile.pen_widths[:3], [1, 90, 100])
        self.assertEqual(profile.pen_colors[7][0], '#339966')
        profile.pen_widths[8] = 36
        profile.save()
        saved = QtConfig(self.path)
        self.assertEqual(saved.shortcuts['highlight-use-pen::8'], '<ctrl>8')
        self.assertEqual(saved.pen_widths, profile.pen_widths)
        self.assertEqual(saved.pen_colors, profile.pen_colors)
        self.assertEqual((saved.ink_mode, saved.pen, saved.exit_ink), ('per-label', 8, False))
        self.path.write_bytes(b'[highlight]\nactive_pen = 10\nmode = other\n')
        invalid = QtConfig(self.path)
        self.assertEqual((invalid.pen, invalid.ink_mode), (5, 'per-page'))

    def test_presenter_placement_roundtrip_and_malformed_values(self):
        config = QtConfig(self.path)
        self.assertIsNone(config.window_placement)
        config.window_placement = 1057, 725, .125, 1.
        config.save()
        self.assertEqual(QtConfig(self.path).window_placement, config.window_placement)
        for value in ('null', '{}', 'not JSON', '[1, 2, 0]', '[1, 2, 0, 0, 0]', '[true, 2, 0, 0]',
                      '[1, 2, false, 0]', '[1, 2, NaN, 0]', '[1, 2, 0, 1.1]', '[1, 2, -1, 0]',
                      '[1, 0, 0, 0]', '[32769, 2, 0, 0]', '[1, "2", 0, 0]'):
            with self.subTest(value=value):
                self.path.write_text('[presenter]\nwindow-placement = ' + value, 'utf8')
                self.assertIsNone(QtConfig(self.path).window_placement)

    def test_pane_profiles_persist_without_migrating_implicitly(self):
        config = QtConfig(self.path)
        config.save()
        self.legacy.write_bytes(util.get_default_config().read_bytes())
        loaded = QtConfig(self.path, self.legacy)
        self.assertEqual(loaded.legacy_layouts(), {})
        defaults = loaded.default_panes()
        gtk = loaded._read(self.legacy)
        highlight = json.loads(gtk['layout']['highlight_notes'])
        weights = highlight['children'][1]['proportions']
        highlight['children'][1]['proportions'] = [n / sum(weights) for n in weights]
        gtk['layout']['highlight_notes'] = json.dumps(highlight)
        gtk['presenter']['next_slide_count'] = '4'
        tree = json.loads(gtk['layout']['plain'])
        tree['proportions'] = [0.63, 0.37]
        tree['children'][1]['children'].reverse()
        gtk['layout']['plain'] = json.dumps(tree)
        tree = json.loads(gtk['layout']['notes'])
        tree['proportions'] = [0.54, 0.46]
        gtk['layout']['notes'] = json.dumps(tree)
        with self.legacy.open('w') as stream:
            gtk.write(stream)
        original = self.legacy.read_bytes()
        choices = loaded.legacy_layouts()
        self.assertEqual(choices, {
            'plain': dict(sidebar=True, panes={'previews': 4, 'split': 0.63, 'sidebar-notes': 'top',
                                               'sidebar-height': 1 - 0.55}),
            'notes': dict(sidebar=True, panes={'previews': 4, 'stack-width': 0.46, 'stack-height': 0.5,
                                               'sidebar-notes': 'left'})})
        self.assertEqual(loaded.panes, defaults)
        loaded.panes.update(choices['notes']['panes'])
        loaded.panes.update({'parallel-notes': 'top', 'parallel-width': .56, 'sidebar-height': .45,
                             'focus-width': .66, 'focus-height': .61})
        loaded.save()
        self.assertEqual(QtConfig(self.path, self.legacy).panes, loaded.panes)
        self.assertEqual(self.legacy.read_bytes(), original)

    def test_legacy_layout_shapes(self):
        slides = dict(orientation='horizontal', children=['current', 'next'])
        tree = dict(orientation='vertical', children=[slides, 'annotations'], resizeable=True,
                    proportions=[.6, .4])
        self.assertEqual(QtConfig._legacy_panes('plain', tree), dict(sidebar=False, panes={
            'parallel-width': .5, 'parallel-height': .6, 'parallel-notes': 'bottom'}))
        right = dict(orientation='horizontal', children=[dict(orientation='vertical', children=['current', 'next']),
                                                         'notes'])
        self.assertEqual(QtConfig._legacy_panes('notes', right)['panes']['sidebar-notes'], 'right')
        for invalid in (None, {}, ['current'], dict(tree, resizeable=False), dict(tree, resizeable=1),
                        dict(tree, orientation='other'), dict(tree, children=[slides, 'notes']),
                        dict(tree, children=[slides, 'annotations', 'notes']), dict(tree, proportions=[.8, .5]),
                        dict(tree, children=['current', 'current']), dict(tree, proportions=[.99, .01]),
                        dict(tree, proportions=[True, False]), dict(tree, proportions=[float('nan'), .4]),
                        dict(tree, children=[dict(slides, children=['next', 'current']), 'annotations'])):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                QtConfig._legacy_panes('plain', invalid)

    def test_invalid_and_unsupported_layouts_do_not_replace_presets(self):
        profile = QtConfig(self.path, self.legacy)
        for text in ('[broken', '[layout]\nplain = {', '[layout]\nnote_pages = {}',
                     '[layout]\nhighlight = "highlight"', '[presenter]\nnext_slide_count = 16'):
            self.legacy.write_text(text)
            self.assertEqual(profile.legacy_layouts(), {'unsupported': True})
        self.legacy.write_text('[presenter]\nnext_slide_count = 3')
        self.assertEqual(profile.legacy_layouts(), {'count': {'panes': {'previews': 3}}})
        self.path.write_text('[presenter]\npreviews = 50\nparallel-notes = left\nstack-width = nan\n'
                             'sidebar-height = inf\nparallel-width = not-a-number')
        self.assertEqual(QtConfig(self.path).panes, profile.default_panes())

    def test_validate_values(self):
        for split, size, expected in [('nan', 'nine', (0.7, 24)), ('8', '-4', (0.735, 14)), ('0', '90', (0.49, 44))]:
            self.path.write_text('[presenter]\nlayout = unknown\npaper = maybe\nsplit = {}\nnote-size = {}'.format(
                split, size), 'utf8')
            profile = QtConfig(self.path)
            self.assertFalse(profile.sidebar or profile.paper)
            self.assertEqual((profile.split, profile.note_size), expected)

    def test_damaged_file_and_failed_write_are_preserved(self):
        self.path.write_bytes(b'[broken')
        with self.assertLogs('pympressqt.config', 'WARNING'):
            config = QtConfig(self.path)
            config.save()
        self.assertEqual(self.path.read_bytes(), b'[broken')
        self.path.write_bytes(b'[presenter]\nlayout = sidebar')
        config = QtConfig(self.path)
        config.sidebar = False
        with patch('pympressqt.config.os.replace', side_effect=PermissionError):
            with self.assertLogs('pympressqt.config', 'WARNING'):
                config.save()
        self.assertTrue(QtConfig(self.path).sidebar)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
