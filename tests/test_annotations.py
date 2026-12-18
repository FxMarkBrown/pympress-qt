"""Edits are attached to PDF pages independently of the chosen notes layout."""

import unittest

from tests import SAMPLES
from pympressqt.annotations import AnnotationEdits
from pympressqt.pages import PageMap, PdfPage


class AnnotationTests(unittest.TestCase):
    def setUp(self):
        self.labels = ['A', 'notes:A', 'B']
        self.pages = PageMap(self.labels, [(400, 300)] * 3, PdfPage.MAP)
        self.edits = AnnotationEdits({0: ['a', 'b', 'c'], 1: ['other']})

    def test_body_notes_and_split_page(self):
        self.edits.change(1, -1, ' ' + SAMPLES['extra_comment'] + ' ')
        entries = list(self.edits.entries(self.pages, 0))
        self.assertEqual(entries[-1], dict(page=1, index=1, text=SAMPLES['extra_comment'], notes=True))
        self.assertEqual([entry['page'] for entry in entries], [0, 0, 0, 1, 1])
        self.assertFalse(list(self.edits.entries(self.pages, 1)))
        split = self.pages.with_mode(PdfPage.RIGHT)
        self.assertEqual(len(list(self.edits.entries(split, 0))), 3)
        self.assertEqual(len(list(self.edits.entries(split, 1))), 2)

    def test_indices_survive_delete_edit_and_branch(self):
        edit = self.edits
        for index, text in ((-1, None), (-1, '  '), (0, ' a '), (10, 'invalid')):
            self.assertFalse(edit.change(0, index, text))
        self.assertFalse(edit.dirty or edit.undo_stack)
        edit.change(0, 0, None)
        edit.change(0, 1, 'C')
        self.assertEqual(edit.pages, {0: ((1, 'b'), (2, 'C'))})
        edit.step()
        edit.change(0, -1, 'D')
        self.assertIsNone(edit.step(True))
        self.assertEqual(edit.rows(0), ((1, 'b'), (2, 'c'), (None, 'D')))
        self.assertEqual(edit.original[0], ['a', 'b', 'c'])

    def test_undo_redo_across_saves(self):
        edit = self.edits
        edit.change(1, 0, 'new')
        edit.checkpoint()
        self.assertFalse(edit.dirty)
        self.assertEqual(edit.step(), 1)
        self.assertTrue(edit.dirty)
        self.assertEqual(edit.pages, {})
        self.assertEqual(edit.step(True), 1)
        self.assertFalse(edit.dirty)
        edit.change(1, 0, 'other')
        self.assertTrue(edit.dirty)
        edit.checkpoint()
        self.assertFalse(edit.dirty or edit.pages)

    def test_history_limit(self):
        for value in range(120):
            self.edits.change(1, 0, str(value))
        for _ in range(100):
            self.assertEqual(self.edits.step(), 1)
        self.assertIsNone(self.edits.step())
        self.assertEqual(self.edits.rows(1), ((0, '19'),))
