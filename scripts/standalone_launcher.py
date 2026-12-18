# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the standalone Qt entry points from a shared PyInstaller runtime."""

import sys

if sys.argv[1:2] == ['--render-worker']:
    if len(sys.argv) != 2 or sys.stdin is None or sys.stdout is None:
        sys.exit(2)
    del sys.argv[1]
    from pympressqt.render.worker import main
else:
    from pympressqt.qt import main

sys.exit(main())
