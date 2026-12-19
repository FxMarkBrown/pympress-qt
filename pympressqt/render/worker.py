"""Private child process. One JSON line per request/reply, pixels in a parent-owned slot."""

from time import perf_counter_ns, process_time_ns

_ENTERED = perf_counter_ns()

from contextlib import closing
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

from pympressqt.files import open_pdf
from pympressqt.pages import PdfPage

if sys.platform == 'win32':
    from multiprocessing.shared_memory import SharedMemory
else:
    from pympressqt.render.memory import QtMemory as SharedMemory


def read_source(path, replacing):
    path = Path(path)
    before = path.stat()
    with open_pdf(path) as source:
        data = source.read()
    after = path.stat()
    if (len(data) != before.st_size or before.st_mtime_ns != after.st_mtime_ns or
            before.st_ino != after.st_ino or (replacing and b'%%EOF' not in data[-4096:])):
        # A PDF parser can "repair" a half-written export. Never replace a working
        # snapshot with that partial result, even if the page tree can be read.
        raise ValueError('Incomplete PDF export')
    return data


def open_snapshot(request, document):
    opened = perf_counter_ns()
    if request.get('backup'):
        slot, length = request['backup']
        with closing(SharedMemory(slot)) as memory:
            if not 0 < length <= len(memory.buf):
                raise ValueError('Invalid backup size')
            source = bytes(memory.buf[:length])
    else:
        source = read_source(request['open'], request['reload'])
    start = perf_counter_ns()
    from pympressqt.pdf_snapshot import prepare_pdf
    imported = perf_counter_ns()
    data, metadata = prepare_pdf(source)
    metadata['revision'] = sha256(source).hexdigest()
    metadata['source_size'] = len(source)
    prepared = perf_counter_ns()
    doc = document(data)
    loaded = perf_counter_ns()
    try:
        sizes, labels = [], []
        for page in range(doc.page_count()):
            size, label = doc.metadata(page)
            labels.append(label or str(page + 1))
            if not all(math.isfinite(v) and v > 0 for v in size):
                raise ValueError(f'Invalid page size on page {page + 1}')
            sizes.append(size)
        if not sizes or len(sizes) != metadata.pop('count'):
            raise ValueError('Mismatched page count')
    except Exception:
        doc.close()
        raise
    done = perf_counter_ns()
    # Keep prepare_ns inclusive of the first pikepdf import for existing diagnostics.
    metadata.update(open_ns=done - opened, read_ns=start - opened, import_ns=imported - start,
                    prepare_ns=prepared - start, load_ns=loaded - prepared, metadata_ns=done - loaded)
    return doc, dict(sizes=sizes, labels=labels, **metadata), source


def snapshot_bytes(original):
    if isinstance(original, bytes):
        return original
    memory, length = original
    return bytes(memory.buf[:length])


def close_snapshot(doc, original):
    if doc is not None:
        doc.close()
    if isinstance(original, tuple):
        original[0].close()


class FrameWriter:
    """Retain one mapping across frames, but never use it after the parent changes its key."""

    memory = None

    def close(self):
        if self.memory is not None:
            self.memory.close()
            self.memory = None

    def render(self, doc, key, slot):
        _, page, width, height, crop = key
        region = PdfPage(crop)
        if (not slot or width < 1 or height < 1 or region != region.crop() or
                not 0 <= page < doc.page_count()):
            raise ValueError('Invalid frame request')
        mapping = perf_counter_ns()
        if self.memory is None or self.memory.name != slot:
            self.close()
            self.memory = SharedMemory(slot)
        size = width * height * 4
        if size > len(self.memory.buf):
            raise ValueError('Invalid pixel buffer size')
        start = perf_counter_ns()
        cpu_start = process_time_ns()
        with self.memory.buf[:size] as pixels:
            copy_ns = doc.render_into(page, width, height, region, pixels)
        return dict(key=key, slot=slot, bytes=size, render_ns=perf_counter_ns() - start - copy_ns,
                    cpu_ns=process_time_ns() - cpu_start, publish_ns=start - mapping + copy_ns)


def main():
    if sys.platform == 'win32' and sys.argv[1:] == ['--pdfium']:
        from pympressqt.render.pdfium import PdfiumDocument as document
        backend = 'pdfium'
    elif len(sys.argv) == 1:
        from PySide6.QtCore import QCoreApplication
        from pympressqt.render.qtpdf import QtDocument as document
        app = QCoreApplication([])  # noqa: F841 - must outlive the document
        backend = 'qt'
    else:
        return 2
    return serve(document, backend)


def serve(document, backend):
    writer = FrameWriter()
    ready = perf_counter_ns()
    doc = original = None
    try:
        for line in sys.stdin.buffer:
            request = json.loads(line)
            try:
                if 'open' in request:
                    if doc is not None and not request['reload']:
                        close_snapshot(doc, original)
                        doc = original = None
                    # Do not retire the live document until all candidate metadata is valid.
                    candidate, reply, source = open_snapshot(request, document)
                    if ready is not None:
                        reply.update(entry_ns=_ENTERED, ready_ns=ready, backend=backend,
                                     qt_loaded='PySide6' in sys.modules)
                        ready = None
                    close_snapshot(doc, original)
                    doc, original = candidate, source
                    del candidate, source
                elif 'media' in request:
                    from pympressqt.pdf_snapshot import extract_media
                    reply = {'path': extract_media(snapshot_bytes(original), *request['media'])}
                elif 'preserve' in request:
                    # Replace the worker's private bytes with one shared copy on the
                    # first edit. The parent holds a read-only handle across crashes.
                    if isinstance(original, bytes):
                        memory = SharedMemory(request['preserve'])
                        try:
                            memory.buf[:len(original)] = original
                        except Exception:
                            memory.close()
                            raise
                        original = (memory, len(original))
                        del memory
                    reply = {'backup': original[0].name}
                elif 'save' in request:
                    from pympressqt.pdf_snapshot import SaveConflict, UnsafeEdit, save_pdf
                    try:
                        reply = save_pdf(snapshot_bytes(original), request['changes'], request['save'],
                                         request['revision'], request['stamp'])
                    except SaveConflict:
                        reply = {'error': 'conflict'}
                    except UnsafeEdit:
                        reply = {'error': 'protected'}
                else:
                    reply = writer.render(doc, request['key'], request['slot'])
            except ModuleNotFoundError as error:
                reply = {'error': 'missing dependency', 'module': error.name}
            except Exception as error:
                reply = {'error': str(error)}
            reply['serial'] = request['serial']
            print(json.dumps(reply, separators=(',', ':')), flush=True)
    finally:
        writer.close()
        close_snapshot(doc, original)
    return 0


if __name__ == '__main__':
    if getattr(sys, 'frozen', False) and sys.argv[1:] != ['--pdfium']:
        sys.exit(2)
    sys.exit(main())
