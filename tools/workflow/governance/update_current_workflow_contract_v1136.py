from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.136"
DECISION_DATE = "2026-08-28"
CURRENT_DATA_DATE = "2026-08-27"

WORKFLOW_DIR_REL = Path("workflow/current")
HISTORY_DIR_REL = WORKFLOW_DIR_REL / "_history"

TARGET_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

# Accepted/authoritative artifacts. Diagnostics that were superseded are
# deliberately omitted from the accepted chain and retained separately below.
STAGES = [
    {
        "id": "01_state",
        "name": "State Estimation",
        "runtime_role": "Describe the current macro, asset, volatility, surface, event, and liquidity state.",
        "status": "COMPLETE_PRESERVED",
        "artifact_mode": "directory_inventory",
        "artifact_dirs": [
            "artifacts/current_run/01_state",
        ],
        "known_artifacts": [],
        "known_creator_names": [
            "run_forecast_weekly_regime_history_rebuild_v1511.ps1",
        ],
        "notes": [
            "Current workflow is anchored to the refreshed 2026-08-27 dataset.",
            "The exact current State producer should be taken from physical provenance in current_run/01_state; v1.5.11 is retained as a known constructor lineage reference, not blindly asserted as the refreshed-run wrapper.",
        ],
    },
    {
        "id": "02_forecast",
        "name": "Forecast",
        "runtime_role": "Produce calibrated quantitative descriptors of likely future market states.",
        "status": "COMPLETE_ACCEPTED",
        "artifact_mode": "explicit",
        "known_artifacts": [
            "artifacts/current_run/02_forecast/02C_frozen_v148/signalforge_calibrated_forecast_replay_v148.jsonl",
        ],
        "known_creator_names": [
            "APPLY_calibrated_multi_target_forecasting_freeze_v148.ps1",
            "VALIDATE_calibrated_multi_target_forecasting_v148.ps1",
        ],
        "notes": [
            "Frozen calibrated Forecast v1.4.8 is the quantitative authority.",
            "965 rows: 193 symbols x horizons 5,10,20,40,60.",
        ],
    },
    {
        "id": "03_opportunity",
        "name": "Opportunity Characterization",
        "runtime_role": "Characterize the economic opportunity without duplicating Forecast or selecting strategy families.",
        "status": "COMPLETE_ACCEPTED",
        "artifact_mode": "explicit",
        "known_artifacts": [
            "artifacts/current_run/03_opportunity/signalforge_forecast_native_opportunity_v1519.jsonl",
            "artifacts/current_run/03_opportunity/opportunity_stage_summary.json",
        ],
        "known_creator_names": [
            "install_forecast_native_opportunity_engine_v1519.ps1",
        ],
        "notes": [
            "Opportunity v1.5.19 is characterization/context.",
            "Forecast remains authoritative for numeric forecast values.",
            "Strategy Family Eligibility is not part of the current live path.",
        ],
    },
    {
        "id": "04a_current_option_chain",
        "name": "Current Option Authority / Chain Materialization",
        "runtime_role": "Provide the physical current option contracts used by Construction/Search.",
        "status": "COMPLETE_ACCEPTED",
        "artifact_mode": "explicit",
        "known_artifacts": [
            "artifacts/current_run/04_current_option_chain/signalforge_current_option_chain_20260827_v1120.jsonl",
            "artifacts/current_run/04_current_option_chain/current_option_chain_materialization_summary_v1120.json",
        ],
        "known_creator_names": [
            "run_exact_current_option_chain_materialization_v1120.py",
            "run_exact_current_option_chain_materialization_v1120.ps1",
        ],
        "notes": [
            "168,416 current contracts for 2026-08-27.",
            "Physical normalized ThetaData authority; stale v21 compatibility snapshot is prohibited.",
        ],
    },
    {
        "id": "04b_structure_search_request",
        "name": "Structure Search Request",
        "runtime_role": "Join Opportunity characterization with calibrated Forecast into the Construction/Search request contract.",
        "status": "COMPLETE_ACCEPTED",
        "artifact_mode": "explicit",
        "known_artifacts": [
            "artifacts/current_run/04_construction_search_request_shadow_v1125/signalforge_structure_search_request_rows_v1125.jsonl",
            "artifacts/current_run/04_construction_search_request_shadow_v1125/structure_search_request_stage_summary_v1125.json",
        ],
        "known_creator_names": [
            "run_search_request_from_opportunity_plus_forecast_v1125.py",
            "run_search_request_from_opportunity_plus_forecast_v1125.ps1",
        ],
        "notes": [
            "965 complete requests.",
            "No strategy/family keys.",
            "v1.0.115 Opportunity-only request is superseded and prohibited.",
        ],
    },
    {
        "id": "04c_adaptive_search_envelope",
        "name": "Forecast-Conditioned Adaptive Search Envelope",
        "runtime_role": "Bound the physical contract pool using actual listed expirations and forecast-conditioned strike corridors.",
        "status": "COMPLETE_ACCEPTED",
        "artifact_mode": "explicit",
        "known_artifacts": [
            "artifacts/current_run/04_adaptive_expiry_search_envelope_v1127/adaptive_search_envelope_summary_v1127.json",
            "artifacts/current_run/04_adaptive_expiry_search_envelope_v1127/adaptive_search_envelope_request_detail_v1127.jsonl",
        ],
        "known_creator_names": [
            "run_adaptive_expiry_search_envelope_v1127.py",
            "run_adaptive_expiry_search_envelope_v1127.ps1",
        ],
        "notes": [
            "Accepted base envelope: nearest 1 actual expiry in DTE 7..90, +/-1x expected move, one nearest strike/right fallback.",
            "Median 8 contracts/request, p95 42, max 160, zero uncovered requests.",
            "Cross-expiry structures require a second actual expiry as a geometry requirement, not a family-eligibility gate.",
        ],
    },
    {
        "id": "04d_registry_bounded_topology",
        "name": "Registry-Reconciled Bounded Construction Topology",
        "runtime_role": "Represent all concrete Construction grammars inside bounded forecast-conditioned pools without Cartesian enumeration.",
        "status": "COMPLETE_ACCEPTED",
        "artifact_mode": "explicit",
        "known_artifacts": [
            "artifacts/current_run/04_registry_reconciled_bounded_topology_v1129/construction_registry_contract_v1129.json",
            "artifacts/current_run/04_registry_reconciled_bounded_topology_v1129/registry_reconciled_bounded_topology_summary_v1129.json",
            "artifacts/current_run/04_registry_reconciled_bounded_topology_v1129/registry_reconciled_topology_request_detail_v1129.jsonl",
        ],
        "known_creator_names": [
            "run_registry_reconciled_bounded_topology_v1129.py",
            "run_registry_reconciled_bounded_topology_v1129.ps1",
        ],
        "notes": [
            "20 concrete live registry families are the grammar authority.",
            "Aliases are provenance only and are not independent families.",
            "Full Cartesian enumeration is prohibited.",
        ],
    },
    {
        "id": "04e_validator_bound_construction",
        "name": "Validator-Bound Bounded Candidate Generation",
        "runtime_role": "Prove bounded pools generate valid structures through the actual v1.5.46 Construction engine and frozen validators/generators.",
        "status": "COMPLETE_ACCEPTED_CANARY",
        "artifact_mode": "explicit",
        "known_artifacts": [
            "artifacts/current_run/04_validator_canary_mismatch_reconciliation_v1131/validator_canary_reconciled_rows_v1131.jsonl",
            "artifacts/current_run/04_validator_canary_mismatch_reconciliation_v1131/validator_canary_mismatch_reconciliation_summary_v1131.json",
        ],
        "known_creator_names": [
            "run_validator_canary_mismatch_reconciliation_v1131.py",
            "run_validator_canary_mismatch_reconciliation_v1131.ps1",
        ],
        "notes": [
            "20/20 live registry families reconciled.",
            "Actual streaming Construction v1.5.46 engine path is proven on canary structures.",
            "Full current candidate materialization has NOT yet been run.",
        ],
    },
    {
        "id": "04f_forecast_semantic_contract",
        "name": "Producer-Native Forecast Semantic Contract",
        "runtime_role": "Define the forecast descriptor contract used by downstream scenario/valuation logic without inventing cross-field identities.",
        "status": "COMPLETE_ACCEPTED",
        "artifact_mode": "explicit",
        "known_artifacts": [
            "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134/producer_native_forecast_semantic_contract_v1134.json",
            "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134/producer_native_forecast_source_evidence_v1134.json",
            "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134/producer_native_forecast_semantic_summary_v1134.json",
        ],
        "known_creator_names": [
            "run_producer_native_forecast_semantic_contract_v1134.py",
            "run_producer_native_forecast_semantic_contract_v1134.ps1",
        ],
        "notes": [
            "965/965 rows satisfy field-local producer-native rules.",
            "The v1.0.132 three-field moment/Jensen gate is retired.",
            "Forecast fields are calibrated descriptors; a joint scenario model is a separate downstream capability.",
        ],
    },
    {
        "id": "04g_horizon_repricing_capability",
        "name": "Horizon Repricing Capability Check",
        "runtime_role": "Determine whether an existing callable core option repricer can support forecast-horizon mark-to-market valuation.",
        "status": "COMPLETE_ACCEPTED_DIAGNOSTIC",
        "artifact_mode": "explicit",
        "known_artifacts": [
            "artifacts/current_run/04_horizon_repricing_api_canary_v1135/horizon_repricing_api_contract_v1135.json",
            "artifacts/current_run/04_horizon_repricing_api_canary_v1135/horizon_repricing_callable_attempts_v1135.json",
            "artifacts/current_run/04_horizon_repricing_api_canary_v1135/canary_horizon_repricing_coverage_v1135.json",
            "artifacts/current_run/04_horizon_repricing_api_canary_v1135/horizon_repricing_api_canary_summary_v1135.json",
        ],
        "known_creator_names": [
            "run_horizon_repricing_api_canary_v1135.py",
            "run_horizon_repricing_api_canary_v1135.ps1",
        ],
        "notes": [
            "Decision: NO_USABLE_CORE_HORIZON_REPRICER_PROVEN.",
            "Path settlement is required for some cross-expiry structures.",
            "This diagnostic does not add a top-level pipeline stage; it identifies a missing internal Construction/Search valuation capability.",
        ],
    },
    {
        "id": "04h_mark_to_market_pricer",
        "name": "Forecast-Horizon Mark-to-Market Repricing Kernel",
        "runtime_role": "Reprice option legs that remain alive at a scenario evaluation time.",
        "status": "ACTIVE_NEXT",
        "artifact_mode": "future",
        "known_artifacts": [],
        "known_creator_names": [],
        "notes": [
            "Implementation next because v1.0.135 proved no usable current core repricer.",
            "This is an internal capability of Construction/Search valuation, not a new top-level decision stage.",
        ],
    },
    {
        "id": "04i_forecast_scenario_model",
        "name": "Forecast-Conditioned Scenario Model",
        "runtime_role": "Convert calibrated Forecast descriptors into explicit future-state scenarios and probabilities across required evaluation times.",
        "status": "PENDING_REQUIRED",
        "artifact_mode": "future",
        "known_artifacts": [],
        "known_creator_names": [],
        "notes": [
            "Must be explicit; do not reconstruct a joint distribution from the retired v1.0.132 three-field moment model.",
            "Must support multi-time paths where a near leg expires before the main forecast horizon.",
        ],
    },
    {
        "id": "04j_structure_valuation",
        "name": "Forecast-Conditioned Structure Valuation",
        "runtime_role": "Apply scenarios, path settlement, and mark-to-market repricing to every valid candidate structure.",
        "status": "PENDING_REQUIRED",
        "artifact_mode": "future",
        "known_artifacts": [],
        "known_creator_names": [],
        "notes": [
            "Primary live replacement for historical expectancy-based structure ranking.",
            "Candidate metrics should include expected P&L, median P&L, P(profit), downside/tail risk, upside capture, and capital-aware return metrics.",
        ],
    },
    {
        "id": "04k_candidate_retention",
        "name": "Theoretical Candidate Retention / Pareto Set",
        "runtime_role": "Retain economically relevant candidates before Execution without using liquidity as a theoretical Construction gate.",
        "status": "PENDING_REQUIRED",
        "artifact_mode": "future",
        "known_artifacts": [],
        "known_creator_names": [],
        "notes": [
            "No Strategy Family Eligibility.",
            "No historical expectancy eligibility filter.",
            "Theoretical value remains separate from execution feasibility.",
        ],
    },
    {
        "id": "05_execution_fill",
        "name": "Execution / Fill Model",
        "runtime_role": "Estimate whether theoretical candidates can actually be traded and at what realized economics.",
        "status": "PENDING_REQUIRED_NOT_ABANDONED",
        "artifact_mode": "future",
        "known_artifacts": [],
        "known_creator_names": [],
        "notes": [
            "Required after theoretical valuation/retention.",
            "Model fill probability, expected slippage, execution cost, capacity, time-to-fill, partial-fill/legging risk, and execution confidence.",
            "Execution-adjusted value concept: P(fill) x theoretical value - expected execution costs, with risk/capacity adjustments as appropriate.",
        ],
    },
    {
        "id": "06_portfolio_allocation",
        "name": "Portfolio Allocation",
        "runtime_role": "Choose the best portfolio combination after structure value and execution feasibility are known.",
        "status": "PENDING_REQUIRED",
        "artifact_mode": "future",
        "known_artifacts": [],
        "known_creator_names": [],
        "notes": [
            "Consider correlation, beta, vega, theta, sector/regime concentration, tail overlap, capital, and diversification.",
            "A lower standalone rank may be a better portfolio addition.",
        ],
    },
    {
        "id": "07_order_handoff",
        "name": "Order / Paper Runtime Handoff",
        "runtime_role": "Translate allocated executable candidates into the downstream paper/live order interface.",
        "status": "PENDING_DOWNSTREAM",
        "artifact_mode": "future",
        "known_artifacts": [],
        "known_creator_names": [],
        "notes": [
            "Outside the six core decision problems but retained in the intended end-to-end workflow.",
        ],
    },
]

SUPERSEDED_OR_DIAGNOSTIC = [
    {
        "version": "v1.0.115",
        "reason": "Opportunity-only Structure Search Request lacked quantitative Forecast payload.",
    },
    {
        "version": "v1.0.116",
        "reason": "Selected stale v21 compatibility option snapshot; diagnostic only.",
    },
    {
        "version": "v1.0.121",
        "reason": "Blocked because it consumed defective v1.0.115 search requests.",
    },
    {
        "version": "v1.0.123",
        "reason": "Selected historical training/outcome forecast history with forward_* labels; rejected to prevent leakage.",
    },
    {
        "version": "v1.0.126",
        "reason": "Fixed continuous DTE windows rejected; replaced by adaptive actual-expiry search.",
    },
    {
        "version": "v1.0.128",
        "reason": "Naive literal grammar-name presence test; superseded by live registry reconciliation v1.0.129.",
    },
    {
        "version": "v1.0.130",
        "reason": "External checker representation mismatch and diagonal same-strike topology issue; superseded by v1.0.131.",
    },
    {
        "version": "v1.0.132",
        "reason": "Imposed unauthorized three-field moment/Jensen identity; retired by v1.0.133/v1.0.134.",
    },
    {
        "version": "v1.0.133",
        "reason": "Accepted diagnostic characterization; its semantic conclusions were codified by v1.0.134.",
    },
]

LOCKED_DECISIONS = [
    {
        "id": "D001",
        "title": "Six-problem live decision architecture",
        "decision": "State -> Forecast -> Opportunity -> Construction/Search -> Execution/Fill -> Portfolio Allocation.",
    },
    {
        "id": "D002",
        "title": "No Strategy Family Eligibility in current live path",
        "decision": "Do not insert Strategy Family Eligibility between Opportunity and Construction/Search.",
    },
    {
        "id": "D003",
        "title": "Forecast remains quantitative authority",
        "decision": "Opportunity supplies characterization/context; it does not duplicate Forecast numeric payloads.",
    },
    {
        "id": "D004",
        "title": "Bounded forecast-conditioned Construction",
        "decision": "Do not enumerate the full grammatical contract Cartesian universe. Use actual expirations, forecast-conditioned strike geometry, and the live Construction registry/validators.",
    },
    {
        "id": "D005",
        "title": "Forecast-conditioned valuation replaces historical expectancy as live structure selector",
        "decision": "Historical expectancy is demoted from the primary live ranking mechanism to calibration, validation, prior/shrinkage, and model-monitoring evidence.",
    },
    {
        "id": "D006",
        "title": "Execution/Fill model is required and separate",
        "decision": "Do not fold liquidity/fill heuristics into theoretical Construction valuation. The Execution/Fill layer remains required after theoretical candidate valuation/retention.",
    },
    {
        "id": "D007",
        "title": "Repricing is an internal Construction/Search capability",
        "decision": "Build forecast-horizon mark-to-market repricing as part of the valuation subsystem inside Construction/Search, not as a new top-level decision stage.",
    },
    {
        "id": "D008",
        "title": "Multi-time valuation for cross-expiry structures",
        "decision": "Calendars/diagonals may require settlement of a near leg before the main forecast horizon and mark-to-market valuation of surviving legs later. Scenario valuation must support this path.",
    },
    {
        "id": "D009",
        "title": "Forecast descriptors are not a presumed three-moment joint distribution",
        "decision": "Use the producer-native v1.4.8 semantic contract. Build an explicit downstream scenario model rather than imposing the retired v1.0.132 cross-field moment identity.",
    },
    {
        "id": "D010",
        "title": "Separate theoretical value from executable value",
        "decision": "Construction/Search produces theoretical forecast-conditioned value. Execution produces fill/slippage/cost/capacity estimates. Portfolio consumes execution-adjusted value.",
    },
]

RUNTIME_WORKFLOW = [
    "01 State Estimation",
    "02 Forecast",
    "03 Opportunity Characterization",
    "04 Construction/Search: bounded candidate generation",
    "04 Construction/Search: forecast-conditioned scenario valuation",
    "04 Construction/Search: theoretical candidate retention/Pareto set",
    "05 Execution/Fill Model",
    "05 Execution-adjusted candidate value",
    "06 Portfolio Allocation",
    "07 Order/Paper Runtime Handoff",
]

IMPLEMENTATION_SEQUENCE = [
    "COMPLETED: current State / Forecast / Opportunity surfaces",
    "COMPLETED: exact current option chain",
    "COMPLETED: Opportunity + Forecast Structure Search Request",
    "COMPLETED: adaptive forecast-conditioned search envelope",
    "COMPLETED: live registry-reconciled bounded topology",
    "COMPLETED: validator-bound 20-family Construction canary",
    "COMPLETED: producer-native Forecast semantic contract",
    "COMPLETED: existing horizon repricer capability check (none proven)",
    "ACTIVE NEXT: build forecast-horizon mark-to-market repricing kernel canary",
    "THEN: build explicit forecast-conditioned scenario model",
    "THEN: build multi-time structure valuation and metrics",
    "THEN: retain theoretical Pareto-relevant candidates",
    "THEN: build Execution/Fill model",
    "THEN: compute execution-adjusted value",
    "THEN: build/complete Portfolio Allocation",
    "THEN: order/paper runtime handoff",
]

HISTORICAL_EXPECTANCY_ROLE = {
    "live_selector": False,
    "allowed_roles": [
        "historical calibration",
        "forecast validation",
        "valuation calibration",
        "model residual/error analysis",
        "prior/shrinkage evidence where explicitly designed",
        "execution calibration once fill outcomes exist",
        "portfolio calibration/monitoring",
    ],
    "prohibited_role": (
        "Do not restore historical expectancy as the primary live structure "
        "eligibility/ranking stage without an explicit architecture decision change."
    ),
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def file_info(repo: Path, rel: str) -> dict[str, Any]:
    p = repo / rel
    out = {
        "relative_path": rel.replace("\\", "/"),
        "exists": p.is_file(),
    }
    if p.is_file():
        st = p.stat()
        out.update({
            "size_bytes": st.st_size,
            "sha256": sha256(p),
            "modified_utc": datetime.fromtimestamp(
                st.st_mtime, tz=timezone.utc
            ).isoformat().replace("+00:00", "Z"),
        })
    return out


def dir_inventory(repo: Path, rel: str) -> dict[str, Any]:
    p = repo / rel
    files = []
    if p.is_dir():
        for child in sorted(p.rglob("*")):
            if child.is_file():
                crel = str(child.relative_to(repo)).replace("\\", "/")
                files.append(file_info(repo, crel))
    return {
        "relative_path": rel.replace("\\", "/"),
        "exists": p.is_dir(),
        "file_count": len(files),
        "files": files,
    }


def walk_json_strings(obj: Any) -> Iterable[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk_json_strings(k)
            yield from walk_json_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_json_strings(v)
    elif isinstance(obj, str):
        yield obj


def artifact_embedded_script_refs(repo: Path, artifact_rels: list[str]) -> list[str]:
    refs = set()
    for rel in artifact_rels:
        p = repo / rel
        if not p.is_file() or p.suffix.lower() != ".json":
            continue
        try:
            obj = json.loads(p.read_text(encoding="utf-8-sig", errors="ignore"))
        except Exception:
            continue
        for s in walk_json_strings(obj):
            low = s.lower()
            if ".py" not in low and ".ps1" not in low:
                continue
            # capture file-like tokens from strings
            for token in re.split(r'[\s,"\'<>()[\]{}]+', s):
                if token.lower().endswith((".py", ".ps1")):
                    refs.add(token.replace("\\", "/"))
    return sorted(refs)


def find_named_files(repo: Path, names: list[str]) -> list[dict[str, Any]]:
    if not names:
        return []

    name_set = set(names)
    hits = []

    roots = [
        repo / "tools",
        repo / "src",
        repo / "config",
        repo,
    ]
    seen = set()

    # Avoid an unbounded duplicate full-repo scan: exact-name rglob only.
    for name in names:
        for root in roots:
            if not root.exists():
                continue
            try:
                matches = list(root.rglob(name))
            except OSError:
                continue
            for p in matches:
                if not p.is_file():
                    continue
                try:
                    rel = str(p.relative_to(repo)).replace("\\", "/")
                except ValueError:
                    continue
                if rel in seen:
                    continue
                seen.add(rel)
                hits.append(file_info(repo, rel))
    hits.sort(key=lambda x: x["relative_path"])
    return hits


def version_script_discovery(repo: Path, stage: dict[str, Any]) -> list[dict[str, Any]]:
    tokens = set()
    for rel in stage.get("known_artifacts", []):
        for m in re.finditer(r"v(\d{3,4})", rel.lower()):
            tokens.add(m.group(0))
    for name in stage.get("known_creator_names", []):
        for m in re.finditer(r"v(\d{3,4})", name.lower()):
            tokens.add(m.group(0))

    if not tokens:
        return []

    hits = []
    seen = set()
    root = repo / "tools" / "workflow"
    if not root.is_dir():
        return []

    for p in root.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in {".py", ".ps1"}:
            continue
        low = p.name.lower()
        if not any(t in low for t in tokens):
            continue
        rel = str(p.relative_to(repo)).replace("\\", "/")
        if rel in seen:
            continue
        seen.add(rel)
        hits.append(file_info(repo, rel))

    hits.sort(key=lambda x: x["relative_path"])
    return hits


def build_provenance(repo: Path) -> dict[str, Any]:
    stage_records = []

    for stage in STAGES:
        artifacts = []
        dirs = []

        for rel in stage.get("known_artifacts", []):
            artifacts.append(file_info(repo, rel))

        for rel in stage.get("artifact_dirs", []):
            dirs.append(dir_inventory(repo, rel))

        embedded = artifact_embedded_script_refs(
            repo, stage.get("known_artifacts", [])
        )
        exact_creator_hits = find_named_files(
            repo, stage.get("known_creator_names", [])
        )
        version_hits = version_script_discovery(repo, stage)

        script_paths = {
            x["relative_path"]: x
            for x in exact_creator_hits + version_hits
        }

        stage_records.append({
            "stage_id": stage["id"],
            "stage_name": stage["name"],
            "status": stage["status"],
            "explicit_artifacts": artifacts,
            "directory_inventories": dirs,
            "known_creator_names": stage.get("known_creator_names", []),
            "creator_scripts_found": sorted(
                script_paths.values(),
                key=lambda x: x["relative_path"],
            ),
            "artifact_embedded_script_references": embedded,
            "notes": stage.get("notes", []),
        })

    return {
        "artifact_type": "signalforge_current_workflow_provenance_manifest",
        "runtime_version": VERSION,
        "generated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "repository_root": str(repo),
        "current_data_date": CURRENT_DATA_DATE,
        "stages": stage_records,
    }


def stage_status_from_provenance(provenance: dict[str, Any]) -> dict[str, Any]:
    records = []
    hard_missing = []

    prov_by_id = {x["stage_id"]: x for x in provenance["stages"]}

    for stage in STAGES:
        prov = prov_by_id[stage["id"]]
        expected_completed = stage["status"].startswith("COMPLETE")

        artifact_evidence = []
        for x in prov["explicit_artifacts"]:
            artifact_evidence.append(x["exists"])
        for x in prov["directory_inventories"]:
            artifact_evidence.append(x["exists"] and x["file_count"] > 0)

        if stage["artifact_mode"] == "future":
            evidence_ok = None
        elif not artifact_evidence:
            evidence_ok = False
        else:
            evidence_ok = all(artifact_evidence)

        if expected_completed and evidence_ok is False:
            hard_missing.append(stage["id"])

        records.append({
            "stage_id": stage["id"],
            "name": stage["name"],
            "status": stage["status"],
            "runtime_role": stage["runtime_role"],
            "accepted_evidence_present": evidence_ok,
            "notes": stage.get("notes", []),
        })

    return {
        "artifact_type": "signalforge_current_workflow_stage_status",
        "runtime_version": VERSION,
        "decision_date": DECISION_DATE,
        "current_data_date": CURRENT_DATA_DATE,
        "stage_count": len(records),
        "completed_evidence_missing_stage_ids": hard_missing,
        "completed_evidence_missing_count": len(hard_missing),
        "stages": records,
        "active_next_stage_id": "04h_mark_to_market_pricer",
        "active_next_action": "Build forecast-horizon mark-to-market repricing kernel canary.",
    }


def workflow_contract() -> dict[str, Any]:
    return {
        "artifact_type": "signalforge_current_intended_workflow_contract",
        "runtime_version": VERSION,
        "decision_date": DECISION_DATE,
        "current_data_date": CURRENT_DATA_DATE,
        "architecture_state": "LOCKED_CURRENT_INTENT",
        "top_level_decision_problems": [
            "State Estimation",
            "Forecast",
            "Opportunity Characterization",
            "Structure Construction/Search",
            "Execution/Fill",
            "Portfolio Allocation",
        ],
        "runtime_workflow": RUNTIME_WORKFLOW,
        "implementation_sequence": IMPLEMENTATION_SEQUENCE,
        "construction_search_internal_runtime": [
            "bounded physical contract search",
            "valid structure generation through live Construction registry/validators",
            "explicit forecast-conditioned scenario model",
            "multi-time settlement where required",
            "mark-to-market option/structure repricing",
            "candidate payoff-distribution metrics",
            "theoretical Pareto/candidate retention",
        ],
        "execution_fill_internal_runtime": [
            "fill probability",
            "expected fill price/slippage",
            "transaction/execution cost",
            "capacity",
            "time-to-fill",
            "partial-fill risk",
            "legging risk",
            "execution confidence",
            "execution-adjusted candidate value",
        ],
        "portfolio_internal_runtime": [
            "expected execution-adjusted value",
            "correlation",
            "beta",
            "vega",
            "theta",
            "sector/regime concentration",
            "tail overlap",
            "capital requirements",
            "diversification",
        ],
        "historical_expectancy_role": HISTORICAL_EXPECTANCY_ROLE,
        "locked_decisions": LOCKED_DECISIONS,
        "prohibited_drift": [
            "Do not reinsert Strategy Family Eligibility into the live path.",
            "Do not restore historical expectancy as the primary live structure selector without an explicit architecture decision change.",
            "Do not collapse theoretical Construction value and Execution/Fill feasibility into one opaque gate.",
            "Do not treat Opportunity as the numeric Forecast authority.",
            "Do not use stale v21 option-chain compatibility data for current Construction.",
            "Do not use forward_* historical labels as live Forecast values.",
            "Do not return to full Cartesian contract enumeration.",
            "Do not reuse the retired v1.0.132 three-field moment/Jensen gate.",
            "Do not silently skip the Execution/Fill model after theoretical valuation.",
        ],
        "superseded_or_diagnostic_history": SUPERSEDED_OR_DIAGNOSTIC,
    }


def markdown_readme(stage_status: dict[str, Any]) -> str:
    rows = []
    for s in stage_status["stages"]:
        evidence = s["accepted_evidence_present"]
        evidence_text = "n/a" if evidence is None else ("yes" if evidence else "NO")
        rows.append(
            f"| `{s['stage_id']}` | {s['name']} | `{s['status']}` | {evidence_text} |"
        )

    return f"""# SignalForge Current Workflow

**Workflow contract version:** {VERSION}  
**Architecture decision date:** {DECISION_DATE}  
**Current data date:** {CURRENT_DATA_DATE}

This directory is the repository source of truth for the **intended current
SignalForge decision workflow**, its accepted stage status, and the provenance
of the scripts/wrappers/artifacts used to establish the current state.

## Locked runtime architecture

```text
STATE
  ↓
FORECAST
  ↓
OPPORTUNITY
  ↓
CONSTRUCTION / SEARCH
  ├─ bounded contract search
  ├─ valid structure generation
  ├─ forecast-conditioned scenarios
  ├─ multi-time settlement where required
  ├─ mark-to-market repricing
  ├─ payoff-distribution scoring
  └─ theoretical Pareto/candidate retention
  ↓
EXECUTION / FILL
  ├─ fill probability
  ├─ slippage / execution cost
  ├─ capacity
  ├─ partial-fill / legging risk
  └─ execution-adjusted value
  ↓
PORTFOLIO ALLOCATION
  ↓
ORDER / PAPER RUNTIME HANDOFF
```

## Decisions that must not drift

1. **No Strategy Family Eligibility** in the current live path.
2. Forecast is the quantitative authority; Opportunity is characterization.
3. Construction/Search is **bounded and forecast-conditioned**, not a Cartesian
   enumeration of every grammatical option combination.
4. Forecast-conditioned valuation replaces **historical expectancy as the
   primary live structure selector**.
5. Historical expectancy is retained as calibration/validation/prior evidence,
   not deleted.
6. The **Execution/Fill model remains required** after theoretical valuation.
7. Repricing is an internal capability of Construction/Search valuation, not a
   new top-level decision stage.
8. Cross-expiry structures may require multi-time settlement and repricing.
9. Producer-native Forecast semantics govern; the retired v1.0.132 moment model
   must not be reintroduced as a hard gate.
10. Portfolio Allocation consumes execution-adjusted candidates rather than raw
    theoretical rank alone.

## Current implementation position

**Active next implementation:** build the forecast-horizon mark-to-market
repricing kernel canary.

The scenario model follows that kernel in implementation order, although the
runtime valuation flow is scenario → settlement/repricing → distribution
metrics.

## Stage status

| ID | Stage | Status | Accepted evidence present |
|---|---|---|---|
{chr(10).join(rows)}

## Files in this directory

- `signalforge_current_workflow.json` — machine-readable intended architecture
  and locked decisions.
- `signalforge_current_stage_status.json` — completed/pending stage registry.
- `signalforge_current_provenance_manifest.json` — accepted artifacts plus
  discovered script/wrapper provenance and SHA-256 hashes.
- `DECISIONS.md` — human-readable architecture decision ledger.
- `CURRENT_WORKFLOW.lock.json` — hashes of the current workflow-control files.

## Change policy

Any future script that materially changes the live decision path should update
this directory in the same commit. A stage should not be marked complete merely
because code exists; it requires accepted physical evidence.

A deliberate architecture change is allowed, but it should be made explicit in
the decision ledger rather than emerging indirectly through implementation.
"""


def markdown_decisions() -> str:
    blocks = []
    for d in LOCKED_DECISIONS:
        blocks.append(
            f"## {d['id']} — {d['title']}\n\n{d['decision']}\n"
        )
    return f"""# SignalForge Current Architecture Decisions

**Locked:** {DECISION_DATE}  
**Workflow contract:** {VERSION}

These decisions capture the architecture agreed for the current forward system.
They are intended to prevent accidental drift during implementation.

{chr(10).join(blocks)}

## Historical expectancy

Historical expectancy remains valuable, but it is **not the primary live
structure selector**.

Allowed roles:

{chr(10).join(f"- {x}" for x in HISTORICAL_EXPECTANCY_ROLE["allowed_roles"])}

Prohibited default role:

> {HISTORICAL_EXPECTANCY_ROLE["prohibited_role"]}

## Current next implementation

`04h_mark_to_market_pricer`

Build a forecast-horizon mark-to-market repricing kernel canary. This is an
internal Construction/Search valuation capability. It does not replace the
required downstream Execution/Fill model.
"""


def backup_targets(repo: Path, workflow_dir: Path) -> Path | None:
    existing = [
        workflow_dir / name
        for name in TARGET_FILES
        if (workflow_dir / name).exists()
    ]
    if not existing:
        return None

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    hist = repo / HISTORY_DIR_REL / stamp
    hist.mkdir(parents=True, exist_ok=True)

    for p in existing:
        shutil.copy2(p, hist / p.name)
    return hist


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def build_lock(workflow_dir: Path) -> dict[str, Any]:
    files = {}
    for name in TARGET_FILES:
        if name == "CURRENT_WORKFLOW.lock.json":
            continue
        p = workflow_dir / name
        if p.is_file():
            files[name] = {
                "sha256": sha256(p),
                "size_bytes": p.stat().st_size,
            }
    return {
        "artifact_type": "signalforge_current_workflow_lock",
        "runtime_version": VERSION,
        "generated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "files": files,
    }


def validate_written(workflow_dir: Path) -> list[str]:
    errors = []
    for name in TARGET_FILES:
        if not (workflow_dir / name).is_file():
            errors.append(f"missing_written_file:{name}")

    lock_path = workflow_dir / "CURRENT_WORKFLOW.lock.json"
    if lock_path.is_file():
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        for name, rec in lock.get("files", {}).items():
            p = workflow_dir / name
            if not p.is_file():
                errors.append(f"lock_missing_file:{name}")
                continue
            actual = sha256(p)
            if actual != rec.get("sha256"):
                errors.append(f"lock_hash_mismatch:{name}")

    return errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow_dir = repo / WORKFLOW_DIR_REL
    workflow_dir.mkdir(parents=True, exist_ok=True)

    print("--- update SignalForge workflow/current contract v1.0.136 ---")
    print(f"repository root:             {repo}")
    print(f"workflow/current:            {workflow_dir}")
    print(f"architecture decision date:  {DECISION_DATE}")
    print(f"current data date:           {CURRENT_DATA_DATE}")
    print("source mutation outside workflow/current: NONE")
    print()

    provenance = build_provenance(repo)
    stage_status = stage_status_from_provenance(provenance)
    workflow = workflow_contract()

    # Completed stages are not silently accepted if their physical evidence is absent.
    missing_completed = stage_status["completed_evidence_missing_stage_ids"]

    backup_dir = backup_targets(repo, workflow_dir)

    write_json(
        workflow_dir / "signalforge_current_workflow.json",
        workflow,
    )
    write_json(
        workflow_dir / "signalforge_current_stage_status.json",
        stage_status,
    )
    write_json(
        workflow_dir / "signalforge_current_provenance_manifest.json",
        provenance,
    )
    (workflow_dir / "README.md").write_text(
        markdown_readme(stage_status),
        encoding="utf-8",
    )
    (workflow_dir / "DECISIONS.md").write_text(
        markdown_decisions(),
        encoding="utf-8",
    )

    lock = build_lock(workflow_dir)
    write_json(workflow_dir / "CURRENT_WORKFLOW.lock.json", lock)

    write_errors = validate_written(workflow_dir)

    print("--- stage evidence compact ---")
    for s in stage_status["stages"]:
        ev = s["accepted_evidence_present"]
        ev_text = "n/a" if ev is None else str(ev)
        print(
            f"{s['stage_id']:<34} "
            f"{s['status']:<34} evidence={ev_text}"
        )

    print()
    print("--- locked architecture compact ---")
    print("live selector:                forecast-conditioned structure valuation")
    print("historical expectancy:        calibration/evidence sidecar")
    print("Strategy Family Eligibility:  NOT USED")
    print("Execution/Fill model:         REQUIRED / NOT ABANDONED")
    print("active next stage:            04h_mark_to_market_pricer")
    print("active next action:           build mark-to-market repricing kernel canary")
    print("full candidate materialize:   NOT YET RUN")
    print()

    blockers = []
    warnings = []

    if missing_completed:
        # Preserve the files so the missing physical provenance is visible,
        # but fail the updater to prevent a false "fully locked" claim.
        blockers.append(
            "completed_stage_evidence_missing:"
            + ",".join(missing_completed)
        )

    if write_errors:
        blockers.append(
            "workflow_current_write_validation_failed:"
            + ",".join(write_errors)
        )

    # Missing creator scripts are provenance warnings, not stage-evidence blockers,
    # because some accepted products were built from downloaded/temporary packages.
    for rec in provenance["stages"]:
        if rec["status"].startswith("COMPLETE"):
            if (
                rec["known_creator_names"]
                and not rec["creator_scripts_found"]
                and not rec["artifact_embedded_script_references"]
            ):
                warnings.append(
                    f"creator_script_not_physically_recovered:{rec['stage_id']}"
                )

    result = {
        "artifact_type": "signalforge_current_workflow_contract_update",
        "runtime_version": VERSION,
        "repository_root": str(repo),
        "workflow_dir": str(workflow_dir),
        "backup_dir": str(backup_dir) if backup_dir else None,
        "is_ready": not blockers,
        "decision": (
            "CURRENT_WORKFLOW_CONTRACT_LOCKED"
            if not blockers
            else "CURRENT_WORKFLOW_CONTRACT_WRITTEN_WITH_EVIDENCE_BLOCKERS"
        ),
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "active_next_stage_id": "04h_mark_to_market_pricer",
        "active_next_action": "Build forecast-horizon mark-to-market repricing kernel canary.",
    }
    result_path = workflow_dir / "workflow_current_update_result_v1136.json"
    write_json(result_path, result)

    print("--- compact result ---")
    print(f"is_ready:                     {result['is_ready']}")
    print(f"decision:                     {result['decision']}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                 {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"workflow:                      {workflow_dir / 'signalforge_current_workflow.json'}")
    print(f"stage status:                  {workflow_dir / 'signalforge_current_stage_status.json'}")
    print(f"provenance:                    {workflow_dir / 'signalforge_current_provenance_manifest.json'}")
    print(f"decisions:                     {workflow_dir / 'DECISIONS.md'}")
    print(f"README:                        {workflow_dir / 'README.md'}")
    print(f"lock:                          {workflow_dir / 'CURRENT_WORKFLOW.lock.json'}")
    print(f"result:                        {result_path}")
    if backup_dir:
        print(f"prior workflow backup:         {backup_dir}")

    if blockers:
        raise RuntimeError(
            "Current workflow contract update has evidence blockers: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
