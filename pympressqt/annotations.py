# SPDX-License-Identifier: GPL-2.0-or-later
"""Private text edits indexed by physical PDF page and original comment ordinal."""


class AnnotationEdits:
    """Store only changed pages. Keep original IDs through deletes, saves and undo."""

    def __init__(self, comments=None):
        self.original = comments or {}
        self.pages = {}
        self.saved = {}
        self.undo_stack = []
        self.redo_stack = []

    @property
    def dirty(self):
        return self.pages != self.saved

    def rows(self, page):
        if page in self.pages:
            return self.pages[page]
        return tuple(enumerate(self.original.get(page, ())))

    def entries(self, mapping, slide):
        """Retain the PDF page even when two pages share a single presenter panel."""
        body = mapping.physical(slide)
        notes = mapping.physical(slide, True)
        for page in (body, notes if notes != body else None):
            if page is None:
                continue
            for index, (_, text) in enumerate(self.rows(page)):
                yield dict(page=page, index=index, text=text, notes=page != body)

    def _set(self, page, rows):
        if rows == tuple(enumerate(self.original.get(page, ()))):
            self.pages.pop(page, None)
        else:
            self.pages[page] = rows

    def change(self, page, index, text):
        """Append at -1, replace a row, or remove a row with None."""
        before = self.rows(page)
        after = list(before)
        if text is not None:
            text = text.strip()
            if not text:
                return False
        if index == -1 and text is not None:
            after.append((None, text))
        elif not 0 <= index < len(before):
            return False
        elif text is None:
            del after[index]
        else:
            after[index] = (before[index][0], text)
        after = tuple(after)
        if before == after:
            return False
        self._set(page, after)
        self.undo_stack.append((page, before, after))
        del self.undo_stack[:-100]
        self.redo_stack.clear()
        return True

    def step(self, redo=False):
        source, target = self.undo_stack, self.redo_stack
        if redo:
            source, target = target, source
        if not source:
            return None
        page, before, after = source.pop()
        target.append((page, before, after))
        self._set(page, after if redo else before)
        return page

    def checkpoint(self):
        self.saved = self.pages.copy()

    def discard(self):
        self.pages = self.saved.copy()
        self.undo_stack.clear()
        self.redo_stack.clear()
