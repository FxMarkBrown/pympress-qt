"""Build the user guide without importing Qt or initializing a graphics platform."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pympressqt import __version__

project = 'PympressQt'
version = release = __version__
author = 'PympressQt contributors'
copyright = '2009–2026, Pympress and PympressQt contributors'
extensions = ['myst_parser']
myst_heading_anchors = 2
exclude_patterns = ['_build']
html_title = f'PympressQt {version}'
html_logo = '../pympressqt/share/pixmaps/pympressqt.png'
html_theme = 'alabaster'
