"""Пути дня 29. Чужие дни подключаются через bridge.py."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DAY21 = REPO / "day21"
DAY24 = REPO / "day24"
DAY26 = REPO / "day26"
DAY28 = REPO / "day28"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
