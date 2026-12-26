"""organism(kit) for tests: the argv that starts the toolkit's organism command on this OS (lib/launch.py).

POSIX: [<kit>/bin/organism], as tests used before. Windows: the pinned Python running bin/organism.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

_LIB = str(Path(__file__).resolve().parents[2] / "lib")
if _LIB not in sys.path:
    sys.path.append(_LIB)
from launch import organism, organism_str  # noqa: E402,F401
