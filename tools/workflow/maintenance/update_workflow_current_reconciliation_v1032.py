from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

VERSION = "1.0.32"
THROUGH_DATE = "2026-08-27"

WORKFLOW_CONTRACT = Path("workflow/current/workflow_contract.json")
CLOSURE_JSON = Path("workflow/current/data_acquisition_validation_closure_v100.json")
CLOSURE_MD = Path("workflow/current/data_acquisition_validation_closure_v100.md")

RECON_JSON = Path("workflow/current/source_materialization_reconciliation_v100.json")
RECON_MD = Path("workflow/current/source_materialization_reconciliation_v100.md")

STAGE_SOURCES = Path("tools/workflow/stage_current_sources.ps1")
FRED_WEEKLY = Path("tools/workflow/run_refresh_current_fred_weekly.ps1")
ASSET_BEHAVIOR = Path("tools/workflow/run_refresh_current_asset_behavior.ps1")

# Known reverse-engineering helpers that can survive v1.0.31 because their file
# names did not match the package marker exactly.
SUPERSEDED_STATE_PATTERNS = (
    re.compile(r".*v1021\.py$", re.I),
    re.compile(r".*v1022\.py$", re.I),
    re.compile(r".*v1023\.py$", re.I),
    re.compile(r".*v1024\.py$", re.I),
    re.compile(r".*v1025\.py$", re.I),
    re.compile(r".*v1026\.py$", re.I),
    re.compile(r".*v1027\.py$", re.I),
    re.compile(r".*v1028\.py$", re.I),
    re.compile(r".*v1029\.py$", re.I),
    re.compile(r".*v1030\.py$", re.I),
)

SUPERSEDED_CONTENT_TERMS = (
    "incremental state source",
    "incremental state exact binding",
    "incremental state derivation interface",
    "incremental fred + market derivations",
    "fred authority contract bridge",
    "fred pit -> frozen v1.5.11 bridge",
    "stateful fred pit",
    "fred bridge shape attribution",
    "fred pit -> core regime",
)

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def atomic_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".next")
    temp.write_text(
        json.dumps(payload, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(temp, path)

def atomic_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".next")
    temp.write_text(text, encoding="ascii", errors="replace")
    os.replace(temp, path)

def inspect_current_source_scripts(repo: Path):
    checks = []

    stage_path = repo / STAGE_SOURCES
    fred_path = repo / FRED_WEEKLY
    asset_path = repo / ASSET_BEHAVIOR

    for p, role in (
        (stage_path, "stage_current_sources"),
        (fred_path, "run_refresh_current_fred_weekly"),
        (asset_path, "run_refresh_current_asset_behavior"),
    ):
        if not p.exists():
            checks.append({
                "role": role,
                "path": str(p.relative_to(repo)),
                "exists": False,
                "execution_state": "BLOCKED_MISSING_SCRIPT",
            })
            continue

        text = p.read_text(encoding="utf-8-sig", errors="replace")
        item = {
            "role": role,
            "path": str(p.relative_to(repo)),
            "exists": True,
            "execution_state": "RECONCILIATION_REQUIRED",
            "evidence": [],
        }

        if role == "stage_current_sources":
            patterns = (
                (
                    "fred_legacy_canonical",
                    r"source_support\\fred_regime\\fred_regime_pipeline\\signalforge_fred_regime_pipeline\.json",
                ),
                (
                    "market_legacy_canonical",
                    r"source_raw\\market_price\\signalforge_qc_replay_market_price_behavior_input\.json",
                ),
                (
                    "legacy_options_execution_features",
                    r"source_raw\\options_data\\signalforge_option_contract_execution_features_v21\.jsonl",
                ),
            )
            for name, pattern in patterns:
                item["evidence"].append({
                    "name": name,
                    "present": bool(re.search(pattern, text, flags=re.I)),
                })

        elif role == "run_refresh_current_fred_weekly":
            m = re.search(
                r"--target-date\s+([0-9]{4}-[0-9]{2}-[0-9]{2})",
                text,
                flags=re.I,
            )
            item["evidence"].append({
                "name": "hard_coded_target_date",
                "value": m.group(1) if m else None,
                "stale_vs_closed_data": bool(m and m.group(1) < THROUGH_DATE),
            })
            item["evidence"].append({
                "name": "expects_standard_current_run_fred_source",
                "present": (
                    "artifacts\\current_run\\00_sources\\fred"
                    in text
                ),
            })

        elif role == "run_refresh_current_asset_behavior":
            item["evidence"].append({
                "name": "expects_standard_current_run_market_source",
                "present": (
                    "artifacts\\current_run\\00_sources\\market_price"
                    in text
                ),
            })

        checks.append(item)

    return checks

def remove_superseded_state_helpers(repo: Path):
    state_dir = repo / "tools/workflow/state"
    removed = []
    if not state_dir.exists():
        return removed

    for p in list(state_dir.glob("*.py")):
        if not any(rx.match(p.name) for rx in SUPERSEDED_STATE_PATTERNS):
            continue
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace").lower()
        except Exception:
            continue
        if not any(term in text for term in SUPERSEDED_CONTENT_TERMS):
            continue
        p.unlink()
        removed.append(str(p.relative_to(repo)))

    return sorted(removed)

def decision_is_green(obj, decision):
    if not isinstance(obj, dict):
        return False
    if obj.get("decision") == decision:
        if obj.get("blocker_count", 0) not in (0, None):
            return False
        if "is_ready" in obj and obj.get("is_ready") is not True:
            return False
        return True
    for value in obj.values():
        if isinstance(value, dict) and decision_is_green(value, decision):
            return True
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and decision_is_green(item, decision):
                    return True
    return False

def update_contract(contract, closure, script_checks, removed):
    now = utc_now()

    contract["data_acquisition_validation_closure"] = {
        "status": "closed_accepted",
        "coverage_through": THROUGH_DATE,
        "decision": "DATA_ACQUISITION_AND_VALIDATION_CLOSED_RETURN_TO_WORKFLOW",
        "closure_state": "CLOSED_DATA_ACQUISITION_AND_SOURCE_VALIDATION",
        "blocker_count": 0,
        "closure_lock": str(CLOSURE_JSON).replace("/", "\\"),
        "closure_ledger": str(CLOSURE_MD).replace("/", "\\"),
        "updated_utc": now,
    }

    contract["current_source_materialization"] = {
        "status": "reconciliation_required",
        "state_execution_authorized": False,
        "reason": (
            "Permanent acquisition and validation are closed through 2026-08-27, "
            "but current source-staging/refresh scripts still point at legacy "
            "historical source payloads and/or a 2026-08-24 target."
        ),
        "standard_outputs": {
            "fred": (
                "artifacts\\current_run\\00_sources\\fred\\"
                "signalforge_fred_regime_pipeline.json"
            ),
            "market_price": (
                "artifacts\\current_run\\00_sources\\market_price\\"
                "signalforge_qc_replay_market_price_behavior_input.json"
            ),
        },
        "script_evidence": script_checks,
        "must_not_run_unmodified": [
            str(STAGE_SOURCES).replace("/", "\\"),
            str(FRED_WEEKLY).replace("/", "\\"),
            str(ASSET_BEHAVIOR).replace("/", "\\"),
        ],
        "required_reconciliation": [
            "Materialize the standard FRED current source from the permanent FRED PIT authority through 2026-08-27 using the existing workflow owner.",
            "Materialize the standard Market current source from the permanent Market authority through 2026-08-27 using the existing workflow owner.",
            "Parameterize/remove the stale 2026-08-24 FRED weekly target date.",
            "After source materialization is current, run the existing State refresh workflow.",
        ],
        "decision": "SOURCE_MATERIALIZATION_RECONCILIATION_REQUIRED",
        "next_gate": (
            "RECONCILE_EXISTING_SOURCE_MATERIALIZATION_WITH_PERMANENT_AUTHORITIES"
        ),
        "updated_utc": now,
    }

    contract["current_pipeline_position"] = {
        "stage": "source_materialization_reconciliation",
        "data_stage_closed": True,
        "state_stage_started": False,
        "coverage_through": THROUGH_DATE,
        "decision": "RETURNED_TO_EXISTING_WORKFLOW_BOUNDARY",
        "next_gate": (
            "RECONCILE_EXISTING_SOURCE_MATERIALIZATION_WITH_PERMANENT_AUTHORITIES"
        ),
        "updated_utc": now,
    }

    contract["workflow_current_maintenance"] = {
        "last_update_version": VERSION,
        "last_update_utc": now,
        "superseded_downstream_scaffolding_removed": removed,
    }

    return contract

def build_reconciliation(script_checks, removed):
    return {
        "artifact_type": "signalforge_source_materialization_reconciliation",
        "version": "1.0.0",
        "created_utc": utc_now(),
        "is_ready": False,
        "blocker_count": 0,
        "data_stage_closed": True,
        "state_execution_authorized": False,
        "coverage_through": THROUGH_DATE,
        "decision": "SOURCE_MATERIALIZATION_RECONCILIATION_REQUIRED",
        "reason": (
            "Existing State consumers are valid workflow components, but the "
            "current source staging path has not yet been reconciled with the "
            "permanent acquisition authorities through 2026-08-27."
        ),
        "observed_current_workflow": script_checks,
        "superseded_helpers_removed": removed,
        "standard_source_contract": {
            "fred": (
                "artifacts\\current_run\\00_sources\\fred\\"
                "signalforge_fred_regime_pipeline.json"
            ),
            "market_price": (
                "artifacts\\current_run\\00_sources\\market_price\\"
                "signalforge_qc_replay_market_price_behavior_input.json"
            ),
        },
        "next_gate": (
            "RECONCILE_EXISTING_SOURCE_MATERIALIZATION_WITH_PERMANENT_AUTHORITIES"
        ),
    }

def reconciliation_markdown(payload):
    lines = [
        "# SignalForge Source Materialization Reconciliation",
        "",
        "```text",
        "data stage          : CLOSED",
        f"coverage            : through {THROUGH_DATE}",
        "state execution     : NOT AUTHORIZED YET",
        "reason              : current source staging is stale vs permanent authorities",
        "decision            : SOURCE_MATERIALIZATION_RECONCILIATION_REQUIRED",
        "next gate           : RECONCILE_EXISTING_SOURCE_MATERIALIZATION_WITH_PERMANENT_AUTHORITIES",
        "```",
        "",
        "## Do not run unmodified",
        "",
    ]
    for x in payload["observed_current_workflow"]:
        lines.append(f"- `{x['path']}`")
    lines += [
        "",
        "## Required reconciliation",
        "",
        "- Materialize the standard current-run FRED source from the permanent FRED PIT authority through 2026-08-27.",
        "- Materialize the standard current-run Market source from the permanent Market authority through 2026-08-27.",
        "- Remove/parameterize the FRED Weekly hard-coded 2026-08-24 target.",
        "- Then resume the existing State refresh workflow.",
        "",
        "No acquisition or validation rerun is required.",
        "",
    ]
    return "\n".join(lines)

def update_closure(closure):
    closure["return_to_workflow"] = {
        "status": "RECONCILIATION_REQUIRED_BEFORE_STATE_EXECUTION",
        "next_gate": (
            "RECONCILE_EXISTING_SOURCE_MATERIALIZATION_WITH_PERMANENT_AUTHORITIES"
        ),
        "reason": (
            "Existing current-source scripts still stage legacy historical "
            "payloads and the FRED Weekly wrapper remains targeted to 2026-08-24."
        ),
    }
    closure["updated_utc"] = utc_now()
    return closure

def closure_markdown_replace(text):
    lines = []
    for line in text.splitlines():
        if line.strip().startswith("next"):
            lines.append(
                "next          : RECONCILE_EXISTING_SOURCE_MATERIALIZATION_WITH_PERMANENT_AUTHORITIES"
            )
        else:
            lines.append(line)
    lines += [
        "",
        "## Workflow-current correction",
        "",
        "The data stage is closed through 2026-08-27, but the existing current-source",
        "staging wrappers still reference historical source payloads and the FRED",
        "Weekly wrapper is still targeted to 2026-08-24. State execution remains",
        "unauthorized until source materialization is reconciled with the permanent",
        "acquisition authorities.",
        "",
    ]
    return "\n".join(lines)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()
    repo = Path(a.repository_root).resolve()

    print("\n--- workflow/current reconciliation v1.0.32 ---", flush=True)
    print(f"repository root:      {repo}", flush=True)
    print("canonical mutation:   NONE", flush=True)
    print("data reruns:          NONE", flush=True)
    print("scope:                workflow/current + exact stale source-workflow evidence", flush=True)

    contract_path = repo / WORKFLOW_CONTRACT
    closure_path = repo / CLOSURE_JSON
    closure_md_path = repo / CLOSURE_MD

    blockers = []
    for p, label in (
        (contract_path, "workflow_contract"),
        (closure_path, "data_closure_lock"),
        (closure_md_path, "data_closure_ledger"),
    ):
        if not p.exists():
            blockers.append(f"missing:{label}:{p}")

    if blockers:
        print("\n--- blockers ---", flush=True)
        for b in blockers:
            print(f"- {b}", flush=True)
        return 2

    contract = read_json(contract_path)
    closure = read_json(closure_path)

    if not decision_is_green(contract, "DATA_ACQUISITION_READY"):
        blockers.append("workflow_contract_missing_green_DATA_ACQUISITION_READY")
    if not decision_is_green(contract, "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE"):
        blockers.append(
            "workflow_contract_missing_green_OPTION_DATASET_INCREMENTAL_READY_FOR_STATE"
        )
    if closure.get("decision") != "DATA_ACQUISITION_AND_VALIDATION_CLOSED":
        # v1.0.31 lock uses this decision internally; tolerate the top-level
        # return-to-workflow variant if already patched.
        if closure.get("decision") != "DATA_ACQUISITION_AND_VALIDATION_CLOSED_RETURN_TO_WORKFLOW":
            blockers.append(
                f"unexpected_closure_decision:{closure.get('decision')}"
            )
    if closure.get("blocker_count") not in (0, None):
        blockers.append("data_closure_has_blockers")

    if blockers:
        print("\n--- blockers ---", flush=True)
        for b in blockers:
            print(f"- {b}", flush=True)
        return 2

    removed = remove_superseded_state_helpers(repo)
    script_checks = inspect_current_source_scripts(repo)

    contract = update_contract(contract, closure, script_checks, removed)
    closure = update_closure(closure)
    recon = build_reconciliation(script_checks, removed)

    atomic_json(contract_path, contract)
    atomic_json(closure_path, closure)
    atomic_json(repo / RECON_JSON, recon)
    atomic_text(repo / RECON_MD, reconciliation_markdown(recon))

    old_md = closure_md_path.read_text(
        encoding="ascii", errors="replace"
    )
    atomic_text(closure_md_path, closure_markdown_replace(old_md))

    print("\n--- current source workflow evidence ---", flush=True)
    for item in script_checks:
        print(f"{item['path']}: {item['execution_state']}", flush=True)
        for ev in item.get("evidence", []):
            print(f"  {ev}", flush=True)

    print("\n--- cleanup ---", flush=True)
    print(f"additional superseded helpers removed: {len(removed)}", flush=True)
    for x in removed:
        print(f"  {x}", flush=True)

    print("\n--- workflow/current compact ---", flush=True)
    print("data acquisition:          CLOSED", flush=True)
    print("source validation:         CLOSED", flush=True)
    print(f"coverage through:          {THROUGH_DATE}", flush=True)
    print("source materialization:    RECONCILIATION_REQUIRED", flush=True)
    print("state execution authorized:False", flush=True)
    print("canonical mutation:        NONE", flush=True)
    print("data reruns:               NONE", flush=True)
    print("workflow/current updated:  True", flush=True)
    print(
        "next gate:                 "
        "RECONCILE_EXISTING_SOURCE_MATERIALIZATION_WITH_PERMANENT_AUTHORITIES",
        flush=True,
    )
    print(f"contract:                  {contract_path}", flush=True)
    print(f"closure lock:              {closure_path}", flush=True)
    print(f"reconciliation lock:       {repo / RECON_JSON}", flush=True)
    print(f"reconciliation ledger:     {repo / RECON_MD}", flush=True)

    return 0

if __name__ == "__main__":
    raise SystemExit(main())
