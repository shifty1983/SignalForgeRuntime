from __future__ import annotations

import argparse
import ast
import json
import os
from datetime import datetime, timezone
from pathlib import Path

VERSION = "1.0.33"
THROUGH_DATE = "2026-08-27"

WORKFLOW_CONTRACT = Path("workflow/current/workflow_contract.json")
CLOSURE_JSON = Path("workflow/current/data_acquisition_validation_closure_v100.json")
TRACKER_JSON = Path("workflow/current/historical_canonical_rebuild_tracker_v100.json")
TRACKER_MD = Path("workflow/current/historical_canonical_rebuild_tracker_v100.md")

FRED_CLI = Path("src/signalforge/data/fred_regime_refresh_cli.py")
MARKET_CLI = Path("src/signalforge/data/daily_eod_refresh_cli.py")

def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def atomic_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".next")
    temp.write_text(json.dumps(obj, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temp, path)

def atomic_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".next")
    temp.write_text(text, encoding="ascii", errors="replace")
    os.replace(temp, path)

def parse_cli(path: Path):
    src = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(src)
    result = {"path": str(path), "subcommands": {}, "global_args": []}

    parser_vars = {}
    subparser_dest = None

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    if isinstance(node.value, ast.Call):
                        func = node.value.func
                        if isinstance(func, ast.Attribute) and func.attr == "add_parser":
                            name = None
                            if node.value.args and isinstance(node.value.args[0], ast.Constant):
                                name = node.value.args[0].value
                            if isinstance(name, str):
                                parser_vars[target.id] = name
                                result["subcommands"].setdefault(name, {"args": []})

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "add_argument":
            continue
        owner = node.func.value
        flags = []
        for a in node.args:
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                flags.append(a.value)
        kwargs = {}
        for kw in node.keywords:
            if kw.arg in ("default", "required", "action", "nargs", "type"):
                try:
                    kwargs[kw.arg] = ast.literal_eval(kw.value)
                except Exception:
                    if isinstance(kw.value, ast.Name):
                        kwargs[kw.arg] = kw.value.id
                    elif isinstance(kw.value, ast.Attribute):
                        try:
                            kwargs[kw.arg] = ast.unparse(kw.value)
                        except Exception:
                            pass
        item = {"line": node.lineno, "flags": flags, "kwargs": kwargs}
        if isinstance(owner, ast.Name) and owner.id in parser_vars:
            result["subcommands"][parser_vars[owner.id]]["args"].append(item)
        else:
            result["global_args"].append(item)

    for sub in result["subcommands"].values():
        sub["args"].sort(key=lambda x: x["line"])
    result["global_args"].sort(key=lambda x: x["line"])
    return result

def update_workflow_contract(contract):
    now = utc_now()

    # Remove the mistaken "current operational pipeline" framing from v1.0.32.
    contract.pop("current_source_materialization", None)
    contract.pop("current_pipeline_position", None)

    contract["active_canonical_rebuild"] = {
        "status": "active",
        "tracker_role": (
            "workflow/current tracks the active end-to-end canonical rebuild; "
            "artifacts/current_run contains artifacts created by this run"
        ),
        "workstream": "HISTORICAL",
        "coverage_through": THROUGH_DATE,
        "completed": {
            "00_data_acquisition": {
                "status": "accepted",
                "decision": "DATA_ACQUISITION_READY",
            },
            "00_data_validation": {
                "status": "accepted",
                "decision": "DATA_ACQUISITION_AND_VALIDATION_CLOSED",
            },
            "00_options_incremental_normalization": {
                "status": "accepted",
                "decision": "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE",
            },
        },
        "active_stage": {
            "stage_id": "01_historical_source_materialization",
            "status": "next",
            "purpose": (
                "materialize the corrected accepted dataset into the standard "
                "historical source inputs consumed by the existing State workflow"
            ),
        },
        "waiting_stages": [
            "02_historical_state",
            "03_historical_forecast",
            "04_historical_opportunity",
            "05_historical_strategy_family_eligibility",
            "06_historical_construction",
            "07_historical_outcomes",
            "08_historical_expectancy",
            "09_historical_ranking_selection_portfolio",
        ],
        "decision": "HISTORICAL_CANONICAL_REBUILD_RESUMED_AFTER_DATA_REPAIR",
        "next_gate": "RUN_HISTORICAL_SOURCE_MATERIALIZATION",
        "updated_utc": now,
    }

    contract["workflow_current_semantics"] = {
        "workflow_current": (
            "persistent tracker for the active canonical rebuild"
        ),
        "artifacts_current_run": (
            "files produced during the active canonical rebuild"
        ),
        "canonical": (
            "durable accepted authorities and final promoted canonical outputs"
        ),
        "current_vs_historical_rule": (
            "CURRENT and HISTORICAL describe artifact semantics, not separate "
            "workflow/current trackers"
        ),
        "updated_utc": now,
    }

    contract["workflow_current_maintenance"] = {
        "last_update_version": VERSION,
        "last_update_utc": now,
    }

    return contract

def tracker_payload(fred_cli, market_cli):
    return {
        "artifact_type": "signalforge_historical_canonical_rebuild_tracker",
        "version": "1.0.0",
        "created_utc": utc_now(),
        "workstream": "HISTORICAL",
        "coverage_through": THROUGH_DATE,
        "tracker_semantics": {
            "workflow_current": "active end-to-end canonical rebuild tracker",
            "artifacts_current_run": "artifacts produced during this rebuild",
            "canonical": "accepted durable authorities / promoted final outputs",
        },
        "stages": [
            {
                "stage": "00_data_acquisition",
                "status": "ACCEPTED",
                "decision": "DATA_ACQUISITION_READY",
            },
            {
                "stage": "00_data_validation",
                "status": "ACCEPTED",
                "decision": "DATA_ACQUISITION_AND_VALIDATION_CLOSED",
            },
            {
                "stage": "00_options_incremental_normalization",
                "status": "ACCEPTED",
                "decision": "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE",
            },
            {
                "stage": "01_historical_source_materialization",
                "status": "NEXT",
                "decision": None,
            },
            {
                "stage": "02_historical_state",
                "status": "WAITING",
                "decision": None,
            },
            {
                "stage": "03_historical_forecast",
                "status": "WAITING",
                "decision": None,
            },
            {
                "stage": "04_historical_opportunity",
                "status": "WAITING",
                "decision": None,
            },
            {
                "stage": "05_historical_strategy_family_eligibility",
                "status": "WAITING",
                "decision": None,
            },
            {
                "stage": "06_historical_construction",
                "status": "WAITING",
                "decision": None,
            },
            {
                "stage": "07_historical_outcomes",
                "status": "WAITING",
                "decision": None,
            },
            {
                "stage": "08_historical_expectancy",
                "status": "WAITING",
                "decision": None,
            },
            {
                "stage": "09_historical_ranking_selection_portfolio",
                "status": "WAITING",
                "decision": None,
            },
        ],
        "existing_source_materialization_interfaces": {
            "fred": fred_cli,
            "market": market_cli,
        },
        "decision": "HISTORICAL_CANONICAL_REBUILD_RESUMED_AFTER_DATA_REPAIR",
        "next_gate": "RUN_HISTORICAL_SOURCE_MATERIALIZATION",
    }

def tracker_markdown(payload):
    lines = [
        "# SignalForge Historical Canonical Rebuild Tracker",
        "",
        "```text",
        "workstream  : HISTORICAL",
        f"coverage    : through {THROUGH_DATE}",
        "tracker     : workflow/current",
        "run files   : artifacts/current_run",
        "next gate   : RUN_HISTORICAL_SOURCE_MATERIALIZATION",
        "```",
        "",
        "## Stage status",
        "",
    ]
    for item in payload["stages"]:
        lines.append(
            f"- {item['stage']}: {item['status']}"
            + (f" ({item['decision']})" if item.get("decision") else "")
        )
    lines += [
        "",
        "## Semantics",
        "",
        "- `workflow/current` tracks this active end-to-end canonical rebuild.",
        "- `artifacts/current_run` contains artifacts created during this rebuild.",
        "- `data/canonical` contains accepted durable authorities and final promoted outputs.",
        "- CURRENT vs HISTORICAL describes artifact semantics; it does not create separate trackers.",
        "",
    ]
    return "\n".join(lines)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()
    repo = Path(a.repository_root).resolve()

    print("\n--- resume HISTORICAL canonical rebuild v1.0.33 ---", flush=True)
    print(f"repository root:      {repo}", flush=True)
    print("workstream:           HISTORICAL", flush=True)
    print("canonical mutation:   NONE", flush=True)
    print("data reruns:          NONE", flush=True)
    print("purpose:              restore tracker semantics and advance to historical source materialization", flush=True)

    contract_path = repo / WORKFLOW_CONTRACT
    closure_path = repo / CLOSURE_JSON
    fred_path = repo / FRED_CLI
    market_path = repo / MARKET_CLI

    blockers = []
    for p, label in (
        (contract_path, "workflow_contract"),
        (closure_path, "data_closure"),
        (fred_path, "fred_materialization_cli"),
        (market_path, "market_materialization_cli"),
    ):
        if not p.exists():
            blockers.append(f"missing:{label}:{p}")

    if blockers:
        print("\n--- blockers ---")
        for b in blockers:
            print(f"- {b}")
        return 2

    closure = read_json(closure_path)
    if closure.get("blocker_count") not in (0, None):
        blockers.append("data_closure_has_blockers")

    if blockers:
        print("\n--- blockers ---")
        for b in blockers:
            print(f"- {b}")
        return 2

    fred_cli = parse_cli(fred_path)
    market_cli = parse_cli(market_path)

    contract = read_json(contract_path)
    contract = update_workflow_contract(contract)
    payload = tracker_payload(fred_cli, market_cli)

    atomic_json(contract_path, contract)
    atomic_json(repo / TRACKER_JSON, payload)
    atomic_text(repo / TRACKER_MD, tracker_markdown(payload))

    print("\n--- existing historical source materialization interfaces ---", flush=True)
    print("\nFRED:", flush=True)
    for name, sub in fred_cli["subcommands"].items():
        print(f"  subcommand: {name}", flush=True)
        for arg in sub["args"]:
            print(f"    line {arg['line']}: {' '.join(arg['flags'])} {arg['kwargs']}", flush=True)

    print("\nMarket:", flush=True)
    for name, sub in market_cli["subcommands"].items():
        print(f"  subcommand: {name}", flush=True)
        for arg in sub["args"]:
            print(f"    line {arg['line']}: {' '.join(arg['flags'])} {arg['kwargs']}", flush=True)

    print("\n--- historical rebuild compact ---", flush=True)
    print("00 data acquisition:      ACCEPTED", flush=True)
    print("00 data validation:       ACCEPTED", flush=True)
    print("00 option normalization:  ACCEPTED", flush=True)
    print("01 source materialization:NEXT", flush=True)
    print("02 historical State:      WAITING", flush=True)
    print("canonical mutation:       NONE", flush=True)
    print("data reruns:              NONE", flush=True)
    print("workflow/current updated: True", flush=True)
    print("decision:                 HISTORICAL_CANONICAL_REBUILD_RESUMED_AFTER_DATA_REPAIR", flush=True)
    print("next gate:                RUN_HISTORICAL_SOURCE_MATERIALIZATION", flush=True)
    print(f"tracker:                  {repo / TRACKER_JSON}", flush=True)
    print(f"ledger:                   {repo / TRACKER_MD}", flush=True)

    return 0

if __name__ == "__main__":
    raise SystemExit(main())
