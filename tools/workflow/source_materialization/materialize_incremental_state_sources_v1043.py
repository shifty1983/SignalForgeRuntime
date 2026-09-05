from __future__ import annotations

import argparse
import inspect
import io
import json
import math
import os
import re
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import zstandard as zstd

VERSION = "1.0.43"
STAGE_ID = "00D"
START_DATE = "2026-08-25"
END_DATE = "2026-08-27"
TARGET_MONTH = END_DATE[:7]
FRED_STABLE_PARITY_MONTHS = 18
TARGET_DATES = ("2026-08-25", "2026-08-26", "2026-08-27")
RESEARCH_SYMBOL_COUNT = 193
EXCLUDED_SYMBOLS = {"GLDM"}
HISTORICAL_DATE_COUNT = 1314
FINAL_DATE_COUNT = 1317

FRED_PARENT_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_support/fred_regime/fred_regime_pipeline/"
    "signalforge_fred_regime_pipeline.json"
)
FRED_AUTH_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_raw/fred_data/fred_point_in_time_authority_v100"
)
FRED_OUT_REL = Path(
    "artifacts/current_run/00_sources/fred/"
    "signalforge_fred_regime_pipeline.json"
)

MARKET_PARENT_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_raw/market_price/"
    "signalforge_qc_replay_market_price_behavior_input.json"
)
MARKET_AUTH_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_raw/market_price/market_price_incremental_authority_v100"
)
MARKET_OUT_REL = Path(
    "artifacts/current_run/00_sources/market_price/"
    "signalforge_qc_replay_market_price_behavior_input.json"
)

REPORT_DIR_REL = Path(
    "artifacts/current_run/00_sources/compatibility_materialization_v1043"
)
SUMMARY_REL = REPORT_DIR_REL / "signalforge_incremental_compatibility_materialization_v1043_summary.json"

WORKFLOW_CONTRACT_REL = Path("workflow/current/workflow_contract.json")
WORKFLOW_LEDGER_REL = Path("workflow/current/workflow_ledger.md")
RUN_MANIFEST_REL = Path("artifacts/current_run/workflow_manifest.json")

DRIFT_FILES = (
    Path("workflow/current/historical_canonical_rebuild_tracker_v100.json"),
    Path("workflow/current/historical_canonical_rebuild_tracker_v100.md"),
    Path("workflow/current/source_materialization_reconciliation_v100.json"),
    Path("workflow/current/source_materialization_reconciliation_v100.md"),
)

FRED_SERIES = (
    "ANFCI",
    "BAMLH0A0HYM2",
    "CPIAUCSL",
    "CPILFESL",
    "DGS10",
    "DGS2",
    "FEDFUNDS",
    "GDPC1",
    "INDPRO",
    "M2SL",
    "NFCI",
    "PAYEMS",
    "PCEPI",
    "PCEPILFE",
    "RESBALNS",
    "T10Y2Y",
    "USREC",
    "VIXCLS",
    "W875RX1",
    "WALCL",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".next")
    tmp.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".next")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def read_zst_json(path: Path) -> Any:
    dctx = zstd.ZstdDecompressor()
    with path.open("rb") as raw, dctx.stream_reader(raw) as reader:
        text = io.TextIOWrapper(reader, encoding="utf-8")
        return json.load(text)


def iter_zst_jsonl(path: Path):
    dctx = zstd.ZstdDecompressor()
    with path.open("rb") as raw, dctx.stream_reader(raw) as reader:
        buf = io.BufferedReader(reader, 1024 * 1024)
        while True:
            line = buf.readline()
            if not line:
                break
            if line.strip():
                yield json.loads(line)


def num(value: Any) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value if math.isfinite(float(value)) else None
    s = str(value).strip()
    if s in {"", ".", "NaN", "nan", "None", "null"}:
        return None
    try:
        x = float(s)
    except Exception:
        return None
    if not math.isfinite(x):
        return None
    if x.is_integer():
        return int(x)
    return x


def observation_date(obs: dict[str, Any]) -> str:
    for key in ("date", "observation_date", "period", "timestamp"):
        value = obs.get(key)
        if value:
            return str(value)[:10]
    return ""


def observation_value(obs: dict[str, Any]) -> float | int | None:
    for key in ("value", "observation_value"):
        if key in obs:
            return num(obs.get(key))
    return None


def latest_numeric_observation(
    observations: list[Any],
    *,
    decision_date: str,
) -> tuple[str | None, float | int | None]:
    best_date = None
    best_value = None
    for raw in observations:
        if not isinstance(raw, dict):
            continue
        d = observation_date(raw)
        if not d or d > decision_date:
            continue
        value = observation_value(raw)
        if value is None:
            continue
        if best_date is None or d > best_date:
            best_date = d
            best_value = value
    return best_date, best_value


def fred_parent_complete_macro_rows(
    parent: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = parent.get("regime_rows")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("FRED historical parent has no regime_rows.")

    complete = []
    sparse = []

    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise RuntimeError(f"FRED parent regime_rows[{i}] is not an object.")
        d = str(row.get("date") or "")[:10]
        values = row.get("source_series_values")
        if not d or not isinstance(values, dict):
            sparse.append({
                "index": i,
                "date": d or None,
                "reason": "missing_date_or_source_series_values",
            })
            continue

        macro = {"date": d}
        missing = []
        for series in FRED_SERIES:
            value = num(values.get(series))
            if value is None:
                missing.append(series)
            else:
                macro[series] = value

        if missing:
            sparse.append({
                "index": i,
                "date": d,
                "missing_series": missing,
            })
            continue

        complete.append(macro)

    complete.sort(key=lambda r: r["date"])

    if not complete:
        raise RuntimeError(
            "FRED parent has no regime rows with a complete 20-series "
            "source_series_values surface."
        )

    if complete[-1]["date"] != "2026-08-24":
        raise RuntimeError(
            "Latest complete FRED parent macro row is not the accepted "
            f"terminal date: {complete[-1]['date']}"
        )

    # This replay is intentionally a tail reconstruction. We need enough
    # complete accepted history to cover every finite window in the frozen
    # regime producer (periods=3, inflation_yoy_periods=12) with a large
    # safety margin. Reject a suspiciously short complete tail rather than
    # infer through sparse warm-up history.
    if len(complete) < 24:
        raise RuntimeError(
            f"FRED complete macro tail is unexpectedly short: {len(complete)} rows"
        )

    return complete, {
        "parent_regime_row_count": len(rows),
        "complete_macro_row_count": len(complete),
        "sparse_warmup_row_count": len(sparse),
        "complete_macro_min_date": complete[0]["date"],
        "complete_macro_max_date": complete[-1]["date"],
        "sparse_warmup_sample": sparse[:10],
    }



def wide_macro_rows_to_native_fred_rows(
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        d = str(row.get("date") or "")[:10]
        if not d:
            raise RuntimeError("Complete FRED macro row has no date.")
        for series in FRED_SERIES:
            value = num(row.get(series))
            if value is None:
                raise RuntimeError(
                    f"Complete FRED macro row {d} lost numeric series {series}."
                )
            out.append({
                "date": d,
                "series_id": series,
                "value": value,
                "source": "fred",
            })
    return out


def decision_snapshots_to_native_fred_rows(
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    # Each PIT decision date is represented as a full long-form snapshot.
    # The existing source builder will forward-fill and collapse these to the
    # latest snapshot within the calendar month.
    return wide_macro_rows_to_native_fred_rows(rows)


def fred_snapshot_path(authority: Path, d: str) -> Path:
    year, month, _ = d.split("-")
    return authority / "snapshots" / f"year={year}" / f"month={month}" / f"{d}.json.zst"


def build_fred_macro_extension(
    authority: Path,
    parent_macro_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    prior = {
        k: v
        for k, v in parent_macro_rows[-1].items()
        if k != "date"
    }
    extension = []
    snapshot_evidence = []

    for d in TARGET_DATES:
        path = fred_snapshot_path(authority, d)
        if not path.is_file():
            raise RuntimeError(f"Missing FRED PIT snapshot: {path}")

        snapshot = read_zst_json(path)
        if not isinstance(snapshot, dict):
            raise RuntimeError(f"FRED snapshot is not an object: {path}")
        if str(snapshot.get("decision_date") or "")[:10] != d:
            raise RuntimeError(
                f"FRED snapshot decision date mismatch: {path} "
                f"{snapshot.get('decision_date')!r} != {d}"
            )

        series_obj = snapshot.get("series")
        if not isinstance(series_obj, dict):
            raise RuntimeError(f"FRED snapshot has no series object: {path}")

        missing_keys = [s for s in FRED_SERIES if s not in series_obj]
        if missing_keys:
            raise RuntimeError(
                f"FRED snapshot {d} missing series containers: {missing_keys}"
            )

        row = {"date": d}
        updates = {}
        carried = []

        for series in FRED_SERIES:
            container = series_obj.get(series)
            if not isinstance(container, dict):
                raise RuntimeError(
                    f"FRED snapshot {d} series {series} container is not an object."
                )
            observations = container.get("observations")
            if not isinstance(observations, list):
                raise RuntimeError(
                    f"FRED snapshot {d} series {series} observations is not a list."
                )

            obs_date, value = latest_numeric_observation(
                observations,
                decision_date=d,
            )
            if value is None:
                if series not in prior:
                    raise RuntimeError(
                        f"FRED snapshot {d} series {series} has no numeric "
                        "observation and no prior accepted value."
                    )
                value = prior[series]
                carried.append(series)
            else:
                updates[series] = {
                    "observation_date": obs_date,
                    "value": value,
                }

            row[series] = value

        prior = {k: v for k, v in row.items() if k != "date"}
        extension.append(row)
        snapshot_evidence.append({
            "decision_date": d,
            "snapshot": str(path),
            "series_container_count": len(series_obj),
            "numeric_updates": updates,
            "carried_forward_series": carried,
        })

    return extension, snapshot_evidence


def import_fred_core(repo: Path):
    src = repo / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from signalforge.engines.regime.fred_pipeline import (
        build_signalforge_fred_regime_pipeline,
    )
    return build_signalforge_fred_regime_pipeline


def regime_rows_by_date(obj: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = obj.get("regime_rows")
    if not isinstance(rows, list):
        raise RuntimeError("FRED pipeline result has no regime_rows list.")
    out = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        d = str(row.get("date") or "")[:10]
        if d:
            if d in out:
                raise RuntimeError(f"Duplicate FRED regime row date: {d}")
            out[d] = row
    return out


def materialize_fred(
    *,
    repo: Path,
    parent_path: Path,
    authority: Path,
    output_path: Path,
) -> dict[str, Any]:
    parent = read_json(parent_path)
    if not isinstance(parent, dict):
        raise RuntimeError("FRED historical parent is not a JSON object.")

    parent_rows = regime_rows_by_date(parent)
    if not parent_rows:
        raise RuntimeError("FRED historical parent has no regime rows.")
    parent_terminal = max(parent_rows)
    if parent_terminal != "2026-08-24":
        raise RuntimeError(
            "FRED historical parent terminal date changed unexpectedly: "
            f"{parent_terminal}"
        )

    macro_rows, macro_evidence = fred_parent_complete_macro_rows(parent)

    # Build the three PIT decision-date full snapshots from the accepted tail
    # plus the exact acquired snapshots.
    decision_rows, snapshot_evidence = build_fred_macro_extension(
        authority,
        macro_rows,
    )

    # Native source-builder contract:
    #   date + series_id + numeric value
    # The accepted complete macro snapshots are converted to long rows, then
    # the new PIT decision-date snapshots are appended in the same contract.
    long_history = wide_macro_rows_to_native_fred_rows(macro_rows)
    long_increment = decision_snapshots_to_native_fred_rows(decision_rows)
    native_rows = long_history + long_increment

    build_core = import_fred_core(repo)
    replay = build_core(
        {"fred_rows": native_rows},
        periods=3,
        inflation_yoy_periods=12,
    )

    if not isinstance(replay, dict):
        raise RuntimeError(
            f"FRED core returned {type(replay).__name__}, expected dict."
        )
    if replay.get("status") == "blocked":
        raise RuntimeError(
            f"FRED core blocked: "
            f"{replay.get('blocked_reasons') or replay.get('blockers')}"
        )

    replay_rows = regime_rows_by_date(replay)
    if not replay_rows:
        raise RuntimeError("FRED native tail replay produced no regime rows.")

    replay_terminal = max(replay_rows)
    if replay_terminal != END_DATE:
        raise RuntimeError(
            f"FRED native tail replay terminal date {replay_terminal} != {END_DATE}"
        )

    # The builder keeps one latest snapshot per calendar month. The accepted
    # parent ends on 2026-08-24; the new PIT rows therefore replace the August
    # 2026 monthly surface with a terminal 2026-08-27 row rather than append
    # three independent monthly regime rows.
    replay_target_month_dates = sorted(
        d for d in replay_rows
        if d[:7] == TARGET_MONTH
    )
    if replay_target_month_dates != [END_DATE]:
        raise RuntimeError(
            "FRED target-month collapse is not the expected single latest "
            f"snapshot. dates={replay_target_month_dates}"
        )

    # Exact recent overlap parity is checked only on months strictly before
    # the refreshed target month. The August row is expected to be replaced.
    overlap_dates = sorted(
        d for d in replay_rows
        if d in parent_rows and d[:7] < TARGET_MONTH
    )
    if not overlap_dates:
        raise RuntimeError(
            "FRED native tail replay has no pre-target-month overlap with "
            "the accepted parent."
        )

    # Acceptance parity is intentionally bounded to the immediately
    # preceding stable monthly surfaces. The frozen producer's longest finite
    # dependency is inflation_yoy_periods=12; an 18-month exact-parity window
    # gives six additional months of cushion without reaching into the
    # reconstruction boundary of the accepted complete-macro tail.
    if len(overlap_dates) < FRED_STABLE_PARITY_MONTHS:
        raise RuntimeError(
            "FRED native tail replay has insufficient stable overlap for "
            f"{FRED_STABLE_PARITY_MONTHS}-month parity: "
            f"available={len(overlap_dates)}"
        )

    parity_dates = overlap_dates[-FRED_STABLE_PARITY_MONTHS:]
    mismatches = [
        d for d in parity_dates
        if replay_rows[d] != parent_rows[d]
    ]
    if mismatches:
        raise RuntimeError(
            "FRED native tail replay does not reproduce the accepted stable "
            f"{FRED_STABLE_PARITY_MONTHS}-month pre-August window. "
            f"mismatch_count={len(mismatches)} sample={mismatches[:10]}"
        )

    # Preserve every accepted historical parent row prior to August exactly.
    # Replace only the current August monthly surface with the new 08/27 row.
    preserved_parent_dates = sorted(
        d for d in parent_rows
        if d[:7] < TARGET_MONTH
    )
    replaced_parent_dates = sorted(
        d for d in parent_rows
        if d[:7] == TARGET_MONTH
    )
    if replaced_parent_dates != [parent_terminal]:
        raise RuntimeError(
            "Accepted FRED parent target-month surface changed unexpectedly: "
            f"{replaced_parent_dates}"
        )

    final_regime_rows = [
        parent_rows[d]
        for d in preserved_parent_dates
    ] + [
        replay_rows[END_DATE]
    ]

    result = dict(replay)
    result["regime_rows"] = final_regime_rows

    # Preserve parent-only metadata fields while keeping refreshed replay
    # current/latest metadata authoritative.
    for key, value in parent.items():
        if key not in result and key != "regime_rows":
            result[key] = value

    final_rows = regime_rows_by_date(result)

    for d in preserved_parent_dates:
        if final_rows.get(d) != parent_rows[d]:
            raise RuntimeError(
                f"FRED accepted pre-target-month row changed during splice: {d}"
            )

    if max(final_rows) != END_DATE:
        raise RuntimeError(
            f"FRED materialized terminal date {max(final_rows)} != {END_DATE}"
        )
    if any(d[:7] == TARGET_MONTH and d != END_DATE for d in final_rows):
        raise RuntimeError(
            "FRED materialized output retained a stale target-month row."
        )

    atomic_json(output_path, result)

    # Physical read-back verification.
    physical = read_json(output_path)
    physical_rows = regime_rows_by_date(physical)
    for d in preserved_parent_dates:
        if physical_rows.get(d) != parent_rows[d]:
            raise RuntimeError(
                f"Physical FRED output changed accepted pre-August row: {d}"
            )
    if max(physical_rows) != END_DATE:
        raise RuntimeError(
            f"Physical FRED output terminal date {max(physical_rows)} != {END_DATE}"
        )

    return {
        "historical_parent_regime_row_count": len(parent_rows),
        "materialized_regime_row_count": len(physical_rows),
        "accepted_pre_target_month_rows_preserved_exactly": True,
        "replaced_parent_target_month_dates": replaced_parent_dates,
        "new_target_month_date": END_DATE,
        "native_long_history_row_count": len(long_history),
        "native_long_increment_row_count": len(long_increment),
        "native_long_increment_expected": len(TARGET_DATES) * len(FRED_SERIES),
        "tail_replay_parity_date_count": len(parity_dates),
        "tail_replay_parity_mismatch_count": 0,
        "tail_replay_parity_range": [
            parity_dates[0],
            parity_dates[-1],
        ],
        "tail_replay_parity_policy": (
            "exact parity across the most recent 18 pre-target-month monthly "
            "surfaces; frozen maximum lookback is 12 months"
        ),
        "macro_tail": macro_evidence,
        "target_month_semantics": (
            "existing monthly FRED source builder retains the latest "
            "snapshot in the month; 2026-08-24 is replaced by 2026-08-27"
        ),
        "terminal_date": max(physical_rows),
        "snapshot_evidence": snapshot_evidence,
        "output": str(output_path),
    }


def import_market_extractor(repo: Path):
    src = repo / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    import signalforge.data.asset_behavior_daily_refresh as mod
    fn = getattr(mod, "_extract_price_rows", None)
    if not callable(fn):
        raise RuntimeError(
            "Existing Market compatibility parser _extract_price_rows is missing."
        )
    return mod, fn


def call_market_extractor(fn, payload: Any) -> list[dict[str, Any]]:
    sig = inspect.signature(fn)
    required = [
        p for p in sig.parameters.values()
        if p.default is inspect._empty
        and p.kind in (
            p.POSITIONAL_ONLY,
            p.POSITIONAL_OR_KEYWORD,
        )
    ]
    if len(required) != 1:
        raise RuntimeError(
            "Existing Market _extract_price_rows interface changed; "
            f"signature={sig}"
        )
    value = fn(payload)
    if isinstance(value, list) and all(isinstance(x, dict) for x in value):
        return value
    if isinstance(value, tuple):
        for item in value:
            if isinstance(item, list) and all(isinstance(x, dict) for x in item):
                return item
    raise RuntimeError(
        "Existing Market _extract_price_rows returned unsupported shape: "
        f"{type(value).__name__}"
    )


def market_identity(row: dict[str, Any]) -> tuple[str, str]:
    symbol = str(
        row.get("symbol")
        or row.get("underlying_symbol")
        or ""
    ).strip().upper()
    d = str(
        row.get("date")
        or row.get("quote_date")
        or row.get("market_date")
        or ""
    )[:10]
    if not symbol or not d:
        raise RuntimeError(
            f"Market row has no symbol/date identity: keys={sorted(row.keys())}"
        )
    return symbol, d


def read_market_increment(
    authority: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = []
    shard_paths = sorted(
        authority.glob("raw/symbol=*/year=2026/q=3.ndjson.zst")
    )
    if not shard_paths:
        raise RuntimeError(
            f"No 2026Q3 Market incremental shards found under {authority}"
        )

    per_date = Counter()
    per_symbol = Counter()
    duplicates = []
    seen = set()

    for path in shard_paths:
        for row in iter_zst_jsonl(path):
            if not isinstance(row, dict):
                raise RuntimeError(f"Market shard row is not an object: {path}")
            symbol, d = market_identity(row)
            if d not in TARGET_DATES:
                continue
            key = (symbol, d)
            if key in seen:
                duplicates.append(key)
                continue
            seen.add(key)
            rows.append(dict(row))
            per_date[d] += 1
            per_symbol[symbol] += 1

    if duplicates:
        raise RuntimeError(
            f"Market incremental authority has duplicate symbol/date rows: {duplicates[:10]}"
        )

    if len(rows) != 579:
        raise RuntimeError(
            f"Market incremental row count {len(rows)} != 579 "
            "(193 symbols x 3 sessions)."
        )
    for d in TARGET_DATES:
        if per_date[d] != 193:
            raise RuntimeError(
                f"Market incremental date {d} has {per_date[d]} rows != 193"
            )
    bad_symbols = [
        symbol for symbol, count in per_symbol.items()
        if count != len(TARGET_DATES)
    ]
    if bad_symbols or len(per_symbol) != 193:
        raise RuntimeError(
            "Market incremental symbol coverage is not 193 x 3. "
            f"symbols={len(per_symbol)} bad={bad_symbols[:10]}"
        )

    rows.sort(key=lambda r: market_identity(r))
    return rows, {
        "incremental_row_count": len(rows),
        "incremental_symbol_count": len(per_symbol),
        "incremental_date_counts": dict(sorted(per_date.items())),
        "incremental_dates": list(TARGET_DATES),
        "shard_count": len(shard_paths),
    }


def select_market_output_shape(
    mod,
    extractor,
    rows: list[dict[str, Any]],
) -> tuple[dict[str, Any], str]:
    keys = list(getattr(mod, "_PRICE_ROW_KEYS", ()))
    candidates = []
    for key in keys:
        if isinstance(key, str) and key:
            candidates.append(key)
    for key in ("normalized_payloads", "rows", "market_price_rows", "price_rows"):
        if key not in candidates:
            candidates.append(key)

    expected = {
        market_identity(row)
        for row in rows
    }

    errors = []
    for key in candidates:
        payload = {
            "artifact_type": "signalforge_qc_replay_market_price_behavior_input",
            "schema_version": "signalforge_incremental_compatibility_materialization.v1",
            "materialized_through": END_DATE,
            key: rows,
        }
        try:
            parsed = call_market_extractor(extractor, payload)
        except Exception as exc:
            errors.append((key, f"{type(exc).__name__}: {exc}"))
            continue
        parsed_keys = {
            market_identity(row)
            for row in parsed
        }
        if parsed_keys == expected and len(parsed) == len(rows):
            return payload, key
        errors.append(
            (key, f"roundtrip rows={len(parsed)} keys={len(parsed_keys)} "
                  f"expected={len(rows)}")
        )

    raise RuntimeError(
        "Could not select a compatibility output container accepted by the "
        f"existing Market parser. attempts={errors}"
    )


def materialize_market(
    *,
    repo: Path,
    parent_path: Path,
    authority: Path,
    output_path: Path,
) -> dict[str, Any]:
    mod, extractor = import_market_extractor(repo)
    parent_payload = read_json(parent_path)
    parent_rows = call_market_extractor(extractor, parent_payload)

    raw_parent_by_key = {}
    for row in parent_rows:
        key = market_identity(row)
        if key in raw_parent_by_key:
            raise RuntimeError(f"Market historical parent duplicate key: {key}")
        raw_parent_by_key[key] = dict(row)

    raw_parent_dates = sorted({d for _, d in raw_parent_by_key})
    if not raw_parent_dates or raw_parent_dates[-1] != "2026-08-24":
        raise RuntimeError(
            "Market historical parent terminal date changed unexpectedly: "
            f"{raw_parent_dates[-1] if raw_parent_dates else None}"
        )
    if len(raw_parent_dates) != HISTORICAL_DATE_COUNT:
        raise RuntimeError(
            f"Market historical parent date count {len(raw_parent_dates)} "
            f"!= {HISTORICAL_DATE_COUNT}"
        )

    excluded_rows = {
        key: row
        for key, row in raw_parent_by_key.items()
        if key[0] in EXCLUDED_SYMBOLS
    }
    parent_by_key = {
        key: row
        for key, row in raw_parent_by_key.items()
        if key[0] not in EXCLUDED_SYMBOLS
    }

    excluded_by_date = Counter(d for _, d in excluded_rows)

    # Historical Market availability is preserved exactly. The locked
    # research universe is a symbol-membership contract, not a claim that
    # every symbol must have a physical bar on every historical session.
    parent_date_counts = Counter(d for _, d in parent_by_key)
    parent_symbols = {symbol for symbol, _ in parent_by_key}

    if parent_symbols & EXCLUDED_SYMBOLS:
        raise RuntimeError(
            f"Excluded symbols remain after historical filter: "
            f"{sorted(parent_symbols & EXCLUDED_SYMBOLS)}"
        )

    incremental_rows, incremental_evidence = read_market_increment(authority)
    incremental_symbols = {market_identity(row)[0] for row in incremental_rows}

    if incremental_symbols & EXCLUDED_SYMBOLS:
        raise RuntimeError(
            f"Excluded symbols found in incremental Market authority rows: "
            f"{sorted(incremental_symbols & EXCLUDED_SYMBOLS)}"
        )
    if len(incremental_symbols) != RESEARCH_SYMBOL_COUNT:
        raise RuntimeError(
            f"Incremental Market authority has {len(incremental_symbols)} "
            f"symbols != locked research universe {RESEARCH_SYMBOL_COUNT}"
        )

    # The incremental authority is the current certified 193-symbol membership
    # surface. Every retained historical symbol must belong to that set. A
    # symbol can legitimately be absent on individual historical dates.
    unknown_historical_symbols = sorted(parent_symbols - incremental_symbols)
    if unknown_historical_symbols:
        raise RuntimeError(
            "Historical Market parent contains symbols outside the locked "
            f"193-symbol research universe after GLDM exclusion: "
            f"{unknown_historical_symbols}"
        )

    combined = dict(parent_by_key)
    overlap = []
    for row in incremental_rows:
        key = market_identity(row)
        if key in combined:
            overlap.append(key)
        combined[key] = dict(row)

    if overlap:
        raise RuntimeError(
            "Market incremental rows overlap the accepted historical parent: "
            f"{overlap[:10]}"
        )

    combined_rows = [
        combined[key]
        for key in sorted(combined, key=lambda x: (x[1], x[0]))
    ]

    payload, output_key = select_market_output_shape(
        mod,
        extractor,
        combined_rows,
    )

    # Validate in-memory using the exact existing downstream parser before
    # writing the source contract.
    parsed = call_market_extractor(extractor, payload)
    parsed_keys = [market_identity(row) for row in parsed]
    if len(parsed_keys) != len(set(parsed_keys)):
        raise RuntimeError(
            "Materialized Market compatibility payload has duplicate symbol/date keys."
        )

    final_dates = sorted({d for _, d in parsed_keys})
    if final_dates[-1] != END_DATE:
        raise RuntimeError(
            f"Market materialized terminal date {final_dates[-1]} != {END_DATE}"
        )
    if len(final_dates) != FINAL_DATE_COUNT:
        raise RuntimeError(
            f"Market materialized date count {len(final_dates)} "
            f"!= {FINAL_DATE_COUNT}"
        )

    final_date_counts = Counter(d for _, d in parsed_keys)
    final_symbols = {symbol for symbol, _ in parsed_keys}

    if final_symbols != incremental_symbols:
        missing = sorted(incremental_symbols - final_symbols)
        extra = sorted(final_symbols - incremental_symbols)
        raise RuntimeError(
            "Materialized Market source symbol membership does not match the "
            f"locked 193-symbol universe. missing={missing} extra={extra}"
        )
    if final_symbols & EXCLUDED_SYMBOLS:
        raise RuntimeError(
            f"Excluded symbols remain in materialized Market source: "
            f"{sorted(final_symbols & EXCLUDED_SYMBOLS)}"
        )

    final_target_counts = Counter(
        d for _, d in parsed_keys
        if d in TARGET_DATES
    )
    for d in TARGET_DATES:
        if final_target_counts[d] != RESEARCH_SYMBOL_COUNT:
            raise RuntimeError(
                f"New Market date {d} has {final_target_counts[d]} rows "
                f"!= {RESEARCH_SYMBOL_COUNT}"
            )

    # Historical incompleteness is evidence, not a blocker. Record the exact
    # per-date deficits relative to the locked research membership.
    historical_deficits = {
        d: RESEARCH_SYMBOL_COUNT - parent_date_counts[d]
        for d in raw_parent_dates
        if parent_date_counts[d] < RESEARCH_SYMBOL_COUNT
    }
    historical_excesses = {
        d: parent_date_counts[d] - RESEARCH_SYMBOL_COUNT
        for d in raw_parent_dates
        if parent_date_counts[d] > RESEARCH_SYMBOL_COUNT
    }
    if historical_excesses:
        raise RuntimeError(
            "Historical Market parent has more than the locked research "
            f"symbol count on some dates after GLDM exclusion: "
            f"{list(historical_excesses.items())[:10]}"
        )

    expected_total_rows = len(parent_by_key) + len(incremental_rows)
    if len(parsed_keys) != expected_total_rows:
        raise RuntimeError(
            f"Materialized Market row accounting mismatch: "
            f"{len(parsed_keys)} != {len(parent_by_key)} + "
            f"{len(incremental_rows)}"
        )

    atomic_json(output_path, payload)

    # Physical read-back must round-trip through the existing parser too.
    physical_payload = read_json(output_path)
    physical_rows = call_market_extractor(extractor, physical_payload)
    physical_keys = {market_identity(row) for row in physical_rows}
    if physical_keys != set(parsed_keys):
        raise RuntimeError(
            "Physical Market compatibility source failed parser round-trip parity."
        )

    return {
        "raw_historical_parent_row_count": len(raw_parent_by_key),
        "historical_excluded_symbol_rows": len(excluded_rows),
        "historical_excluded_symbols": sorted(EXCLUDED_SYMBOLS),
        "historical_parent_row_count_after_research_universe_filter": len(parent_by_key),
        "historical_parent_symbol_count_after_filter": len(parent_symbols),
        "historical_parent_date_count": len(raw_parent_dates),
        "historical_parent_terminal_date": raw_parent_dates[-1],
        "historical_date_min_symbol_count_after_filter": min(parent_date_counts.values()),
        "historical_date_max_symbol_count_after_filter": max(parent_date_counts.values()),
        "historical_dates_with_symbol_deficits": historical_deficits,
        "historical_symbol_deficit_date_count": len(historical_deficits),
        "incremental": incremental_evidence,
        "materialized_row_count": len(physical_rows),
        "materialized_unique_symbol_date_count": len(physical_keys),
        "materialized_symbol_count": len({symbol for symbol, _ in physical_keys}),
        "materialized_date_count": len({d for _, d in physical_keys}),
        "terminal_date": max(d for _, d in physical_keys),
        "output_container_key": output_key,
        "target_date_counts": dict(sorted(final_target_counts.items())),
        "expected_row_count_from_preserved_history_plus_increment": expected_total_rows,
        "output": str(output_path),
    }


def append_ledger(repo: Path, summary: dict[str, Any]) -> None:
    ledger_path = repo / WORKFLOW_LEDGER_REL
    if not ledger_path.is_file():
        raise RuntimeError(f"Workflow ledger missing: {ledger_path}")

    marker = "<!-- SIGNALFORGE_INCREMENTAL_COMPATIBILITY_MATERIALIZATION_V1043_ACCEPTED -->"
    text = ledger_path.read_text(encoding="utf-8-sig", errors="replace")
    if marker in text:
        text = text.split(marker, 1)[0].rstrip() + "\n\n"

    block = f"""{marker}
## 2026-08-27 - 00D Incremental compatibility materialization v1.0.43 accepted

Status: READY

Decision: INCREMENTAL_STATE_COMPATIBILITY_SOURCES_READY

Purpose:
- Preserve accepted historical values through 2026-08-24 for the locked 193-symbol research universe.
- Materialize the already-acquired 2026-08-25 through 2026-08-27 increments into the standard current-run source contracts consumed by the existing State workflow.
- This stage performs no provider acquisition and no State derivation.

FRED:
- Historical parent: `data\\canonical\\signalforge_pipeline\\00_qc_source_root\\source_support\\fred_regime\\fred_regime_pipeline\\signalforge_fred_regime_pipeline.json`
- PIT authority: `data\\canonical\\signalforge_pipeline\\00_qc_source_root\\source_raw\\fred_data\\fred_point_in_time_authority_v100`
- Output: `artifacts\\current_run\\00_sources\\fred\\signalforge_fred_regime_pipeline.json`
- Sparse early warm-up regime rows are preserved from the accepted parent and are not reconstructed
- Frozen-core stable 18-month pre-August overlap parity mismatches: 0
- Every accepted regime row before August 2026 is preserved exactly
- The accepted August 2026 monthly surface dated 2026-08-24 is replaced by the latest PIT monthly surface dated 2026-08-27
- Native FRED source-builder input uses long rows: date + series_id + numeric value
- Materialized terminal date: 2026-08-27
- New regime dates: {summary['fred']['new_regime_dates']}

Market Price:
- Historical parent: `data\\canonical\\signalforge_pipeline\\00_qc_source_root\\source_raw\\market_price\\signalforge_qc_replay_market_price_behavior_input.json`
- Incremental authority: `data\\canonical\\signalforge_pipeline\\00_qc_source_root\\source_raw\\market_price\\market_price_incremental_authority_v100`
- Output: `artifacts\\current_run\\00_sources\\market_price\\signalforge_qc_replay_market_price_behavior_input.json`
- GLDM is excluded wherever it exists in the historical parent
- Historical per-date source availability is preserved exactly; missing physical bars are not fabricated
- Incremental rows: 579 = 193 symbols x 3 sessions
- Materialized terminal date: 2026-08-27
- Duplicate symbol/date keys: 0

Canonical mutation: NONE

Next workflow boundary:
01A FRED Weekly refresh through 2026-08-27
+ 01B1 Market Asset Behavior refresh through 2026-08-27
-> 01B2 Full-calendar Regime Date Map
-> 01B3 Historical Asset Behavior
-> 01C Historical Option State
-> 01D Unified State Feature History
"""

    atomic_text(ledger_path, text.rstrip() + "\n\n" + block.rstrip() + "\n")


def update_contract(repo: Path, summary: dict[str, Any]) -> None:
    path = repo / WORKFLOW_CONTRACT_REL
    if not path.is_file():
        raise RuntimeError(f"Workflow contract missing: {path}")
    contract = read_json(path)
    if not isinstance(contract, dict):
        raise RuntimeError("workflow_contract.json is not an object.")

    contract["incremental_compatibility_materialization"] = {
        "stage_id": STAGE_ID,
        "version": VERSION,
        "state": "ready",
        "decision": "INCREMENTAL_STATE_COMPATIBILITY_SOURCES_READY",
        "coverage_through": END_DATE,
        "canonical_mutation": "NONE",
        "fred": {
            "historical_parent": str(FRED_PARENT_REL).replace("/", "\\"),
            "incremental_authority": str(FRED_AUTH_REL).replace("/", "\\"),
            "output": str(FRED_OUT_REL).replace("/", "\\"),
            "terminal_date": summary["fred"]["terminal_date"],
            "accepted_pre_target_month_rows_preserved_exactly": True,
            "target_month_replaced": "2026-08-24 -> 2026-08-27",
            "tail_replay_parity_mismatch_count": 0,
        },
        "market_price": {
            "historical_parent": str(MARKET_PARENT_REL).replace("/", "\\"),
            "incremental_authority": str(MARKET_AUTH_REL).replace("/", "\\"),
            "output": str(MARKET_OUT_REL).replace("/", "\\"),
            "terminal_date": summary["market_price"]["terminal_date"],
            "incremental_row_count": summary["market_price"]["incremental"]["incremental_row_count"],
        },
        "next_stage": "01A_and_01B1_refresh_through_2026_08_27",
        "updated_utc": utc_now(),
    }

    # Preserve all prior contract history, but make the actual active boundary
    # unambiguous.
    contract["next_stage"] = {
        "stage": "01A_and_01B1",
        "action": (
            "refresh FRED Weekly and Market Asset Behavior from accepted "
            "current-run compatibility sources through 2026-08-27"
        ),
    }

    atomic_json(path, contract)


def update_manifest(repo: Path, summary: dict[str, Any]) -> None:
    path = repo / RUN_MANIFEST_REL
    if path.is_file():
        manifest = read_json(path)
        if not isinstance(manifest, dict):
            manifest = {}
    else:
        manifest = {}

    manifest["source_compatibility_materialization"] = {
        "version": VERSION,
        "stage_id": STAGE_ID,
        "decision": "INCREMENTAL_STATE_COMPATIBILITY_SOURCES_READY",
        "coverage_through": END_DATE,
        "fred": {
            "path": str(FRED_OUT_REL).replace("/", "\\"),
            "terminal_date": summary["fred"]["terminal_date"],
        },
        "market_price": {
            "path": str(MARKET_OUT_REL).replace("/", "\\"),
            "terminal_date": summary["market_price"]["terminal_date"],
            "incremental_row_count": summary["market_price"]["incremental"]["incremental_row_count"],
        },
        "updated_utc": utc_now(),
    }
    manifest["next_stage"] = "01A_and_01B1_refresh_through_2026_08_27"
    atomic_json(path, manifest)


def cleanup_parallel_trackers(repo: Path) -> list[str]:
    removed = []
    for rel in DRIFT_FILES:
        path = repo / rel
        if path.exists():
            path.unlink()
            removed.append(str(rel).replace("\\", "/"))
    return removed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()

    fred_parent = repo / FRED_PARENT_REL
    fred_auth = repo / FRED_AUTH_REL
    fred_out = repo / FRED_OUT_REL
    market_parent = repo / MARKET_PARENT_REL
    market_auth = repo / MARKET_AUTH_REL
    market_out = repo / MARKET_OUT_REL
    report_dir = repo / REPORT_DIR_REL
    summary_path = repo / SUMMARY_REL

    print("\n--- 00D incremental compatibility materialization v1.0.43 ---", flush=True)
    print(f"repository root:        {repo}", flush=True)
    print("active workflow:        canonical rebuild tracked by workflow/current", flush=True)
    print("historical parents:     through 2026-08-24", flush=True)
    print("incremental coverage:   2026-08-25 .. 2026-08-27", flush=True)
    print("output coverage target: through 2026-08-27", flush=True)
    print("provider acquisition:   NOT RUN", flush=True)
    print("State derivation:        NOT RUN", flush=True)
    print("canonical mutation:      NONE", flush=True)

    required = (
        (fred_parent, "FRED historical parent"),
        (fred_auth, "FRED PIT authority"),
        (market_parent, "Market historical parent"),
        (market_auth, "Market incremental authority"),
        (repo / WORKFLOW_CONTRACT_REL, "workflow contract"),
        (repo / WORKFLOW_LEDGER_REL, "workflow ledger"),
    )
    blockers = [
        f"missing:{label}:{path}"
        for path, label in required
        if not path.exists()
    ]
    if blockers:
        for b in blockers:
            print(f"BLOCKER: {b}", flush=True)
        return 2

    report_dir.mkdir(parents=True, exist_ok=True)

    try:
        print("\n--- 00D.1 FRED PIT -> standard FRED regime compatibility source ---", flush=True)
        fred = materialize_fred(
            repo=repo,
            parent_path=fred_parent,
            authority=fred_auth,
            output_path=fred_out,
        )
        print(f"historical parent rows: {fred['historical_parent_regime_row_count']}", flush=True)
        print(f"materialized rows:      {fred['materialized_regime_row_count']}", flush=True)
        print(f"sparse warm-up rows:    {fred['macro_tail']['sparse_warmup_row_count']}", flush=True)
        print(f"complete macro tail:     {fred['macro_tail']['complete_macro_row_count']}", flush=True)
        print(f"tail parity dates:       {fred['tail_replay_parity_date_count']}", flush=True)
        print(f"tail parity mismatches:  {fred['tail_replay_parity_mismatch_count']}", flush=True)
        print(f"replaced August row:    {fred['replaced_parent_target_month_dates']}", flush=True)
        print(f"new August row:         {fred['new_target_month_date']}", flush=True)
        print(f"native increment rows:  {fred['native_long_increment_row_count']} / {fred['native_long_increment_expected']}", flush=True)
        print(f"terminal date:          {fred['terminal_date']}", flush=True)

        print("\n--- 00D.2 Market incremental authority -> standard Market compatibility source ---", flush=True)
        market = materialize_market(
            repo=repo,
            parent_path=market_parent,
            authority=market_auth,
            output_path=market_out,
        )
        print(f"raw historical rows:    {market['raw_historical_parent_row_count']:,}", flush=True)
        print(f"GLDM rows removed:       {market['historical_excluded_symbol_rows']:,}", flush=True)
        print(f"historical deficit dates:{market['historical_symbol_deficit_date_count']:,}", flush=True)
        print(f"historical min symbols:  {market['historical_date_min_symbol_count_after_filter']:,}", flush=True)
        print(f"historical max symbols:  {market['historical_date_max_symbol_count_after_filter']:,}", flush=True)
        print(f"research-history rows:   {market['historical_parent_row_count_after_research_universe_filter']:,}", flush=True)
        print(f"incremental rows:       {market['incremental']['incremental_row_count']:,}", flush=True)
        print(f"materialized rows:      {market['materialized_row_count']:,}", flush=True)
        print(f"materialized symbols:   {market['materialized_symbol_count']:,}", flush=True)
        print(f"materialized dates:     {market['materialized_date_count']:,}", flush=True)
        print(f"unique symbol/dates:    {market['materialized_unique_symbol_date_count']:,}", flush=True)
        print(f"target date counts:     {market['target_date_counts']}", flush=True)
        print(f"terminal date:          {market['terminal_date']}", flush=True)
        print(f"parser container:       {market['output_container_key']}", flush=True)

        summary = {
            "artifact_type": "signalforge_incremental_compatibility_materialization",
            "version": VERSION,
            "stage_id": STAGE_ID,
            "is_ready": True,
            "blocker_count": 0,
            "blockers": [],
            "historical_parent_through": "2026-08-24",
            "incremental_range": [START_DATE, END_DATE],
            "coverage_through": END_DATE,
            "provider_acquisition_run": False,
            "state_derivation_run": False,
            "canonical_mutation": "NONE",
            "fred": fred,
            "market_price": market,
            "decision": "INCREMENTAL_STATE_COMPATIBILITY_SOURCES_READY",
            "next_stage": "01A_and_01B1_refresh_through_2026_08_27",
            "created_utc": utc_now(),
        }
        atomic_json(summary_path, summary)

        append_ledger(repo, summary)
        update_contract(repo, summary)
        update_manifest(repo, summary)
        removed = cleanup_parallel_trackers(repo)

        # Update summary after tracker cleanup.
        summary["parallel_drift_trackers_removed"] = removed
        atomic_json(summary_path, summary)

        print("\n--- 00D compatibility materialization compact ---", flush=True)
        print("FRED staged source:       READY through 2026-08-27", flush=True)
        print("Market staged source:     READY through 2026-08-27", flush=True)
        print("FRED pre-August history:    PRESERVED EXACTLY", flush=True)
        print("FRED August monthly row:    2026-08-24 -> 2026-08-27", flush=True)
        print("FRED tail parity mismatch: 0", flush=True)
        print("Market research universe:  193 symbols", flush=True)
        print("GLDM historical rows cut:   1,314", flush=True)
        print("Market incremental rows:    579", flush=True)
        print(f"Market materialized rows:   {market['materialized_row_count']:,}", flush=True)
        print("provider acquisition:     NOT RUN", flush=True)
        print("State derivation:          NOT RUN", flush=True)
        print("canonical mutation:        NONE", flush=True)
        print("workflow contract updated: True", flush=True)
        print("workflow ledger updated:   True", flush=True)
        print("workflow manifest updated: True", flush=True)
        print(f"drift trackers removed:    {len(removed)}", flush=True)
        print("decision:                  INCREMENTAL_STATE_COMPATIBILITY_SOURCES_READY", flush=True)
        print("next stage:                01A_AND_01B1_REFRESH_THROUGH_2026_08_27", flush=True)
        print(f"summary:                   {summary_path}", flush=True)
        return 0

    except Exception as exc:
        failure = {
            "artifact_type": "signalforge_incremental_compatibility_materialization_failure",
            "version": VERSION,
            "stage_id": STAGE_ID,
            "is_ready": False,
            "error": f"{type(exc).__name__}: {exc}",
            "provider_acquisition_run": False,
            "state_derivation_run": False,
            "canonical_mutation": "NONE",
            "next_action": "REPAIR_ONLY_REPORTED_00D_BLOCKER",
            "created_utc": utc_now(),
        }
        failure_path = report_dir / "signalforge_incremental_compatibility_materialization_v1043_failure.json"
        atomic_json(failure_path, failure)
        print("\n--- 00D concrete blocker ---", flush=True)
        print(f"{type(exc).__name__}: {exc}", flush=True)
        print("provider acquisition: NOT RUN", flush=True)
        print("State derivation:      NOT RUN", flush=True)
        print("canonical mutation:    NONE", flush=True)
        print(f"failure:               {failure_path}", flush=True)
        print("next action:           REPAIR_ONLY_REPORTED_00D_BLOCKER", flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
