# SPDX-License-Identifier: GPL-2.0-or-later
"""Build and verify standalone archives for Linux and Apple Silicon macOS."""

from hashlib import file_digest
import os
from pathlib import Path
import platform
import re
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
    required = (gui, cli, runtime / 'pympressqt/share/qml/Presenter.qml',
                runtime / 'pympressqt/share/locale/pympressqt_zh_CN.qm', runtime / 'PySide6/Qt/qml',
                runtime / 'PySide6/Qt/translations/qtbase_zh_CN.qm',
                runtime / 'PySide6/Qt/translations/qtdeclarative_zh_CN.qm')
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        raise RuntimeError(f'Incomplete standalone bundle: {missing}')

    if target.startswith('macos-'):
        for launcher in (gui, cli):
            subprocess.run(['lipo', launcher, '-verify_arch', 'arm64'], check=True)
        subprocess.run(['codesign', '--verify', '--deep', '--strict', output / 'PympressQt.app'], check=True)

    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(('QT_', 'QML_', 'PYTHON', 'PYI_'))
           and key not in ('LD_LIBRARY_PATH', 'LD_PRELOAD', 'DYLD_LIBRARY_PATH', 'DYLD_FRAMEWORK_PATH')}
    # Even the smallest presenter layout must exercise a frame larger than macOS's 4 MiB System V limit.
    env.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QT_FORCE_STDERR_LOGGING='1',
               QT_SCALE_FACTOR='6')
    from tests.pdf_fixtures import presenter_pdf

    with TemporaryDirectory(prefix='pympressqt-smoke-') as temporary:
        home = Path(temporary)
        env.update(HOME=str(home), USERPROFILE=str(home), XDG_CONFIG_HOME=str(home / 'config'),
                   XDG_CACHE_HOME=str(home / 'cache'))
        expected = f'PympressQt {version}'
        result = subprocess.run([cli, '--version'], cwd=home, env=env, stdout=subprocess.PIPE,
                                text=True, timeout=30, check=True)
        if result.stdout.strip() != expected:
            raise RuntimeError(f'Unexpected CLI version output: {result.stdout!r}')
        subprocess.run([cli, '--render-worker'], cwd=home, env=env, input=b'', timeout=30, check=True)

        log = (home / 'Library/Logs/pympressqt.log' if target.startswith('macos-')
               else home / 'cache/pympressqt.log')
        deck = home / 'presentation.pdf'
        deck.write_bytes(presenter_pdf())
        errors = home / 'stderr.log'

        def large_frame(text):
            for line in text.splitlines():
                match = re.search(r'Received PDF frame (\d+)x(\d+) .*?; page 1,', line)
                if match and int(match[1]) * int(match[2]) * 4 > 4 * 1024**2:
                    return line

        def wait_for(description, probe):
            deadline = monotonic() + 60
            while monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f'Frozen presenter exited with {process.returncode} before {description}')
                if log.exists() and (result := probe(log.read_text(errors='replace'))):
                    return result
                sleep(0.25)
            raise RuntimeError(f'Frozen presenter timed out waiting for {description}')

        with errors.open('wb') as stderr, subprocess.Popen(
                [gui, '--log', 'DEBUG'], cwd=home, env=env, stdout=subprocess.DEVNULL, stderr=stderr) as process:
            try:
                wait_for('display setup', lambda text: 'display setup' in text)
                if 'Received PDF frame' in log.read_text(errors='replace'):
                    raise RuntimeError('PympressQt opened a PDF before one was selected')
                subprocess.run([cli, deck], cwd=home, env=env, timeout=30, check=True)
                print(wait_for('a first-page frame larger than 4 MiB', large_frame))
                # Exercise normal shutdown, including the presenter's shared-memory cleanup.
                subprocess.run([cli, '--quit'], cwd=home, env=env, timeout=30, check=True)
                failures = rb'Traceback|libpyside:|FT_New_?Face failed|\.qml:\d+:|failed to load component'
                if process.wait(timeout=30) or re.search(failures, errors.read_bytes()):
                    raise RuntimeError(f'Frozen presenter failed (exit code {process.returncode})')
            except Exception:
                if log.exists():
                    print(log.read_text(errors='replace')[-4000:], file=sys.stderr)
                print(errors.read_text(errors='replace')[-4000:], file=sys.stderr)
                raise
            finally:
                if process.poll() is None:
                    process.kill()


def archive(output, target, version):
    """Test the extracted release archive before making it available for upload."""
    dist = ROOT / 'dist'
    dist.mkdir(exist_ok=True)
    linux = target.startswith('linux-')
    suffix = 'tar.gz' if linux else 'zip'
    name = f'PympressQt-{version}-{target}.{suffix}'
    destination = dist / name
    manifest = dist / (name + '.sha256')
    if destination.exists() or manifest.exists():
        raise FileExistsError(f'Refusing to replace existing release artifact: {destination}')
    with TemporaryDirectory(dir=dist, prefix='standalone-') as temporary:
        stage = Path(temporary)
        package = stage / name
        extracted = stage / 'extracted'
        if linux:
            with tarfile.open(package, 'w:gz') as tar:
                tar.add(output / 'PympressQt', arcname='PympressQt')
            with tarfile.open(package, 'r:gz') as tar:
                tar.extractall(extracted, filter='data')
        else:
            subprocess.run(['ditto', '-c', '-k', '--sequesterRsrc', '--keepParent',
                            output / 'PympressQt.app', package], check=True)
            subprocess.run(['ditto', '-x', '-k', package, extracted], check=True)
        smoke_test(extracted, target, version)
        with package.open('rb') as stream:
            digest = file_digest(stream, 'sha256').hexdigest()
        checksum = stage / manifest.name
        checksum.write_text(f'{digest}  {name}\n', encoding='ascii')
        # Publish complete files without overwriting a concurrent build.
        destination.hardlink_to(package)
        try:
            manifest.hardlink_to(checksum)
        except OSError:
            if destination.samefile(package):
                destination.unlink()
            raise
        print(f'{destination}\nSHA-256: {digest}')


def main():
    target = require_platform()
    sys.path.insert(0, str(ROOT))
    from pympressqt import __version__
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
        archive(stage / 'dist', target, __version__)


if __name__ == '__main__':
    main()
