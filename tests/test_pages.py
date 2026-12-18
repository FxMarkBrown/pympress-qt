"""Unit tests for slide numbering and geometry, with no installed UI or PDF binding."""

import unittest

from pympressqt.pages import Navigation, PageMap, PdfPage


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.pages = PageMap(['A', 'notes:A', 'A', 'notes:A', 'End'], [(960, 540)] * 5)
        self.nav = Navigation(self.pages)

    def test_history_branch(self):
        nav = self.nav
        self.assertIsNone(nav.hist_prev())
        self.assertIsNone(nav.hist_next())
        for n in (-1, 0, 2, 8):
            nav.goto(n)
        self.assertEqual(nav.history, [0, 2, 4])
        self.assertEqual(nav.hist_prev(), 2)
        nav.goto(2)
        self.assertEqual(nav.hist_next(), 4)
        nav.hist_prev()
        nav.goto(1)
        self.assertIsNone(nav.hist_next())
        self.assertEqual(nav.history, [0, 2, 1])

    def test_reload_and_merge(self):
        nav = self.nav
        for n in (0, 1, 3, 4):
            nav.goto(n)
        nav.hist_prev()
        nav.replace_pages(self.pages.with_mode(PdfPage.MAP))
        self.assertEqual(nav.history, [0, 1, 2])
        self.assertEqual(nav.current_slide, 1)
        nav.replace_pages(PageMap(['A', 'B'], [(960, 540)] * 2))
        self.assertEqual(nav.history, [0, 1])
        self.assertEqual(nav.current_slide, 1)
        self.assertIsNone(nav.hist_next())
        nav.replace_pages(PageMap([], []))
        self.assertEqual(nav.goto(0), -1)
        self.assertFalse(nav.history)

    def test_labels(self):
        self.assertEqual(self.nav.lookup_label('A'), 2)
        self.assertEqual(self.nav.lookup_label('NoTeS:'), 3)
        self.assertEqual(self.nav.lookup_label('EN'), 4)
        self.assertIsNone(self.nav.lookup_label('unknown'))
        self.nav.replace_pages(self.pages.with_mode(PdfPage.MAP))
        self.assertEqual(self.nav.lookup_label('a'), 1)
        self.assertIsNone(self.nav.lookup_label('notes:A'))


class PageMapTests(unittest.TestCase):
    def test_notes_options(self):
        for name, mode in zip(('none', 'right', 'left', 'bottom', 'top', 'after', 'odd', 'prefix'), PageMap.modes):
            self.assertEqual(PdfPage.from_option(name), mode)
            self.assertEqual(PdfPage.from_option(name[0].upper()), mode)
        self.assertEqual(PdfPage.from_option('MAP'), PdfPage.MAP)
        for name in ('', 'full', 'random', 'unexpected'):
            with self.assertRaises(ValueError):
                PdfPage.from_option(name)

    def pages(self, count, mode=PdfPage.NONE):
        return PageMap([str(i + 1) for i in range(count)], [(960, 540)] * count, mode)

    def test_identity(self):
        pages = self.pages(3)
        self.assertEqual(pages.physical(1), 1)
        self.assertIsNone(pages.physical(1, notes=True))
        self.assertEqual(pages.region(), PdfPage.FULL)
        self.assertEqual(pages.size(1), (960, 540))
        self.assertEqual(pages.guess_notes(), PdfPage.NONE)
        self.assertIs(pages.with_mode(PdfPage.NONE), pages)

    def test_round_trip_all_pages_and_layouts(self):
        for count in range(12):
            for mode in PageMap.modes:
                pages = self.pages(count, mode)
                for invalid in (-1, len(pages)):
                    self.assertIsNone(pages.physical(invalid))
                    self.assertIsNone(pages.physical(invalid, notes=True))
                    self.assertIsNone(pages.size(invalid))
                self.assertIsNone(pages.logical(-1))
                self.assertIsNone(pages.logical(count))
                for n in range(count):
                    slide = pages.logical(n)
                    self.assertIn(n, (pages.physical(slide), pages.physical(slide, True)))
                for slide in range(len(pages)):
                    self.assertEqual(slide, pages.logical(pages.physical(slide)))
                    self.assertEqual(pages.labels[slide], str(pages.physical(slide) + 1))

    def test_media_must_be_entirely_inside_the_public_area(self):
        for notes in (PdfPage.LEFT, PdfPage.RIGHT, PdfPage.TOP, PdfPage.BOTTOM):
            pages = self.pages(2, notes)
            body = notes.complement()
            public = body.from_screen(.25, .25) + body.from_screen(.75, .75)
            private = notes.from_screen(.25, .25) + notes.from_screen(.75, .75)
            media = {0: [dict(rect=r) for r in (public, private, (.25, .25, .75, .75), (0, 0, 0, 0))]}
            self.assertEqual(pages.media_regions(0, media), [dict(page=0, rect=public, left=.25, top=.25,
                                                             width=.5, height=.5)])
            self.assertFalse(pages.media_regions(-1, media))

    def test_media_in_paired_notes_is_never_selected(self):
        media = {n: [dict(rect=(0, 0, 1, 1), ordinal=n)] for n in range(4)}
        for mode, expected in ((PdfPage.MAP, 2), (PdfPage.ODD, 2), (PdfPage.AFTER, 1)):
            pages = PageMap(['A', 'notes:A', 'B', 'notes:B'], [(960, 540)] * 4, mode)
            clip, = pages.media_regions(1, media)
            self.assertEqual((clip['page'], clip['ordinal']), (expected, expected))

    def test_pairs(self):
        self.assertEqual(self.pages(5, PdfPage.ODD).mapping, [(0, 1), (2, 3), (4, None)])
        self.assertEqual(self.pages(5, PdfPage.AFTER).mapping, [(0, 3), (1, 4), (2, None)])
        self.assertEqual(self.pages(6, PdfPage.AFTER).mapping, [(0, 3), (1, 4), (2, 5)])
        self.assertEqual(self.pages(6, PdfPage.ODD).mapping, [(0, 1), (2, 3), (4, 5)])
        self.assertIsNone(self.pages(1, PdfPage.ODD).size(0, True))

    def test_labeled_notes_are_adjacent_and_never_chained(self):
        labels = ['A', 'A', 'notes:A', 'notes:notes:A', 'B', 'notes:C', 'B', 'notes:B']
        pages = PageMap(labels, [(100, 100)] * len(labels))
        self.assertEqual(pages.guess_notes(), PdfPage.MAP)
        mapped = pages.with_mode(PdfPage.MAP)
        self.assertEqual(mapped.mapping, [(0, None), (1, 2), (3, None), (4, None), (5, None), (6, 7)])
        self.assertEqual(mapped.labels, ['A', 'A', 'notes:notes:A', 'B', 'notes:C', 'B'])
        self.assertEqual(mapped.logical(7), 5)
        self.assertEqual(mapped.physical(5), 6)
        self.assertEqual(len(pages), 8)

    def test_complementary_crops_and_coordinate_transforms(self):
        for mode, crop, size, viewport in (
                (PdfPage.RIGHT, PdfPage.LEFT, (480, 540), (0, 0, 402, 101)),
                (PdfPage.LEFT, PdfPage.RIGHT, (480, 540), (201, 0, 402, 101)),
                (PdfPage.BOTTOM, PdfPage.TOP, (960, 270), (0, 0, 201, 202)),
                (PdfPage.TOP, PdfPage.BOTTOM, (960, 270), (0, 101, 201, 202))):
            pages = self.pages(2, mode)
            self.assertEqual(pages.physical(1, True), 1)
            self.assertEqual(pages.region(True), mode)
            self.assertEqual(pages.region(), crop)
            self.assertEqual(pages.size(0), size)
            self.assertEqual(pages.size(0, True), size)
            self.assertEqual(crop.viewport(201, 101), viewport)
            self.assertEqual(crop.to_screen(*crop.from_screen(0.25, 0.75)), (0.25, 0.75))

    def test_comments_and_outline_follow_mapping(self):
        comments = {0: ['one', 'two'], 1: ['notes'], 2: ['three']}
        outline = [('Intro', 0, 0), ('Detail', 1, 1), ('Final', 2, 0), ('Broken', 3, 0)]
        pages = self.pages(3, PdfPage.ODD)
        self.assertEqual(pages.annotations(0, comments), ['one', 'two', 'notes'])
        self.assertEqual(pages.annotations(1, comments), ['three'])
        self.assertEqual(pages.annotations(-1, comments), [])
        self.assertEqual(pages.bookmarks(outline), [dict(title='Intro', slide=0, depth=0),
                                                    dict(title='Detail', slide=0, depth=1),
                                                    dict(title='Final', slide=1, depth=0)])
        for mode in (PdfPage.NONE, PdfPage.RIGHT):
            changed = pages.with_mode(mode)
            self.assertEqual(changed.annotations(0, comments), ['one', 'two'])
            self.assertEqual([b['slide'] for b in changed.bookmarks(outline)], [0, 1, 2])

    def test_link_clipping(self):
        rect = (0.25, 0.25, 0.75, 0.75)
        links = {0: [(rect, 'page', 1), ((1, 1, 2, 2), 'page', 0)]}
        for mode, expected in ((PdfPage.RIGHT, (0.5, 0.25)), (PdfPage.LEFT, (0, 0.25)),
                               (PdfPage.BOTTOM, (0.25, 0.5)), (PdfPage.TOP, (0.25, 0))):
            pages = self.pages(2, mode)
            result = pages.link_regions(0, links)
            self.assertEqual(result, [dict(left=expected[0], top=expected[1], width=0.5, height=0.5,
                                           slide=1, url='')])
            self.assertEqual(pages.with_mode(mode.complement()).link_regions(0, links, True), result)
        pages = self.pages(2, PdfPage.RIGHT)
        right = {0: [((0.5, 0, 1, 1), 'page', 1)]}
        self.assertEqual(pages.link_regions(0, right), [])
        self.assertEqual(pages.link_regions(0, right, True)[0]['width'], 1)

    def test_link_targets(self):
        pages = self.pages(6, PdfPage.ODD)
        rect = (0, 0, 1, 1)
        commands = [(rect, 'named', name) for name in ('FirstPage', 'LastPage', 'PrevPage', 'NextPage', 'Print')]
        links = {0: commands, 4: commands, 3: commands + [(rect, 'page', 5), (rect, 'page', 6),
                                                          (rect, 'url', 'https://example.org')]}
        self.assertEqual([r['slide'] for r in pages.link_regions(0, links)], [0, 2, 1])
        self.assertEqual([r['slide'] for r in pages.link_regions(2, links)], [0, 2, 1])
        self.assertEqual(pages.link_regions(1, links), [])
        regions = pages.link_regions(1, links, True)
        self.assertEqual([r['slide'] for r in regions], [0, 2, 0, 2, 2, -1])
        self.assertEqual(regions[-1]['url'], 'https://example.org')

    def test_guess_notes(self):
        def guess(size, **prefs):
            return PageMap(['1'], [size]).guess_notes(**prefs)
        self.assertEqual(self.pages(0).guess_notes(), PdfPage.NONE)
        self.assertEqual(guess((1920, 540)), PdfPage.RIGHT)
        self.assertEqual(guess((1920, 540), horizontal='left'), PdfPage.LEFT)
        self.assertEqual(guess((960, 1080)), PdfPage.BOTTOM)
        self.assertEqual(guess((960, 1080), vertical='top'), PdfPage.TOP)
        self.assertEqual(guess((210, 297)), PdfPage.NONE)
        self.assertEqual(guess((8.5, 11)), PdfPage.NONE)
        sizes = [(960, 540)] * 2 + [(540, 960)] * 2
        self.assertEqual(PageMap(list('abcd'), sizes).guess_notes(), PdfPage.AFTER)
        self.assertEqual(PageMap(list('abcd'), sizes).guess_notes(current_page=4), PdfPage.NONE)


if __name__ == '__main__':
    unittest.main()
