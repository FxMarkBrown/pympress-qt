"""Bounded slide rendering for the Qt presenter."""

from importlib.util import find_spec
from pathlib import Path
import sys


def slot_key(memory):
    """Windows workers open the actual kernel mapping, not Qt's hashed input key."""
    return memory.nativeKey() if sys.platform == 'win32' else memory.key()


def available_renderers():
    """Default first. Never load a PDF engine in the GUI just to test availability."""
    if sys.platform == 'win32':
        if getattr(sys, 'frozen', False):
            directory = Path(sys.executable).parent
            bundled = (directory / 'PympressQt-render.exe', directory / 'runtime/pypdfium2_raw/pdfium.dll')
            available = all(path.is_file() for path in bundled)
        else:
            available = find_spec('pypdfium2') is not None
        if available:
            return 'pdfium', 'qt'
    return ('qt',)


def frozen_worker_path(directory, renderer, platform=None):
    """Resolve the helper executable shipped beside the frozen presenter."""
    platform = platform or sys.platform
    if renderer == 'pdfium':
        name = 'PympressQt-render.exe'
    else:
        name = 'PympressQt-cli' + ('.exe' if platform == 'win32' else '')
    return Path(directory) / name


def create_worker(*, renderer=None, start=False):
    """Prepare a worker. Prelaunch only when a PDF is already selected."""
    from time import perf_counter_ns
    from PySide6.QtCore import QProcess

    choices = available_renderers()
    if renderer is not None and renderer not in choices:
        raise ValueError('Invalid PDF renderer')
    renderer = renderer or choices[0]
    process = QProcess()
    if getattr(sys, 'frozen', False):
        # The standalone PDFium executable has no PySide runtime hooks.
        directory = Path(sys.executable).parent
        program = frozen_worker_path(directory, renderer)
        args = [] if renderer == 'pdfium' else ['--render-worker']
    else:
        program = Path(sys.executable)
        directory = Path(__file__).resolve().parents[2]
        args = ['-B', '-u', '-m', 'pympressqt.render.worker']
    process.setProgram(str(program))
    process.setWorkingDirectory(str(directory))
    if renderer == 'pdfium':
        args.append('--pdfium')
    process.setArguments(args)
    process.setProcessChannelMode(QProcess.ForwardedErrorChannel)
    if start:
        process.launch_ns = perf_counter_ns()
        process.start()
    return process
