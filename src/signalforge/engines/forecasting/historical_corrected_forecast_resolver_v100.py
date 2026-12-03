"""Logical corrected historical Forecast authority resolver."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping


class CorrectedHistoricalForecastResolver:
    """Returns predecessor rows with only drawdown overlaid."""

    REPLACEMENT_FIELDS = frozenset({"forecast.drawdown_before_upside"})

    def __init__(self, predecessor_root: str | Path, sidecar_path: str | Path):
        self.predecessor_root = Path(predecessor_root)
        self.sidecar = {}
        with Path(sidecar_path).open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                key = (row["decision_date"], row["symbol"], int(row["horizon_days"]))
                if key in self.sidecar:
                    raise ValueError(f"duplicate overlay key: {key}")
                self.sidecar[key] = float(row["drawdown_before_upside"])

    def resolve(self, row: Mapping[str, Any]) -> dict[str, Any]:
        result = json.loads(json.dumps(row))
        key = (row["decision_date"], row["symbol"], int(row["horizon_days"]))
        result["forecast"]["drawdown_before_upside"] = self.sidecar[key]
        return result
