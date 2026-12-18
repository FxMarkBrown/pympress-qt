"""Exercise the public command line without opening a window or contacting a presenter."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from pympressqt import __main__ as entry, __version__


class EntryTests(unittest.TestCase):
    def test_version_and_compatibility_alias(self):
        for options in ([], ['--qt']):
            output = StringIO()
            with redirect_stdout(output), self.assertRaises(SystemExit) as result:
                entry.main(['pympressqt', *options, '--version'])
            self.assertEqual(result.exception.code, 0)
            self.assertEqual(output.getvalue().strip(), 'PympressQt ' + __version__)

    def test_help_only_advertises_the_presenter(self):
        output = StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as result:
            entry.main(['pympressqt', '--help'])
        self.assertEqual(result.exception.code, 0)
        self.assertIn('--renderer', output.getvalue())
        for flag in ('--gtk', '--qt', '--direct', '--poppler-dir', 'poppler'):
            self.assertNotIn(flag, output.getvalue())

    def test_reject_retired_render_paths_before_startup(self):
        for args in (['--direct'], ['--poppler-dir', 'unused'], ['--renderer', 'poppler']):
            with (self.subTest(args=args), redirect_stderr(StringIO()),
                  patch.object(entry.qt, 'create_application') as app):
                with self.assertRaises(SystemExit) as result:
                    entry.main(['pympressqt', *args])
                self.assertEqual(result.exception.code, 2)
                app.assert_not_called()

    def test_reject_removed_frontend_before_startup(self):
        for flag in ('--next', '--qt'):
            output = StringIO()
            with redirect_stderr(output), self.assertRaises(SystemExit) as result:
                entry.main(['pympressqt', '--gtk', flag])
            self.assertEqual(result.exception.code, 2)
            self.assertIn('--gtk', output.getvalue())

    def test_filename_after_end_of_options(self):
        with patch.object(entry.qt, 'validate') as validate, patch.object(entry.qt, 'create_application'), \
                patch.object(entry.qt, 'Instance') as instance:
            instance.return_value.claim.return_value = False
            self.assertEqual(entry.main(['pympressqt', '--sidebar', '--', '--gtk']), 0)
            request = {'sidebar': True, 'pdf': str(Path('--gtk').resolve())}
            validate.assert_called_once_with(request)
            instance.return_value.forward.assert_called_once_with(request)
