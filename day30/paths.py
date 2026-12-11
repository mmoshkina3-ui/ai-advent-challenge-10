"""Пути дня 30. Чужие дни этот файл не меняет."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DAY02 = REPO / "day02"
DAY21 = REPO / "day21"
DAY28 = REPO / "day28"

RUNS_PATH = ROOT / "runs.json"
REPORT_PATH = ROOT / "report.md"
OFFLINE_RUNS_PATH = ROOT / "offline-runs.json"
OFFLINE_REPORT_PATH = ROOT / "offline-report.md"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
