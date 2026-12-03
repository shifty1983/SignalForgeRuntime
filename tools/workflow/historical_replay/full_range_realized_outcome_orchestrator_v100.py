"""Chronological full-range owner; launch is intentionally explicit."""
from __future__ import annotations

import json
from pathlib import Path

from tools.workflow.historical_replay.realized_outcome_materializer_v100 import materialize_realized_outcomes_for_decision_date

DATES = ("2021-08-03", "2026-08-21")


def discover_first_incomplete(output_root: Path, dates: list[str]) -> tuple[str | None, str | None]:
    for d in dates:
        marker = Path(output_root) / d / "DATE.COMPLETE.json"
        if not marker.exists():
            return d, "RAW_FUTURE_OBSERVATION_PATH"
    return None, None


def run_full_range(parent_root: Path, output_root: Path, authorities: dict) -> None:
    for date_dir in sorted(Path(parent_root).iterdir()):
        d = date_dir.name
        if not (Path(parent_root) / d / "final_historical_decision_artifact.jsonl").exists():
            continue
        rows = [json.loads(line) for line in (Path(parent_root) / d / "final_historical_decision_artifact.jsonl").open(encoding="utf-8")]
        materialize_realized_outcomes_for_decision_date(d, rows, authorities, Path(output_root))

