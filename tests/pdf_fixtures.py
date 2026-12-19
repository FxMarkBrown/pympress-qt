# SPDX-License-Identifier: GPL-2.0-or-later
"""PDF fixtures shared by the presenter, renderer and document tests."""

import zlib


def make_pdf(streams, sizes=None, labels=None):
    """Pack test streams with optional page sizes and simple ASCII label prefixes."""
    sizes = sizes or [(960, 540)] * len(streams)
    catalog = b'/Type /Catalog /Pages 2 0 R'
    if labels:
        entries = b' '.join(b'%d << /P (%s) >>' % (i, label.encode('ascii')) for i, label in enumerate(labels))
        catalog += b' /PageLabels << /Nums [' + entries + b'] >>'
    kids = b' '.join(b'%d 0 R' % (3 + 2 * i) for i in range(len(streams)))
    objects = [b'<< ' + catalog + b' >>',
               b'<< /Type /Pages /Count %d /Kids [%s] >>' % (len(streams), kids)]
    for stream, (width, height) in zip(streams, sizes):
        data = zlib.compress(stream)
        objects.append(b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] '
                       b'/Resources << >> /Contents %d 0 R >>' % (width, height, len(objects) + 2))
        objects.append(b'<< /Filter /FlateDecode /Length %d >>\nstream\n' % len(data) + data + b'\nendstream')
    return pack_pdf(objects)


def presenter_pdf():
    """Build a six-page vector PDF for application integration tests."""
    colors = ((0.09, 0.20, 0.32), (0.96, 0.86, 0.72), (0.15, 0.52, 0.49),
              (0.38, 0.38, 0.66), (0.82, 0.66, 0.26), (0.24, 0.43, 0.62))
    streams = [f'{r:.3f} {g:.3f} {b:.3f} rg 0 0 960 540 re f'.encode('ascii') for r, g, b in colors]
    return make_pdf(streams)


def pack_pdf(objects):
    """Write numbered PDF objects and a matching cross-reference table."""
    pdf = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b'%d 0 obj\n' % index + obj + b'\nendobj\n')
    xref = len(pdf)
    pdf.extend(b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1))
    for offset in offsets:
        pdf.extend(b'%010d 00000 n \n' % offset)
    pdf.extend(b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n' % (len(objects) + 1, xref) + b'%%EOF\n')
    return pdf


def split_pdf():
    """Horizontal, vertical and rotated half pages. Blue is outside the rotated crop box."""
    from io import BytesIO
    import pikepdf as pdf

    streams = [b'1 0 0 rg 0 0 960 540 re f 0 1 0 rg 960 0 960 540 re f',
               b'1 0 0 rg 0 540 960 540 re f 0 1 0 rg 0 0 960 540 re f',
               b'0 0 1 rg 0 0 960 540 re f 1 0 0 rg 20 40 200 200 re f 0 1 0 rg 220 40 200 200 re f']
    with pdf.open(BytesIO(make_pdf(streams, [(1920, 540), (960, 1080), (960, 540)]))) as doc:
        doc.pages[2].obj.CropBox = pdf.Array([20, 40, 420, 240])
        doc.pages[2].obj.Rotate = 90
        result = BytesIO()
        doc.save(result, deterministic_id=True)
        return result.getvalue()


def interactive_pdf():
    """Presenter test PDF with visible annotation appearances, paired pages and links."""
    from io import BytesIO
    from tests import SAMPLES
    import pikepdf as pdf
    from pikepdf import Array, Dictionary, Name, String

    streams = [color + b' rg 0 0 960 540 re f' for color in (b'1 1 1', b'1 1 0', b'0 0 1', b'0 1 1')]
    data = make_pdf(streams, labels=['A', 'notes:A', 'B', 'notes:B'])
    with pdf.open(BytesIO(data)) as doc:
        first, notes, second, end = doc.pages

        def annot(kind, rect, **values):
            return doc.make_indirect(Dictionary(Type=Name.Annot, Subtype=kind, Rect=Array(rect), **values))

        def appearance(color):
            form = doc.make_stream(color + b' rg 0 0 100 100 re f')
            form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 100, 100])
            return Dictionary(N=form)

        destination = Array([end.obj, Name.Fit])
        doc.Root.Names = Dictionary(Dests=Dictionary(Names=Array([String('end'), destination])))
        doc.Root.Dests = Dictionary(back=Array([first.obj, Name.Fit]))
        first.obj.Annots = Array([
            annot(Name.FreeText, [360, 200, 600, 340], Contents=String(SAMPLES['speaker_comment']),
                  DA=String('/Helvetica 12 Tf 0 g'), AP=appearance(b'1 0 0')),
            annot(Name.Text, [50, 50, 120, 120], Contents=String('second comment'), AP=appearance(b'1 0 0')),
            annot(Name.Popup, [400, 0, 550, 100], Contents=String('popup')),
            annot(Name.Text, [750, 50, 800, 120], AP=appearance(b'1 0 0')),
            annot(Name.Square, [64, 400, 180, 520], AP=appearance(b'0 1 0')),
            annot(Name.Link, [360, 200, 600, 340], Dest=String('end'), Border=Array([0, 0, 0])),
            annot(Name.Link, [625, 200, 815, 340], A=Dictionary(S=Name.URI, URI=String('https://example.org/talk'))),
            annot(Name.Link, [0, 0, 64, 64], A=Dictionary(S=Name.URI, URI=String('file:///ignored'))),
            annot(Name.Link, [0, 0, 64, 64], A=Dictionary(S=Name.Launch, F=String('ignored'))),
            annot(Name.Link, [0, 0, 64, 64], Dest=String('missing')),
        ])
        notes.obj.Annots = Array([
            annot(Name.Text, [80, 80, 140, 140], Contents=String('paired notes')),
            annot(Name.Link, [360, 200, 600, 340], A=Dictionary(S=Name.Named, N=Name.NextPage)),
        ])
        second.obj.Annots = Array([annot(Name.Link, [360, 200, 600, 340], A=Dictionary(S=Name.GoTo, D=Name.back))])
        with doc.open_outline() as outline:
            intro = pdf.OutlineItem(SAMPLES['outline_intro'], 0)
            action = Dictionary(S=Name.GoTo, D=String('end'))
            intro.children.append(pdf.OutlineItem(SAMPLES['outline_section'], action=action))
            outline.root.extend([intro, pdf.OutlineItem(SAMPLES['outline_same_page'], 2)])
        result = BytesIO()
        doc.save(result)
        return result.getvalue()


def make_renderer():
    """Deliver page maps through the same signals as the worker, without starting a PDF process."""
    from pathlib import Path
    from pympressqt.pages import PageMap
    from PySide6.QtCore import QObject, Signal

    class Renderer(QObject):
        reloading = Signal(bool)
        reloaded = Signal()
        documentChanged = Signal()
        snapshotChanged = Signal()
        saveFinished = Signal(str, str)
        mediaReady = Signal(object, str)
        bookmarks = []
        media = {}
        externalChange = Signal()
        comments = {}
        statusChanged = Signal()
        pages = PageMap([], [])
        opening = False
        backend_ready = True
        manual_mode = None
        saved = None
        error = ''

        def set_lookahead(self, pages):
            self.lookahead = pages

        def preserve(self):
            pass

        def save(self, path, changes):
            self.saved = (Path(path), changes.copy())

        def open(self, url, notes):
            self.pages = PageMap([], [])
            self.snapshotChanged.emit()
            self.documentChanged.emit()

        def publish(self, count):
            self.pages = PageMap([str(i + 1) for i in range(count)], [(960, 540)] * count)
            self.snapshotChanged.emit()
            self.documentChanged.emit()

    return Renderer()
