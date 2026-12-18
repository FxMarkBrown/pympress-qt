# SPDX-License-Identifier: GPL-2.0-or-later
"""Single-threaded PDFium adapter. Only open bytes returned by prepare_pdf()."""

from contextlib import closing
import ctypes

import pypdfium2 as pdf
import pypdfium2.raw as raw


class PdfiumDocument:
    def __init__(self, data):
        self.doc = pdf.PdfDocument(data)

    def page_count(self):
        return len(self.doc)

    def metadata(self, page):
        return self.doc.get_page_size(page), self.doc.get_page_label(page)

    def render_into(self, page, width, height, region, pixels):
        # The parent owns the mapping. No bitmap or exported view may outlive this request.
        x, y, full_width, full_height = region.viewport(width, height, guard=1)
        buffer = (ctypes.c_ubyte * (width * height * 4)).from_buffer(pixels)
        bitmap = pdf.PdfBitmap.new_native(width, height, raw.FPDFBitmap_BGRA, buffer=buffer)
        with closing(bitmap), closing(self.doc[page]) as source:
            # Clear even unpainted pixels when reusing a slot. PageView supplies white paper.
            bitmap.fill_rect((0, 0, 0, 0), 0, 0, width, height)
            raw.FPDF_RenderPageBitmap(bitmap, source, -x, -y, full_width, full_height, 0, raw.FPDF_ANNOT)
        return 0  # No separate publication copy.

    def close(self):
        self.doc.close()
