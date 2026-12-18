# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt PDF fallback. Keep Qt objects on this side of the worker interface."""

from time import perf_counter_ns

from PySide6.QtCore import QBuffer, QIODevice, QSharedMemory, QSize
from PySide6.QtGui import QImage
from PySide6.QtPdf import QPdfDocument, QPdfDocumentRenderOptions

from pympressqt.pages import PdfPage


class QtMemory:
    """Use Qt's portable IPC keys on platforms without Windows named mappings."""

    def __init__(self, name, create=False, size=0):
        self.name = name
        self.memory = QSharedMemory(name)
        if not (self.memory.create(size) if create else self.memory.attach()):
            raise OSError(self.memory.errorString())
        self.buf = self.memory.data()

    def close(self):
        self.buf.release()
        self.memory.detach()


class QtDocument:
    """Render the filtered snapshot, then copy the exact ARGB32 raster into the transfer slot."""

    def __init__(self, data):
        self.doc = QPdfDocument()
        buffer = QBuffer(self.doc)
        buffer.setData(data)
        buffer.open(QIODevice.ReadOnly)
        self.doc.load(buffer)
        if self.doc.status() != QPdfDocument.Status.Ready:
            raise ValueError(f'PDF load failed: {self.doc.error().name}')

    def page_count(self):
        return self.doc.pageCount()

    def metadata(self, page):
        return self.doc.pagePointSize(page).toTuple(), self.doc.pageLabel(page)

    def render_into(self, page, width, height, region, pixels):
        # Qt 6.11 scaledClipRect can include a column from the adjacent half.
        # Even a full render can round a rotated CropBox into the other half.
        # Map the seam to the middle of one discarded pixel, not a published edge.
        x, y, full_width, full_height = region.viewport(width, height, guard=1)
        options = QPdfDocumentRenderOptions()
        options.setRenderFlags(QPdfDocumentRenderOptions.RenderFlag.Annotations)
        image = self.doc.render(page, QSize(full_width, full_height), options)
        if image.isNull() or image.size() != QSize(full_width, full_height):
            raise ValueError(f'Cannot render page {page + 1}')
        if region != PdfPage.FULL:
            image = image.copy(x, y, width, height)
        if image.format() != QImage.Format_ARGB32:
            image = image.convertToFormat(QImage.Format_ARGB32)
        if image.bytesPerLine() != width * 4 or image.sizeInBytes() != len(pixels):
            raise ValueError('Invalid Qt image')
        copying = perf_counter_ns()
        pixels[:] = image.constBits()
        return perf_counter_ns() - copying

    def close(self):
        self.doc.close()
