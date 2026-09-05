from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.47"

START_DATE = "2021-06-01"
END_DATE = "2026-08-27"
EXPECTED_DATE_COUNT = 1317
EXPECTED_SYMBOL_COUNT = 193
EXPECTED_ASSET_ROW_COUNT = 254179
EXCLUDED_SYMBOL = "GLDM"


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".next")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".next")
    tmp.write_text(text, encoding="ascii", errors="strict")
    os.replace(tmp, path)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def jsonl_rows(path: Path):
    with path.open("r", encoding="utf-8-sig") as f:
        for lineno, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception as exc:
                raise RuntimeError(
                    f"JSONL parse failure {path} line {lineno}: {exc}"
                ) from exc
            if not isinstance(row, dict):
                raise RuntimeError(
                    f"JSONL row is not an object: {path} line {lineno}"
                )
            yield row


def first_present(row: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).strip() != "":
            return value
    return None


def symbol_date(row: dict[str, Any]) -> tuple[str, str]:
    symbol = str(
        first_present(
            row,
            ("symbol", "ticker", "underlying_symbol", "market_symbol"),
        )
        or ""
    ).strip().upper()

    date = str(
        first_present(
            row,
            ("date", "quote_date", "feature_date", "market_date", "timestamp"),
        )
        or ""
    )[:10]

    if not symbol or not date:
        raise RuntimeError(
            f"Historical asset row missing symbol/date identity: {row}"
        )
    return symbol, date


def validate_01b2(repo: Path) -> dict[str, Any]:
    root = repo / "artifacts/current_run/01_state/regime_date_map"
    result_path = root / "signalforge_historical_regime_date_map.json"
    summary_path = root / "refresh_summary.json"

    for path in (result_path, summary_path):
        if not path.is_file():
            raise RuntimeError(f"01B2 artifact missing: {path}")

    summary = read_json(summary_path)
    if not isinstance(summary, dict):
        raise RuntimeError("01B2 refresh summary is not an object.")

    blockers = []

    if summary.get("is_ready") is not True:
        blockers.append("is_ready_false")

    # Support the native summary names as well as bounded aliases.
    target = (
        summary.get("target_date_count")
        if summary.get("target_date_count") is not None
        else summary.get("target_dates")
    )
    mapped = (
        summary.get("mapped_date_count")
        if summary.get("mapped_date_count") is not None
        else summary.get("mapped_dates")
    )
    unmatched = (
        summary.get("unmatched_date_count")
        if summary.get("unmatched_date_count") is not None
        else summary.get("unmatched_dates")
    )
    weekly_failures = (
        summary.get("weekly_context_failure_count")
        if summary.get("weekly_context_failure_count") is not None
        else summary.get("weekly_context_failures")
    )
    overlay = (
        summary.get("accepted_overlay_mismatch_count")
        if summary.get("accepted_overlay_mismatch_count") is not None
        else summary.get("accepted_overlay_mismatches")
    )
    chronology = (
        summary.get("chronology_violation_count")
        if summary.get("chronology_violation_count") is not None
        else summary.get("chronology_violations")
    )

    for label, actual, expected in (
        ("target_dates", target, EXPECTED_DATE_COUNT),
        ("mapped_dates", mapped, EXPECTED_DATE_COUNT),
        ("unmatched_dates", unmatched, 0),
        ("weekly_context_failures", weekly_failures, 0),
        ("accepted_overlay_mismatches", overlay, 0),
        ("chronology_violations", chronology, 0),
    ):
        if actual != expected:
            blockers.append(f"{label}={actual!r} expected={expected!r}")

    # Confirm physical result terminal coverage without assuming its full
    # internal schema beyond known map item containers.
    result = read_json(result_path)
    if not isinstance(result, dict):
        blockers.append("result_not_object")

    if blockers:
        raise RuntimeError(
            "01B2 physical verification failed: " + "; ".join(blockers)
        )

    return {
        "result_path": str(result_path),
        "summary_path": str(summary_path),
        "date_count": EXPECTED_DATE_COUNT,
        "date_start": START_DATE,
        "date_end": END_DATE,
        "unmatched_date_count": 0,
        "weekly_context_failure_count": 0,
        "accepted_overlay_mismatch_count": 0,
        "chronology_violation_count": 0,
        "sha256": file_sha256(result_path),
        "is_ready": True,
    }


def load_tracking(repo: Path):
    cp = repo / "workflow/current/workflow_contract.json"
    lp = repo / "workflow/current/workflow_ledger.md"
    mp = repo / "artifacts/current_run/workflow_manifest.json"

    for path in (cp, lp, mp):
        if not path.is_file():
            raise RuntimeError(f"Tracking surface missing: {path}")

    return (
        cp,
        read_json(cp),
        lp,
        lp.read_text(encoding="ascii"),
        mp,
        read_json(mp),
    )


def find_stage(contract: dict[str, Any], stage_id: str) -> dict[str, Any]:
    sequence = contract.get("active_sequence")
    if not isinstance(sequence, list):
        raise RuntimeError("workflow contract has no active_sequence list.")

    matches = [
        x for x in sequence
        if isinstance(x, dict) and x.get("stage_id") == stage_id
    ]
    if len(matches) != 1:
        raise RuntimeError(
            f"Expected one workflow stage {stage_id}; found {len(matches)}."
        )
    return matches[0]


def record_01b2(repo: Path, evidence: dict[str, Any]) -> None:
    cp, contract, lp, ledger, mp, manifest = load_tracking(repo)

    stage = find_stage(contract, "01B2")
    stage.update(
        {
            "status": "ACCEPTED",
            "decision": "READY_FOR_HISTORICAL_BEHAVIOR",
            "date_count": evidence["date_count"],
            "date_range": [START_DATE, END_DATE],
            "unmatched_date_count": 0,
            "weekly_context_failure_count": 0,
            "accepted_overlay_mismatch_count": 0,
            "chronology_violation_count": 0,
            "sha256": evidence["sha256"],
        }
    )
    find_stage(contract, "01B3")["status"] = "NEXT"

    contract["next_gate"] = "RUN_01B3_HISTORICAL_ASSET_BEHAVIOR"
    contract["updated_utc"] = now_utc()
    atomic_json(cp, contract)

    ledger = ledger.replace(
        "next gate   : RUN_01B2_FULL_CALENDAR_REGIME_DATE_MAP",
        "next gate   : RUN_01B3_HISTORICAL_ASSET_BEHAVIOR",
    )
    ledger = ledger.replace(
        "01B2 Full-calendar Regime Date Map            NEXT",
        "01B2 Full-calendar Regime Date Map            ACCEPTED",
    )
    ledger = ledger.replace(
        "01B3 Historical Asset Behavior/Regime History WAITING",
        "01B3 Historical Asset Behavior/Regime History NEXT",
    )

    marker = "<!-- SIGNALFORGE_01B2_REGIME_MAP_ACCEPTED -->"
    if marker not in ledger:
        ledger += f"""

{marker}
## 01B2 Full-Calendar Regime Date Map accepted

    decision                    : READY_FOR_HISTORICAL_BEHAVIOR
    target dates                : {EXPECTED_DATE_COUNT}
    mapped dates                : {EXPECTED_DATE_COUNT}
    range                       : {START_DATE} .. {END_DATE}
    unmatched dates             : 0
    weekly context failures     : 0
    accepted overlay mismatches : 0
    chronology violations       : 0
    sha256                      : {evidence['sha256']}
    next gate                   : RUN_01B3_HISTORICAL_ASSET_BEHAVIOR
"""
    atomic_text(lp, ledger)

    active = manifest.setdefault("active_workflow", {})
    active["accepted_through"] = "01B2_full_calendar_regime_date_map"
    active["next_gate"] = "RUN_01B3_HISTORICAL_ASSET_BEHAVIOR"
    active["updated_utc"] = now_utc()
    atomic_json(mp, manifest)


def run_01b3(repo: Path) -> dict[str, Path]:
    regime_map = (
        repo
        / "artifacts/current_run/01_state/regime_date_map/"
        "signalforge_historical_regime_date_map.json"
    )
    market = (
        repo
        / "artifacts/current_run/00_sources/market_price/"
        "signalforge_qc_replay_market_price_behavior_input.json"
    )

    asset_dir = repo / "artifacts/current_run/01_state/asset_behavior/historical"
    regime_dir = repo / "artifacts/current_run/01_state/regime_history"
    option_dir = repo / "artifacts/current_run/01_state/option_state/historical"
    summary_dir = repo / "artifacts/current_run/01_state/historical_behavior"
    stage = repo / "artifacts/current_run/_staging/historical_behavior_normalizer_v1047"

    for path in (regime_map, market):
        if not path.is_file():
            raise RuntimeError(f"01B3 input missing: {path}")

    for d in (asset_dir, regime_dir, option_dir, summary_dir):
        d.mkdir(parents=True, exist_ok=True)

    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "signalforge.backtesting.historical_behavior_row_normalizer_cli",
        "--regime-date-map",
        str(regime_map),
        "--market-price-input",
        str(market),
        "--start-date",
        START_DATE,
        "--end-date",
        END_DATE,
        "--output-dir",
        str(stage),
        "--short-window",
        "20",
        "--long-window",
        "50",
    ]

    print("\n--- 01B3 Historical Asset Behavior ---", flush=True)
    print(
        "producer: signalforge.backtesting."
        "historical_behavior_row_normalizer_cli",
        flush=True,
    )
    print(f"regime map: {regime_map}", flush=True)
    print(f"market:     {market}", flush=True)
    print(f"range:      {START_DATE} .. {END_DATE}", flush=True)
    print("windows:    20 / 50", flush=True)
    print("options:    OMITTED asset-only pass", flush=True)

    completed = subprocess.run(cmd, cwd=str(repo))
    if completed.returncode != 0:
        raise RuntimeError(
            f"Historical normalizer exited {completed.returncode}"
        )

    src_asset = stage / "signalforge_historical_asset_behavior_rows.jsonl"
    src_option = stage / "signalforge_historical_option_behavior_rows.jsonl"
    src_regime = stage / "signalforge_historical_regime_rows.jsonl"
    src_summary = stage / "signalforge_historical_behavior_rows_summary.json"

    for path in (src_asset, src_option, src_regime, src_summary):
        if not path.is_file():
            raise RuntimeError(f"Normalizer bundle output missing: {path}")

    dst_asset = asset_dir / src_asset.name
    dst_regime = regime_dir / src_regime.name
    dst_option = option_dir / src_option.name
    dst_summary = summary_dir / src_summary.name

    for path in (dst_asset, dst_regime, dst_option, dst_summary):
        if path.exists():
            path.unlink()

    shutil.move(str(src_asset), str(dst_asset))
    shutil.move(str(src_regime), str(dst_regime))
    shutil.move(str(src_summary), str(dst_summary))

    option_row_count = sum(1 for _ in jsonl_rows(src_option))
    if option_row_count:
        shutil.move(str(src_option), str(dst_option))
    else:
        src_option.unlink()
        if dst_option.exists():
            dst_option.unlink()

    shutil.rmtree(stage)

    staging_root = repo / "artifacts/current_run/_staging"
    if staging_root.exists() and not any(staging_root.iterdir()):
        staging_root.rmdir()

    return {
        "asset": dst_asset,
        "regime": dst_regime,
        "summary": dst_summary,
        "option": dst_option,
        "option_row_count": option_row_count,
        "market": market,
    }


def validate_01b3(repo: Path, paths: dict[str, Any]) -> dict[str, Any]:
    summary = read_json(paths["summary"])
    if not isinstance(summary, dict):
        raise RuntimeError("Historical normalizer summary is not an object.")

    blockers: list[str] = []

    if summary.get("is_ready") is not True:
        blockers.append("normalizer_is_ready_false")

    if summary.get("blocker_count") not in (0, None):
        blockers.append(
            f"normalizer_blocker_count={summary.get('blocker_count')}"
        )

    nested = summary.get("summary")
    if not isinstance(nested, dict):
        nested = {}

    asset_keys = []
    symbols = set()
    dates = set()
    for row in jsonl_rows(paths["asset"]):
        key = symbol_date(row)
        asset_keys.append(key)
        symbols.add(key[0])
        dates.add(key[1])

    duplicate_count = len(asset_keys) - len(set(asset_keys))

    if len(asset_keys) != EXPECTED_ASSET_ROW_COUNT:
        blockers.append(
            f"asset_row_count={len(asset_keys)} "
            f"expected={EXPECTED_ASSET_ROW_COUNT}"
        )
    if duplicate_count != 0:
        blockers.append(f"duplicate_symbol_date_count={duplicate_count}")
    if len(symbols) != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"asset_symbol_count={len(symbols)} "
            f"expected={EXPECTED_SYMBOL_COUNT}"
        )
    if EXCLUDED_SYMBOL in symbols:
        blockers.append("GLDM_present")
    if len(dates) != EXPECTED_DATE_COUNT:
        blockers.append(
            f"asset_date_count={len(dates)} expected={EXPECTED_DATE_COUNT}"
        )
    if dates and min(dates) != START_DATE:
        blockers.append(f"min_date={min(dates)} expected={START_DATE}")
    if dates and max(dates) != END_DATE:
        blockers.append(f"max_date={max(dates)} expected={END_DATE}")

    # Preserve the known physical gaps; do not demand a rectangle.
    date_counts = Counter(d for _, d in asset_keys)
    deficit_dates = {
        d: EXPECTED_SYMBOL_COUNT - date_counts[d]
        for d in sorted(dates)
        if date_counts[d] < EXPECTED_SYMBOL_COUNT
    }
    excess_dates = {
        d: date_counts[d] - EXPECTED_SYMBOL_COUNT
        for d in sorted(dates)
        if date_counts[d] > EXPECTED_SYMBOL_COUNT
    }

    if len(deficit_dates) != 2:
        blockers.append(
            f"historical_deficit_date_count={len(deficit_dates)} expected=2"
        )
    if excess_dates:
        blockers.append(
            f"historical_excess_dates={list(excess_dates.items())[:10]}"
        )
    if date_counts.get("2026-08-25") != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"2026-08-25_count={date_counts.get('2026-08-25')}"
        )
    if date_counts.get("2026-08-26") != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"2026-08-26_count={date_counts.get('2026-08-26')}"
        )
    if date_counts.get("2026-08-27") != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"2026-08-27_count={date_counts.get('2026-08-27')}"
        )

    # Native summary must agree with physical output when those fields exist.
    if nested.get("asset_behavior_row_count") not in (None, len(asset_keys)):
        blockers.append(
            "summary.asset_behavior_row_count="
            f"{nested.get('asset_behavior_row_count')} "
            f"physical={len(asset_keys)}"
        )
    if nested.get("asset_symbol_count") not in (None, len(symbols)):
        blockers.append(
            "summary.asset_symbol_count="
            f"{nested.get('asset_symbol_count')} physical={len(symbols)}"
        )

    regime_rows = list(jsonl_rows(paths["regime"]))
    if not regime_rows:
        blockers.append("historical_regime_rows_empty")

    if paths["option_row_count"] != 0:
        blockers.append(
            f"unexpected_option_byproduct_rows={paths['option_row_count']}"
        )

    validation = {
        "artifact_type": "signalforge_01B3_historical_asset_behavior_validation",
        "version": VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "producer": (
            "signalforge.backtesting.historical_behavior_row_normalizer_cli"
        ),
        "parameters": {
            "short_window": 20,
            "long_window": 50,
            "option_behavior_input": "omitted_asset_only_pass",
        },
        "asset_behavior_row_count": len(asset_keys),
        "asset_symbol_count": len(symbols),
        "asset_date_count": len(dates),
        "date_range": [min(dates) if dates else None, max(dates) if dates else None],
        "duplicate_symbol_date_key_count": duplicate_count,
        "historical_deficit_date_count": len(deficit_dates),
        "historical_deficit_dates": deficit_dates,
        "historical_min_rows_per_date": min(date_counts.values()) if date_counts else None,
        "historical_max_rows_per_date": max(date_counts.values()) if date_counts else None,
        "new_date_counts": {
            d: date_counts.get(d, 0)
            for d in ("2026-08-25", "2026-08-26", "2026-08-27")
        },
        "excluded_symbol": EXCLUDED_SYMBOL,
        "excluded_symbol_present": EXCLUDED_SYMBOL in symbols,
        "regime_row_count": len(regime_rows),
        "option_byproduct_row_count": paths["option_row_count"],
        "normalizer_summary_is_ready": summary.get("is_ready"),
        "normalizer_blocker_count": summary.get("blocker_count"),
        "asset_path": str(paths["asset"]),
        "regime_path": str(paths["regime"]),
        "normalizer_summary_path": str(paths["summary"]),
        "asset_sha256": file_sha256(paths["asset"]),
        "regime_sha256": file_sha256(paths["regime"]),
        "decision": (
            "HISTORICAL_ASSET_BEHAVIOR_READY"
            if not blockers
            else "HISTORICAL_ASSET_BEHAVIOR_BLOCKED"
        ),
    }

    validation_path = (
        repo
        / "artifacts/current_run/01_state/asset_behavior/historical/"
        "refresh_summary.json"
    )
    atomic_json(validation_path, validation)
    validation["validation_path"] = str(validation_path)
    return validation


def record_01b3(repo: Path, e: dict[str, Any]) -> None:
    if e.get("is_ready") is not True:
        raise RuntimeError("Refusing to advance workflow: 01B3 is blocked.")

    cp, contract, lp, ledger, mp, manifest = load_tracking(repo)

    stage = find_stage(contract, "01B3")
    stage.update(
        {
            "status": "ACCEPTED",
            "decision": "HISTORICAL_ASSET_BEHAVIOR_READY",
            "producer": (
                "signalforge.backtesting."
                "historical_behavior_row_normalizer_cli"
            ),
            "research_symbol_count": EXPECTED_SYMBOL_COUNT,
            "excluded_symbols": [EXCLUDED_SYMBOL],
            "row_count": e["asset_behavior_row_count"],
            "symbol_count": e["asset_symbol_count"],
            "date_count": e["asset_date_count"],
            "date_range": [START_DATE, END_DATE],
            "duplicate_symbol_date_key_count": 0,
            "historical_deficit_date_count": 2,
            "option_rows": "not_materialized_asset_only_pass",
            "blocker_count": 0,
            "sha256": e["asset_sha256"],
        }
    )
    find_stage(contract, "01C")["status"] = "NEXT"

    contract["next_gate"] = "RUN_01C_HISTORICAL_OPTION_STATE"
    contract["updated_utc"] = now_utc()
    atomic_json(cp, contract)

    ledger = ledger.replace(
        "next gate   : RUN_01B3_HISTORICAL_ASSET_BEHAVIOR",
        "next gate   : RUN_01C_HISTORICAL_OPTION_STATE",
    )
    ledger = ledger.replace(
        "01B3 Historical Asset Behavior/Regime History NEXT",
        "01B3 Historical Asset Behavior/Regime History ACCEPTED",
    )
    ledger = ledger.replace(
        "01C Historical Option State                   WAITING",
        "01C Historical Option State                   NEXT",
    )

    marker = "<!-- SIGNALFORGE_01B3_HISTORICAL_ASSET_BEHAVIOR_ACCEPTED -->"
    if marker not in ledger:
        ledger += f"""

{marker}
## 01B3 Historical Asset Behavior accepted

    decision                 : HISTORICAL_ASSET_BEHAVIOR_READY
    producer                 : signalforge.backtesting.historical_behavior_row_normalizer_cli
    asset rows               : {e['asset_behavior_row_count']}
    symbols                  : {e['asset_symbol_count']}
    dates                    : {e['asset_date_count']}
    range                    : {START_DATE} .. {END_DATE}
    duplicate symbol/dates   : 0
    historical deficit dates : {e['historical_deficit_date_count']}
    rows/date min-max        : {e['historical_min_rows_per_date']} .. {e['historical_max_rows_per_date']}
    GLDM                     : excluded
    option by-product        : not materialized
    blockers                 : 0
    sha256                   : {e['asset_sha256']}
    next gate                : RUN_01C_HISTORICAL_OPTION_STATE
"""
    atomic_text(lp, ledger)

    active = manifest.setdefault("active_workflow", {})
    active["accepted_through"] = "01B3_historical_asset_behavior"
    active["next_gate"] = "RUN_01C_HISTORICAL_OPTION_STATE"
    active["updated_utc"] = now_utc()
    atomic_json(mp, manifest)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()

    print("\n--- 01B2 accept + 01B3 Historical Asset Behavior v1.0.47 ---")
    print(f"repository root:      {repo}")
    print("01B2 computation:      NOT RERUN")
    print("provider acquisition: NOT RUN")
    print("canonical mutation:   NONE")

    print("\n--- verify already-built 01B2 ---")
    b2 = validate_01b2(repo)
    print(f"is_ready:               {b2['is_ready']}")
    print(f"dates:                  {b2['date_count']}")
    print(f"range:                  {b2['date_start']} .. {b2['date_end']}")
    print(f"unmatched:              {b2['unmatched_date_count']}")
    print(f"weekly failures:        {b2['weekly_context_failure_count']}")
    print(f"overlay mismatches:     {b2['accepted_overlay_mismatch_count']}")
    print(f"chronology violations:  {b2['chronology_violation_count']}")
    print(f"sha256:                 {b2['sha256']}")

    record_01b2(repo, b2)
    print("tracker: 01B2 ACCEPTED / 01B3 NEXT")

    paths = run_01b3(repo)
    b3 = validate_01b3(repo, paths)

    print("\n--- 01B3 validation compact ---")
    print(f"is_ready:                 {b3['is_ready']}")
    print(f"asset rows:               {b3['asset_behavior_row_count']:,}")
    print(f"symbols:                  {b3['asset_symbol_count']}")
    print(f"dates:                    {b3['asset_date_count']}")
    print(f"range:                    {b3['date_range'][0]} .. {b3['date_range'][1]}")
    print(f"duplicate symbol/dates:   {b3['duplicate_symbol_date_key_count']}")
    print(f"historical deficit dates: {b3['historical_deficit_date_count']}")
    print(
        f"rows/date min-max:        "
        f"{b3['historical_min_rows_per_date']} .. "
        f"{b3['historical_max_rows_per_date']}"
    )
    print(f"new date counts:          {b3['new_date_counts']}")
    print(f"GLDM present:             {b3['excluded_symbol_present']}")
    print(f"regime rows:              {b3['regime_row_count']}")
    print(f"option by-product rows:   {b3['option_byproduct_row_count']}")
    print(f"normalizer blockers:      {b3['normalizer_blocker_count']}")
    print(f"decision:                 {b3['decision']}")

    if not b3["is_ready"]:
        print("\n--- 01B3 concrete blockers ---")
        for blocker in b3["blockers"]:
            print(f"- {blocker}")
        print("\ntracker remains: 01B2 ACCEPTED / 01B3 NEXT")
        return 2

    record_01b3(repo, b3)

    print("\n--- workflow advance ---")
    print("01A:  ACCEPTED")
    print("01B1: ACCEPTED")
    print("01B2: ACCEPTED")
    print("01B3: ACCEPTED")
    print("01C:  NEXT")
    print("next gate: RUN_01C_HISTORICAL_OPTION_STATE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
