from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from signalforge.engines.forecasting.history_from_daily_state import (
    load_daily_state,
    load_regime_series,
    materialize,
    regime_asof,
    validate_history,
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bind_state_history(*, daily_state_path: Path, regime_path: Path,
                       decision_date: str, output_path: Path) -> dict[str, Any]:
    decision = datetime.fromisoformat(decision_date).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
    daily, daily_stats = load_daily_state(daily_state_path)
    regime_days, regime_labels, regime_stats = load_regime_series(regime_path)
    temp_path = output_path.with_suffix(".materialized.jsonl")
    temp = materialize(
        daily_state=daily,
        output_path=temp_path,
        horizons=(5, 10, 20, 40, 60),
        regime_days=regime_days,
        regime_labels=regime_labels,
    )
    admitted = 0
    with temp_path.open("r", encoding="utf-8-sig") as source, output_path.open("w", encoding="utf-8") as target:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            feature = datetime.fromisoformat(str(row["feature_as_of"]).replace("Z", "+00:00"))
            target_end = datetime.fromisoformat(str(row["target_end"]).replace("Z", "+00:00"))
            if feature <= decision and target_end < decision:
                target.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")
                admitted += 1
    validation = validate_history(output_path)
    return {
        "daily_state_path": str(daily_state_path.resolve()),
        "daily_state_sha256": sha256_file(daily_state_path),
        "daily_state_rows": sum(len(v) for v in daily.values()),
        "daily_state_stats": daily_stats,
        "regime_stats": regime_stats,
        "materialized_row_count": temp.get("row_count"),
        "admitted_row_count": admitted,
        "output_path": str(output_path.resolve()),
        "output_sha256": sha256_file(output_path),
        "validation": validation,
        "decision_date": decision_date,
    }
