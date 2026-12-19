# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise release archives and installer manifests without installing software."""

from hashlib import sha256
from pathlib import Path
import plistlib
import runpy
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from scripts import build_standalone
from scripts.windows import check_installer, installer


class StandaloneArchiveTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(patch.object(build_standalone, 'ROOT', self.root))
        self.source = self.root / 'source'
        self.launcher = self.source / 'PympressQt/PympressQt'
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_bytes(b'presenter')
        self.dist = self.root / 'dist'
        self.package = self.dist / 'PympressQt-1.2.3-linux-x86_64.tar.gz'
        self.checksum = self.package.with_suffix('.gz.sha256')

    def build(self):
        build_standalone.archive(self.source, 'linux-x86_64', '1.2.3')

    def test_macos_launch_services_requires_a_foreground_pdf_viewer(self):
        app = self.source / 'PympressQt.app'
        plist = app / 'Contents/Info.plist'
        plist.parent.mkdir(parents=True)
        info = dict(CFBundleExecutable='PympressQt', CFBundleIdentifier='io.github.pympressqt',
                    CFBundleVersion='1.2.3', CFBundleShortVersionString='1.2.3', LSMinimumSystemVersion='15.0',
                    CFBundleDocumentTypes=[dict(CFBundleTypeRole='Viewer', LSHandlerRank='Alternate',
                                                LSItemContentTypes=['com.adobe.pdf'])])
        with patch.object(build_standalone.subprocess, 'run') as command:
            for key, value in [('LSBackgroundOnly', True), ('LSUIElement', True), ('CFBundleDocumentTypes', []),
                               ('CFBundleExecutable', 'PympressQt-cli'), ('CFBundleVersion', '1.0.0')]:
                plist.write_bytes(plistlib.dumps({**info, key: value}))
                with self.subTest(key=key), self.assertRaises(RuntimeError):
                    build_standalone.verify_macos_app(app, '1.2.3')
            command.assert_not_called()
            plist.write_bytes(plistlib.dumps(info))
            build_standalone.verify_macos_app(app, '1.2.3')
            command.assert_called_with(['codesign', '--verify', '--deep', '--strict', app], check=True)

    def test_validate_extracted_copy_before_exporting_archive_and_checksum(self):
        def check(extracted, target, version):
            self.assertFalse(self.package.exists())
            self.assertFalse(self.checksum.exists())
            self.assertEqual((target, version), ('linux-x86_64', '1.2.3'))
            gui, _, _ = build_standalone.frozen_paths(extracted, target)
            self.assertFalse(gui.samefile(self.launcher))
            self.assertEqual(gui.read_bytes(), self.launcher.read_bytes())

        with patch.object(build_standalone, 'smoke_test', side_effect=check) as smoke:
            self.build()
            smoke.assert_called_once()
        digest = sha256(self.package.read_bytes()).hexdigest()
        self.assertEqual(self.checksum.read_text('ascii'), f'{digest}  {self.package.name}\n')
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertEqual(sha256(self.package.read_bytes()).hexdigest(), digest)

    def test_preserve_manifest_created_during_verification(self):
        def create_manifest(*args):
            self.checksum.write_bytes(b'other build')

        with patch.object(build_standalone, 'smoke_test', side_effect=create_manifest):
            with self.assertRaises(FileExistsError):
                self.build()
        self.assertFalse(self.package.exists())
        self.assertEqual(self.checksum.read_bytes(), b'other build')

    def test_failed_check_leaves_no_release_files(self):
        with patch.object(build_standalone, 'smoke_test', side_effect=RuntimeError('startup failed')):
            with self.assertRaisesRegex(RuntimeError, 'startup failed'):
                self.build()
        self.assertEqual(list(self.dist.iterdir()), [])


class InstallerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.zip = self.root / 'test.zip'
        self.files = [*installer.LAUNCHERS, 'runtime/PySide6/Qt6Core.dll', 'runtime/pypdfium2_raw/pdfium.dll',
                      'runtime/pympressqt/share/presenter.rcc', 'runtime/qml/Slide.qml']

    def test_archive_cache_is_local_and_has_independent_cursors(self):
        exe = self.root / 'presenter.exe'
        other = self.root / 'other.bin'
        exe.write_bytes(b'archive')
        other.write_bytes(b'other')

        def load():
            reader = ModuleType('pyimod01_archive')
            with patch.dict(sys.modules, pyimod01_archive=reader), patch.object(sys, 'executable', str(exe)):
                runpy.run_path(str(installer.HERE / 'rth_archive.py'))
            return reader

        reader = load()
        exe.write_bytes(b'new on disk')
        with reader.open(str(exe), 'rb') as first, reader.open(str(exe), 'rb') as second:
            self.assertEqual(first.read(3), b'arc')
            self.assertEqual(second.read(), b'archive')
            self.assertEqual(first.read(), b'hive')
        with reader.open(str(other), 'rb') as stream:
            self.assertEqual(stream.read(), b'other')
        self.assertEqual(exe.read_bytes(), b'new on disk')
        with exe.open('wb') as stream:
            stream.truncate(8 * 1024**2 + 1)
        self.assertFalse(hasattr(load(), 'open'))
        exe.unlink()
        self.assertFalse(hasattr(load(), 'open'))

    def archive(self, names):
        with ZipFile(self.zip, 'w') as bundle:
            for name in names:
                bundle.writestr('PympressQt/' + name, b'test')
        # ZipFile normalizes backslashes on write on Windows; exercise a noncanonical member on disk.
        if r'runtime\a' in names:
            self.zip.write_bytes(self.zip.read_bytes().replace(b'runtime/a', b'runtime\\a'))
        digest = sha256(self.zip.read_bytes()).hexdigest()
        self.zip.with_suffix('.zip.sha256').write_text(f'{digest}  {self.zip.name}\n', 'ascii')

    def test_reject_altered_or_unexpected_payload_before_extraction(self):
        self.archive(self.files)
        with self.zip.open('ab') as stream:
            stream.write(b'changed')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            installer.unpack(self.zip, self.root)
        for extra in ('pympress.conf', 'pympress-qt.ini', 'runtime/../other', 'runtime//other', 'runtime/file:other',
                      'runtime/name.', 'runtime/name ', 'runtime/NUL.txt', r'runtime\a', 'runtime/QML/slide.qml',
                      'runtime/QML', 'runtime/qml/Slide.qml/child', 'runtime/./other'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.archive([*self.files, extra])
                installer.unpack(self.zip, self.root)
        for missing in ('PympressQt.exe', 'PympressQt-render.exe', 'runtime/pypdfium2_raw/pdfium.dll',
                        'runtime/pympressqt/share/presenter.rcc'):
            self.archive([name for name in self.files if name != missing])
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, 'Incomplete'):
                installer.unpack(self.zip, self.root)
        self.assertFalse((self.root / 'PympressQt').exists())

    def test_unpack_preserves_the_checked_payload(self):
        self.archive(self.files)
        folder = installer.unpack(self.zip, self.root)
        actual = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob('*') if p.is_file()}
        self.assertEqual(actual, dict.fromkeys(self.files, b'test'))

    def test_manifest_is_stable_and_never_removes_user_files(self):
        def generate(name, paths):
            directory = self.root / name
            for path in paths:
                source = directory / 'PympressQt' / path
                source.parent.mkdir(exist_ok=True, parents=True)
                source.write_bytes(b'test')
            output = directory / 'files.wxs'
            installer.payload(directory / 'PympressQt', output)
            return ET.parse(output).getroot()

        def ids(root):
            return {item.get('Directory'): item.get('Guid') for item in root.iterfind('.//{*}Component')}

        a = generate('a', self.files)
        b = generate('b', reversed(self.files))
        self.assertEqual(ET.tostring(a), ET.tostring(b))
        extended = generate('c', [*self.files, 'runtime/new/module.dll'])
        self.assertLess(ids(a).items(), ids(extended).items())
        self.assertEqual(len(ids(a)), len(set(ids(a).values())))
        self.assertEqual(len(ids(a)), len(a.findall('.//{*}RemoveFolder')))
        self.assertFalse(a.findall('.//{*}RemoveFile'))
        self.assertEqual({Path(node.get('Source')).as_posix() for node in a.iterfind('.//{*}File')},
                         {'PympressQt/' + path for path in self.files[1:]})
        for key in a.iterfind('.//{*}RegistryValue'):
            self.assertEqual((key.get('Root'), key.get('KeyPath')), ('HKCU', 'yes'))

    def test_bilingual_installers_have_matching_messages(self):
        def catalog(language):
            path = installer.HERE / f'{language}.wxl'
            entries = ET.parse(path).getroot()
            self.assertEqual(entries.get('Culture'), language)
            translations = {entry.get('Id'): entry.get('Value') for entry in entries}
            self.assertEqual(len(translations), len(entries))
            self.assertTrue(all(translations.values()))
            return translations

        english, chinese = catalog('en-US'), catalog('zh-CN')
        self.assertEqual(english.keys(), chinese.keys())
        self.assertEqual((english['Language'], chinese['Language']), ('1033', '2052'))
        for key in english:
            self.assertNotEqual(english[key], chinese[key])

    def test_real_install_requires_explicit_hosted_workflow(self):
        opt_in = ['--ci-install']
        hosted = dict(GITHUB_ACTIONS='true', RUNNER_ENVIRONMENT='github-hosted', GITHUB_EVENT_NAME='workflow_dispatch')
        for args, env in ((opt_in, {}), ([], hosted), (opt_in, dict(hosted, RUNNER_ENVIRONMENT='self-hosted')),
                          (opt_in, dict(hosted, GITHUB_EVENT_NAME='push')), (opt_in, dict(hosted, GITHUB_ACTIONS=''))):
            with self.subTest(args=args, env=env), self.assertRaises(SystemExit):
                check_installer.require_hosted_runner(args, env)
        if __debug__:
            check_installer.require_hosted_runner(opt_in, hosted)

    def test_mismatched_tool_is_never_extracted(self):
        cache = self.root / 'build' / f'wix-{installer.WIX}.nupkg'
        cache.parent.mkdir()
        cache.write_bytes(b'unexpected')
        with patch.object(installer, 'ROOT', self.root), self.assertRaisesRegex(ValueError, 'Invalid WiX cache'):
            installer.tools(self.root)
        self.assertFalse((self.root / 'wix').exists())
