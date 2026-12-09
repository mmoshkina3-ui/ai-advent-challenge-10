"""Пути дня 28. Чужие дни подключаются точечно в bridge.py, не через общий sys.path."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DAY21 = REPO / "day21"
DAY22 = REPO / "day22"
DAY23 = REPO / "day23"
DAY24 = REPO / "day24"
DAY26 = REPO / "day26"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
