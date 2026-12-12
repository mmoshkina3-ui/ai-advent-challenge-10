"""Пути эксперимента. Дни 21-29 этот пакет не переписывает."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DAY29 = ROOT.parent
REPO = DAY29.parent
DAY21 = REPO / "day21"
DAY24 = REPO / "day24"
DAY28 = REPO / "day28"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
