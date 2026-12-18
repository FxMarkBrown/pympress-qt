"""Qt source messages, shipped translations and locale fallback."""

from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET


PACKAGE = Path(__file__).resolve().parents[1] / 'pympressqt'
CATALOG = PACKAGE / 'share/locale/pympressqt_zh_CN.ts'


def messages(path):
    for context in ET.parse(path).getroot().findall('context'):
        for message in context.findall('message'):
            yield context.findtext('name'), message.findtext('source'), message.find('translation')


class CatalogTests(unittest.TestCase):
    def test_complete_translations_and_placeholders(self):
        root = ET.parse(CATALOG).getroot()
        self.assertEqual((root.get('sourcelanguage'), root.get('language')), ('en', 'zh_CN'))
        self.assertTrue(root.findall('context'))
        placeholders = re.compile(r'%(?:L?\d+|n)')
        for context, source, target in messages(CATALOG):
            with self.subTest(context=context, source=source):
                self.assertIsNone(target.get('type'))
                self.assertTrue(target.text and target.text.strip())
                self.assertCountEqual(placeholders.findall(source), placeholders.findall(target.text))

    def test_compiled_messages_match_the_catalog(self):
        from PySide6.QtCore import QTranslator
        translator = QTranslator()
        self.assertTrue(translator.load(str(CATALOG.with_suffix('.qm'))))
        for context, source, target in messages(CATALOG):
            self.assertEqual(translator.translate(context, source), target.text, (context, source))

    def test_catalog_covers_current_sources(self):
        from PySide6.QtCore import QLibraryInfo
        tools = QLibraryInfo.path(QLibraryInfo.LibraryExecutablesPath)
        lupdate = shutil.which('lupdate', path=tools) or shutil.which('pyside6-lupdate')
        if not lupdate:
            self.skipTest('Qt Linguist tools not installed')
        with TemporaryDirectory() as folder:
            extracted = Path(folder) / 'messages.ts'
            sources = sorted(str(path.relative_to(PACKAGE)) for path in PACKAGE.rglob('*.py'))
            subprocess.run([lupdate, 'share/qml', *sources, '-silent', '-locations', 'none', '-ts', str(extracted)],
                           check=True, cwd=PACKAGE, stdout=subprocess.PIPE)
            self.assertEqual({(c, s) for c, s, _ in messages(extracted)}, {(c, s) for c, s, _ in messages(CATALOG)})

    def test_system_language_and_overrides(self):
        from PySide6.QtCore import QLocale
        from pympressqt.qt import ui_language
        for locale, language in [('en_US', 'en'), ('de_DE', 'en'), ('zh_CN', 'zh_CN'), ('zh_SG', 'zh_CN'),
                                 ('zh_TW', 'en'), ('zh_HK', 'en')]:
            self.assertEqual(ui_language('system', QLocale(locale)), language, locale)
            for override in ('en', 'zh_CN'):
                self.assertEqual(ui_language(override, QLocale(locale)), override)
