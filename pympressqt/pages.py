# -*- coding: utf-8 -*-
#
#       pages.py
#
#       Copyright 2009, 2010 Thomas Jost <thomas.jost@gmail.com>
#       Copyright 2015 Cimbali <me@cimba.li>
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
"""PDF page geometry and slide numbering shared by the presenter backends.

All indices are zero-based. Only physical indices are passed to PDF libraries.
"""

import enum
import math


class PdfPage(enum.IntEnum):
    """ Represents the part of a PDF page that we want to draw.
    """
    #: No notes on PDF page, only falsy value
    NONE    = 0
    #: Full PDF page (without notes)
    FULL    = 1
    #: Bottom half of PDF page
    BOTTOM  = 2
    #: Top half of PDF page
    TOP     = 3
    #: Right half of PDF page
    RIGHT   = 4
    #: Left half of PDF page
    LEFT    = 5
    #: Full page + draw another page for notes, which is after the slides
    AFTER   = 6
    #: Complementary of AFTER: for a notes page, the slide page is BEFORE by half a document
    BEFORE  = 7
    #: Slides on even pages (0-indexed), notes on uneven pages
    ODD     = 8
    #: Complementary of ODD
    EVEN    = 9
    #: An arbitrary mapping of notes pages to slide pages
    MAP     = 10
    #: Reverse the arbitrary mapping MAP
    RMAP    = 11

    @classmethod
    def from_option(cls, value):
        """Parse a notes position, including the historical prefix and short forms."""
        name = value.lower()
        for mode in PageMap.modes:
            option = 'prefix' if mode == cls.MAP else mode.name.lower()
            if name in (option, option[0], mode.name.lower()):
                return mode
        raise ValueError('Expected none, left, right, top, bottom, after, odd or prefix')

    def complement(val):
        """ Return the enum value for the other part of the page.
        """
        return PdfPage(val ^ 1)


    def scale(val):
        """ Return the enum value that does only scaling not shifting.
        """
        return PdfPage(val | 1)


    def from_screen(val, x, y, x2 = None, y2 = None):
        """ Transform visible part of the page coordinates to full page coordinates.

        Pass 2 floats to transform coordinates, 4 to transform margins,
        i.e. the second pair of coordinates is taken from the opposite corner.

        Args:
            x (`float`): x coordinate on the screen, on a scale 0..1
            y (`float`): y coordinate on the screen, on a scale 0..1
            x2 (`float`): second x coordinate on the screen, from the other side, on a scale 0..1
            y2 (`float`): second y coordinate on the screen, from the other side, on a scale 0..1
        """
        if val == PdfPage.RIGHT:
            page = ((1 + x) / 2., y)
        elif val == PdfPage.LEFT:
            page = (x / 2., y)
        elif val == PdfPage.BOTTOM:
            page = (x, (1 + y) / 2.)
        elif val == PdfPage.TOP:
            page = (x, y / 2.)
        else:
            page = (x, y)

        if x2 is None or y2 is None:
            return page
        else:
            return page + val.complement().from_screen(x2, y2)


    def to_screen(val, x, y, x2 = None, y2 = None):
        """ Transform full page coordinates to visible part coordinates.

        Pass two floats for a point or four for the two corners of a rectangle.

        Args:
            x (`float`): x coordinate on the page, on a scale 0..1
            y (`float`): y coordinate on the page, on a scale 0..1
            x2 (`float`): optional second x coordinate on the page, on a scale 0..1
            y2 (`float`): optional second y coordinate on the page, on a scale 0..1
        """
        if val == PdfPage.RIGHT:
            screen = (x * 2 - 1, y)
        elif val == PdfPage.LEFT:
            screen = (x * 2, y)
        elif val == PdfPage.BOTTOM:
            screen = (x, y * 2 - 1)
        elif val == PdfPage.TOP:
            screen = (x, y * 2)
        else:
            screen = (x, y)

        if x2 is None or y2 is None:
            return screen
        else:
            return screen + val.to_screen(x2, y2)


    def crop(self):
        """Return just the visible region, independent of page numbering."""
        return self if self in (PdfPage.LEFT, PdfPage.RIGHT, PdfPage.TOP, PdfPage.BOTTOM) else PdfPage.FULL


    def size(self, width, height):
        """Size of this region in a page of the given dimensions."""
        return self.scale().from_screen(width, height)


    def viewport(self, width, height, *, guard=0):
        """Return the raster origin and extent, optionally leaving unused pixels between halves."""
        if self in (PdfPage.LEFT, PdfPage.RIGHT):
            return (width + guard if self == PdfPage.RIGHT else 0), 0, 2 * width + guard, height
        if self in (PdfPage.TOP, PdfPage.BOTTOM):
            return 0, (height + guard if self == PdfPage.BOTTOM else 0), width, 2 * height + guard
        return 0, 0, width, height


class PageMap:
    """Lightweight document metadata. Changing mode never opens or renders a page.

    ``mode`` specifies where the notes are, so slides use the complementary
    region. In paired modes a final slide may have no corresponding notes.
    """
    modes = (PdfPage.NONE, PdfPage.RIGHT, PdfPage.LEFT, PdfPage.BOTTOM, PdfPage.TOP,
             PdfPage.AFTER, PdfPage.ODD, PdfPage.MAP)

    def __init__(self, labels, sizes, mode=PdfPage.NONE):
        if len(labels) != len(sizes) or mode not in self.modes:
            raise ValueError('Invalid page metadata or notes mode')
        self.doc_labels = labels
        self.sizes = sizes
        self.mode = PdfPage(mode)
        self.mapping = self._pair_pages()
        if self.mapping is None:
            self.labels = labels
            self._logical = None
        else:
            self.labels = [labels[slide] for slide, notes in self.mapping]
            self._logical = [None] * len(labels)
            for index, (slide, notes) in enumerate(self.mapping):
                self._logical[slide] = index
                if notes is not None:
                    self._logical[notes] = index

    def _pair_pages(self):
        count = len(self.doc_labels)
        if self.mode == PdfPage.AFTER:
            half = (count + 1) // 2
            return [(n, n + half if n + half < count else None) for n in range(half)]
        if self.mode == PdfPage.ODD:
            return [(n, n + 1 if n + 1 < count else None) for n in range(0, count, 2)]
        if self.mode == PdfPage.MAP:
            pairs = []
            for n, label in enumerate(self.doc_labels):
                if pairs and pairs[-1][1] is None and label == 'notes:' + self.doc_labels[n - 1]:
                    pairs[-1] = (n - 1, n)
                else:
                    pairs.append((n, None))
            return pairs
        return None

    def with_mode(self, mode):
        return self if mode == self.mode else PageMap(self.doc_labels, self.sizes, mode)

    def __len__(self):
        return len(self.labels)

    def physical(self, slide, notes=False):
        """Physical PDF index for a slide or its notes, or None if absent."""
        if not 0 <= slide < len(self) or (notes and not self.mode):
            return None
        return slide if self.mapping is None else self.mapping[slide][int(notes)]

    def logical(self, page):
        """Map a physical page (including a notes page) back to its slide."""
        if page is None or not 0 <= page < len(self.doc_labels):
            return None
        return page if self._logical is None else self._logical[page]

    def region(self, notes=False):
        return (self.mode if notes else self.mode.complement()).crop()

    def size(self, slide, notes=False):
        page = self.physical(slide, notes)
        if page is not None:
            return self.region(notes).size(*self.sizes[page])

    def aspect_ratio(self, slide, notes=False):
        size = self.size(slide, notes)
        if size is not None:
            return size[0] / size[1]

    def annotations(self, slide, comments):
        """Collect presenter text once per physical page, including paired notes."""
        page = self.physical(slide)
        notes = self.physical(slide, notes=True)
        if page is None:
            return []
        result = list(comments.get(page, ()))
        if notes is not None and notes != page:
            result.extend(comments.get(notes, ()))
        return result

    def bookmarks(self, outline):
        """Keep document order, nesting and repeated targets through a layout change."""
        items = []
        for title, page, depth in outline:
            slide = self.logical(page)
            if slide is not None:
                items.append(dict(title=title, slide=slide, depth=depth))
        return items

    def media_regions(self, slide, media):
        """Only expose clips fully contained in the visible slide, excluding notes."""
        page = self.physical(slide)
        if page is None:
            return []
        region = self.region()
        items = []
        for clip in media.get(page, ()):
            x1, y1, x2, y2 = region.to_screen(*clip['rect'])
            if 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1:
                items.append(dict(clip, page=page, left=x1, top=y1, width=x2 - x1, height=y2 - y1))
        return items

    def link_regions(self, slide, links, notes=False):
        """Clip normalized link rectangles to a view and resolve their current destinations."""
        page = self.physical(slide, notes)
        if page is None:
            return []
        region = self.region(notes)
        named = {'FirstPage': 0, 'LastPage': len(self) - 1, 'NextPage': slide + 1, 'PrevPage': slide - 1}
        items = []
        for rect, kind, value in links.get(page, ()):
            x1, y1, x2, y2 = region.to_screen(*rect)
            x1, y1, x2, y2 = max(x1, 0), max(y1, 0), min(x2, 1), min(y2, 1)
            if x2 <= x1 or y2 <= y1:
                continue
            target = None
            if kind == 'page':
                target = self.logical(value)
            elif kind == 'named':
                target = named.get(value)
            if kind != 'url' and (target is None or not 0 <= target < len(self)):
                continue
            items.append(dict(left=x1, top=y1, width=x2 - x1, height=y2 - y1,
                              slide=target if target is not None else -1, url=value if kind == 'url' else ''))
        return items

    def guess_notes(self, horizontal='right', vertical='bottom', current_page=0):
        """Guess a layout from physical labels and dimensions, without loading links or media."""
        if any(label.startswith('notes:') for label in self.doc_labels):
            return PdfPage.MAP
        if not 0 <= current_page < len(self.sizes):
            return PdfPage.NONE

        def ratio(n):
            width, height = self.sizes[n]
            return width / height

        half, remainder = divmod(len(self.sizes), 2)
        if not remainder:
            slides, notes = ratio(0), ratio(half)
            if (slides != notes and all(ratio(n) == slides for n in range(1, half)) and
                    all(ratio(n) == notes for n in range(half + 1, 2 * half))):
                return PdfPage.AFTER

        ar = ratio(current_page)
        if ar >= 2:
            return PdfPage.LEFT if horizontal.lower() == 'left' else PdfPage.RIGHT
        # US Letter and ISO portrait paper usually contain a single page.
        if abs(ar - 8.5 / 11) < 1e-3 or abs(ar - 1 / math.sqrt(2)) < 1e-3:
            return PdfPage.NONE
        if ar < 1:
            return PdfPage.TOP if vertical.lower() == 'top' else PdfPage.BOTTOM
        return PdfPage.NONE


class Navigation:
    """Slide history in logical page coordinates."""

    def __init__(self, pages):
        self.page_map = pages
        self.history = []
        self.hist_pos = -1

    @property
    def current_slide(self):
        return self.history[self.hist_pos] if self.hist_pos >= 0 else 0

    def replace_pages(self, pages):
        """Keep the physical position of every visit through a reload or layout change."""
        old = self.page_map
        if old is pages:
            return
        self.page_map = pages
        history, pos = [], -1
        if pages:
            for index, slide in enumerate(self.history):
                physical = old.physical(slide)
                target = pages.logical(physical)
                if target is None:
                    target = len(pages) - 1 if physical is not None else 0
                # Merging a slide and its notes can turn adjacent visits into one.
                if not history or history[-1] != target:
                    history.append(target)
                if index == self.hist_pos:
                    pos = len(history) - 1
        self.history, self.hist_pos = history, pos

    def goto(self, number, replace=False):
        """Record a new visit, dropping any forward branch after going back."""
        number = min(max(0, number), len(self.page_map) - 1)
        if number >= 0 and (self.hist_pos < 0 or number != self.current_slide):
            if replace and self.hist_pos > 0:
                self.hist_pos -= 1
                del self.history[self.hist_pos + 1:]
                if number == self.current_slide:
                    return number
            self.hist_pos += 1
            self.history[self.hist_pos:] = [number]
        return number

    def hist_next(self):
        if self.hist_pos + 1 < len(self.history):
            self.hist_pos += 1
            return self.current_slide

    def hist_prev(self):
        if self.hist_pos > 0:
            self.hist_pos -= 1
            return self.current_slide

    def lookup_label(self, label, prefix_unique=True):
        """Resolve a PDF label. Repeated labels select the final build of the slide."""
        prefix = label.lower()
        matches = {name: n for n, name in enumerate(self.page_map.labels) if name.lower().startswith(prefix)}
        if label in matches:
            return matches[label]
        if len(matches) == 1:
            return next(iter(matches.values()))
        for name in matches:
            if len(name) == len(label):
                return matches[name]
        for name in matches:
            if name.startswith(label):
                return matches[name]
        if matches and not prefix_unique:
            return next(iter(matches.values()))
