"""Check the PDF adapter without starting any GUI or render engine."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pikepdf as pdf

from tests import SAMPLES
from tests.pdf_fixtures import interactive_pdf, make_pdf, pack_pdf

from pympressqt.files import file_stamp
from pympressqt.pdf_snapshot import SaveConflict, UnsafeEdit, extract_media, prepare_pdf, save_pdf


def with_changes(change):
    with pdf.open(BytesIO(interactive_pdf())) as doc:
        change(doc.pages[0])
        output = BytesIO()
        doc.save(output)
        return output.getvalue()


class MediaTests(unittest.TestCase):
    def document(self, annotations, compress=True):
        with pdf.open(BytesIO(make_pdf([b'']))) as doc:
            page = doc.pages[0].obj
            page.CropBox = pdf.Array([20, 40, 420, 240])
            page.Rotate = 90
            page.Annots = pdf.Array([pdf.Dictionary(Subtype=pdf.Name.Text, Contents='private')])
            for annotation in annotations(doc):
                annotation.Rect = pdf.Array([220, 190, 120, 140])
                page.Annots.append(doc.make_indirect(annotation))
            output = BytesIO()
            doc.save(output, compress_streams=compress)
            return output.getvalue()

    def test_embedded_rendition_keeps_original_index_and_rotates(self):
        D, N = pdf.Dictionary, pdf.Name
        payload = b'movie' * 600000

        def annotations(doc):
            spec = D(F='../../name', EF=D(F=doc.make_stream(payload)))
            clip = D(S=N.MCD, D=spec, CT='video/mp4')
            yield D(Subtype=N.Screen, A=D(S=N.Rendition, OP=0, R=D(C=clip, P=D(BE=D(RC=2)))))

        for compress in (True, False):
            original = self.document(annotations, compress)
            filtered, metadata = prepare_pdf(original)
            self.assertEqual(metadata['media'][0], [dict(ordinal=1, rect=(.5, .25, .75, .5), audio=False,
                                                         embedded=True, loops=2, start=0, duration=0)])
            self.assertFalse(prepare_pdf(filtered)[1]['comments'])
            with TemporaryDirectory() as folder:
                path = Path(extract_media(original, 0, 1, folder, 'deck.pdf'))
                self.assertEqual(path, Path(folder) / 'clip.mp4')
                self.assertEqual(path.read_bytes(), payload)
                # Deleting a preceding comment renumbers the annotation on disk.
                # Reopening must preserve the clip and use its new ordinal.
                saved = Path(folder) / 'saved.pdf'
                save_pdf(original, {0: []}, saved, None, None)
                updated = saved.read_bytes()
                self.assertEqual(prepare_pdf(updated)[1]['media'][0][0]['ordinal'], 0)
                with TemporaryDirectory() as next_folder:
                    clip = extract_media(updated, 0, 0, next_folder, saved)
                    self.assertEqual(Path(clip).read_bytes(), payload)

    def test_movie_and_local_files(self):
        D, N = pdf.Dictionary, pdf.Name
        names = (SAMPLES['movie'], r'..\test.mp4', '/test.mp4', 'C:/test.mp4', 'https://x/test.mp4',
                 r'\\server\test.mp4', 'x.exe', 'x.js', 'test.pdf:audio.mp3', '.. /test.mp4')
        options = D(Mode=N.Repeat, Start=[150, 100], Duration=[pdf.String(b'\x00\x00\x00\x05'), 2])
        data = self.document(lambda doc: (D(Subtype=N.Movie, Movie=D(F=name), A=options) for name in names))
        clip, = prepare_pdf(data)[1]['media'][0]
        self.assertFalse(clip['embedded'] or clip['audio'])
        self.assertEqual((clip['start'], clip['duration'], clip['loops']), (1500, 2500, -1))
        with TemporaryDirectory() as folder:
            path = Path(folder) / names[0]
            path.parent.mkdir()
            path.write_bytes(b'data')
            self.assertEqual(Path(extract_media(data, 0, 1, folder, Path(folder) / 'deck.pdf')), path.resolve())

    def test_sound_and_additional_action(self):
        import wave
        D, N = pdf.Dictionary, pdf.Name

        def annotations(doc):
            sound = doc.make_stream(b'\x00\x01\xff\xfe', R=22050, E=N.Signed, B=16, C=1)
            yield D(Subtype=N.Sound, Sound=sound)
            yield D(Subtype=N.Screen, AA=D(PO=7, PV=D(S=N.Sound, Repeat=True, Sound=sound)))
            yield D(Subtype=N.Link, A=D(S=N.Sound, Sound=sound))

        original = self.document(annotations)
        clips = prepare_pdf(original)[1]['media'][0]
        self.assertEqual([c['loops'] for c in clips], [1, -1, 1])
        self.assertEqual([c.get('trigger') for c in clips], [None, 'PV', None])
        for clip in clips:
            self.assertTrue(clip['audio'])
            with TemporaryDirectory() as folder:
                path = extract_media(original, 0, clip['ordinal'], folder, 'deck.pdf')
                with wave.open(path, 'rb') as wav:
                    self.assertEqual(wav.getframerate(), 22050)
                    self.assertEqual(wav.readframes(2), b'\x01\x00\xfe\xff')

    def test_gif_and_screen_triggers(self):
        D, N = pdf.Dictionary, pdf.Name

        def annotations(doc):
            spec = D(F='embedded', EF=D(F=doc.make_stream(b'GIF89a')))
            rendition = D(C=D(D=spec, CT='image/gif'), P=D(MH=D(RC=0)))
            play = doc.make_indirect(D(S=N.Rendition, OP=0, R=rendition))
            other = D(S=N.Rendition, OP=0, R=D(C=D(D='local.GIF')))
            yield D(Subtype=N.Screen, AA=D(PO=play))
            yield D(Subtype=N.Screen, A=play, AA=D(PV=play))
            yield D(Subtype=N.Screen, A=play, AA=D(PO=other))
            yield D(Subtype=N.Screen, AA=D(PO=other))
            yield D(Subtype=N.Screen, AA=D(PO=D(S=N.Rendition, OP=4, R=rendition)))
            yield D(Subtype=N.Screen, AA=D(PO=D(S=N.Rendition, OP=0, R=rendition, JS='ignored')))
            yield D(Subtype=N.Movie, Movie=D(F='../private.gif'))
            yield D(Subtype=N.Movie, Movie=D(F='https://example.org/image.gif'))
            yield D(Subtype=N.Screen, AA=D(PC=play, PI=play))

        data = self.document(annotations)
        clips = prepare_pdf(data)[1]['media'][0]
        self.assertEqual([c.get('trigger') for c in clips], ['PO', 'PV', None, None, None, None])
        self.assertTrue(all(c['animation'] and not c['audio'] for c in clips))
        self.assertEqual(clips[0]['loops'], -1)
        with TemporaryDirectory() as folder:
            path = Path(extract_media(data, 0, 1, folder, 'deck.pdf'))
            self.assertEqual((path.name, path.read_bytes()), ('clip.gif', b'GIF89a'))
            local = Path(folder) / 'local.GIF'
            local.write_bytes(b'GIF89a')
            self.assertEqual(Path(extract_media(data, 0, 4, folder, local.with_suffix('.pdf'))), local.resolve())

    def test_only_direct_rich_media_and_valid_actions(self):
        D, N = pdf.Dictionary, pdf.Name

        def annotations(doc):
            spec = D(F='present.mp4', EF=D(F=doc.make_stream(b'a' * 50000)))
            for kind in (N.Flash, N.Video):
                config = D(Subtype=kind, Instances=[D(Asset=spec)])
                yield D(Subtype=N.RichMedia, RichMediaContent=D(Configurations=[config]))
            yield D(Subtype=N.Movie, Movie=D(F=D(F='video.mp4', FS=N.URL)))
            yield D(Subtype=N.Movie, F=2, Movie=D(F='hidden.mp4'))
            yield D(Subtype=N.Movie, F=32, Movie=D(F='hidden.mp4'))
            yield D(Subtype=N.Screen, AA=24)
            yield D(Subtype=N.Screen, A=D(S=N.Rendition, OP=1))
            yield D(Subtype=N.Link, A=D(S=N.JavaScript))
            yield D(Subtype=N.Sound, Sound='not a stream')

        data = self.document(annotations)
        with patch('pympressqt.pdf_snapshot._MAX_MEDIA_BYTES', 256), TemporaryDirectory() as folder:
            clip, = prepare_pdf(data)[1]['media'][0]
            self.assertEqual(clip['ordinal'], 2)
            with self.assertRaisesRegex(ValueError, 'too large'):
                extract_media(data, 0, clip['ordinal'], folder, 'deck.pdf')


class SnapshotTests(unittest.TestCase):
    def test_no_changes_returns_original_bytes(self):
        original = bytes(make_pdf([b'', b'']))
        data, metadata = prepare_pdf(original)
        self.assertIs(data, original)
        self.assertEqual(metadata, dict(comments={}, links={}, outline=[], count=2))

    def test_private_annotations_and_public_shapes(self):
        original = interactive_pdf()
        data, metadata = prepare_pdf(original)
        self.assertEqual(metadata['comments'], {0: [SAMPLES['speaker_comment'], 'second comment', 'popup'],
                                                1: ['paired notes']})
        with pdf.open(BytesIO(data)) as doc:
            kinds = [str(a.Subtype) for p in doc.pages for a in p.get('/Annots', [])]
            self.assertEqual(kinds.count('/Square'), 1)
            self.assertEqual(set(kinds), {'/Square', '/Link'})
        self.assertIs(prepare_pdf(data)[0], data)

    def test_internal_links_without_bookmarks(self):
        with pdf.open(BytesIO(interactive_pdf())) as doc:
            del doc.Root.Outlines
            out = BytesIO()
            doc.save(out)
        _, metadata = prepare_pdf(out.getvalue())
        self.assertEqual(metadata['outline'], [])
        self.assertEqual(metadata['links'][0][0][1:], ('page', 3))
        self.assertEqual(metadata['links'][2][0][1:], ('page', 0))
        self.assertIn(1, metadata['comments'])

    def test_links_destinations_and_bookmarks(self):
        _, metadata = prepare_pdf(interactive_pdf())
        self.assertEqual(metadata['outline'], [(SAMPLES['outline_intro'], 0, 0), (SAMPLES['outline_section'], 3, 1),
                                               (SAMPLES['outline_same_page'], 2, 0)])
        self.assertEqual({page: [region[1:] for region in links] for page, links in metadata['links'].items()},
                         {0: [('page', 3), ('url', 'https://example.org/talk')],
                          1: [('named', 'NextPage')], 2: [('page', 0)]})

    def test_rotated_crop_box(self):
        def rotate(page):
            page.obj.CropBox = pdf.Array([20, 40, 420, 240])
            page.obj.Rotate = angle
            page.obj.Annots[5].Rect = pdf.Array([220, 190, 120, 140])

        for angle, expected in ((0, (.25, .25, .5, .5)), (90, (.5, .25, .75, .5)),
                                (180, (.5, .5, .75, .75)), (270, (.25, .5, .5, .75))):
            _, metadata = prepare_pdf(with_changes(rotate))
            self.assertEqual(metadata['links'][0][0][0], expected)

    def test_broken_links_are_ignored_without_disabling_filtering(self):
        def change(page):
            page.obj.Annots[5].Rect = pdf.Array([1, 2])
            page.obj.Annots[6].A.URI = pdf.String(url)

        for url in ('https://', 'https://user@host', 'https://@host', 'https://bad host', 'https://a\\b',
                    'https://a\nb', 'file:///ignored', 'mailto:name@example.org', 'https://[bad'):
            _, metadata = prepare_pdf(with_changes(change))
            self.assertNotIn(0, metadata['links'], url)
            self.assertIn(0, metadata['comments'])

    def test_parser_repairs_are_not_bypassed(self):
        original = bytes(pack_pdf([
            b'<< /Type /Catalog /Pages 2 0 R >>',
            b'<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Resources << >> /Annots << >> >>',
        ]))
        data, metadata = prepare_pdf(original)
        self.assertNotEqual(data, original)
        self.assertNotIn(0, metadata['links'])
        with pdf.open(BytesIO(data)) as doc:
            self.assertNotIn('/Annots', doc.pages[0].obj)
            self.assertFalse(doc.get_warnings())

    def test_invalid_annotation_fails_closed(self):
        def corrupt(page):
            page.obj.Annots.append(42)

        with self.assertRaises(ValueError):
            prepare_pdf(with_changes(corrupt))


class SaveTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / SAMPLES['deck']
        self.data = bytes(interactive_pdf())
        self.path.write_bytes(self.data)
        self.revision = sha256(self.data).hexdigest()
        self.stamp = file_stamp(self.path)
        self.changes = {0: [(0, SAMPLES['new_body']), (2, 'popup'), (None, SAMPLES['supplement'])],
                        1: [(0, SAMPLES['new_note'])], 3: [(None, SAMPLES['last_slide'])]}

    def assert_untouched(self, data=None):
        self.assertEqual(self.path.read_bytes(), self.data if data is None else data)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_save_as_preserves_public_content_and_filters_private_text(self):
        dest = self.path.with_name(SAMPLES['new_file'])
        result = save_pdf(self.data, self.changes, dest, None, None)
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertEqual(result['stamp'], file_stamp(dest))
        self.assertEqual(result['revision'], sha256(dest.read_bytes()).hexdigest())
        snapshot, metadata = prepare_pdf(dest.read_bytes())
        self.assertEqual(metadata['comments'], {page: [text for i, text in rows]
                                                for page, rows in self.changes.items()})
        self.assertFalse(prepare_pdf(snapshot)[1]['comments'])
        before = prepare_pdf(self.data)[1]
        for key in ('links', 'outline', 'count'):
            self.assertEqual(metadata[key], before[key])
        with pdf.open(dest) as doc:
            annots = doc.pages[0].Annots
            self.assertEqual(annots[0].Subtype, pdf.Name.FreeText)
            self.assertNotIn('/AP', annots[0])
            self.assertEqual(annots[-1].Name, pdf.Name.Note)
            self.assertEqual(annots[-1].Subtype, pdf.Name.Text)
            self.assertTrue(any(a.Subtype == pdf.Name.Text and '/Contents' not in a for a in annots))
            self.assertTrue(any(a.Subtype == pdf.Name.Square and '/AP' in a for a in annots))

    def test_visibility_flags_survive_failed_replace_and_save_as(self):
        def set_flags(page):
            page.Annots[0].F = 4  # Printable FreeText with a visible appearance.
            page.Annots[1].F = 2  # Hidden Text must remain hidden in the saved document.

        data = with_changes(set_flags)
        dest = self.path.with_name('copy.pdf')
        changes = {0: [(0, 'edited'), (1, 'second comment'), (2, 'popup'), (None, 'added')]}
        with patch('pathlib.Path.replace', side_effect=PermissionError), self.assertRaises(PermissionError):
            save_pdf(data, changes, dest, None, None)
        self.assert_untouched()
        save_pdf(data, changes, dest, None, None)
        with pdf.open(dest) as doc:
            self.assertEqual([int(doc.pages[0].Annots[i].F) for i in range(2)], [4, 2])
        snapshot, metadata = prepare_pdf(dest.read_bytes())
        self.assertEqual(metadata['comments'][0], [text for _, text in changes[0]])
        self.assertFalse(prepare_pdf(snapshot)[1]['comments'])

    def test_save_as_stamp_allows_immediate_resave(self):
        dest = self.path.with_name('copy.pdf')

        def stamp(path):
            # Detect the temporary hard link even on filesystems with coarse timestamps.
            if path.exists():
                return [*file_stamp(path), path.stat().st_nlink]

        with patch('pympressqt.pdf_snapshot.file_stamp', side_effect=stamp):
            saved = save_pdf(self.data, self.changes, dest, None, None)
            save_pdf(self.data, {}, dest, **saved)
        self.assertEqual(dest.read_bytes(), self.data)

    def test_repeat_save_and_restore_exact_original(self):
        first = save_pdf(self.data, self.changes, self.path, self.revision, self.stamp)
        second = save_pdf(self.data, {'0': [[1, 'kept']]}, self.path, **first)
        self.assertEqual(prepare_pdf(self.path.read_bytes())[1]['comments'], {0: ['kept'], 1: ['paired notes']})
        final = save_pdf(self.data, {}, self.path, **second)
        self.assertEqual(final['revision'], self.revision)
        self.assert_untouched()

    def test_reject_changed_missing_and_newly_created_files(self):
        other = bytes(make_pdf([b'']))
        self.path.write_bytes(other)
        # Stale original digest, changed Save As target, or a newly claimed name.
        for revision, stamp in ((self.revision, file_stamp(self.path)), (None, self.stamp), (None, None)):
            with self.assertRaises(SaveConflict):
                save_pdf(self.data, self.changes, self.path, revision, stamp)
            self.assert_untouched(other)
        self.path.unlink()
        with self.assertRaises(SaveConflict):
            save_pdf(self.data, self.changes, self.path, self.revision, None)
        self.assertFalse(list(self.path.parent.iterdir()))

    def test_write_errors_and_invalid_edits_are_atomic(self):
        for action in ('os.fsync', 'pathlib.Path.replace'):
            with patch(action, side_effect=PermissionError), self.assertRaises(PermissionError):
                save_pdf(self.data, self.changes, self.path, self.revision, self.stamp)
            self.assert_untouched()
        for changes in ({99: []}, {1: [(1, 'missing')]}, {1: [(0, '  ')]}):
            with self.assertRaises(ValueError):
                save_pdf(self.data, changes, self.path, self.revision, self.stamp)
            self.assert_untouched()
        with self.assertRaises(ValueError):
            save_pdf(self.data, self.changes, self.path.parent, None, None)

    def test_protected_or_signed_pdf(self):
        def sign(page):
            page.obj.Sig = pdf.Dictionary(Type=pdf.Name.Sig, ByteRange=pdf.Array([0, 1, 2, 3]))

        def lock(page):
            page.Annots[0].F = flag

        def reply(page):
            page.Annots[2].IRT = page.Annots[1]

        def malformed(page):
            page.Annots.append(42)

        for flag in (64, 128, 512):
            with self.assertRaises(UnsafeEdit):
                save_pdf(with_changes(lock), self.changes, self.path, self.revision, self.stamp)
        for change in (sign, reply, malformed):
            with self.assertRaises(UnsafeEdit):
                save_pdf(with_changes(change), self.changes, self.path, self.revision, self.stamp)
        with pdf.open(BytesIO(self.data)) as doc:
            encrypted = BytesIO()
            doc.save(encrypted, encryption=pdf.Encryption(owner='test', user=''))
        with self.assertRaises(UnsafeEdit):
            save_pdf(encrypted.getvalue(), self.changes, self.path, self.revision, self.stamp)
        self.assert_untouched()

    def test_linked_popup_and_parent(self):
        def link(page):
            page.Annots[1].Popup = page.Annots[2]
            page.Annots[2].Parent = page.Annots[1]
            if empty:
                del page.Annots[2]['/Contents']

        empty = False
        with self.assertRaises(UnsafeEdit):
            save_pdf(with_changes(link), self.changes, self.path, self.revision, self.stamp)
        dest = self.path.with_name('popup.pdf')
        save_pdf(with_changes(link), {0: [(0, 'first'), (1, 'second')]}, dest, None, None)
        with pdf.open(dest) as doc:
            self.assertNotIn('/Popup', doc.pages[0].Annots[1])
        empty = True
        save_pdf(with_changes(link), {0: [(0, 'first')]}, dest, None, file_stamp(dest))
        with pdf.open(dest) as doc:
            self.assertNotIn(pdf.Name.Popup, [a.Subtype for a in doc.pages[0].Annots])
