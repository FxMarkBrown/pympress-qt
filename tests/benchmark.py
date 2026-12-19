# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure offscreen presentation latency with a reproducible deck and an in-memory profile."""

import argparse
from math import ceil
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from PySide6.QtCore import QCoreApplication, QObject, QUrl
from PySide6.QtQml import QQmlApplicationEngine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.offscreen import create_offscreen, find_item
from pympressqt.qt import load, renderer_options
from tests.pdf_fixtures import make_pdf


def wait(condition, timeout=15):
    deadline = perf_counter() + timeout
    while not condition():
        if perf_counter() > deadline:
            raise TimeoutError('The presenter did not reach the expected state')
        QCoreApplication.processEvents()
        sleep(.001)


def report_frames(stats):
    if stats['renders'] and stats['frame_ns']:
        stages = ('render_ns', 'publish_ns', 'copy_ns', 'frame_ns')
        print('Mean per render (including any prefetch): ' + ', '.join(
            f'{stage[:-3]}={stats[stage] / stats["renders"] / 1e6:.2f} ms' for stage in stages))


def measure_pdf(engine, path, width, backend):
    """Measure real slides in order, without QML composition, prediction or screenshot readback."""
    from pympressqt.render import create_worker
    from pympressqt.render.service import RenderService

    start = perf_counter()
    renderer = engine.renderer = RenderService(engine, create_worker(renderer=backend))
    renderer.open(QUrl.fromLocalFile(str(path.resolve())))
    wait(lambda: renderer.pageCount or renderer.error, 35)
    if renderer.error:
        raise RuntimeError(renderer.error)
    print(f'Worker launch to metadata: {(perf_counter() - start) * 1000:.1f} ms; '
          f'{renderer.pageCount} slides, notes mode {renderer.notesMode}')
    stats = renderer.stats
    phases = ('boot_ns', 'setup_ns', 'read_ns', 'import_ns', 'prepare_ns', 'load_ns', 'metadata_ns')
    print('Open (prepare includes import): ' + ', '.join(
        f'{stage[:-3]}={stats[stage] / 1e6:.1f} ms' for stage in phases if stage in stats))
    times = []
    delivered = []
    view = renderer.subscribe()
    renderer.delivered.connect(lambda recipient, url: delivered.append((recipient, url)))
    for page in range(min(24, renderer.pageCount)):
        start = perf_counter()
        renderer.request(view, page, width, width * 9 // 16, 1)
        wait(lambda: delivered or renderer.error, 35)
        times.append((perf_counter() - start) * 1000)
        if renderer.error or not delivered:
            raise RuntimeError(renderer.error or 'No reply')
        recipient, url = delivered.pop()
        assert recipient == view and url and not delivered, page
    print(f'Request to delivery n={len(times)} first={times[0]:.2f} ms median={median(times):.2f} ms '
          f'p95={sorted(times)[ceil(.95 * len(times)) - 1]:.2f} ms renders={stats["renders"]} hits={stats["hits"]}')
    report_frames(stats)


def measure(engine, path, width, backend):
    start = perf_counter()
    window = load(engine, path, renderer=backend)
    renderer = engine.renderer
    current = find_item(window, 'current')
    output = find_item(window, 'output')
    wait(lambda: current.property('ready'))
    print(f'load() to first presenter image: {(perf_counter() - start) * 1000:.1f} ms')
    print(f'Initial presenter objects: {len(window.findChildren(QObject))}')
    displays = engine.displays
    displays.project(displays.target, False)
    audience = displays.audience
    height = width * 9 // 16
    audience.resize(width, height)
    print(f'Audience: {width}x{height}')

    def idle():
        return (renderer.busy is None and not renderer.timer.isActive() and
                renderer.scheduler.next_frame() is None and output.property('ready') and current.property('ready'))

    def turn(page, *, cold=False):
        start = perf_counter()
        engine.session.gotoPage(page)
        assert output.property('ready') != cold, (page, 'unexpected cache state')
        assert not cold or output.property('holding'), page
        wait(lambda: output.property('ready') and output.property('presented') == page)
        # Include composition and readback rather than just timing a property change.
        image = audience.grabWindow()
        elapsed = (perf_counter() - start) * 1000
        assert image.width() == width and image.height() == height, image.size()
        assert abs(image.pixelColor(50, 50).red() - page * 4) <= 1, page
        wait(idle)
        return elapsed

    # QML debounces resize requests. A ready frame at the old size is not
    # a warmed-up projector. Wait for the current slide and the full lookahead.
    def warmed():
        pages = {f.page for f in renderer.scheduler.cache if f.width == width and f.height == height}
        return set(range(5)) <= pages and idle()

    wait(warmed)
    print(f'First advance: {turn(1):.2f} ms')
    for page in (2, 3, 0):
        turn(page)
    # Walk backwards through untouched slides so forward prefetch cannot turn
    # the cold sample into a cache-hit benchmark.
    for description, pages in [('Cached', [1, 2, 3, 0] * 6), ('Cold', range(54, 6, -2))]:
        before = renderer.stats.copy()
        times = sorted(turn(page, cold=description == 'Cold') for page in pages)
        delta = renderer.stats - before
        p95 = times[ceil(.95 * len(times)) - 1]
        print(f'{description} n={len(times)} median={median(times):.2f} ms p95={p95:.2f} ms'
              f' renders={delta["renders"]} hits={delta["hits"]} merged={delta["merged"]} recycled={delta["recycled"]}')
        assert (delta['renders'] == 0) == (description == 'Cached')
        report_frames(delta)
    print(f'Peak bitmap cache: {renderer.scheduler.peak / 2**20:.1f} MiB')
    for action, name in [('edit-talk-time', 'estimateDialog'), ('goto-page', 'jump'),
                         ('preferences', 'preferences'), ('deck-overview', 'overview')]:
        start = perf_counter()
        window.dispatch(action)
        dialog = find_item(window, name)
        wait(lambda: dialog.property('opened'))
        print(f'First open {name}: {(perf_counter() - start) * 1000:.1f} ms')
        if name == 'overview':
            # A responsive grid is useful, but an empty one is not a finished preview.
            grid = find_item(window, 'tiles')
            page = engine.session.page
            assert grid.property('currentIndex') == page

            def selected_ready():
                pending = [grid.property('currentItem')]
                while pending:
                    item = pending.pop()
                    if item is None:
                        continue
                    if item.property('presented') == page and item.property('ready'):
                        return True
                    pending.extend(item.childItems())
                return False

            wait(selected_ready)
            print(f'Overview including selected thumbnail: {(perf_counter() - start) * 1000:.1f} ms')
        dialog.close()
        wait(lambda: window.property('fileCommands'))
    window.close()


def main():
    if not __debug__:
        sys.exit('Run the benchmark without -O to verify the displayed pages')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--4k', dest='width', action='store_const', const=3840, default=1920,
                        help='Use a 3840x2160 audience window instead of 1920x1080')
    renderer_options(parser)
    parser.add_argument('--pdf', type=Path, help='Measure the backend alone on the first 24 slides of a local PDF')
    args = parser.parse_args()
    if args.pdf and not args.pdf.is_file():
        parser.error('Expected a local PDF file')
    os.environ['QML_DISABLE_DISK_CACHE'] = '1'
    app = create_offscreen()
    engine = QQmlApplicationEngine()
    with TemporaryDirectory() as folder:
        try:
            if args.pdf:
                measure_pdf(engine, args.pdf, args.width, args.renderer)
            else:
                path = Path(folder) / 'benchmark.pdf'
                # Distinct red levels detect stale frames even on a cache hit.
                streams = [f'{i * 4 / 255:.6f} 0 0 rg 0 0 960 540 re f'.encode() for i in range(56)]
                path.write_bytes(make_pdf(streams))
                measure(engine, path, args.width, args.renderer)
        finally:
            if getattr(engine, 'renderer', None):
                engine.renderer.close()
            app.processEvents()


if __name__ == '__main__':
    main()
