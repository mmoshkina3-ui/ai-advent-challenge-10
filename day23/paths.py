"""Пути дня 23 и импорт модулей дня 21."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DAY21 = REPO / "day21"
DAY22 = REPO / "day22"

if str(DAY21) not in sys.path:
    sys.path.insert(0, str(DAY21))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
