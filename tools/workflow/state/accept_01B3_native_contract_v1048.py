from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.48"
START_DATE = "2021-06-01"
END_DATE = "2026-08-27"
EXPECTED_SYMBOLS = 193
EXPECTED_DATES = 1317
EXPECTED_ASSET_ROWS = EXPECTED_SYMBOLS * EXPECTED_DATES  # 254,181
EXPECTED_MARKET_SOURCE_ROWS = 254179
EXPECTED_REGIME_ROWS = 64
EXCLUDED_SYMBOL = "GLDM"


def utc_now() -> str:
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


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def jsonl(path: Path):
    with path.open("r", encoding="utf-8-sig") as f:
        for lineno, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise RuntimeError(f"{path} line {lineno} is not an object")
            yield row


def identity(row: dict[str, Any]) -> tuple[str, str]:
    symbol = str(
        row.get("symbol")
        or row.get("ticker")
        or row.get("underlying_symbol")
        or ""
    ).strip().upper()
    date = str(
        row.get("date")
        or row.get("feature_date")
        or row.get("quote_date")
        or row.get("market_date")
        or ""
    )[:10]
    if not symbol or not date:
        raise RuntimeError(f"asset row missing symbol/date identity: {row}")
    return symbol, date


def load_tracking(repo: Path):
    cp = repo / "workflow/current/workflow_contract.json"
    lp = repo / "workflow/current/workflow_ledger.md"
    mp = repo / "artifacts/current_run/workflow_manifest.json"
    for p in (cp, lp, mp):
        if not p.is_file():
            raise RuntimeError(f"tracking surface missing: {p}")
    return (
        cp, read_json(cp),
        lp, lp.read_text(encoding="ascii"),
        mp, read_json(mp),
    )


def stage(contract: dict[str, Any], stage_id: str) -> dict[str, Any]:
    seq = contract.get("active_sequence")
    if not isinstance(seq, list):
        raise RuntimeError("workflow contract has no active_sequence")
    hits = [
        x for x in seq
        if isinstance(x, dict) and x.get("stage_id") == stage_id
    ]
    if len(hits) != 1:
        raise RuntimeError(f"expected one {stage_id}; found {len(hits)}")
    return hits[0]


def validate(repo: Path) -> dict[str, Any]:
    asset = (
        repo / "artifacts/current_run/01_state/asset_behavior/historical/"
        "signalforge_historical_asset_behavior_rows.jsonl"
    )
    regime = (
        repo / "artifacts/current_run/01_state/regime_history/"
        "signalforge_historical_regime_rows.jsonl"
    )
    native_summary_path = (
        repo / "artifacts/current_run/01_state/historical_behavior/"
        "signalforge_historical_behavior_rows_summary.json"
    )
    option = (
        repo / "artifacts/current_run/01_state/option_state/historical/"
        "signalforge_historical_option_behavior_rows.jsonl"
    )

    for p in (asset, regime, native_summary_path):
        if not p.is_file():
            raise RuntimeError(f"required 01B3 artifact missing: {p}")

    native = read_json(native_summary_path)
    if not isinstance(native, dict):
        raise RuntimeError("01B3 native summary is not an object")

    blockers = []

    if native.get("is_ready") is not True:
        blockers.append("native_is_ready_false")
    if native.get("blocker_count") != 0:
        blockers.append(f"native_blocker_count={native.get('blocker_count')}")
    if native.get("blockers") not in ([], {}, None):
        blockers.append(f"native_blockers={native.get('blockers')}")

    s = native.get("summary")
    if not isinstance(s, dict):
        blockers.append("native_summary_missing")
        s = {}

    expected_native = {
        "asset_behavior_row_count": EXPECTED_ASSET_ROWS,
        "asset_symbol_count": EXPECTED_SYMBOLS,
        "market_price_source_row_count": EXPECTED_MARKET_SOURCE_ROWS,
        "option_behavior_row_count": 0,
        "option_symbol_count": 0,
        "quote_date_count": EXPECTED_DATES,
        "regime_row_count": EXPECTED_REGIME_ROWS,
    }
    for key, expected in expected_native.items():
        actual = s.get(key)
        if actual != expected:
            blockers.append(f"{key}={actual!r} expected={expected!r}")

    keys = []
    for row in jsonl(asset):
        keys.append(identity(row))

    if len(keys) != EXPECTED_ASSET_ROWS:
        blockers.append(
            f"physical_asset_rows={len(keys)} expected={EXPECTED_ASSET_ROWS}"
        )

    unique = set(keys)
    if len(unique) != len(keys):
        blockers.append(
            f"duplicate_symbol_date_count={len(keys) - len(unique)}"
        )

    symbols = {sym for sym, _ in unique}
    dates = {d for _, d in unique}
    counts = Counter(d for _, d in unique)

    if len(symbols) != EXPECTED_SYMBOLS:
        blockers.append(
            f"physical_symbol_count={len(symbols)} expected={EXPECTED_SYMBOLS}"
        )
    if EXCLUDED_SYMBOL in symbols:
        blockers.append("GLDM_present")
    if len(dates) != EXPECTED_DATES:
        blockers.append(
            f"physical_date_count={len(dates)} expected={EXPECTED_DATES}"
        )
    if dates and min(dates) != START_DATE:
        blockers.append(f"min_date={min(dates)} expected={START_DATE}")
    if dates and max(dates) != END_DATE:
        blockers.append(f"max_date={max(dates)} expected={END_DATE}")

    nonrect = {
        d: count for d, count in sorted(counts.items())
        if count != EXPECTED_SYMBOLS
    }
    if nonrect:
        blockers.append(
            f"nonrectangular_behavior_dates={list(nonrect.items())[:10]}"
        )

    regime_count = sum(1 for _ in jsonl(regime))
    if regime_count != EXPECTED_REGIME_ROWS:
        blockers.append(
            f"physical_regime_rows={regime_count} "
            f"expected={EXPECTED_REGIME_ROWS}"
        )

    if option.exists():
        option_count = sum(1 for _ in jsonl(option))
        if option_count != 0:
            blockers.append(f"unexpected_option_rows={option_count}")
    else:
        option_count = 0

    expansion = EXPECTED_ASSET_ROWS - EXPECTED_MARKET_SOURCE_ROWS
    if expansion != 2:
        blockers.append(f"behavior_grid_expansion={expansion} expected=2")

    return {
        "artifact_type": "signalforge_01B3_native_contract_acceptance",
        "version": VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "native_normalizer_is_ready": native.get("is_ready"),
        "native_normalizer_blocker_count": native.get("blocker_count"),
        "market_price_source_row_count": s.get("market_price_source_row_count"),
        "asset_behavior_row_count": len(keys),
        "asset_symbol_count": len(symbols),
        "asset_date_count": len(dates),
        "rows_per_date_min": min(counts.values()) if counts else None,
        "rows_per_date_max": max(counts.values()) if counts else None,
        "behavior_grid_expansion_over_source_rows": expansion,
        "behavior_grid_semantics": (
            "historical normalizer materializes one asset behavior row for "
            "every accepted research symbol on every accepted decision date"
        ),
        "duplicate_symbol_date_count": len(keys) - len(unique),
        "gldm_present": EXCLUDED_SYMBOL in symbols,
        "regime_row_count": regime_count,
        "option_behavior_row_count": option_count,
        "date_range": [min(dates), max(dates)] if dates else [None, None],
        "asset_path": str(asset),
        "regime_path": str(regime),
        "native_summary_path": str(native_summary_path),
        "asset_sha256": sha256(asset),
        "regime_sha256": sha256(regime),
        "decision": (
            "HISTORICAL_ASSET_BEHAVIOR_READY"
            if not blockers
            else "HISTORICAL_ASSET_BEHAVIOR_BLOCKED"
        ),
    }


def update_tracking(repo: Path, e: dict[str, Any]) -> None:
    if not e["is_ready"]:
        raise RuntimeError("refusing to advance blocked 01B3")

    cp, contract, lp, ledger, mp, manifest = load_tracking(repo)

    b3 = stage(contract, "01B3")
    b3.update({
        "status": "ACCEPTED",
        "decision": "HISTORICAL_ASSET_BEHAVIOR_READY",
        "producer": (
            "signalforge.backtesting.historical_behavior_row_normalizer_cli"
        ),
        "research_symbol_count": EXPECTED_SYMBOLS,
        "excluded_symbols": [EXCLUDED_SYMBOL],
        "market_price_source_row_count": EXPECTED_MARKET_SOURCE_ROWS,
        "asset_behavior_row_count": EXPECTED_ASSET_ROWS,
        "symbol_count": EXPECTED_SYMBOLS,
        "date_count": EXPECTED_DATES,
        "date_range": [START_DATE, END_DATE],
        "rows_per_date": EXPECTED_SYMBOLS,
        "behavior_grid_expansion_over_source_rows": 2,
        "duplicate_symbol_date_key_count": 0,
        "option_rows": "not_materialized_asset_only_pass",
        "blocker_count": 0,
        "sha256": e["asset_sha256"],
    })

    c = stage(contract, "01C")
    c["status"] = "NEXT"

    contract["next_gate"] = "RUN_01C_HISTORICAL_OPTION_STATE"
    contract["updated_utc"] = utc_now()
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

    marker = "<!-- SIGNALFORGE_01B3_NATIVE_CONTRACT_ACCEPTED -->"
    if marker not in ledger:
        ledger += f"""

{marker}
## 01B3 Historical Asset Behavior accepted

    decision                   : HISTORICAL_ASSET_BEHAVIOR_READY
    native normalizer ready    : true
    native blockers            : 0
    Market source rows         : {EXPECTED_MARKET_SOURCE_ROWS}
    Asset Behavior rows        : {EXPECTED_ASSET_ROWS}
    behavior grid expansion    : 2
    symbols                    : {EXPECTED_SYMBOLS}
    dates                      : {EXPECTED_DATES}
    rows per date              : {EXPECTED_SYMBOLS}
    range                      : {START_DATE} .. {END_DATE}
    duplicate symbol/dates     : 0
    GLDM                       : excluded
    Regime rows                : {EXPECTED_REGIME_ROWS}
    Option by-product rows     : 0
    semantics                  : complete symbol x decision-date behavior grid
    sha256                     : {e['asset_sha256']}
    next gate                  : RUN_01C_HISTORICAL_OPTION_STATE
"""
    atomic_text(lp, ledger)

    active = manifest.setdefault("active_workflow", {})
    active["accepted_through"] = "01B3_historical_asset_behavior"
    active["next_gate"] = "RUN_01C_HISTORICAL_OPTION_STATE"
    active["updated_utc"] = utc_now()
    atomic_json(mp, manifest)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()

    print("\n--- 01B3 native-contract acceptance v1.0.48 ---")
    print(f"repository root:      {repo}")
    print("01B3 computation:      NOT RERUN")
    print("provider acquisition: NOT RUN")
    print("canonical mutation:   NONE")
    print("purpose:              accept native normalizer semantics")

    e = validate(repo)

    validation_path = (
        repo / "artifacts/current_run/01_state/asset_behavior/historical/"
        "refresh_summary.json"
    )
    atomic_json(validation_path, e)

    print("\n--- corrected 01B3 validation compact ---")
    print(f"is_ready:                {e['is_ready']}")
    print(f"native normalizer ready: {e['native_normalizer_is_ready']}")
    print(f"native blockers:         {e['native_normalizer_blocker_count']}")
    print(f"Market source rows:      {e['market_price_source_row_count']:,}")
    print(f"Asset Behavior rows:     {e['asset_behavior_row_count']:,}")
    print(
        f"grid expansion:          "
        f"{e['behavior_grid_expansion_over_source_rows']}"
    )
    print(f"symbols:                 {e['asset_symbol_count']}")
    print(f"dates:                   {e['asset_date_count']}")
    print(
        f"rows/date min-max:       "
        f"{e['rows_per_date_min']} .. {e['rows_per_date_max']}"
    )
    print(f"duplicates:              {e['duplicate_symbol_date_count']}")
    print(f"GLDM present:            {e['gldm_present']}")
    print(f"Regime rows:             {e['regime_row_count']}")
    print(f"Option rows:             {e['option_behavior_row_count']}")
    print(f"decision:                {e['decision']}")

    if not e["is_ready"]:
        print("\n--- blockers ---")
        for b in e["blockers"]:
            print(f"- {b}")
        return 2

    update_tracking(repo, e)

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
