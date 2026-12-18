# SPDX-License-Identifier: GPL-2.0-or-later
"""Build, smoke-test and archive the Linux or Apple Silicon macOS application."""

from hashlib import file_digest
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[1]


def require_platform():
    """Keep release artifacts aligned with the available pinned binary dependencies."""
    machine = platform.machine().lower()
    if sys.version_info[:2] != (3, 12):
        raise SystemExit('Build release bundles with CPython 3.12')
    if sys.platform == 'linux' and machine in ('x86_64', 'amd64'):
        return 'linux-x86_64'
    if sys.platform == 'darwin' and machine in ('arm64', 'aarch64'):
        return 'macos-arm64'
    raise SystemExit(f'Unsupported release target: {sys.platform}/{machine}')


def frozen_paths(output, target):
    """Return the GUI, CLI and runtime paths in a collected PyInstaller bundle."""
    if target.startswith('macos-'):
        macos = output / 'PympressQt.app/Contents/MacOS'
        return macos / 'PympressQt', macos / 'PympressQt-cli', macos.parent / 'Resources'
    folder = output / 'PympressQt'
    return folder / 'PympressQt', folder / 'PympressQt-cli', folder / 'runtime'


def smoke_test(output, target, version):
    """Exercise frozen imports, the Qt worker and an actual rendered PDF frame."""
    gui, cli, runtime = frozen_paths(output, target)
    required = (gui, cli, runtime / 'pympressqt/share/qml/Presenter.qml', runtime / 'PySide6/Qt/qml',
                runtime / 'PySide6/Qt/translations/qtbase_zh_CN.qm',
                runtime / 'PySide6/Qt/translations/qtdeclarative_zh_CN.qm')
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        raise RuntimeError(f'Incomplete standalone bundle: {missing}')

    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(('QT_', 'QML_', 'PYTHON', 'PYI_'))
           and key not in ('LD_LIBRARY_PATH', 'LD_PRELOAD', 'DYLD_LIBRARY_PATH', 'DYLD_FRAMEWORK_PATH')}
    env.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QT_FORCE_STDERR_LOGGING='1')
    from tests.pdf_fixtures import presenter_pdf

    with TemporaryDirectory(prefix='pympressqt-smoke-') as temporary:
        home = Path(temporary)
        env.update(HOME=str(home), USERPROFILE=str(home), XDG_CONFIG_HOME=str(home / 'config'),
                   XDG_CACHE_HOME=str(home / 'cache'))
        expected = f'PympressQt {version}'
        result = subprocess.run([cli, '--version'], cwd=home, env=env,
                                capture_output=True, text=True, timeout=30, check=True)
        if result.stdout.strip() != expected:
            raise RuntimeError(f'Unexpected CLI version output: {result.stdout!r}')
        worker = subprocess.run([cli, '--render-worker'], cwd=home, env=env, input=b'',
                                capture_output=True, timeout=30, check=False)
        if worker.returncode:
            raise RuntimeError(f'Frozen render worker failed: {worker.stderr[-4000:]!r}')

        log = (home / 'Library/Logs/pympressqt.log' if target.startswith('macos-')
               else home / 'cache/pympressqt.log')
        deck = home / 'presentation.pdf'
        deck.write_bytes(presenter_pdf())
        process = subprocess.Popen([gui, '--log', 'DEBUG'], cwd=home, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = monotonic() + 60
            while monotonic() < deadline:
                if process.poll() is not None:
                    details = log.read_text(errors='replace')[-6000:] if log.exists() else 'No application log.'
                    raise RuntimeError(f'Frozen presenter exited with {process.returncode}:\n{details}')
                if log.exists() and 'display setup' in log.read_text(errors='replace'):
                    break
                sleep(0.25)
            else:
                details = log.read_text(errors='replace')[-6000:] if log.exists() else 'No application log.'
                raise RuntimeError(f'Frozen empty presenter did not finish starting:\n{details}')
            if 'Received PDF frame' in log.read_text(errors='replace'):
                raise RuntimeError('PympressQt opened a PDF before one was selected')
            subprocess.run([cli, deck], cwd=home, env=env, capture_output=True, timeout=30, check=True)
            while monotonic() < deadline:
                if process.poll() is not None:
                    details = log.read_text(errors='replace')[-6000:] if log.exists() else 'No application log.'
                    raise RuntimeError(f'Frozen presenter exited with {process.returncode}:\n{details}')
                if 'Received PDF frame' in log.read_text(errors='replace'):
                    break
                sleep(0.25)
            else:
                details = log.read_text(errors='replace')[-6000:] if log.exists() else 'No application log.'
                raise RuntimeError(f'Frozen presenter did not render a selected PDF:\n{details}')
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def archive(output, target, version):
    """Write a platform archive and a matching SHA-256 manifest without replacing files."""
    dist = ROOT / 'dist'
    dist.mkdir(exist_ok=True)
    if target.startswith('linux-'):
        bundle = output / 'PympressQt'
        destination = dist / f'PympressQt-{version}-{target}.tar.gz'
        if destination.exists() or Path(str(destination) + '.sha256').exists():
            raise FileExistsError(f'Refusing to replace existing release artifact: {destination}')
        with tarfile.open(destination, 'w:gz') as package:
            package.add(bundle, arcname='PympressQt')
    else:
        bundle = output / 'PympressQt.app'
        destination = dist / f'PympressQt-{version}-{target}.zip'
        if destination.exists() or Path(str(destination) + '.sha256').exists():
            raise FileExistsError(f'Refusing to replace existing release artifact: {destination}')
        subprocess.run(['ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', bundle, destination], check=True)
    checksum = Path(str(destination) + '.sha256')
    with destination.open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    if checksum.exists():
        raise FileExistsError(f'Refusing to replace existing checksum: {checksum}')
    checksum.write_text(f'{digest}  {destination.name}\n', encoding='ascii')
    print(f'{destination}\nSHA-256: {digest}')


def main():
    target = require_platform()
    sys.path.insert(0, str(ROOT))
    from pympressqt import __version__
    import re
    if not re.fullmatch(r'\d+\.\d+\.\d+', __version__):
        raise SystemExit('Standalone release builds require a stable X.Y.Z version')

    with TemporaryDirectory(prefix='pympressqt-pyinstaller-') as temporary:
        stage = Path(temporary)
        env = os.environ.copy()
        if target.startswith('macos-'):
            iconset = stage / 'PympressQt.iconset'
            iconset.mkdir()
            source = ROOT / 'pympressqt/share/pixmaps/pympressqt.png'
            for size in (16, 32, 128, 256, 512):
                for scale in (1, 2):
                    pixels = size * scale
                    suffix = '@2x' if scale == 2 else ''
                    output = iconset / f'icon_{size}x{size}{suffix}.png'
                    subprocess.run(['sips', '-z', str(pixels), str(pixels), source, '--out', output],
                                   check=True, stdout=subprocess.DEVNULL)
            icon = stage / 'PympressQt.icns'
            subprocess.run(['iconutil', '-c', 'icns', iconset, '-o', icon], check=True)
            env['PYMPRESSQT_ICNS'] = str(icon)
        subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
                        '--workpath', stage / 'work', '--distpath', stage / 'dist',
                        ROOT / 'scripts/standalone.spec'], cwd=ROOT, env=env, check=True)
        smoke_test(stage / 'dist', target, __version__)
        archive(stage / 'dist', target, __version__)


if __name__ == '__main__':
    main()
