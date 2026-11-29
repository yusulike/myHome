"""Unit test package for myHome server modules (stdlib unittest only)."""

import sys
from pathlib import Path

SERVER_DIR = str(Path(__file__).resolve().parent.parent / "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)
