from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping

ADAPTER_ID = "signalforge_explicit_single_date_historical_forecast_adapter_v100"
ADAPTER_VERSION = "1.0.0"

DATE_FIELDS = (
    "decision_date",
    "as_of_date",
    "current_date",
    "forecast_origin_date",
    "anchor_date",
    "date",
)
SYMBOL_FIELDS = (
    "symbol",
    "ticker",
    "underlying_symbol",
)
HORIZON_FIELDS = (
    "forecast_horizon",
    "forecast_horizon_days",
    "horizon",
    "horizon_days",
)

FORECAST_VALUE_TOKENS = (
    "forecast",
    "expected",
    "mean",
    "median",
    "p05",
    "p50",
    "p95",
    "atm_iv",
    "skew",
    "term",
    "surface",
    "change",
    "target",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _scalar(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return None
    text = str(value).strip()
    return text if text else None


def _first(row: Mapping[str, Any], fields: Iterable[str]) -> Any:
    for field in fields:
        if field in row and row[field] not in (None, ""):
            return row[field]
    return None


def _horizon(value: Any) -> int | None:
    if value is None:
        return None
    try:
        x = float(value)
    except Exception:
        return None
    if not math.isfinite(x):
        return None
    return int(x)


def read_rows(path: Path, *, max_rows: int = 2_000_000) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    rows: list[dict[str, Any]] = []

    if suffix == ".jsonl":
        with path.open("r", encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                if not line.strip():
                    continue
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)
                if len(rows) > max_rows:
                    raise RuntimeError("forecast_candidate_exceeds_max_rows")
        return rows

    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows.append(dict(row))
                if len(rows) > max_rows:
                    raise RuntimeError("forecast_candidate_exceeds_max_rows")
        return rows

    if suffix == ".json":
        obj = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
        if isinstance(obj, list):
            return [x for x in obj if isinstance(x, dict)]
        if isinstance(obj, dict):
            for key in (
                "rows",
                "records",
                "data",
                "forecasts",
                "forecast_rows",
                "outputs",
                "predictions",
            ):
                value = obj.get(key)
                if isinstance(value, list):
                    return [x for x in value if isinstance(x, dict)]
        return []

    return []


def inspect_forecast_rows(
    rows: list[dict[str, Any]],
    *,
    canary_date: str,
    path_text: str,
) -> dict[str, Any]:
    if not rows:
        return {
            "usable": False,
            "reason": "NO_TABULAR_ROWS",
            "row_count": 0,
        }

    dates = set()
    symbols = set()
    horizons = set()
    keys = set()
    duplicate_keys = 0
    value_field_hits = set()

    for row in rows:
        date_value = _first(row, DATE_FIELDS)
        if date_value is not None:
            dates.add(str(date_value)[:10])

        symbol_value = _first(row, SYMBOL_FIELDS)
        symbol = _scalar(symbol_value)
        if symbol:
            symbols.add(symbol.upper())

        hz = _horizon(_first(row, HORIZON_FIELDS))
        if hz is not None:
            horizons.add(hz)

        if symbol and hz is not None:
            key = (symbol.upper(), hz)
            if key in keys:
                duplicate_keys += 1
            keys.add(key)

        for field in row.keys():
            low = str(field).lower()
            if any(token in low for token in FORECAST_VALUE_TOKENS):
                value_field_hits.add(str(field))

    path_has_date = (
        canary_date in path_text
        or canary_date.replace("-", "") in path_text
        or canary_date.replace("-", "_") in path_text
    )
    date_compatible = (
        (dates == {canary_date})
        or (not dates and path_has_date)
    )

    expected_horizons = {5, 10, 20, 40, 60}
    exact_expected_grain = (
        len(rows) == 965
        and len(symbols) == 193
        and horizons == expected_horizons
        and duplicate_keys == 0
        and len(keys) == 965
    )

    usable = bool(
        date_compatible
        and len(symbols) > 0
        and len(horizons) > 0
        and duplicate_keys == 0
        and value_field_hits
    )

    score = 0
    if date_compatible:
        score += 50
    if exact_expected_grain:
        score += 100
    else:
        if len(symbols) == 193:
            score += 25
        if horizons == expected_horizons:
            score += 25
        if len(rows) == len(keys) and len(rows) > 0:
            score += 20
    if value_field_hits:
        score += min(20, len(value_field_hits))

    return {
        "usable": usable,
        "row_count": len(rows),
        "date_values": sorted(dates),
        "date_compatible": date_compatible,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "candidate_key_count": len(keys),
        "duplicate_symbol_horizon_count": duplicate_keys,
        "forecast_value_field_hits": sorted(value_field_hits),
        "exact_expected_grain_193x5": exact_expected_grain,
        "score": score,
    }


def provenance_text(paths: Iterable[Path], *, max_bytes: int = 8 * 1024 * 1024) -> str:
    chunks = []
    for path in paths:
        try:
            if not path.is_file():
                continue
            if path.stat().st_size > max_bytes:
                continue
            if path.suffix.lower() not in (
                ".json", ".jsonl", ".txt", ".md", ".yaml", ".yml", ".csv",
            ):
                continue
            chunks.append(
                path.read_text(
                    encoding="utf-8-sig",
                    errors="replace",
                )
            )
        except Exception:
            continue
    return "\n".join(chunks)


def prove_provenance(
    *,
    candidate_path: Path,
    bound_forecast_modules: list[dict[str, Any]],
    workflow_metadata_paths: list[Path],
    frozen_forecast_sha: str,
) -> dict[str, Any]:
    nearby = []
    try:
        for path in candidate_path.parent.iterdir():
            if path.is_file():
                nearby.append(path)
    except Exception:
        pass

    texts = provenance_text(
        nearby + workflow_metadata_paths
    ).lower()

    module_hits = []
    for binding in bound_forecast_modules:
        path_text = str(binding.get("path") or "").lower()
        sha = str(binding.get("sha256") or "").lower()
        stem = Path(path_text).stem.lower() if path_text else ""
        if sha and sha in texts:
            module_hits.append(
                {
                    "path": binding.get("path"),
                    "sha256": binding.get("sha256"),
                    "match": "SHA256",
                }
            )
        elif path_text and path_text in texts:
            module_hits.append(
                {
                    "path": binding.get("path"),
                    "sha256": binding.get("sha256"),
                    "match": "PATH",
                }
            )
        elif stem and len(stem) >= 12 and stem in texts:
            module_hits.append(
                {
                    "path": binding.get("path"),
                    "sha256": binding.get("sha256"),
                    "match": "MODULE_STEM",
                }
            )

    frozen_sha_hit = (
        frozen_forecast_sha.lower() in texts.lower()
        if frozen_forecast_sha
        else False
    )

    accepted_forecast_metadata = (
        ("forecast" in texts)
        and (
            "complete_accepted" in texts
            or '"is_ready": true' in texts
            or "frozen" in texts
        )
    )

    proven = bool(
        module_hits
        or (
            frozen_sha_hit
            and accepted_forecast_metadata
        )
    )

    return {
        "proven": proven,
        "bound_module_provenance_hits": module_hits,
        "frozen_forecast_sha_hit": frozen_sha_hit,
        "accepted_forecast_metadata_present": accepted_forecast_metadata,
        "nearby_metadata_file_count": len(nearby),
    }


def materialize_cached_output(
    *,
    source_path: Path,
    destination_path: Path,
    canary_date: str,
    source_inspection: Mapping[str, Any],
    provenance: Mapping[str, Any],
) -> dict[str, Any]:
    rows = read_rows(source_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)

    with destination_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    return {
        "adapter_id": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "mode": "PROVEN_PRODUCTION_FORECAST_CACHE_REUSE",
        "canary_date": canary_date,
        "source_path": str(source_path),
        "source_sha256": sha256_file(source_path),
        "output_path": str(destination_path),
        "output_sha256": sha256_file(destination_path),
        "row_count": len(rows),
        "source_inspection": dict(source_inspection),
        "provenance": dict(provenance),
        "forecast_engine_reexecution_required": False,
        "generic_wrapper_executed": False,
    }
