"""Corrected historical Forecast drawdown overlay resolver.

The overlay intentionally exposes only the target-specific drawdown value; all
other Forecast fields remain owned by the predecessor Forecast authority.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping


def load_sidecar(path: str | Path) -> dict[tuple[str, str, int], float]:
    result: dict[tuple[str, str, int], float] = {}
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            key = (str(row["decision_date"]), str(row["symbol"]), int(row["horizon_days"]))
            if key in result:
                raise ValueError(f"duplicate drawdown overlay key: {key}")
            value = float(row["drawdown_before_upside"])
            if value > 0:
                raise ValueError(f"positive drawdown overlay value: {key}")
            result[key] = value
    return result


def overlay_forecast_row(row: Mapping[str, Any], sidecar: Mapping[tuple[str, str, int], float]) -> dict[str, Any]:
    result = json.loads(json.dumps(row))
    key = (str(row["decision_date"]), str(row["symbol"]), int(row["horizon_days"]))
    if key not in sidecar:
        raise KeyError(key)
    result["forecast"]["drawdown_before_upside"] = sidecar[key]
    return result
