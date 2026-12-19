# SPDX-License-Identifier: GPL-2.0-or-later
"""One presentation, shared by the two windows, keyboard and local commands."""

import logging
from pathlib import Path
import re
from typing import NamedTuple

from PySide6.QtCore import QObject, Property, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QKeySequence

from pympressqt.annotations import AnnotationEdits
from pympressqt.config import QtConfig
from pympressqt.ink import Ink
from pympressqt.media import Playback
from pympressqt.pages import Navigation, PageMap, PdfPage
from pympressqt.talk_time import Stopwatch, TimingLog, parse_talk_time


logger = logging.getLogger(__name__)
RESERVED_KEYS = {'Esc', 'Tab', 'Shift+Tab', 'Backtab', 'Return', 'Enter'}


def _key_sequence(token):
    """Convert single GTK accelerators and Qt portable key names to Qt strings."""
    aliases = {'primary': 'Ctrl', 'control': 'Ctrl', 'page_up': 'PgUp', 'page_down': 'PgDown',
               'prior': 'PgUp', 'next': 'PgDown', 'super': 'Meta', 'period': '.', 'comma': ',',
               'minus': '-', 'plus': '+', 'backspace': 'Backspace'}
    parts = re.split(r'[<>]', token) if re.fullmatch(r'(?:<\w+>)+[^<>]+', token) else [token]
    key = '+'.join(aliases.get(part.lower(), part) for part in parts if part)
    modifiers = key.lower().split('+')[:-1]
    if len(set(modifiers)) != len(modifiers):
        return ''
    sequence = QKeySequence.fromString(key, QKeySequence.PortableText)
    if sequence.count() == 1:
        return sequence.toString(QKeySequence.PortableText)
    return ''


def shortcuts(config):
    """Reserve dialog keys. Explicit mappings win over defaults, then first action wins."""
    used = set(RESERVED_KEYS)
    result = {}
    for action in sorted(config.shortcuts, key=lambda name: config.shortcuts[name] == config.defaults[name]):
        keys = result[action] = []
        for token in config.shortcuts[action].split():
            key = _key_sequence(token)
            if not key or key in used:
                logger.warning('Ignoring invalid or conflicting shortcut %s for %s', token, action)
                continue
            used.add(key)
            keys.append(key)
    return result


class Autoplay(NamedTuple):
    first: int
    last: int
    interval: int
    loop: bool
    origin: int


class Session(QObject):
    sourceChanged = Signal()
    pageChanged = Signal()
    noteChanged = Signal()
    displayChanged = Signal()
    preferencesChanged = Signal()
    panesChanged = Signal()
    languageChanged = Signal(str)
    shortcutsChanged = Signal()
    timeChanged = Signal()
    autoplayChanged = Signal()
    upcomingChanged = Signal()
    replacing = Signal(bool)
    replaced = Signal()
    commentsChanged = Signal()
    editStepped = Signal(int, bool)
    unsaved = Signal()
    saveAsRequested = Signal()
    exitRequested = Signal()
    editError = Signal(str, bool)

    def __init__(self, parent, renderer, config=None, talk_time=0):
        super().__init__(parent)
        self.config = config or QtConfig()
        self.keys = shortcuts(self.config)
        self._source = QUrl()
        self._blanked = self._laser = False
        self._ink = Ink(self)
        self._notes = {}
        self._talk_time = talk_time
        self.watch = Stopwatch()
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self._tick)
        self._seconds = 0
        self.timing = TimingLog()
        self._previous_report = None
        self._autoplay = None
        self._hold = False
        self._advance_timer = QTimer(self, singleShot=True, timerType=Qt.PreciseTimer)
        self._advance_timer.timeout.connect(self._advance)
        self.navigation = Navigation(PageMap([], []))
        self.pending = []
        self.renderer = renderer
        self._media = Playback(self)
        self.edits = AnnotationEdits()
        self._saving = self._external = self._editing = self._choosing = False
        self._deferred = None
        self.pageChanged.connect(self.upcomingChanged)
        self.autoplayChanged.connect(self.upcomingChanged)
        self.upcomingChanged.connect(self._prefetch)
        self.pageChanged.connect(self._record_page)
        self.pageChanged.connect(self._turn_ink)
        self.pageChanged.connect(self.commentsChanged)
        renderer.snapshotChanged.connect(self._snapshot_changed)
        renderer.externalChange.connect(self._external_change)
        renderer.saveFinished.connect(self._saved)
        renderer.reloading.connect(self.replacing)
        renderer.reloaded.connect(self.replaced)
        renderer.documentChanged.connect(self._document_changed)
        renderer.statusChanged.connect(self._status_changed)

    @Property('QVariantMap', notify=shortcutsChanged)
    def shortcuts(self):
        return self.keys

    @Property('QVariantList', notify=shortcutsChanged)
    def bindings(self):
        return [{'action': action, 'key': key} for action, keys in self.keys.items() for key in keys]

    @Slot(result='QVariantMap')
    def preferences(self):
        config = self.config
        return dict(
            language=config.language, sidebar=config.sidebar, paper=config.paper, noteSize=config.note_size,
            panes=dict(config.panes), defaultPanes=config.default_panes(), previewCounts=list(config.preview_counts),
            inkMode=config.ink_mode, exitInk=config.exit_ink, cacheMiB=config.cache_mib,
            cacheSizes=list(config.cache_sizes), inkModes=list(config.ink_modes), languages=list(config.languages),
            actions=list(config.defaults), keys={action: ' '.join(keys) for action, keys in self.keys.items()},
            defaults={name: ' '.join(map(_key_sequence, text.split())) for name, text in config.defaults.items()},
        )

    @Slot(str, result=int)
    def durationSeconds(self, text):
        try:
            return parse_talk_time(text)
        except ValueError:
            return -1

    @Slot('QVariantMap', result=str)
    def shortcutError(self, assignments):
        used = set()
        for text in assignments.values():
            if not isinstance(text, str):
                return self.tr('Invalid shortcut format.')
            for token in text.split():
                key = _key_sequence(token)
                if not key or key in RESERVED_KEYS:
                    return self.tr('Invalid or reserved shortcut: %1').replace('%1', token)
                if key in used:
                    return self.tr('Shortcut used more than once: %1').replace('%1', key)
                used.add(key)
        return ''

    @Slot('QVariantMap', result=bool)
    def applyPreferences(self, values):
        """Validate the whole dialog before applying any changes to the current talk."""
        config = self.config
        keys = values.get('keys')
        size = values.get('noteSize')
        panes = values.get('panes')
        if (values.get('language') not in config.languages or values.get('inkMode') not in config.ink_modes
                or values.get('cacheMiB') not in config.cache_sizes or not isinstance(size, (int, float))
                or size not in range(14, 45) or not isinstance(keys, dict) or keys.keys() != self.keys.keys()
                or any(not isinstance(values.get(k), bool) for k in ('sidebar', 'paper', 'exitInk'))
                or not isinstance(panes, dict) or panes.keys() != config.panes.keys()
                or not all(config.valid_pane(k, v) for k, v in panes.items()) or self.shortcutError(keys)):
            return False
        normalized = {k: list(map(_key_sequence, text.split())) for k, text in keys.items()}
        if normalized != self.keys:
            # Keep a previously shadowed binding disabled if the user moves the key that hid it.
            config.update_shortcuts({k: ' '.join(tokens) for k, tokens in normalized.items()
                                     if tokens != list(map(_key_sequence, config.shortcuts[k].split()))})
            self.keys = normalized
            self.shortcutsChanged.emit()
        config.sidebar, config.paper, config.note_size = values['sidebar'], values['paper'], int(values['noteSize'])
        config.ink_mode, config.exit_ink = values['inkMode'], values['exitInk']
        config.cache_mib = int(values['cacheMiB'])
        if panes != config.panes:
            count_changed = panes['previews'] != config.panes['previews']
            config.panes = dict(panes)
            self.panesChanged.emit()
            if count_changed:
                self.upcomingChanged.emit()
        if config.language != values['language']:
            config.language = values['language']
            self.languageChanged.emit(config.language)
        self.preferencesChanged.emit()
        return True

    @Property(bool, notify=preferencesChanged)
    def sidebar(self):
        return self.config.sidebar

    @sidebar.setter
    def sidebar(self, value):
        self.config.sidebar = value
        self.preferencesChanged.emit()

    @Slot(result='QVariantMap')
    def legacyLayouts(self):
        return self.config.legacy_layouts()

    @Property('QVariantMap', notify=panesChanged)
    def panes(self):
        return dict(self.config.panes)

    @Slot(str, float)
    def resizePane(self, key, value):
        if self.config.resize_pane(key, value):
            self.panesChanged.emit()

    @Property(int, notify=preferencesChanged)
    def noteSize(self):
        return self.config.note_size

    @noteSize.setter
    def noteSize(self, value):
        self.config.note_size = max(14, min(44, value))
        self.preferencesChanged.emit()

    @Property(bool, notify=preferencesChanged)
    def paperNotes(self):
        return self.config.paper

    @paperNotes.setter
    def paperNotes(self, value):
        self.config.paper = value
        self.preferencesChanged.emit()

    @Property(bool, notify=displayChanged)
    def blanked(self):
        return self._blanked

    @blanked.setter
    def blanked(self, value):
        self._blanked = value
        self._sync_autoplay()
        if value:
            self.media.suspend()
        self.displayChanged.emit()

    @Property(QObject, constant=True)
    def media(self):
        return self._media

    @Property(QObject, constant=True)
    def ink(self):
        return self._ink

    def _turn_ink(self):
        if self.page < 0 or not self.navigation.page_map:
            return
        pages = self.navigation.page_map
        self.ink.turn(pages.physical(self.page), pages.labels[self.page], pages.region())

    @Property(bool, notify=displayChanged)
    def laser(self):
        return self._laser

    @laser.setter
    def laser(self, value):
        if self._laser == value:
            return
        if value:
            self.ink.stop()
        self._laser = value
        self.displayChanged.emit()

    @Property(int, notify=timeChanged)
    def talkTime(self):
        return self._talk_time

    @talkTime.setter
    def talkTime(self, value):
        self._talk_time = value
        self.timeChanged.emit()

    @Property(bool, notify=timeChanged)
    def paused(self):
        return self.watch.paused

    @Property(int, notify=timeChanged)
    def seconds(self):
        return self._seconds

    def _tick(self):
        elapsed = int(self.watch.current_time())
        if self._seconds != elapsed:
            self._seconds = elapsed
            self.timeChanged.emit()

    def toggle_time(self):
        if self.watch.paused:
            self.watch.unpause()
            self._previous_report = None
            if self.navigation.page_map:
                self.timing.transition(self.navigation.page_map.physical(self.page), self.watch.elapsed_time)
            self.timer.start()
        else:
            self.watch.pause()
            self.timer.stop()
        self._sync_autoplay()
        self._seconds = int(self.watch.current_time())
        self.timeChanged.emit()

    def reset_time(self, keep_report=True):
        self.stopAutoplay()
        self.timer.stop()
        self.watch.pause()
        if not keep_report:
            self._previous_report = None
        elif self.timing.page is not None or self.timing.totals:
            self._previous_report = self.timingReport()
        self.timing = TimingLog()
        self.watch.reset()
        self._seconds = 0
        self.timeChanged.emit()

    def _record_page(self):
        if not self.paused and self.navigation.page_map:
            self.timing.transition(self.navigation.page_map.physical(self.page), self.watch.current_time())

    @Slot(result='QVariantMap')
    def timingReport(self):
        if self._previous_report is not None:
            return self._previous_report
        return self.timing.report(self.watch.current_time(), self.navigation.page_map, self.renderer.bookmarks)

    @Property(bool, notify=autoplayChanged)
    def autoplay(self):
        return self._autoplay is not None

    def _following(self, page):
        if self.autoplay and page == self._autoplay.last:
            return self._autoplay.first if self._autoplay.loop else -1
        return page + 1

    @Property(int, notify=upcomingChanged)
    def upcoming(self):
        return self._following(self.page)

    def _upcoming_pages(self, limit):
        """Follow logical slide order, wrapping at most once and never revisiting this slide."""
        count = len(self.navigation.page_map)
        result = []
        target = self.upcoming
        for _ in range(limit):
            if not 0 <= target < count or target == self.page:
                break
            result.append(target)
            target = self._following(target)
        return result

    def _prefetch(self):
        self.renderer.set_lookahead(self._upcoming_pages(4))

    @Property('QVariantList', notify=upcomingChanged)
    def previewPages(self):
        return self._upcoming_pages(self.config.panes['previews'])

    @Slot(result='QVariantMap')
    def autoplaySettings(self):
        if self.autoplay:
            return dict(first=self._autoplay.first + 1, last=self._autoplay.last + 1,
                        interval=self._autoplay.interval / 1000, loop=self._autoplay.loop)
        last = len(self.navigation.page_map)
        return dict(first=min(self.page + 1, last - 1), last=last, interval=3, loop=True)

    @Slot(int, int, int, bool, result=bool)
    def startAutoplay(self, first, last, interval, loop):
        """Inclusive slide range. Use a fresh one-shot after each rendered slide, never catch up."""
        if not (0 <= first < last < len(self.navigation.page_map) and 100 <= interval <= 3600000):
            return False
        self.ink.stop()
        self.gotoPage(first)
        self._autoplay = Autoplay(first, last, interval, loop, self.navigation.hist_pos)
        self._remaining = interval
        if self.paused:
            self.toggle_time()
        self._sync_autoplay()
        self.autoplayChanged.emit()
        return True

    @Slot()
    def stopAutoplay(self):
        if self.autoplay:
            self._advance_timer.stop()
            self._autoplay = None
            self.autoplayChanged.emit()

    @Slot(bool)
    def holdAutoplay(self, hold):
        """Suspend page turns during edits, modal UI or a pending frame on either display."""
        self._hold = hold
        self._sync_autoplay()

    def _sync_autoplay(self):
        if not self.autoplay:
            return
        if self.paused or self.blanked or self._hold:
            if self._advance_timer.isActive():
                self._remaining = max(1, self._advance_timer.remainingTime())
                self._advance_timer.stop()
        elif not self._advance_timer.isActive():
            self._advance_timer.start(self._remaining)

    def _advance(self):
        if not self.autoplay or self.paused or self.blanked or self._hold:
            return
        target = self.upcoming
        if target < 0:
            self.stopAutoplay()
            self.toggle_time()
            return
        self._remaining = self._autoplay.interval
        # One history entry for the whole run, even if an exhibition loops overnight.
        self.navigation.goto(target, replace=self.navigation.hist_pos > self._autoplay.origin)
        self.pageChanged.emit()
        self.noteChanged.emit()
        self._sync_autoplay()

    @Property(QUrl, notify=sourceChanged)
    def source(self):
        return self._source

    @Property(int, notify=pageChanged)
    def page(self):
        return self.navigation.current_slide

    def _note_key(self):
        physical = self.navigation.page_map.physical(self.page)
        return Path(self._source.toLocalFile()), physical

    @Property('QVariant', notify=noteChanged)
    def note(self):
        return self._notes.get(self._note_key())

    @Slot(str)
    def editNote(self, text):
        if self.navigation.page_map and self.note != text:
            self._notes[self._note_key()] = text
            self.noteChanged.emit()

    @Property('QVariantList', notify=commentsChanged)
    def comments(self):
        return list(self.edits.entries(self.navigation.page_map, self.page))

    @Property(bool, notify=commentsChanged)
    def dirty(self):
        return self.edits.dirty

    @Property(bool, notify=commentsChanged)
    def saving(self):
        return self._saving

    @Property(bool, notify=commentsChanged)
    def externalChange(self):
        return self._external

    @Property(bool, notify=commentsChanged)
    def canUndo(self):
        return bool(self.edits.undo_stack)

    @Property(bool, notify=commentsChanged)
    def canRedo(self):
        return bool(self.edits.redo_stack)

    def _update_comments(self):
        self.renderer.protected = self.dirty or self._editing or self._saving or self._choosing
        self.commentsChanged.emit()

    def _snapshot_changed(self):
        self.ink.reset()
        self.edits = AnnotationEdits(self.renderer.comments)
        self._external = False
        self._update_comments()

    def _external_change(self):
        self._external = True
        self.commentsChanged.emit()

    @Slot(result=bool)
    def beginComment(self):
        if not self.renderer.pages or self.blocked:
            return False
        if self.renderer.opening or not self.renderer.backend_ready:
            self.editError.emit(self.tr('The document is being updated or is unavailable. Try again later.'), False)
            return False
        self._editing = True
        self.renderer.preserve()
        self._update_comments()
        return True

    @Slot()
    def endComment(self):
        self._editing = False
        self._update_comments()

    @Slot(int, int, str, bool)
    def changeComment(self, page, index, text, remove):
        if not self._editing or self.renderer.pages.logical(page) != self.page:
            return
        if self.edits.change(page, index, None if remove else text):
            self._update_comments()

    @Slot(bool, result=int)
    def physicalPage(self, notes):
        page = self.renderer.pages.physical(self.page, notes)
        return -1 if page is None else page

    @Slot(bool)
    def stepEdit(self, redo):
        if self.blocked or self.renderer.opening:
            return
        page = self.edits.step(redo)
        if page is not None:
            # Undoing an earlier slide's notes must never move the live projection.
            self._update_comments()
            self.editStepped.emit(self.renderer.pages.logical(page), redo)

    @property
    def blocked(self):
        return self._editing or self._saving or self._choosing or self._deferred is not None

    def _leave(self, action):
        if self.blocked:
            return
        if self.dirty:
            self._deferred = action
            self.unsaved.emit()
        else:
            action()

    @Slot(result=bool)
    def canClose(self):
        if self.blocked:
            return False
        if self.dirty:
            self._leave(self.exitRequested.emit)
            return False
        return True

    @Slot()
    def cancelLeave(self):
        self._deferred = None
        if self._choosing:
            self._choosing = False
            self._update_comments()

    def _resume(self):
        action, self._deferred = self._deferred, None
        if action:
            action()

    @Slot()
    def discard(self):
        self.edits.discard()
        self._update_comments()
        self._resume()

    @Slot(bool)
    def save(self, save_as=False):
        if self._editing or self._saving or self._choosing or not self.renderer.pages:
            return
        if not save_as and not self.dirty:
            return
        if self.renderer.opening or not self.renderer.backend_ready:
            self.cancelLeave()
            self.editError.emit(self.tr('Cannot save while the document is being updated or is unavailable.'), False)
            return
        if save_as or self._external:
            self._choosing = True
            self._update_comments()
            self.saveAsRequested.emit()
        else:
            self.saveTo(self.source)

    @Slot(QUrl)
    def saveTo(self, url):
        if self._editing or self._saving:
            return
        path = url.toLocalFile()
        if not path:
            self.cancelLeave()
            self.editError.emit(self.tr('Choose a different local PDF file.'), True)
            return
        self._choosing = False
        self._saving = True
        self._update_comments()
        try:
            self.renderer.save(path, self.edits.pages)
        except (OSError, RuntimeError, ValueError):
            self._saved(path, 'failed')

    def _saved(self, path, error):
        self._saving = False
        if error:
            self.cancelLeave()
            if error == 'conflict':
                self._external = True
                message = self.tr('The file changed on disk. Save a copy to keep your comments.')
            elif error == 'destination changed':
                message = self.tr('The destination changed. Choose a file again.')
            elif error == 'protected':
                message = self.tr(
                    'Cannot safely update this PDF. Check for damage, signatures, locked comments or replies.')
            else:
                message = self.tr(
                    'Could not save your changes. They are still in memory. Check the file and write permissions.')
            self._update_comments()
            self.editError.emit(message, error != 'protected' and self.renderer.backend_ready)
            return
        self.edits.checkpoint()
        self._external = False
        if Path(path) != Path(self.source.toLocalFile()):
            # Save As changes the source identity but preserves the displayed snapshot.
            self.replacing.emit(True)
            origin = Path(self.source.toLocalFile())
            self._notes.update({(Path(path), page): note for (file, page), note in self._notes.items()
                                if file == origin and (Path(path), page) not in self._notes})
            self._source = QUrl.fromLocalFile(path)
            self.sourceChanged.emit()
            self.noteChanged.emit()
            self.replaced.emit()
        self._update_comments()
        self._resume()

    @Slot(QUrl)
    def open(self, url, notes=None):
        self._leave(lambda: self._open(url, notes))

    def _open(self, url, notes):
        if not url.isEmpty() and not url.isLocalFile():
            return
        if not url.isEmpty() and Path(url.toLocalFile()) == Path(self._source.toLocalFile()):
            if notes is not None:
                self.renderer.set_notes_mode(notes)
            self.renderer.reload()
            return
        # Synchronously dismiss old views and any pending projection consent first.
        self.replacing.emit(True)
        self.pending.clear()
        self._source = url
        self._laser = self._blanked = False
        self.displayChanged.emit()
        self.reset_time(keep_report=url.isEmpty())
        self.renderer.open(url, notes)
        self.sourceChanged.emit()
        self.replaced.emit()

    def _document_changed(self):
        self.stopAutoplay()
        pages = self.renderer.pages
        if len(pages.doc_labels) < len(self.navigation.page_map.doc_labels):
            self.timing.truncate(len(pages.doc_labels), self.watch.current_time())
        self.navigation.replace_pages(pages)
        if self.navigation.hist_pos < 0:
            self.navigation.goto(0)
        self.pageChanged.emit()
        self.noteChanged.emit()
        if self.navigation.page_map:
            pending, self.pending = self.pending, []
            for action in pending:
                self.trigger(action)

    def _status_changed(self):
        if self.renderer.error and not self.renderer.pages and not self.renderer.opening:
            self.pending.clear()

    @Slot(str)
    def selectMode(self, mode):
        if not self._source.isEmpty():
            self.renderer.set_notes_mode(PdfPage.from_option(mode))

    @Slot(str, result=int)
    def lookupLabel(self, label):
        page = self.navigation.lookup_label(label) if label else None
        return -1 if page is None else page

    @Slot(int)
    def gotoPage(self, page):
        self.stopAutoplay()
        if 0 <= page < len(self.navigation.page_map) and page != self.page:
            self.navigation.goto(page)
            self.pageChanged.emit()
            self.noteChanged.emit()

    def control(self, actions):
        """Acknowledge navigation only if we can execute or queue the whole batch."""
        if self.source.isEmpty():
            raise ValueError('No PDF is open')
        if not self.navigation.page_map:
            if self.renderer.error and not self.renderer.opening:
                raise ValueError('Cannot open the current PDF')
            if len(self.pending) + len(actions) > 256:
                raise ValueError('Too many commands waiting for the PDF')
        for action in actions:
            self.trigger(action)

    @Slot(str)
    def trigger(self, action):
        if action in ('next-page', 'prev-page', 'first-page', 'last-page'):
            count = len(self.navigation.page_map)
            if not count:
                if not self._source.isEmpty() and len(self.pending) < 256:
                    self.pending.append(action)
                return
            self.gotoPage({'next-page': self.page + 1, 'prev-page': self.page - 1,
                           'first-page': 0, 'last-page': count - 1}[action])
        elif action in ('hist-back', 'hist-forward'):
            self.stopAutoplay()
            step = self.navigation.hist_prev if action == 'hist-back' else self.navigation.hist_next
            if step() is not None:
                self.pageChanged.emit()
                self.noteChanged.emit()
        elif action == 'pause-timer':
            self.toggle_time()
        elif action == 'reset-timer':
            self.reset_time()
        elif action == 'blank-screen':
            self.blanked = not self.blanked
        elif action == 'pointer-mode::toggle':
            self.laser = not self.laser
        elif action == 'highlight':
            if self.ink.active:
                self.ink.stop()
            else:
                self.ink.choose(self.config.pen)
        elif action == 'highlight-clear' and self.ink.active:
            self.ink.clear()
        elif action in self.config.pen_actions and self.ink.active:
            self.ink.choose(self.config.pen_actions[action])
        elif action == 'zoom':
            self.ink.selectZoom()
        elif action == 'unzoom':
            self.ink.restore()
        elif action == 'media-toggle':
            self.media.select(max(0, self.media.index))
        elif action == 'toggle-layout':
            self.sidebar = not self.sidebar
        elif action == 'close-file':
            self.open(QUrl())
        elif action == 'reload-file':
            # A conflict can lead through Save As. Reload the file the user
            # asked to refresh, even if the saved copy now has another name.
            self.open(self.source, self.renderer.manual_mode)
        elif action in ('save-file', 'save-file-as'):
            self.save(action == 'save-file-as')
        elif action in ('undo-comment', 'redo-comment'):
            if self.ink.active:
                self.ink.step(action == 'redo-comment')
            else:
                self.stepEdit(action == 'redo-comment')
