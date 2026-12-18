"""Shared non-ASCII data for PDF, filesystem and UI tests."""

import json
from pathlib import Path


SAMPLES = json.loads(Path(__file__).with_name('fixtures').joinpath('unicode.json').read_text('utf8'))
