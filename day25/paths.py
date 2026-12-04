"""Пути дня 25. Модули дней 21–24 подключаются через support, не копируются."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DAY13 = REPO / "day13"
DAY14 = REPO / "day14"
DAY15 = REPO / "day15"
DAY21 = REPO / "day21"
DAY22 = REPO / "day22"
DAY23 = REPO / "day23"
DAY24 = REPO / "day24"
SESSIONS = ROOT / "sessions"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
