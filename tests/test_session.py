"""Session behavior independent of Qt Quick, PDF processes and desktop settings."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pympressqt.config import QtConfig
from pympressqt.pages import PageMap, PdfPage
from tests.pdf_fixtures import make_renderer


class SessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import QCoreApplication
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_local_file_url_with_hash_and_remote_rejection(self):
        from PySide6.QtCore import QUrl
        from pympressqt.session import Session
        from tests import SAMPLES

        session = Session(None, make_renderer())
        path = Path.cwd() / SAMPLES['file_with_hash']
        session.open(QUrl(path.as_uri()))
        self.assertEqual(Path(session.source.toLocalFile()), path)
        session.open(QUrl('https://example.org/talk.pdf'))
        self.assertEqual(Path(session.source.toLocalFile()), path)

    def test_shortcuts(self):
        from pympressqt.session import shortcuts
        config = QtConfig()
        keys = shortcuts(config)
        self.assertEqual(keys['next-page'], ['Right', 'Down', 'PgDown', 'Space'])
        self.assertEqual(keys['hist-back'], ['Alt+Left'])
        config.shortcuts.update({'next-page': '<Control>Page_Down <shift><ctrl>j Esc BadKey',
                                 'blank-screen': 'Ctrl+Shift+J F11 F11', 'pause-timer': ''})
        with self.assertLogs('pympressqt.session', 'WARNING'):
            keys = shortcuts(config)
        self.assertEqual(keys['next-page'], ['Ctrl+PgDown', 'Ctrl+Shift+J'])
        self.assertEqual(keys['blank-screen'], ['F11'])
        self.assertFalse(keys['content-fullscreen'] or keys['pause-timer'])

    def test_preferences_are_validated_as_a_unit(self):
        from pympressqt.session import Session
        session = Session(None, make_renderer(), talk_time=630)
        languages, bindings = [], []
        session.languageChanged.connect(languages.append)
        session.shortcutsChanged.connect(lambda: bindings.append(session.bindings))
        initial = session.preferences()
        self.assertEqual(initial['keys'], initial['defaults'])
        self.assertEqual(initial['keys']['preferences'], 'Ctrl+,')
        self.assertEqual(initial['keys']['hist-back'], 'Alt+Left')
        proposed = dict(initial, language='en', noteSize=36, sidebar=True, paper=True, cacheMiB=512,
                        exitInk=False, inkMode='global')
        self.assertFalse(session.applyPreferences({}))
        for key, value in [('language', 'xx'), ('inkMode', None), ('cacheMiB', 15), ('noteSize', 45),
                           ('noteSize', 14.5), ('noteSize', '16'), ('sidebar', 1), ('paper', 'yes'),
                           ('exitInk', None), ('keys', {}), ('keys', [])]:
            self.assertFalse(session.applyPreferences(dict(proposed, **{key: value})))
        for token in ('Tab', 'Shift+Tab', 'Backtab', 'Return', 'Enter', 'Escape', 'Ctrl+', 'Ctrl+Ctrl+J', 'NotAKey',
                      'Ctrl+J Ctrl+J', '<Alt>Left', 'Ctrl+,', 'Shift+Ctrl+Z', None):
            keys = {**initial['keys'], 'next-page': token}
            self.assertTrue(session.shortcutError(keys), token)
            self.assertFalse(session.applyPreferences(dict(proposed, keys=keys)))
        self.assertEqual(session.preferences(), initial)
        self.assertFalse(languages or bindings)
        keys = {**initial['keys'], 'next-page': 'Ctrl+J F8', 'prev-page': ''}
        self.assertTrue(session.applyPreferences(dict(proposed, keys=keys)))
        self.assertEqual(session.preferences(), dict(proposed, keys=keys))
        self.assertEqual(languages, ['en'])
        self.assertEqual(bindings, [session.bindings])
        self.assertTrue(session.applyPreferences(session.preferences()))
        self.assertEqual((len(languages), len(bindings), session.talkTime), (1, 1, 630))
        self.assertEqual(session.durationSeconds('10:30'), 630)
        self.assertEqual(session.durationSeconds('invalid'), -1)

    def test_moving_an_imported_shortcut_does_not_restore_a_hidden_binding(self):
        from pympressqt.session import Session
        config = QtConfig()
        config.shortcuts['blank-screen'] = 'F11'
        with self.assertLogs('pympressqt.session', 'WARNING'):
            session = Session(None, make_renderer(), config)
        draft = session.preferences()
        self.assertEqual(draft['keys']['content-fullscreen'], '')
        draft['keys']['blank-screen'] = 'F10'
        self.assertTrue(session.applyPreferences(draft))
        self.assertEqual(Session(None, make_renderer(), config).keys, session.keys)
        self.assertEqual(session.keys['content-fullscreen'], [])

    def test_new_ink_policy_waits_for_the_next_document(self):
        from pympressqt.session import Session
        session = Session(None, make_renderer())
        session.renderer.publish(2)
        ink = session.ink
        ink.choose(5)
        ink.begin(0.4, 0.6, False)
        ink.finish()
        self.assertTrue(session.applyPreferences(dict(session.preferences(), inkMode='global', exitInk=False)))
        session.gotoPage(1)
        self.assertFalse(ink.marked)
        self.assertTrue(ink.active)
        session.gotoPage(0)
        self.assertTrue(ink.marked)
        session.renderer.publish(2)
        ink.choose(5)
        ink.begin(0.4, 0.6, False)
        ink.finish()
        session.gotoPage(1)
        self.assertTrue(ink.marked)

    def test_navigation_and_draft_lifetime(self):
        from PySide6.QtCore import QUrl
        from pympressqt.session import Session
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.ini'
            session = Session(None, make_renderer(), QtConfig(path))
            source = QUrl.fromLocalFile(str(Path(tmp) / 'one.pdf'))
            session.open(source)
            session.control(['next-page', 'last-page', 'prev-page'])
            session.renderer.publish(6)
            self.assertEqual(session.navigation.history, [0, 1, 5, 4])
            session.editNote('private notes')
            session.trigger('hist-back')
            self.assertIsNone(session.note)
            session.trigger('hist-forward')
            self.assertEqual(session.note, 'private notes')
            session.control(['pause-timer', 'blank-screen'])
            self.assertTrue(session.timer.isActive() and session.blanked)
            session.laser = True
            session.open(QUrl.fromLocalFile(str(Path(tmp) / 'two.pdf')))
            session.renderer.publish(6)
            self.assertTrue(session.paused and not session.timer.isActive())
            self.assertFalse(session.laser or session.blanked)
            session.gotoPage(4)
            self.assertIsNone(session.note)
            session.open(source)
            session.renderer.publish(6)
            session.gotoPage(4)
            self.assertEqual(session.note, 'private notes')
            session.trigger('close-file')
            with self.assertRaises(ValueError):
                session.control(['next-page'])
            session.config.save()
            saved = path.read_text('utf8')
            self.assertNotIn('private notes', saved)
            self.assertNotIn('one.pdf', saved)

    def test_media_trigger_once_per_public_visit(self):
        from pympressqt.session import Session
        renderer = make_renderer()
        renderer.pages = PageMap(['a', 'b'], [(960, 540)] * 2, PdfPage.RIGHT)
        clip = dict(rect=(0, 0, .5, 1), embedded=True, start=0, duration=0, loops=1, trigger='PO')
        renderer.media = {0: [dict(clip, rect=(.5, 0, 1, 1)), dict(clip, embedded=False)]}
        jobs = []
        renderer.request_media = lambda item: jobs.append(item) or object()
        renderer.cancel_media = lambda job: None
        session = Session(None, renderer)
        media = session.media
        renderer.documentChanged.emit()
        self.assertFalse(media.offersAutoplay())
        media.presented(0)
        self.assertFalse(jobs)
        renderer.media[1] = [dict(clip, trigger='PV'), clip]
        self.assertTrue(media.offersAutoplay())
        session.gotoPage(1)
        media.presented(0)
        self.assertFalse(jobs)
        media.presented(1)
        media.presented(1)
        self.assertEqual((media.index, len(jobs)), (0, 1))
        media.stop()
        media.presented(1)
        self.assertEqual(media.index, -1)
        for interrupt in (media.suspend, lambda: setattr(session, 'blanked', True), lambda: media.select(1)):
            session.gotoPage(0)
            session.gotoPage(1)
            interrupt()
            session.blanked = False
            media.presented(1)
        self.assertEqual([job['trigger'] for job in jobs], ['PV', 'PO'])
        session.gotoPage(0)
        session.gotoPage(1)
        media.presented(1)
        self.assertEqual(len(jobs), 3)

    def test_media_late_replies_after_cancel_and_replacement(self):
        from pympressqt.session import Session
        renderer = make_renderer()
        renderer.pages = PageMap(['a', 'b'], [(960, 540)] * 2)
        renderer.media = {0: [dict(rect=(0, 0, 1, 1), start=0, duration=0, loops=1)]}
        cancelled, errors = [], []
        renderer.request_media = lambda clip: object()
        renderer.cancel_media = cancelled.append
        session = Session(None, renderer)
        renderer.documentChanged.emit()
        media = session.media
        media.failed.connect(errors.append)
        session.trigger('media-toggle')
        first = media.job
        self.assertTrue(media.loading)
        session.gotoPage(1)
        self.assertEqual(cancelled, [first])
        self.assertFalse(media.clips)
        session.gotoPage(0)
        session.trigger('media-toggle')
        second = media.job
        renderer.mediaReady.emit(first, '')
        self.assertIs(media.job, second)
        session.blanked = True
        session.trigger('media-toggle')
        self.assertEqual(media.index, -1)
        renderer.mediaReady.emit(second, '')
        self.assertEqual(cancelled, [first, second])
        session.blanked = False
        session.trigger('media-toggle')
        renderer.reloading.emit(False)
        self.assertEqual(media.index, -1)
        self.assertFalse(errors)
        session.trigger('media-toggle')
        renderer.mediaReady.emit(media.job, '')
        self.assertEqual(len(errors), 1)
        self.assertEqual(media.index, -1)

    def editable(self):
        from PySide6.QtCore import QUrl
        from pympressqt.session import Session
        renderer = make_renderer()
        session = Session(None, renderer)
        session.open(QUrl.fromLocalFile(str(Path('source.pdf').resolve())))
        renderer.pages = PageMap(['a', 'notes:a'], [(400, 300)] * 2, PdfPage.MAP)
        renderer.documentChanged.emit()
        session.editNote('draft')
        self.assertTrue(session.beginComment())
        session.changeComment(1, -1, 'new', False)
        session.endComment()
        return session

    def test_ink_history_never_undoes_a_comment(self):
        session = self.editable()
        session.trigger('highlight')
        session.trigger('undo-comment')
        self.assertTrue(session.dirty and session.canUndo)
        session.ink.begin(.5, .5, False)
        session.ink.finish()
        session.trigger('undo-comment')
        self.assertTrue(session.dirty and session.ink.canRedo)
        session.trigger('redo-comment')
        session.trigger('highlight')
        session.trigger('undo-comment')
        self.assertFalse(session.dirty)
        self.assertTrue(session.ink.marked)
        session.renderer.snapshotChanged.emit()
        self.assertFalse(session.ink.canUndo or session.ink.canRedo)

    def test_save_failure_cancels_close_and_preserves_edits(self):
        session = self.editable()
        errors = []
        exits = []
        session.editError.connect(lambda message, retry: errors.append(retry))
        session.exitRequested.connect(lambda: exits.append(True))
        self.assertFalse(session.canClose())
        session.save()
        self.assertTrue(session.saving and session.renderer.protected)
        self.assertEqual(session.renderer.saved[1], {1: ((None, 'new'),)})
        session.stepEdit(False)
        self.assertFalse(session.beginComment())
        session.renderer.saveFinished.emit(session.source.toLocalFile(), 'protected')
        self.assertEqual(errors, [False])
        self.assertFalse(session.blocked or exits)
        self.assertTrue(session.dirty and session.canUndo)
        self.assertEqual(session.comments[0]['text'], 'new')
        session.save()
        session.renderer.saveFinished.emit(session.source.toLocalFile(), '')
        self.assertFalse(session.dirty or exits or session.renderer.protected)
        self.assertTrue(session.canClose())

    def test_save_as_dialog_cancel_and_source_change(self):
        from PySide6.QtCore import QUrl
        session = self.editable()
        original = session.source
        dialogs = []
        session.saveAsRequested.connect(lambda: dialogs.append(True))
        session.renderer.externalChange.emit()
        session.trigger('close-file')
        session.save()
        self.assertTrue(session.blocked and session.renderer.protected)
        session.cancelLeave()
        self.assertFalse(session.blocked)
        self.assertTrue(session.dirty and session.externalChange)
        session.save()
        session.saveTo(QUrl())
        self.assertFalse(session.blocked or session.renderer.saved)
        self.assertEqual(session.source, original)
        session.save()
        copy = QUrl.fromLocalFile(str(Path('copy.pdf').resolve()))
        session.saveTo(copy)
        session.renderer.saveFinished.emit(copy.toLocalFile(), '')
        self.assertEqual(len(dialogs), 3)
        self.assertEqual(session.source, copy)
        self.assertEqual(session.note, 'draft')
        self.assertFalse(session.externalChange or session.dirty or session.blocked)
        self.assertTrue(session.canUndo)

    def test_refresh_after_save_as_reopens_conflicting_source(self):
        from PySide6.QtCore import QUrl
        session = self.editable()
        original = session.source
        session.renderer.externalChange.emit()
        session.trigger('reload-file')
        session.save()
        copy = QUrl.fromLocalFile(str(Path('copy.pdf').resolve()))
        session.saveTo(copy)
        session.renderer.saveFinished.emit(copy.toLocalFile(), '')
        self.assertEqual(session.source, original)
        self.assertFalse(session.blocked)

    def test_remap_and_failed_initial_load(self):
        from PySide6.QtCore import QUrl
        from pympressqt.session import Session

        renderer = make_renderer()
        session = Session(None, renderer)
        session.open(QUrl.fromLocalFile(str(Path('file.pdf').absolute())))
        session.control(['last-page'])
        renderer.error = 'Open failed'
        renderer.statusChanged.emit()
        with self.assertRaises(ValueError):
            session.control(['next-page'])
        renderer.error = ''
        renderer.pages = PageMap(['a', 'b', 'c', 'd'], [(100, 100)] * 4)
        renderer.documentChanged.emit()
        self.assertEqual(session.page, 0)
        session.gotoPage(2)
        session.editNote('page c')
        renderer.pages = renderer.pages.with_mode(PdfPage.ODD)
        renderer.documentChanged.emit()
        self.assertEqual((session.page, session.note), (1, 'page c'))
        self.assertEqual(session.lookupLabel('c'), 1)
        session.trigger('hist-back')
        self.assertEqual(session.page, 0)

    @patch('pympressqt.talk_time.time.monotonic')
    def test_report_pause_history_reset_and_close(self, clock):
        from PySide6.QtCore import QUrl
        from pympressqt.session import Session
        session = Session(None, make_renderer())
        session.open(QUrl.fromLocalFile(str(Path('talk.pdf').absolute())))
        session.renderer.publish(4)
        clock.return_value = 10
        session.toggle_time()
        clock.return_value = 12
        session.gotoPage(1)
        clock.return_value = 14
        session.toggle_time()
        session.gotoPage(3)
        session.trigger('hist-back')
        clock.return_value = 114
        session.toggle_time()
        clock.return_value = 116
        session.trigger('hist-back')
        clock.return_value = 119
        report = session.timingReport()
        self.assertEqual(report['elapsed'], 9)
        self.assertEqual([(r['visits'], r['duration']) for r in report['rows']], [(2, 5), (1, 4)])
        session.reset_time()
        session.gotoPage(3)
        session.reset_time()
        self.assertEqual(session.timingReport(), report)
        session.trigger('close-file')
        self.assertEqual(session.timingReport(), report)
        session.open(QUrl.fromLocalFile(str(Path('other.pdf').absolute())))
        session.renderer.publish(2)
        self.assertFalse(session.timingReport()['rows'])
        session.toggle_time()
        clock.return_value = 120
        session.reset_time()
        self.assertEqual(session.timingReport()['elapsed'], 1)

    def test_layout_edits_are_atomic_and_independent_of_navigation(self):
        from pympressqt.session import Session
        session = Session(None, make_renderer())
        session.renderer.publish(8)
        draft = session.preferences()
        changes = []
        session.pageChanged.connect(lambda: changes.append(session.page))
        for invalid in ({}, None, {'extra': True}, {'previews': True}, {'previews': 5}, {'split': .95},
                        {'stack-width': float('nan')}, {'sidebar-notes': 'middle'}, {'parallel-notes': 'left'}):
            panes = dict(draft['panes'], **invalid) if invalid else invalid
            self.assertFalse(session.applyPreferences(dict(draft, panes=panes, sidebar=True)))
            self.assertEqual(session.preferences(), draft)
        session.resizePane('split', float('inf'))
        session.resizePane('wrong', .5)
        session.resizePane('parallel-width', .6)
        session.resizePane('sidebar-height', 99)
        self.assertEqual(session.panes, {**draft['panes'], 'parallel-width': .6, 'sidebar-height': .85})
        self.assertTrue(session.applyPreferences(draft))
        self.assertEqual(session.panes, session.config.default_panes())
        self.assertEqual(changes, [])

    def test_previews_end_and_wrap_at_logical_boundaries(self):
        from pympressqt.session import Session
        session = Session(None, make_renderer())
        self.assertEqual(session.previewPages, [])
        session.renderer.publish(8)
        self.assertEqual(session.previewPages, [1])
        self.assertEqual(session.renderer.lookahead, [1, 2, 3, 4])
        draft = session.preferences()
        draft['panes']['previews'] = 4
        self.assertTrue(session.applyPreferences(draft))
        self.assertEqual(session.previewPages, [1, 2, 3, 4])
        session.gotoPage(6)
        self.assertEqual(session.previewPages, [7])
        session.gotoPage(7)
        self.assertEqual(session.previewPages, [])
        session.startAutoplay(2, 4, 1000, False)
        self.assertEqual(session.previewPages, [3, 4])
        session._advance()
        self.assertEqual(session.previewPages, [4])
        session._advance()
        self.assertEqual(session.previewPages, [])
        self.assertEqual(session.renderer.lookahead, [])
        session.startAutoplay(2, 4, 1000, True)
        session._advance()
        self.assertEqual(session.previewPages, [4, 2])
        self.assertEqual(session.renderer.lookahead, [4, 2])
        session._advance()
        self.assertEqual(session.previewPages, [2, 3])
        session.stopAutoplay()
        self.assertEqual(session.previewPages, [5, 6, 7])
        self.assertEqual(session.renderer.lookahead, [5, 6, 7])

    def test_autoplay_hold_resume_stop_and_history(self):
        from pympressqt.session import Session
        session = Session(None, make_renderer())
        session.renderer.publish(4)
        for invalid in [(-1, 1, 100), (0, 0, 100), (2, 1, 100), (0, 4, 100), (0, 1, 99), (0, 2, 3600001)]:
            self.assertFalse(session.startAutoplay(*invalid, True))
        self.assertTrue(session.paused)
        self.assertTrue(session.startAutoplay(1, 2, 60000, True))
        self.assertFalse(session.paused)
        self.assertEqual((session.page, session.upcoming), (1, 2))
        timer = session._advance_timer
        timer.start(2740)
        session.toggle_time()
        session.blanked = True
        session.toggle_time()
        self.assertFalse(timer.isActive())
        session.holdAutoplay(True)
        session.blanked = False
        self.assertFalse(timer.isActive())
        session.holdAutoplay(False)
        self.assertTrue(0 < timer.remainingTime() <= 2740)
        for index in range(99):
            timer.stop()
            session._advance()
            self.assertEqual(session.page, 1 + (index + 1) % 2)
        self.assertEqual(session.navigation.history, [0, 1, 2])
        session.trigger('hist-back')
        self.assertFalse(session.autoplay or timer.isActive() or session.paused)
        self.assertEqual(session.page, 1)
        session.startAutoplay(1, 3, 500, True)
        session.trigger('next-page')
        self.assertFalse(session.autoplay)
        session.startAutoplay(0, 1, 500, True)
        session.reset_time()
        self.assertFalse(session.autoplay or timer.isActive())

    @patch('pympressqt.talk_time.time.monotonic')
    def test_running_report_after_notes_change_and_reload(self, clock):
        from pympressqt.session import Session
        renderer = make_renderer()
        renderer.pages = PageMap(['a', 'b', 'c', 'd'], [(160, 90)] * 4)
        session = Session(None, renderer)
        renderer.documentChanged.emit()
        clock.return_value = 0
        session.startAutoplay(1, 3, 1000, False)
        clock.return_value = 4
        renderer.pages = renderer.pages.with_mode(PdfPage.ODD)
        renderer.documentChanged.emit()
        self.assertFalse(session.autoplay)
        self.assertEqual(session.page, 0)
        clock.return_value = 7
        session.gotoPage(1)
        clock.return_value = 10
        session.toggle_time()
        renderer.pages = PageMap(['a', 'b'], [(160, 90)] * 2, PdfPage.ODD)
        renderer.documentChanged.emit()
        rows = session.timingReport()['rows']
        self.assertEqual([(r['slide'], r['duration']) for r in rows], [(0, 7), (-1, 3)])
        session.reset_time()
        self.assertEqual(session.timingReport()['rows'], rows)
