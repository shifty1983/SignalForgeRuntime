from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from signalforge.engines.alignment.historical_regime_asset_options_alignment_cli import (
    build_historical_regime_asset_options_alignment,
)

VERSION = "1.0.54"
ARTIFACT_TYPE = "signalforge_01D_current_unified_state_feature_history"
EXPECTED_SYMBOLS = 193
EXPECTED_DATES = 1317
EXPECTED_ASSET_ROWS = 254181
EXPECTED_OPTION_ROWS = 250239
EXPECTED_OUTPUT_ROWS = 250239
EXPECTED_MIN_DATE = "2021-06-01"
EXPECTED_MAX_DATE = "2026-08-27"
EXPECTED_MISSING_OPTION_PAIRS = EXPECTED_ASSET_ROWS - EXPECTED_OPTION_ROWS
HARD_FREE_GIB = 70.0

REL_REGIME = Path(
    "artifacts/current_run/01_state/regime_date_map/"
    "signalforge_historical_regime_date_map.json"
)
REL_OPTION = Path(
    "artifacts/current_run/01_state/option_behavior/"
    "signalforge_historical_option_behavior_state.jsonl"
)
REL_OUTPUT = Path("artifacts/current_run/01_state/unified_feature_history")


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return value


def scan_jsonl(path: Path) -> dict[str, Any]:
    rows = 0
    symbols: set[str] = set()
    dates: set[str] = set()
    duplicate_keys = 0
    seen: set[tuple[str, str]] = set()

    with path.open("r", encoding="utf-8-sig") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"malformed JSONL {path}:{line_no}: {exc}") from exc
            if not isinstance(item, dict):
                raise RuntimeError(f"non-object JSONL row {path}:{line_no}")

            symbol = str(
                item.get("symbol")
                or item.get("underlying_symbol")
                or item.get("asset_symbol")
                or ""
            ).strip().upper()
            date_text = str(
                item.get("quote_date")
                or item.get("decision_date")
                or item.get("date")
                or item.get("observation_date")
                or ""
            )[:10]

            if not symbol or len(date_text) != 10:
                raise RuntimeError(
                    f"missing symbol/date in {path}:{line_no}: "
                    f"symbol={symbol!r} date={date_text!r}"
                )

            rows += 1
            symbols.add(symbol)
            dates.add(date_text)
            key = (symbol, date_text)
            if key in seen:
                duplicate_keys += 1
            else:
                seen.add(key)

    return {
        "row_count": rows,
        "symbol_count": len(symbols),
        "symbols": sorted(symbols),
        "date_count": len(dates),
        "minimum_date": min(dates) if dates else None,
        "maximum_date": max(dates) if dates else None,
        "duplicate_symbol_date_count": duplicate_keys,
    }


def resolve_asset_rows(repo: Path) -> Path:
    state_root = repo / "artifacts/current_run/01_state"
    candidates = sorted(
        p
        for p in state_root.rglob("signalforge_historical_asset_behavior_rows.jsonl")
        if p.is_file()
    )
    if len(candidates) != 1:
        raise RuntimeError(
            "expected exactly one current-run historical asset behavior JSONL; "
            f"found {len(candidates)}: {[str(p) for p in candidates]}"
        )
    return candidates[0]


def engine_source_path() -> Path:
    import signalforge.engines.alignment.historical_regime_asset_options_alignment_cli as mod
    return Path(str(mod.__file__)).resolve()


def fingerprint_payload(
    regime: Path,
    asset: Path,
    option: Path,
    engine: Path,
) -> dict[str, Any]:
    return {
        "runtime_version": VERSION,
        "regime": {"path": str(regime), "sha256": sha256_file(regime)},
        "asset": {"path": str(asset), "sha256": sha256_file(asset)},
        "option": {"path": str(option), "sha256": sha256_file(option)},
        "engine": {"path": str(engine), "sha256": sha256_file(engine)},
        "semantic_contract": {
            "date_mode": "regime_map_dates",
            "explicit_symbol_universe": "all_current_01C_option_symbols",
            "symbol_policy": None,
            "universe_mode": "option_underlyings",
            "current_research_symbol_count": EXPECTED_SYMBOLS,
        },
    }


def fingerprint(payload: dict[str, Any]) -> str:
    raw = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def reusable(output_dir: Path, fp: str) -> bool:
    lock = output_dir / "01D_source_lock.json"
    summary = output_dir / "refresh_summary.json"
    rows = output_dir / "signalforge_historical_regime_asset_options_alignment_rows.jsonl"
    if not (lock.is_file() and summary.is_file() and rows.is_file()):
        return False
    try:
        lock_obj = read_json(lock)
        summary_obj = read_json(summary)
    except Exception:
        return False
    return (
        lock_obj.get("source_fingerprint") == fp
        and summary_obj.get("is_ready") is True
        and summary_obj.get("decision") == "UNIFIED_STATE_FEATURE_HISTORY_READY"
        and summary_obj.get("output_row_count") == EXPECTED_OUTPUT_ROWS
        and sha256_file(rows) == summary_obj.get("rows_sha256")
    )


def validate_native_summary(summary: dict[str, Any]) -> list[str]:
    blockers: list[str] = []

    if summary.get("status") == "blocked":
        blockers.append("native_alignment_status_blocked")
    if summary.get("is_ready") is False:
        blockers.append("native_alignment_not_ready")

    checks = [
        ("candidate_symbol_count", summary.get("candidate_symbol_count"), EXPECTED_SYMBOLS),
        ("target_date_count", summary.get("target_date_count"), EXPECTED_DATES),
        ("emitted_date_count", summary.get("emitted_date_count"), EXPECTED_DATES),
        ("input_asset_row_count", summary.get("input_asset_row_count"), EXPECTED_ASSET_ROWS),
        ("input_option_row_count", summary.get("input_option_row_count"), EXPECTED_OPTION_ROWS),
        (
            "historical_alignment_row_count",
            summary.get("historical_alignment_row_count"),
            EXPECTED_OUTPUT_ROWS,
        ),
        ("missing_regime_candidate_count", summary.get("missing_regime_candidate_count"), 0),
        ("missing_asset_candidate_count", summary.get("missing_asset_candidate_count"), 0),
        (
            "missing_option_candidate_count",
            summary.get("missing_option_candidate_count"),
            EXPECTED_MISSING_OPTION_PAIRS,
        ),
    ]
    for label, actual, expected in checks:
        if actual != expected:
            blockers.append(f"{label}:{actual!r}!={expected!r}")

    return blockers


def run(repo: Path) -> int:
    regime = repo / REL_REGIME
    option = repo / REL_OPTION
    asset = resolve_asset_rows(repo)
    output_dir = repo / REL_OUTPUT
    engine = engine_source_path()

    for p in (regime, asset, option, engine):
        if not p.is_file():
            raise RuntimeError(f"required input missing: {p}")

    print("\n--- run 01D current Unified State Feature History v1.0.54 ---")
    print(f"repository root:  {repo}")
    print(f"regime map:       {regime}")
    print(f"asset behavior:   {asset}")
    print(f"option state:     {option}")
    print(f"engine:           {engine}")
    print(f"output:           {output_dir}")
    print("date mode:        regime_map_dates")
    print("symbol universe:  explicit current 01C option symbols")
    print("symbol policy:    disabled")
    print("parallel workers: 1")
    print("reason:           ~250k-row deterministic join; no sharding benefit")
    print(f"hard disk floor:  {HARD_FREE_GIB:.2f} GiB")

    disk = free_gib(repo)
    print(f"free disk:        {disk:.2f} GiB")
    if disk < HARD_FREE_GIB:
        raise RuntimeError(
            f"disk safety stop: {disk:.2f} GiB < {HARD_FREE_GIB:.2f} GiB"
        )

    print("\n--- current accepted input preflight ---")
    asset_scan = scan_jsonl(asset)
    option_scan = scan_jsonl(option)

    print(
        f"Asset: rows={asset_scan['row_count']:,} "
        f"symbols={asset_scan['symbol_count']} dates={asset_scan['date_count']:,} "
        f"range={asset_scan['minimum_date']}..{asset_scan['maximum_date']} "
        f"dupes={asset_scan['duplicate_symbol_date_count']}"
    )
    print(
        f"Option: rows={option_scan['row_count']:,} "
        f"symbols={option_scan['symbol_count']} dates={option_scan['date_count']:,} "
        f"range={option_scan['minimum_date']}..{option_scan['maximum_date']} "
        f"dupes={option_scan['duplicate_symbol_date_count']}"
    )

    preflight_blockers: list[str] = []
    expected_scan = [
        ("asset_rows", asset_scan["row_count"], EXPECTED_ASSET_ROWS),
        ("asset_symbols", asset_scan["symbol_count"], EXPECTED_SYMBOLS),
        ("asset_dates", asset_scan["date_count"], EXPECTED_DATES),
        ("asset_min_date", asset_scan["minimum_date"], EXPECTED_MIN_DATE),
        ("asset_max_date", asset_scan["maximum_date"], EXPECTED_MAX_DATE),
        ("asset_duplicates", asset_scan["duplicate_symbol_date_count"], 0),
        ("option_rows", option_scan["row_count"], EXPECTED_OPTION_ROWS),
        ("option_symbols", option_scan["symbol_count"], EXPECTED_SYMBOLS),
        ("option_dates", option_scan["date_count"], EXPECTED_DATES),
        ("option_min_date", option_scan["minimum_date"], EXPECTED_MIN_DATE),
        ("option_max_date", option_scan["maximum_date"], EXPECTED_MAX_DATE),
        ("option_duplicates", option_scan["duplicate_symbol_date_count"], 0),
    ]
    for label, actual, expected in expected_scan:
        if actual != expected:
            preflight_blockers.append(f"{label}:{actual!r}!={expected!r}")

    if "GLDM" in asset_scan["symbols"] or "GLDM" in option_scan["symbols"]:
        preflight_blockers.append("GLDM_present_in_current_01D_inputs")

    if preflight_blockers:
        raise RuntimeError(
            "01D current-input preflight blocked:\n  "
            + "\n  ".join(preflight_blockers)
        )

    fp_payload = fingerprint_payload(regime, asset, option, engine)
    fp = fingerprint(fp_payload)

    if reusable(output_dir, fp):
        print("\n--- 01D recovery ---")
        print("current-source fingerprint: matched")
        print("completed 01D output:       reused")
        print("decision:                   UNIFIED_STATE_FEATURE_HISTORY_READY")
        return 0

    stage = output_dir.parent / "_01D_unified_feature_history_stage_v1054"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)

    started = time.time()

    print("\n--- invoke native alignment semantics ---")
    result = build_historical_regime_asset_options_alignment(
        regime_date_map_path=regime,
        asset_behavior_rows_path=asset,
        option_behavior_rows_path=option,
        output_dir=stage,
        date_mode="regime_map_dates",
        start_date=None,
        end_date=None,
        max_dates=None,
        symbols=set(option_scan["symbols"]),
        include_needs_review=False,
        symbol_policy_path=None,
        universe_mode="option_underlyings",
    )

    native_summary = dict(result.get("summary") or {})
    blockers = validate_native_summary(native_summary)

    rows_path = stage / "signalforge_historical_regime_asset_options_alignment_rows.jsonl"
    if not rows_path.is_file():
        blockers.append("native_rows_output_missing")
        output_scan = {}
    else:
        output_scan = scan_jsonl(rows_path)
        output_checks = [
            ("output_rows", output_scan["row_count"], EXPECTED_OUTPUT_ROWS),
            ("output_symbols", output_scan["symbol_count"], EXPECTED_SYMBOLS),
            ("output_dates", output_scan["date_count"], EXPECTED_DATES),
            ("output_min_date", output_scan["minimum_date"], EXPECTED_MIN_DATE),
            ("output_max_date", output_scan["maximum_date"], EXPECTED_MAX_DATE),
            ("output_duplicates", output_scan["duplicate_symbol_date_count"], 0),
        ]
        for label, actual, expected in output_checks:
            if actual != expected:
                blockers.append(f"{label}:{actual!r}!={expected!r}")

    if blockers:
        failed = {
            "artifact_type": ARTIFACT_TYPE,
            "version": VERSION,
            "is_ready": False,
            "decision": "UNIFIED_STATE_FEATURE_HISTORY_BLOCKED",
            "blockers": blockers,
            "native_summary": native_summary,
            "input_scans": {"asset": asset_scan, "option": option_scan},
            "output_scan": output_scan,
            "source_fingerprint": fp,
        }
        (stage / "refresh_summary.json").write_text(
            json.dumps(failed, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        raise RuntimeError(
            "01D physical gate failed:\n  " + "\n  ".join(blockers)
        )

    rows_sha = sha256_file(rows_path)
    summary = {
        "artifact_type": ARTIFACT_TYPE,
        "version": VERSION,
        "is_ready": True,
        "decision": "UNIFIED_STATE_FEATURE_HISTORY_READY",
        "source_fingerprint": fp,
        "source_lock": fp_payload,
        "date_mode": "regime_map_dates",
        "symbol_universe": "explicit_current_01C_option_symbols",
        "symbol_policy_used": False,
        "parallel_workers": 1,
        "input_asset_row_count": EXPECTED_ASSET_ROWS,
        "input_option_row_count": EXPECTED_OPTION_ROWS,
        "output_row_count": EXPECTED_OUTPUT_ROWS,
        "symbol_count": EXPECTED_SYMBOLS,
        "date_count": EXPECTED_DATES,
        "date_range": [EXPECTED_MIN_DATE, EXPECTED_MAX_DATE],
        "missing_regime_candidate_count": 0,
        "missing_asset_candidate_count": 0,
        "missing_option_candidate_count": EXPECTED_MISSING_OPTION_PAIRS,
        "duplicate_symbol_date_count": 0,
        "gldm_present": False,
        "rows_sha256": rows_sha,
        "native_summary": native_summary,
        "input_scans": {"asset": asset_scan, "option": option_scan},
        "output_scan": output_scan,
        "elapsed_seconds": time.time() - started,
        "next_gate": "ACCEPT_01D_THEN_RUN_02_FORECAST_FROZEN_V1_4_8",
        "created_utc": now_utc(),
    }

    (stage / "01D_source_lock.json").write_text(
        json.dumps(
            {
                "artifact_type": "signalforge_01D_source_lock",
                "source_fingerprint": fp,
                "source_lock": fp_payload,
                "created_utc": now_utc(),
            },
            indent=2,
            sort_keys=True,
        ) + "\n",
        encoding="utf-8",
    )
    (stage / "refresh_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    # Atomic directory promotion after every physical gate passes.
    backup = output_dir.parent / "_01D_unified_feature_history_previous_v1054"
    if backup.exists():
        shutil.rmtree(backup)
    if output_dir.exists():
        os.replace(output_dir, backup)
    os.replace(stage, output_dir)
    if backup.exists():
        shutil.rmtree(backup)

    print("\n--- 01D Unified State Feature History compact ---")
    print("is_ready:                True")
    print("decision:                UNIFIED_STATE_FEATURE_HISTORY_READY")
    print(f"asset rows:              {EXPECTED_ASSET_ROWS:,}")
    print(f"option rows:             {EXPECTED_OPTION_ROWS:,}")
    print(f"output rows:             {EXPECTED_OUTPUT_ROWS:,}")
    print(f"symbols:                 {EXPECTED_SYMBOLS}")
    print(f"dates:                   {EXPECTED_DATES:,}")
    print(f"date range:              {EXPECTED_MIN_DATE} .. {EXPECTED_MAX_DATE}")
    print("missing regime pairs:    0")
    print("missing asset pairs:     0")
    print(f"missing option pairs:    {EXPECTED_MISSING_OPTION_PAIRS:,}")
    print("duplicate symbol/date:   0")
    print("GLDM present:            False")
    print(f"rows SHA256:             {rows_sha}")
    print(f"output:                  {output_dir}")
    print("next gate:               ACCEPT_01D_THEN_RUN_02_FORECAST_FROZEN_V1_4_8")
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=Path, required=True)
    args = p.parse_args()
    return run(args.repo.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
