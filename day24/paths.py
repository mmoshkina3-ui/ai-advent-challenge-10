"""Пути дня 24. Модули дня 21 доступны для индекса и эмбеддингов."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DAY21 = REPO / "day21"
DAY22 = REPO / "day22"
DAY23 = REPO / "day23"

if str(DAY21) not in sys.path:
    sys.path.insert(0, str(DAY21))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
