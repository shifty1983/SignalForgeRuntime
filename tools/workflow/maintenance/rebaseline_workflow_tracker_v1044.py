from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.44"
CONTRACT_VERSION = "2.0.0"

V1043_SUMMARY_REL = Path(
    "artifacts/current_run/00_sources/compatibility_materialization_v1043/"
    "signalforge_incremental_compatibility_materialization_v1043_summary.json"
)
FRED_REL = Path(
    "artifacts/current_run/00_sources/fred/"
    "signalforge_fred_regime_pipeline.json"
)
MARKET_REL = Path(
    "artifacts/current_run/00_sources/market_price/"
    "signalforge_qc_replay_market_price_behavior_input.json"
)

LEDGER_REL = Path("workflow/current/workflow_ledger.md")
CONTRACT_REL = Path("workflow/current/workflow_contract.json")
MANIFEST_REL = Path("artifacts/current_run/workflow_manifest.json")

DRIFT_FILES = (
    Path("workflow/current/historical_canonical_rebuild_tracker_v100.json"),
    Path("workflow/current/historical_canonical_rebuild_tracker_v100.md"),
    Path("workflow/current/source_materialization_reconciliation_v100.json"),
    Path("workflow/current/source_materialization_reconciliation_v100.md"),
)

RESEARCH_SYMBOL_COUNT = 193
EXPECTED_DATE_COUNT = 1317
EXPECTED_MARKET_ROWS = 254179
TARGET_DATES = ("2026-08-25", "2026-08-26", "2026-08-27")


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


def regime_rows_by_date(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = payload.get("regime_rows")
    if not isinstance(rows, list):
        raise RuntimeError("FRED staged source has no regime_rows list.")
    out = {}
    for row in rows:
        if not isinstance(row, dict):
            raise RuntimeError("FRED regime row is not an object.")
        d = str(row.get("date") or "")[:10]
        if not d:
            raise RuntimeError("FRED regime row has no date.")
        if d in out:
            raise RuntimeError(f"Duplicate FRED regime date: {d}")
        out[d] = row
    return out


def market_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    # The v1.0.43 materializer selected this container by round-tripping it
    # through the existing downstream Market parser.
    rows = payload.get("normalized_payloads")
    if not isinstance(rows, list):
        raise RuntimeError(
            "Market staged source does not contain normalized_payloads list."
        )
    if not all(isinstance(row, dict) for row in rows):
        raise RuntimeError("Market staged source contains non-object rows.")
    return rows


def market_key(row: dict[str, Any]) -> tuple[str, str]:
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
        raise RuntimeError("Market row missing symbol/date identity.")
    return symbol, d


def validate_v1043(repo: Path) -> dict[str, Any]:
    summary_path = repo / V1043_SUMMARY_REL
    fred_path = repo / FRED_REL
    market_path = repo / MARKET_REL

    for path in (summary_path, fred_path, market_path):
        if not path.is_file():
            raise RuntimeError(f"Required v1.0.43 artifact missing: {path}")

    summary = read_json(summary_path)
    if not isinstance(summary, dict):
        raise RuntimeError("v1.0.43 summary is not an object.")
    if not summary.get("is_ready"):
        raise RuntimeError(
            "v1.0.43 summary was not written at the successful materialization gate."
        )
    if summary.get("decision") != "INCREMENTAL_STATE_COMPATIBILITY_SOURCES_READY":
        raise RuntimeError(
            f"Unexpected v1.0.43 decision: {summary.get('decision')!r}"
        )

    fred = read_json(fred_path)
    if not isinstance(fred, dict):
        raise RuntimeError("FRED staged source is not an object.")
    fred_rows = regime_rows_by_date(fred)
    fred_dates = sorted(fred_rows)
    if fred_dates[-1] != "2026-08-27":
        raise RuntimeError(
            f"FRED staged source terminal date {fred_dates[-1]} != 2026-08-27"
        )
    if "2026-08-24" in fred_rows:
        raise RuntimeError(
            "FRED staged source retained stale 2026-08-24 August surface."
        )

    fred_summary = summary.get("fred") or {}
    if fred_summary.get("tail_replay_parity_mismatch_count") != 0:
        raise RuntimeError("FRED v1.0.43 tail parity mismatch count is not zero.")
    if fred_summary.get("new_target_month_date") != "2026-08-27":
        raise RuntimeError("FRED v1.0.43 target-month date is not 2026-08-27.")

    market = read_json(market_path)
    if not isinstance(market, dict):
        raise RuntimeError("Market staged source is not an object.")
    rows = market_rows(market)

    keys = []
    for row in rows:
        keys.append(market_key(row))

    if len(keys) != EXPECTED_MARKET_ROWS:
        raise RuntimeError(
            f"Market staged row count {len(keys)} != {EXPECTED_MARKET_ROWS}"
        )
    if len(set(keys)) != len(keys):
        raise RuntimeError("Market staged source has duplicate symbol/date keys.")

    symbols = {s for s, _ in keys}
    dates = {d for _, d in keys}
    if len(symbols) != RESEARCH_SYMBOL_COUNT:
        raise RuntimeError(
            f"Market staged source symbol count {len(symbols)} != 193"
        )
    if "GLDM" in symbols:
        raise RuntimeError("GLDM remains in the staged Market research source.")
    if len(dates) != EXPECTED_DATE_COUNT:
        raise RuntimeError(
            f"Market staged source date count {len(dates)} != {EXPECTED_DATE_COUNT}"
        )
    if max(dates) != "2026-08-27":
        raise RuntimeError(
            f"Market staged source terminal date {max(dates)} != 2026-08-27"
        )

    target_counts = Counter(d for _, d in keys if d in TARGET_DATES)
    for d in TARGET_DATES:
        if target_counts[d] != RESEARCH_SYMBOL_COUNT:
            raise RuntimeError(
                f"Market staged source {d} count {target_counts[d]} != 193"
            )

    market_summary = summary.get("market_price") or {}
    if market_summary.get("historical_symbol_deficit_date_count") != 2:
        raise RuntimeError(
            "Expected exactly two historical Market deficit dates from v1.0.43."
        )

    return {
        "v1043_summary": str(summary_path),
        "fred": {
            "row_count": len(fred_rows),
            "terminal_date": fred_dates[-1],
            "tail_parity_dates": fred_summary.get("tail_replay_parity_date_count"),
            "tail_parity_mismatches": 0,
            "target_month_replacement": "2026-08-24 -> 2026-08-27",
            "path": str(fred_path),
        },
        "market": {
            "row_count": len(keys),
            "symbol_count": len(symbols),
            "date_count": len(dates),
            "terminal_date": max(dates),
            "historical_deficit_date_count": 2,
            "historical_min_symbols": market_summary.get(
                "historical_date_min_symbol_count_after_filter"
            ),
            "historical_max_symbols": market_summary.get(
                "historical_date_max_symbol_count_after_filter"
            ),
            "target_date_counts": dict(sorted(target_counts.items())),
            "gldm_present": False,
            "duplicate_key_count": 0,
            "path": str(market_path),
        },
    }


def build_contract(evidence: dict[str, Any]) -> dict[str, Any]:
    return {
        "artifact_type": "signalforge_active_canonical_rebuild_workflow_contract",
        "version": CONTRACT_VERSION,
        "updated_utc": utc_now(),
        "workflow_semantics": {
            "workflow_current": (
                "authoritative tracker for the active end-to-end canonical rebuild"
            ),
            "artifacts_current_run": (
                "replaceable artifacts produced during the active canonical rebuild"
            ),
            "data_canonical": (
                "durable accepted source authorities and final promoted outputs"
            ),
            "current_vs_historical": (
                "artifact semantics only; not separate workflow trackers"
            ),
            "acceptance_rule": (
                "tracker records only gates proven by physical artifacts; "
                "tracking-write failures do not invalidate already proven data"
            ),
        },
        "retention": {
            "canonical": "retain",
            "artifacts_current_run": "exactly_one_replaceable_run",
            "workflow_current": "retain_authoritative_tracker_only",
            "timestamped_artifact_runs": "do_not_create",
        },
        "research_universe": {
            "symbol_count": 193,
            "excluded_symbols": ["GLDM"],
            "rule": (
                "193 is the locked research membership; historical physical "
                "Market gaps are preserved and never fabricated"
            ),
        },
        "accepted_authorities": {
            "fred_incremental_raw": (
                "data/canonical/signalforge_pipeline/00_qc_source_root/"
                "source_raw/fred_data/fred_point_in_time_authority_v100"
            ),
            "market_incremental_raw": (
                "data/canonical/signalforge_pipeline/00_qc_source_root/"
                "source_raw/market_price/market_price_incremental_authority_v100"
            ),
            "options_normalized": (
                "data/canonical/signalforge_pipeline/00_qc_source_root/"
                "source_normalized/options_data/"
                "thetadata_option_normalized_authority_v1576"
            ),
        },
        "accepted_gates": {
            "00_data_acquisition": {
                "status": "ACCEPTED",
                "decision": "DATA_ACQUISITION_READY",
                "coverage_through": "2026-08-27",
            },
            "00_data_validation": {
                "status": "ACCEPTED",
                "decision": "DATA_ACQUISITION_AND_VALIDATION_CLOSED",
            },
            "00_options_incremental_normalization": {
                "status": "ACCEPTED",
                "decision": "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE",
                "coverage_through": "2026-08-27",
            },
            "00D_state_source_compatibility": {
                "status": "ACCEPTED",
                "decision": "INCREMENTAL_STATE_COMPATIBILITY_SOURCES_READY",
                "coverage_through": "2026-08-27",
                "evidence": evidence,
                "note": (
                    "v1.0.43 data materialization completed successfully; "
                    "the subsequent KeyError was tracker-only and did not "
                    "invalidate the staged sources"
                ),
            },
        },
        "active_sequence": [
            {
                "stage_id": "01A",
                "name": "FRED Weekly State",
                "status": "NEXT",
                "producer": "existing frozen v1.5.11 workflow",
                "output": (
                    "artifacts/current_run/01_state/fred_weekly/"
                    "signalforge_weekly_regime_feature_history_v1511.jsonl"
                ),
            },
            {
                "stage_id": "01B1",
                "name": "Market Asset Behavior State",
                "status": "WAITING",
                "producer": "signalforge.engines.behavior.market_price_behavior_cli",
            },
            {
                "stage_id": "01B2",
                "name": "Full-calendar Regime Date Map",
                "status": "WAITING",
            },
            {
                "stage_id": "01B3",
                "name": "Historical Asset Behavior and Regime History",
                "status": "WAITING",
                "producer": (
                    "signalforge.backtesting.historical_behavior_row_normalizer_cli"
                ),
            },
            {
                "stage_id": "01C",
                "name": "Historical Option State",
                "status": "WAITING",
                "input_authority": (
                    "thetadata_option_normalized_authority_v1576"
                ),
                "required_domains": ["option_behavior.*", "option_market.*"],
            },
            {
                "stage_id": "01D",
                "name": "Unified State Feature History",
                "status": "WAITING",
            },
            {
                "stage_id": "02",
                "name": "Forecast",
                "status": "WAITING",
                "authority": "frozen v1.4.8",
            },
            {
                "stage_id": "03",
                "name": "Opportunity",
                "status": "WAITING",
                "authority": "v1.5.19",
            },
            {
                "stage_id": "04",
                "name": "Strategy-family eligibility",
                "status": "WAITING",
            },
            {
                "stage_id": "05",
                "name": "Construction",
                "status": "WAITING",
            },
            {
                "stage_id": "06",
                "name": "Outcomes",
                "status": "WAITING",
            },
            {
                "stage_id": "07",
                "name": "Expectancy",
                "status": "WAITING",
            },
            {
                "stage_id": "08",
                "name": "Ranking / selection / portfolio",
                "status": "WAITING",
            },
        ],
        "next_gate": "RUN_01A_FRED_WEEKLY_STATE",
    }


def build_ledger(evidence: dict[str, Any]) -> str:
    fred = evidence["fred"]
    market = evidence["market"]
    return f"""# SignalForge Active Canonical Rebuild Ledger

```text
tracker     : workflow/current
run files   : artifacts/current_run
canonical   : data/canonical
universe    : 193 symbols
excluded    : GLDM
coverage    : through 2026-08-27
next gate   : RUN_01A_FRED_WEEKLY_STATE
```

## Tracker rule

This ledger records only physically proven workflow gates.

A failure that occurs only while writing tracking metadata does not invalidate
an upstream data artifact that has already passed its physical validation.

No parallel historical/current tracker is used.

## Accepted gates

- 00 Data acquisition: ACCEPTED
  - decision: DATA_ACQUISITION_READY
  - coverage: through 2026-08-27
- 00 Data validation: ACCEPTED
  - decision: DATA_ACQUISITION_AND_VALIDATION_CLOSED
- 00 Options incremental normalization: ACCEPTED
  - decision: OPTION_DATASET_INCREMENTAL_READY_FOR_STATE
  - coverage: through 2026-08-27
- 00D State-source compatibility materialization: ACCEPTED
  - decision: INCREMENTAL_STATE_COMPATIBILITY_SOURCES_READY
  - v1.0.43 materialization succeeded physically
  - later KeyError was tracker-only

## 00D physical acceptance

### FRED staged source

```text
path              : artifacts/current_run/00_sources/fred/signalforge_fred_regime_pipeline.json
regime rows       : {fred['row_count']}
terminal date     : {fred['terminal_date']}
tail parity dates : {fred['tail_parity_dates']}
tail mismatches   : 0
August surface    : 2026-08-24 -> 2026-08-27
```

### Market staged source

```text
path                    : artifacts/current_run/00_sources/market_price/signalforge_qc_replay_market_price_behavior_input.json
rows                    : {market['row_count']:,}
symbols                 : {market['symbol_count']}
dates                   : {market['date_count']}
terminal date           : {market['terminal_date']}
duplicate symbol/dates  : 0
GLDM present            : no
historical deficit dates: {market['historical_deficit_date_count']}
historical min symbols  : {market['historical_min_symbols']}
historical max symbols  : {market['historical_max_symbols']}
2026-08-25 rows         : {market['target_date_counts']['2026-08-25']}
2026-08-26 rows         : {market['target_date_counts']['2026-08-26']}
2026-08-27 rows         : {market['target_date_counts']['2026-08-27']}
```

Historical Market availability gaps are preserved. Missing historical bars are
not fabricated.

## Active rebuild sequence

```text
01A FRED Weekly State                         NEXT
01B1 Market Asset Behavior State              WAITING
01B2 Full-calendar Regime Date Map            WAITING
01B3 Historical Asset Behavior/Regime History WAITING
01C Historical Option State                   WAITING
01D Unified State Feature History             WAITING
02 Forecast - frozen v1.4.8                   WAITING
03 Opportunity - v1.5.19                      WAITING
04 Strategy-family eligibility                WAITING
05 Construction                               WAITING
06 Outcomes                                   WAITING
07 Expectancy                                 WAITING
08 Ranking / selection / portfolio            WAITING
```

## State source contracts

FRED State consumes:

```text
artifacts/current_run/00_sources/fred/
signalforge_fred_regime_pipeline.json
```

Market/Behavior State consumes:

```text
artifacts/current_run/00_sources/market_price/
signalforge_qc_replay_market_price_behavior_input.json
```

Historical Option State consumes the repaired normalized ThetaData authority,
not the legacy flat option execution-features file:

```text
data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/
options_data/thetadata_option_normalized_authority_v1576
```

## Required workflow update rule

After each accepted stage, update exactly these three surfaces:

```text
workflow/current/workflow_contract.json
workflow/current/workflow_ledger.md
artifacts/current_run/workflow_manifest.json
```

Do not create a second workflow tracker.

## Current resume point

Run the existing 01A FRED Weekly State workflow against the accepted staged
FRED and Market sources through 2026-08-27.

After 01A is accepted, continue sequentially to 01B1.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()

    print("\n--- workflow tracker physical-state rebaseline v1.0.44 ---")
    print(f"repository root:   {repo}")
    print("data mutation:      NONE")
    print("State derivation:   NONE")
    print("canonical mutation: NONE")
    print("purpose:            make workflow/current match verified physical state")

    evidence = validate_v1043(repo)

    print("\n--- verified physical state ---")
    print(
        f"FRED:   rows={evidence['fred']['row_count']} "
        f"terminal={evidence['fred']['terminal_date']} "
        f"tail_mismatches={evidence['fred']['tail_parity_mismatches']}"
    )
    print(
        f"Market: rows={evidence['market']['row_count']:,} "
        f"symbols={evidence['market']['symbol_count']} "
        f"dates={evidence['market']['date_count']} "
        f"terminal={evidence['market']['terminal_date']}"
    )
    print(
        f"Market historical deficit dates: "
        f"{evidence['market']['historical_deficit_date_count']}"
    )

    contract = build_contract(evidence)
    ledger = build_ledger(evidence)

    contract_path = repo / CONTRACT_REL
    ledger_path = repo / LEDGER_REL
    manifest_path = repo / MANIFEST_REL

    atomic_json(contract_path, contract)
    atomic_text(ledger_path, ledger)

    if manifest_path.is_file():
        manifest = read_json(manifest_path)
        if not isinstance(manifest, dict):
            manifest = {}
    else:
        manifest = {}

    manifest["active_workflow"] = {
        "contract_version": CONTRACT_VERSION,
        "tracker_rebaseline_version": VERSION,
        "decision": "WORKFLOW_TRACKER_REBASELINED_TO_VERIFIED_PHYSICAL_STATE",
        "coverage_through": "2026-08-27",
        "research_symbol_count": 193,
        "excluded_symbols": ["GLDM"],
        "accepted_through": "00D_state_source_compatibility",
        "next_gate": "RUN_01A_FRED_WEEKLY_STATE",
        "updated_utc": utc_now(),
    }
    atomic_json(manifest_path, manifest)

    removed = []
    for rel in DRIFT_FILES:
        path = repo / rel
        if path.exists():
            path.unlink()
            removed.append(str(rel).replace("\\", "/"))

    print("\n--- tracker rebaseline compact ---")
    print("workflow_contract.json: UPDATED")
    print("workflow_ledger.md:      UPDATED")
    print("workflow_manifest.json:  UPDATED")
    print(f"parallel drift files removed: {len(removed)}")
    print("data/source outputs:     NOT RERUN")
    print("State:                   NOT RERUN")
    print("canonical mutation:      NONE")
    print("decision: WORKFLOW_TRACKER_REBASELINED_TO_VERIFIED_PHYSICAL_STATE")
    print("next gate: RUN_01A_FRED_WEEKLY_STATE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
