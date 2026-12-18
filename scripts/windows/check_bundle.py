# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise a locally built Windows ZIP outside the checkout, with no Python or Qt on PATH."""

import argparse
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter, sleep
from uuid import uuid4
from zipfile import ZipFile

import pefile
import pikepdf as pdf
from PIL import Image
from PySide6.QtCore import QSharedMemory

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pympressqt import __version__
from pympressqt.render.scheduler import Frame
from tests import SAMPLES
from tests.pdf_fixtures import presenter_pdf


def check_imports(files, names):
    """Check the PE headers, including plugins not exercised by the offscreen platform."""
    system = Path(os.environ['SystemRoot']) / 'System32'
    shipped = {n.lower() for n in names}
    subsystems = {'PympressQt.exe': 2, 'PympressQt-cli.exe': 3, 'PympressQt-render.exe': 3}  # Windows GUI and CUI
    for path in files:
        if path.suffix.lower() not in ('.exe', '.dll', '.pyd'):
            continue
        with pefile.PE(str(path), fast_load=True) as pe:
            assert pe.FILE_HEADER.Machine == 0x8664, path
            if path.name in subsystems:
                assert pe.OPTIONAL_HEADER.Subsystem == subsystems[path.name], path
            pe.parse_data_directories([pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT']])
            for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', ()):
                dll = entry.dll.decode('ascii').lower()
                if dll not in shipped and not dll.startswith(('api-ms-win-', 'ext-ms-win-')):
                    assert (system / dll).is_file(), (path, dll)


def check_archives(folder):
    """Guard the Qt-only distribution, including Python modules embedded in each EXE."""
    from PyInstaller.archive.readers import CArchiveReader

    excluded = {'gi', 'cairo', 'watchdog', 'pympress', 'pympressqt.render.poppler'}
    runtime = folder / 'runtime/PySide6'
    assert not (runtime / 'Qt6PdfQuick.dll').exists()
    assert not (runtime / 'qml/QtQuick/Pdf').exists()
    prefixes = tuple(n + '.' for n in excluded)
    for name in ('PympressQt', 'PympressQt-cli', 'PympressQt-render'):
        exe = CArchiveReader(str(folder / (name + '.exe')))
        assert 'rth_archive' in exe.toc, name
        modules = exe.open_embedded_archive('PYZ.pyz').toc
        unexpected = {mod for mod in modules if mod in excluded or mod.startswith(prefixes)}
        assert not unexpected, (name, unexpected)
        if name == 'PympressQt-render':
            assert 'pyi_rth_pyside6' not in exe.toc and 'PySide6' not in modules
        else:
            assert 'pyi_rth_multiprocessing' not in exe.toc


def unpack(source, destination):
    if source.is_dir():
        folder = shutil.copytree(source, destination / 'PympressQt')
    else:
        with ZipFile(source) as archive:
            assert all(name.startswith('PympressQt/') for name in archive.namelist())
            archive.extractall(destination)
        folder = destination / 'PympressQt'
    files = [path for path in folder.rglob('*') if path.is_file()]
    names = {path.name for path in files}
    required = {'PympressQt.exe', 'PympressQt-cli.exe', 'PympressQt-render.exe', 'pdfium.dll',
                'python312.dll', 'Qt6Pdf.dll',
                'qwindows.dll', 'qoffscreen.dll', 'Qt6Multimedia.dll', 'ffmpegmediaplugin.dll',
                'qmldir', 'presenter.rcc', 'pympressqt_zh_CN.qm', 'qtbase_zh_CN.qm', 'qtdeclarative_zh_CN.qm',
                'NOTICE.txt'}
    assert not required - names, required - names
    assert not list((folder / 'runtime/pympressqt/share').rglob('*.pdf'))
    for name in names:
        assert not name.lower().startswith(('libgtk', 'libgirepository', 'msys-', 'qt6webengine', 'libpoppler')), name
    licenses = folder / 'runtime/licenses/pypdfium2'
    assert (licenses / 'LICENSES/BSD-3-Clause.txt').is_file()
    assert (licenses / 'BUILD_LICENSES/pdfium.txt').is_file()
    check_imports(files, names)
    print(f'{len(files)} files, {sum(p.stat().st_size for p in files) / 2**20:.2f} MiB extracted')
    return folder


def make_deck(path):
    # A portrait page distinguishable from the landscape fixture even in a frame-size-only log.
    with pdf.new() as doc:
        page = doc.add_blank_page(page_size=(300, 600))
        page.obj.Contents = doc.make_stream(b'1 0 0 rg 0 0 300 600 re f')
        sound = doc.make_stream(bytes(8000 * 3), R=8000, B=8, E=pdf.Name.Signed)
        annotation = pdf.Dictionary(Subtype=pdf.Name.Sound, Rect=[5, 5, 22, 22], Sound=sound)
        gif = BytesIO()
        red, blue = (Image.new('RGB', (80, 40), color) for color in ('red', 'blue'))
        red.save(gif, format='GIF', save_all=True, append_images=[blue], duration=500)
        spec = pdf.Dictionary(F='frames.gif', EF=pdf.Dictionary(F=doc.make_stream(gif.getvalue())))
        animation = pdf.Dictionary(Subtype=pdf.Name.Movie, Rect=[25, 25, 225, 125], Movie=pdf.Dictionary(F=spec),
                                   A=pdf.Dictionary(Mode=pdf.Name.Repeat))
        page.obj.Annots = [doc.make_indirect(item) for item in (annotation, animation)]
        doc.save(path)


def check_worker(run, deck, backend):
    frame = Frame(1, 0, 80, 160)
    slot = QSharedMemory(uuid4().hex)
    assert slot.create(frame.cost), slot.errorString()
    try:
        commands = [dict(serial=1, open=str(deck), reload=False), dict(serial=2, key=frame, slot=slot.nativeKey())]
        data = ''.join(json.dumps(cmd) + '\n' for cmd in commands).encode()
        opened, result = map(json.loads, run(data=data, backend=backend).splitlines())
        assert opened['backend'] == backend and opened['qt_loaded'] == (backend == 'qt')
        assert opened['sizes'] == [[300, 600]] and opened['media']['0'][1]['animation'], opened
        assert opened['entry_ns'] <= opened['ready_ns']
        assert 0 <= opened['import_ns'] <= opened['prepare_ns'] <= opened['open_ns']
        assert sum(opened[stage] for stage in ('read_ns', 'prepare_ns', 'load_ns', 'metadata_ns')) == opened['open_ns']
        assert result['publish_ns'] >= 0 and result['render_ns'] > 0
        assert result['key'] == list(frame) and result['bytes'] == frame.cost, result
        assert result['slot'] == slot.nativeKey(), result
        offset = frame.cost // 2 + frame.width * 2
        assert bytes(slot.constData()[offset:offset + 4]) == b'\x00\x00\xff\xff'
    finally:
        slot.detach()


def wait_frame(process, log, portrait=False, *, started=None, offset=0):
    """Wait for the requested frame, optionally bounding the time before the GUI startup clock."""
    end = monotonic() + 30
    before_qt = None
    while process.poll() is None and monotonic() < end:
        text = log.read_bytes()[offset:] if log.exists() else b''
        if started is not None:
            # The last published phase must already have finished. Take the tightest
            # upper bound across polls; some early phases are logged retroactively.
            stamps = re.findall(rb'Startup \+([0-9.]+) ms:', text)
            if stamps:
                bound = (perf_counter() - started) * 1000 - float(stamps[-1])
                before_qt = bound if before_qt is None else min(bound, before_qt)
        for w, h in re.findall(rb'Received PDF frame (\d+)x(\d+)', text):
            if (int(h) > int(w)) == portrait:
                return before_qt
        sleep(.02)
    raise AssertionError((process.poll(), log.read_bytes() if log.exists() else 'No log'))


# Insert a test driver only in the disposable extraction. Do not add a test mode to the product.
PROBE = '''
    VideoLayer { visible: false }
    Connections {
        target: root.media
        function onFrameChanged() {
            if (root.media.index === 1 && root.media.video) ++driver.gifUpdates
        }
        function onFailed(message: string) { console.warn("media failure", message); root.close() }
    }
    Timer {
        id: driver
        property int gifUpdates: 0
        interval: 75; running: true; repeat: true
        property int step: 0
        property int ticks: 0
        onTriggered: {
            if (++ticks > 200) {
                stop()
                console.warn("timeout at", step, root.renderer.error, root.media.index, root.media.ready, gifUpdates)
                root.close()
                return
            }
            if (!current.ready) return
            if (root.count === 6) {
                // Close before asynchronous thumbnail creation finishes.
                root.dispatch("deck-overview")
                if (overview.busy) console.log("overview-ready")
                root.close()
            } else if (step === 0) {
                root.dispatch("preferences")
                ++step
            } else if (step === 1 && preferences.busy) {
                preferences.dismiss()
                const draft = root.session.preferences()
                draft.language = "zh_CN"
                draft.panes.previews = 4
                draft.panes["parallel-notes"] = "top"
                root.session.applyPreferences(draft)
                ++step
            } else if (step === 2 && stage.above && stage.panes.previews === 4 && root.modeLabel !== "Full slides"
                       && qsTranslate("QPlatformTheme", "Cancel") !== "Cancel") {
                root.dispatch("pick-file")
                ++step
            } else if (step === 3 && picker.busy) {
                picker.item.close()
                root.displays.project(root.displays.target, false)
                ++step
            } else if (step === 4 && audience.visible && output.ready) {
                root.media.muted = true
                root.media.select(0)
                ++step
            } else if (step === 5 && root.media.playing && root.media.duration > 0) {
                root.media.select(1)
                ++step
            } else if (step === 6 && root.media.playing && root.media.video && gifUpdates > 0) {
                root.media.stop()
                console.log("portable-ready")
                root.close()
            }
        }
    }
'''


# Exercise the native render loop without covering the desktop or accepting input.
# A fully off-screen or fully transparent window can stop swapping on Windows.
NATIVE_PROBE = """
    flags: Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput
    x: 1 - width; y: 1 - height; opacity: 0.004
    property bool sentFirst: false
    onFrameSwapped: {
        if (!sentFirst && current.ready && current.presented === 0) {
            sentFirst = true
            console.log("presented-first-slide")
        }
    }
"""


# Drive real RenderService requests in a temporary QML copy, without a screenshot or a prefetch.
FRAME_PROBE = """
    Timer {
        id: benchmark
        interval: 500; running: current.ready
        property int view: 0
        property int page: 0
        onTriggered: {
            if (view) return
            view = root.renderer.subscribe()
            request()
        }
        function request() { root.renderer.request(view, page, 3840, 2160, 1, false, 1, -1) }
    }
    Connections {
        target: root.renderer
        function onDelivered(recipient: int, url: string) {
            if (!benchmark.view || recipient !== benchmark.view) return
            if (!url) { console.warn("4K request failed"); root.close(); return }
            if (++benchmark.page < 6) Qt.callLater(benchmark.request)
            else root.renderer.release(benchmark.view)
        }
    }
"""


def instrument(folder, probe):
    """Rebuild the disposable copy from the actual bundled QML, never from the checkout."""
    from PySide6.QtCore import QDir, QResource
    from scripts.windows.build import pack_qml
    bundle = folder / 'runtime/pympressqt/share/presenter.rcc'
    with TemporaryDirectory() as stage:
        target = Path(stage)
        assert QResource.registerResource(str(bundle))
        try:
            source = QDir(':/pympressqt/qml')
            for name in source.entryList(QDir.Files):
                data = QResource(source.filePath(name)).uncompressedData()
                (target / name).write_bytes(bytes(data))
        finally:
            assert QResource.unregisterResource(str(bundle))
        qml = target / 'Presenter.qml'
        original = qml.read_text('utf8').rstrip()
        assert original.endswith('}')
        qml.write_text(original[:-1] + probe + '}\n', encoding='utf8')
        pack_qml(target, bundle)


def compare(folder, presenter, runs, log, user, check_logs):
    instrument(folder, FRAME_PROBE)
    results = {'qt': ([], []), 'pdfium': ([], [])}
    order = list(results)
    for n in range(runs):
        for backend in order:
            log.unlink(missing_ok=True)
            user.unlink(missing_ok=True)
            with presenter(backend) as (gui, elapsed):
                deadline = monotonic() + 35
                while gui.poll() is None and monotonic() < deadline:
                    data = log.read_bytes()
                    frames = re.findall(rb'Received PDF frame 3840x2160 .*?page (\d+), .*?round trip ([0-9.]+)', data)
                    if len(frames) >= 6:
                        break
                    sleep(.02)
                else:
                    raise AssertionError((gui.poll(), check_logs()))
                assert f'PDF backend: {backend}, Qt loaded: {backend == "qt"}'.encode() in data
                assert [int(page) for page, _ in frames] == list(range(1, 7)), frames
                times = [float(t) for _, t in frames]
                results[backend][0].append(elapsed)
                results[backend][1].extend(times)
                print(f'Round {n + 1} {backend}: first {elapsed:.0f} ms; 4K {times} ms')
            check_logs()
        order.reverse()
    for backend, (starts, times) in results.items():
        print(f'{backend}: median to first worker frame {median(starts):.0f} ms, '
              f'4K n={len(times)}, median {median(times):.2f} ms, max {max(times):.2f} ms')


def check(folder, temp, startup_runs=0, compare_runs=0, *, native=False):
    system = Path(os.environ['SystemRoot'])
    env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'COMSPEC', 'SystemDrive', 'PROGRAMDATA')}
    env.update(PATH=str(system / 'System32'), USERPROFILE=str(temp), TEMP=str(temp), TMP=str(temp),
               APPDATA=str(temp / 'roaming'), LOCALAPPDATA=str(temp / 'local'), QT_QPA_PLATFORM='offscreen',
               QT_QUICK_BACKEND='software', QT_MEDIA_BACKEND='ffmpeg', QML_DISABLE_DISK_CACHE='1',
               QT_FORCE_STDERR_LOGGING='1')
    if native:
        assert startup_runs and not compare_runs
        instrument(folder, NATIVE_PROBE)
        del env['QT_QUICK_BACKEND']
        env.update(QT_QPA_PLATFORM='windows', QSG_RHI_BACKEND='d3d11', QSG_INFO='1')
    for key in ('APPDATA', 'LOCALAPPDATA'):
        Path(env[key]).mkdir()
    opts = dict(cwd=temp, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    cli = folder / 'PympressQt-cli.exe'
    log = Path(env['LOCALAPPDATA']) / 'pympressqt.log'
    user = Path(env['APPDATA']) / 'pympress-qt.ini'
    landscape = temp / 'slides.pdf'
    landscape.write_bytes(presenter_pdf())
    deck = temp / SAMPLES['file_with_hash']
    make_deck(deck)
    errors = temp / 'stderr.log'

    def check_logs():
        output = errors.read_bytes() + log.read_bytes()
        failures = rb'FT_New_?Face failed|libpyside:|\.qml:\d+:|Traceback|ERROR:|failed to load component'
        failures += rb'|in the process of being created at engine destruction'
        assert not re.search(failures, output), output
        return output

    def run(*args, data=b'', expected=0, backend=None):
        command = [cli, *args]
        if backend:
            command = [cli, '--render-worker'] if backend == 'qt' else [folder / 'PympressQt-render.exe', '--pdfium']
        with errors.open('ab') as stderr:
            proc = subprocess.run(command, input=data, stdout=subprocess.PIPE, stderr=stderr, timeout=40, **opts)
        assert proc.returncode == expected, (args, proc.returncode, errors.read_bytes())
        return proc.stdout

    startup_bounds, swaps = [], []

    @contextmanager
    def presenter(backend=None):
        command = [folder / 'PympressQt.exe', '--log', 'DEBUG']
        if backend:
            command.extend(['--renderer', backend])
        if backend or startup_runs:
            command.append(landscape)
        with errors.open('ab') as stderr:
            start = perf_counter()
            gui = subprocess.Popen(command, stderr=stderr, **opts)
            try:
                if not (backend or startup_runs):
                    deadline = monotonic() + 20
                    while monotonic() < deadline and gui.poll() is None:
                        if log.exists() and b'display setup' in log.read_bytes():
                            break
                        sleep(.02)
                    else:
                        raise AssertionError((gui.poll(), check_logs()))
                    assert b'Received PDF frame' not in log.read_bytes(), 'A PDF opened without user selection'
                    run(landscape)
                bound = wait_frame(gui, log, started=start if startup_runs else None)
                elapsed = (perf_counter() - start) * 1000
                if startup_runs:
                    assert bound is not None, 'Missing GUI startup markers'
                    startup_bounds.append(bound)
                if native:
                    deadline = monotonic() + 15
                    while gui.poll() is None and monotonic() < deadline:
                        output = errors.read_bytes()
                        if b'presented-first-slide' in output:
                            swaps.append((perf_counter() - start) * 1000)
                            assert b'backend D3D11' in output, output
                            break
                        sleep(.02)
                    else:
                        raise AssertionError((gui.poll(), check_logs()))
                yield gui, elapsed
                run('--quit')
                assert gui.wait(timeout=15) == 0
            finally:
                if gui.poll() is None:
                    gui.kill()
                    gui.wait()

    if compare_runs:
        return compare(folder, presenter, compare_runs, log, user, check_logs)
    if startup_runs:
        times, raster = [], []
        for n in range(startup_runs):
            errors.unlink(missing_ok=True)
            log.unlink(missing_ok=True)
            user.unlink(missing_ok=True)
            with presenter() as (_, elapsed):
                times.append(elapsed)
                data = log.read_bytes()
                size, duration = re.search(rb'Received PDF frame (\d+x\d+) in ([0-9.]+) ms raster time', data).groups()
                raster.append(float(duration))
                print(f'Run {n + 1}: {elapsed:.0f} ms to first worker frame, '
                      f'{raster[-1]:.2f} ms raster ({size.decode()})')
                print(f'  Before GUI startup clock: <= {startup_bounds[-1]:.1f} ms')
                if native:
                    print(f'  D3D11 frame swap with current slide ready: {swaps[-1]:.0f} ms')
                for line in data.splitlines():
                    if any(tag in line for tag in (b'Startup +', b'Worker startup:', b'PDF open round trip',
                                                   b'PDF stages:', b'Received PDF frame')):
                        print(' ', line.decode('ascii'))
                    if b'Received PDF frame' in line:
                        break
            check_logs()
        print(f'Median: {median(times):.0f} ms to first worker frame, {median(raster):.2f} ms raster')
        print(f'Median upper bound before GUI startup clock: {median(startup_bounds):.1f} ms')
        if native:
            print(f'Median D3D11 frame swap with current slide ready: {median(swaps):.0f} ms')
        return

    # Older comparison baselines need not contain this release's runtime hook.
    check_archives(folder)
    assert run('--version').strip() == f'PympressQt {__version__}'.encode()
    help_text = run('--help')
    assert b'--renderer' in help_text and b'--sidebar' in help_text
    for flag in ('--gtk', '--direct', '--poppler-dir', '--render-worker'):
        assert flag.encode() not in help_text
        run(flag, 'unused', expected=2)
    marker = folder / 'pympress.conf'
    for backend in ('qt', 'pdfium'):
        check_worker(run, deck, backend)
    print('CLI and shared-memory pixel check passed')

    with presenter() as (gui, elapsed):
        assert b'PDF backend: pdfium, Qt loaded: False' in log.read_bytes()
        print(f'GUI process start to first worker frame: {elapsed:.0f} ms')
        # An opt-in portable profile must not send commands to the roaming instance.
        marker.touch(exist_ok=False)
        run('--next', expected=2)
        assert b'No running Qt presenter' in errors.read_bytes()
        marker.unlink()
        run('--next', '--sidebar')
        run(deck, '--notes', 'none')
        wait_frame(gui, log, portrait=True)
        # The file watcher, not a second CLI invocation, must pick up an editor's atomic save.
        replacement = temp / 'replacement.pdf'
        shutil.copyfile(landscape, replacement)
        offset = log.stat().st_size
        replacement.replace(deck)
        wait_frame(gui, log, offset=offset)
    saved = user.read_bytes()
    assert b'layout = sidebar' in saved and not (folder / user.name).exists()
    print('GUI, second-instance commands, PDF replacement and normal shutdown passed')

    make_deck(deck)  # Restore the sound and GIF annotations after the watcher check.
    instrument(folder, PROBE)
    marker.touch(exist_ok=False)
    (folder / user.name).write_text('[presenter]\nlanguage = en\n', encoding='utf8')
    run('--log', 'DEBUG', '--renderer', 'qt', '--parallel', '--notes', 'none', deck)
    assert b'PDF backend: qt, Qt loaded: True' in log.read_bytes()
    # Exercise automatic selection in the disposable copy without the PDFium worker.
    (folder / 'PympressQt-render.exe').rename(folder / 'disabled-worker.exe')
    offset = log.stat().st_size
    run('--log', 'DEBUG', '--new-instance', landscape)
    assert b'PDF backend: qt, Qt loaded: True' in log.read_bytes()[offset:]
    output = check_logs()
    assert b'portable-ready' in output and b'overview-ready' in output, output
    portable = (folder / user.name).read_bytes()
    assert all(v in portable for v in (b'language = zh_CN', b'parallel-notes = top', b'previews = 4'))
    assert not marker.read_bytes() and user.read_bytes() == saved
    assert not list(temp.glob('pympress-qt-*.lock'))
    print('Portable settings, translation, dialogs, audience, sound, GIF and Qt fallback passed')


if __name__ == '__main__':
    if not __debug__:
        sys.exit('Run the bundle checks without -O')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path, help='Trusted local ZIP or extracted PympressQt directory')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--compare-runs', type=int, default=0, help='Alternate Qt and PDFium on a generated PDF fixture')
    mode.add_argument('--startup-runs', type=int, default=0, help='Only time repeated offscreen launches')
    parser.add_argument('--native', action='store_true', help='Use Windows D3D11 for --startup-runs')
    args = parser.parse_args()
    if args.native and not args.startup_runs:
        parser.error('--native requires --startup-runs')
    if min(args.startup_runs, args.compare_runs) < 0:
        parser.error('Expected a nonnegative number of launches')
    with TemporaryDirectory() as directory:
        temp = Path(directory)
        folder = unpack(args.bundle, temp / ('Qt ' + SAMPLES['config_value']))
        check(folder, temp, args.startup_runs, args.compare_runs, native=args.native)
