# -*- coding: utf-8 -*-
#
#       config.py
#
#       Copyright 2017 Cimbali <me@cimba.li>
#
#       This program is free software; you can redistribute it and/or modify
#       it under the terms of the GNU General Public License as published by
#       the Free Software Foundation; either version 2 of the License, or
#       (at your option) any later version.
#
#       This program is distributed in the hope that it will be useful,
#       but WITHOUT ANY WARRANTY; without even the implied warranty of
#       MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#       GNU General Public License for more details.
#
#       You should have received a copy of the GNU General Public License
#       along with this program; if not, write to the Free Software
#       Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston,
#       MA 02110-1301, USA.
"""Presenter settings and read-only import of compatible older profiles."""

import configparser
import contextlib
import json
import logging
import math
import os
import tempfile

from pympressqt import util


logger = logging.getLogger(__name__)


def profile_path():
    """Use the same profile for the instance lock and settings."""
    marker = util.get_portable_config()
    return marker if marker is not None and marker.exists() else util.get_user_config()


def _normalize_weights(node):
    """Match the legacy writer's normalization of built-in split proportions."""
    weights = node.get('proportions')
    if weights and abs(sum(weights) - 1) > 1e-10:
        total = sum(weights)
        node['proportions'] = [weight / total for weight in weights]
    return node


def _save(config, path):
    """Replace a complete INI file, with the original intact if writing fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=str(path.parent), delete=False)
    try:
        with stream:
            config.write(stream)
        os.replace(stream.name, str(path))
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(stream.name)


class QtConfig:
    """Read compatible GTK shortcuts once. Keep Qt preferences in a sibling file.

    With no path this is an in-memory profile for previews and benchmarks.
    """
    languages = ('system', 'en', 'zh_CN')
    cache_sizes = (128, 256, 384, 512, 768, 1024)
    ink_modes = ('per-page', 'per-label', 'single-page', 'global')
    # Fractions exclude the handle. A zero height means fit the slide aspect ratio.
    # Keep the original sidebar 'split' key for existing Qt profiles.
    pane_ratios = {'split': (0.70, 0.49, 0.735), 'parallel-width': (0.50, 0.32, 0.68),
                   'stack-width': (0.60, 0.35, 0.78), 'stack-height': (0.55, 0.25, 0.75),
                   'focus-width': (0.60, 0.42, 0.78), 'focus-height': (0.52, 0.28, 0.76),
                   'parallel-height': (0.0, 0.20, 0.85), 'sidebar-height': (0.0, 0.20, 0.85)}
    note_positions = {'parallel-notes': ('bottom', 'top'), 'sidebar-notes': ('bottom', 'top', 'left', 'right')}
    preview_counts = (1, 2, 3, 4)
    pen_actions = {'highlight-use-pen::' + name: n for n, name in enumerate(('eraser', *'123456789'))}
    commands = ('next-page', 'prev-page', 'first-page', 'last-page', 'hist-back', 'hist-forward',
                'goto-page', 'content-fullscreen', 'presenter-fullscreen', 'deck-overview',
                'blank-screen', 'pick-file', 'close-file', 'pointer-mode::toggle',
                'pause-timer', 'reset-timer', 'edit-talk-time', 'timing-report',
                'save-file', 'save-file-as', 'highlight', 'zoom', 'unzoom',
                'highlight-clear', *pen_actions)

    @classmethod
    def user(cls, legacy=None):
        if legacy is None:
            legacy = profile_path()
        return cls(legacy.with_name('pympress-qt.ini'), legacy)

    @staticmethod
    def _read(path, encoding='utf-8-sig'):
        parser = configparser.ConfigParser(delimiters=('=',), interpolation=None)
        if path is not None and path.exists():
            with path.open(encoding=encoding) as stream:
                parser.read_file(stream)
        return parser

    def __init__(self, path=None, legacy=None):
        self.path = path
        self.legacy = legacy
        try:
            self.data = self._read(path)
        except (configparser.Error, OSError, UnicodeError):
            logger.warning('Cannot read %s, preserving the original', path, exc_info=True)
            self.path = None
            self.data = self._read(None)

        standard = self._read(util.get_default_config())
        self._gtk_layouts = standard['layout']
        defaults = standard['shortcuts']
        self.defaults = {name: defaults[name] for name in self.commands}
        self.defaults.update({'pick-file': 'Ctrl+O O', 'goto-page': 'G Ctrl+G', 'reload-file': 'Ctrl+R',
                              'undo-comment': 'Ctrl+Z', 'redo-comment': 'Ctrl+Y Ctrl+Shift+Z',
                              'highlight-clear': 'Del', 'toggle-layout': 'V', 'media-toggle': 'M',
                              'content-fullscreen': 'F11', 'pause-timer': 'P',
                              'autoplay': 'Ctrl+Shift+P', 'timing-report': 'Ctrl+T', 'preferences': 'Ctrl+,'})
        self.shortcuts = dict(self.defaults)
        highlight = dict(standard['highlight'], active_pen='5', mode='per-page')
        if legacy is not None and self.path is not None and not path.exists():
            try:
                previous = self._read(legacy, encoding=None)
                if previous.has_section('highlight'):
                    highlight.update(previous['highlight'])
                for name in self.commands:
                    keys = previous.get('shortcuts', name, fallback=defaults[name])
                    if keys != defaults[name]:
                        self.shortcuts[name] = keys
            except (configparser.Error, OSError, UnicodeError):
                logger.warning('Cannot import shortcuts from %s', legacy, exc_info=True)
        for name in self.shortcuts:
            if self.data.has_option('shortcuts', name):
                self.shortcuts[name] = self.data.get('shortcuts', name)

        self._changed_keys = set()
        self.window_placement = None
        try:
            bounds = json.loads(self.data.get('presenter', 'window-placement', fallback='null'))
            if (isinstance(bounds, list) and len(bounds) == 4
                    and all(type(n) is int and 0 < n <= 32768 for n in bounds[:2])
                    and all(type(n) in (int, float) and 0 <= n <= 1 for n in bounds[2:])):
                self.window_placement = tuple(bounds)
        except (ValueError, RecursionError):
            pass
        if self.data.has_section('highlight'):
            highlight.update(self.data['highlight'])
        self.pen_colors = [(highlight['color_' + str(n)], standard['highlight']['color_' + str(n)])
                           for n in range(1, 10)]
        self.pen_widths = []
        for key in ['width_eraser'] + ['width_' + str(n) for n in range(1, 10)]:
            try:
                self.pen_widths.append(max(1, min(100, round(float(highlight[key])))))
            except (ValueError, OverflowError):
                self.pen_widths.append(int(standard['highlight'][key]))
        self.pen = self.pen_actions.get('highlight-use-pen::' + highlight['active_pen']) or 5
        self.ink_mode = highlight['mode'] if highlight['mode'] in self.ink_modes else 'per-page'
        self.exit_ink = highlight['page_change_exits'].lower() not in ('0', 'false', 'off', 'no')

        language = self.data.get('presenter', 'language', fallback='system')
        self.language = language if language in self.languages else 'system'
        size = self.data.get('presenter', 'cache-mib', fallback='384')
        self.cache_mib = next((n for n in self.cache_sizes if str(n) == size), 384)
        self.sidebar = self.data.get('presenter', 'layout', fallback='parallel') == 'sidebar'
        self.panes = self.default_panes()
        for key, default in self.panes.items():
            raw = self.data.get('presenter', key, fallback=None)
            if raw is None:
                continue
            try:
                value = type(default)(raw)
            except ValueError:
                continue
            if self.valid_pane(key, value):
                self.panes[key] = value
            elif key in self.pane_ratios:
                self.resize_pane(key, value)
        self.note_size = self._number('note-size', 24, 14, 44)
        try:
            self.paper = self.data.getboolean('presenter', 'paper', fallback=False)
        except ValueError:
            self.paper = False

    @classmethod
    def default_panes(cls):
        panes = {key: values[0] for key, values in cls.pane_ratios.items()}
        panes.update({key: positions[0] for key, positions in cls.note_positions.items()})
        panes['previews'] = 1
        return panes

    @classmethod
    def valid_pane(cls, key, value):
        if key in cls.pane_ratios:
            default, low, high = cls.pane_ratios[key]
            return type(value) in (float, int) and (value == default or low <= value <= high)
        if key == 'previews':
            return type(value) is int and value in cls.preview_counts
        return value in cls.note_positions.get(key, ())

    def resize_pane(self, key, value):
        if key not in self.pane_ratios or not math.isfinite(value):
            return False
        _, low, high = self.pane_ratios[key]
        value = max(low, min(high, value))
        if self.panes[key] == value:
            return False
        self.panes[key] = value
        return True

    @property
    def split(self):
        return self.panes['split']

    @split.setter
    def split(self, value):
        self.resize_pane('split', value)

    @classmethod
    def _legacy_panes(cls, name, tree):
        """Match two binary splits, never instantiate or normalize a GTK widget tree."""
        def pair(node, axis):
            if (not isinstance(node, dict) or node.get('orientation') != axis
                    or set(node) - {'orientation', 'children', 'resizeable', 'proportions'}
                    or not isinstance(node.get('children'), list) or len(node['children']) != 2
                    or type(node.get('resizeable', False)) is not bool):
                raise ValueError
            parts = node.get('proportions', [0.5, 0.5])
            if (not isinstance(parts, list) or len(parts) != 2
                    or ('proportions' in node and not node.get('resizeable'))
                    or not all(type(n) is float and 0 < n < 1 for n in parts)
                    or abs(sum(parts) - 1) > 1e-10):
                raise ValueError
            return node['children'], parts

        notes = {'plain': 'annotations', 'notes': 'notes'}.get(name)
        if not notes or not isinstance(tree, dict):
            raise ValueError
        if tree.get('orientation') == 'vertical':
            rows, heights = pair(tree, 'vertical')
            index = rows.index(notes)
            slides, widths = pair(rows[1 - index], 'horizontal')
            if slides != ['current', 'next']:
                raise ValueError
            panes = {'parallel-notes': ('top', 'bottom')[index], 'parallel-width': widths[0],
                     'parallel-height': heights[1 - index]}
            sidebar = False
        else:
            columns, widths = pair(tree, 'horizontal')
            sidebar = True
            if columns[0] == 'current':
                side, heights = pair(columns[1], 'vertical')
                index = side.index(notes)
                if side[1 - index] != 'next':
                    raise ValueError
                panes = {'sidebar-notes': ('top', 'bottom')[index], 'split': widths[0],
                         'sidebar-height': heights[1 - index]}
            else:
                index = columns.index(notes)
                slides, heights = pair(columns[1 - index], 'vertical')
                if slides != ['current', 'next']:
                    raise ValueError
                panes = {'sidebar-notes': ('left', 'right')[index], 'stack-width': widths[1 - index],
                         'stack-height': heights[0]}
        if not all(cls.valid_pane(key, value) for key, value in panes.items()):
            raise ValueError
        return dict(sidebar=sidebar, panes=panes)

    def legacy_layouts(self):
        """Read GTK layouts on demand, including for users with an existing Qt profile."""
        result = {}
        if self.legacy is None:
            return result
        try:
            previous = self._read(self.legacy, encoding=None)
            count = previous.getint('presenter', 'next_slide_count', fallback=1)
        except (configparser.Error, OSError, ValueError):
            return dict(unsupported=True)
        if count not in self.preview_counts:
            return dict(unsupported=True)
        for name in ('plain', 'notes', 'note_pages', 'highlight', 'highlight_notes'):
            raw = previous.get('layout', name, fallback=None)
            if raw is None:
                continue
            try:
                tree = json.loads(raw)
                default = json.loads(self._gtk_layouts[name])
                if tree == default:
                    continue
                # Normalize trusted defaults only, never repair an invalid user layout.
                if tree == json.loads(self._gtk_layouts[name], object_hook=_normalize_weights):
                    continue
                entry = self._legacy_panes(name, tree)
                entry['panes']['previews'] = count
                result[name] = entry
            except (ValueError, RecursionError):
                result['unsupported'] = True
        if count != 1 and not ('plain' in result or 'notes' in result):
            result['count'] = dict(panes=dict(previews=count))
        return result

    def update_shortcuts(self, changes):
        self.shortcuts.update(changes)
        self._changed_keys.update(changes)

    def _number(self, key, default, low, high):
        try:
            value = type(default)(self.data.get('presenter', key, fallback=default))
            if isinstance(value, int) or math.isfinite(value):
                return max(low, min(high, value))
        except ValueError:
            pass
        return default

    def save(self):
        if self.path is None:
            return
        try:
            # Keep unknown options and shortcut edits made during the talk.
            data = self._read(self.path)
            if not data.has_section('presenter'):
                data.add_section('presenter')
            data['presenter'].update({'layout': 'sidebar' if self.sidebar else 'parallel',
                                      'note-size': str(self.note_size),
                                      'language': self.language, 'cache-mib': str(self.cache_mib),
                                      'paper': 'yes' if self.paper else 'no'})
            data['presenter'].update({key: str(value) for key, value in self.panes.items()})
            if self.window_placement:
                data['presenter']['window-placement'] = json.dumps(self.window_placement)
            if not data.has_section('highlight'):
                data.add_section('highlight')
            settings = data['highlight']
            settings.update({'active_pen': str(self.pen), 'mode': self.ink_mode,
                             'page_change_exits': 'yes' if self.exit_ink else 'no'})
            settings['width_eraser'] = str(self.pen_widths[0])
            for n, (value, _) in enumerate(self.pen_colors, 1):
                settings.setdefault('color_' + str(n), value)
                settings['width_' + str(n)] = str(self.pen_widths[n])
            if not data.has_section('shortcuts'):
                data['shortcuts'] = self.shortcuts
            else:
                for name in self._changed_keys:
                    data['shortcuts'][name] = self.shortcuts[name]
            _save(data, self.path)
            self._changed_keys.clear()
        except (OSError, UnicodeError, configparser.Error):
            logger.warning('Cannot save %s', self.path, exc_info=True)
