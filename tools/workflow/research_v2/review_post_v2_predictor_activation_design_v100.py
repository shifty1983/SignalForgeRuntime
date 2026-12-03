"""Record the bounded activation-design ownership blocker; never run producers."""

from __future__ import annotations

import ast
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/471_design_post_v2_prospective_predictor_authority_persistence_activation_v100"
CURRENT = ROOT / "workflow/current"
PREVIOUS = ROOT / "artifacts/current_run/470_reconcile_and_freeze_post_v2_prospective_predictor_authority_persistence_v100"
GATE = "DESIGN_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_ACTIVATION_V100"
DECISION = "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_ACTIVATION_DESIGN_BLOCKED"
NEXT = "RETURN_EXACT_POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_ACTIVATION_BLOCKERS_ONLY"
KEY = "research_v2_prospective_predictor_authority_persistence_activation_v100"
FROZEN_SHA = "d994ed4a5fb74597e62a7201db0b20224d37a7040a8b245a33be0012388a5ecc"
RESULT_SHA = "0fe07ac06cb7cefe9bcbafeb9bef063fbbd69af252cdb0388e1cab88b97626f1"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def encoded(value: object) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".activation_review.tmp")
    with temporary.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def source_evidence(relative: str, symbol: str | None = None) -> dict:
    path = ROOT / relative
    source = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source, filename=relative) if path.suffix == ".py" else None
    if tree is not None:
        compile(tree, relative, "exec")  # Static only: never import or execute.
    matches = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == symbol] if tree and symbol else []
    if symbol and not matches:
        raise RuntimeError(f"missing cited symbol: {relative}:{symbol}")
    return {"path": relative, "sha256": sha(path), "symbol": symbol,
            "line": matches[0].lineno if matches else 1}


def main() -> int:
    # Preflight every authority before any write. Existing output is never replaced.
    if OUT.exists():
        raise RuntimeError("gate output exists; reconcile it before any rerun")
    frozen_path = PREVIOUS / "post_v2_prospective_predictor_authority_persistence_frozen_v100.json"
    result_path = PREVIOUS / "result_v100.json"
    frozen, previous = read(frozen_path), read(result_path)
    assert sha(frozen_path) == FROZEN_SHA and sha(result_path) == RESULT_SHA
    assert previous["decision"] == "POST_V2_PROSPECTIVE_PREDICTOR_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED"
    assert previous["blocker_count"] == 0 and previous["next_gate"] == GATE
    assert previous["long_run_collection"] == "NOT_STARTED"
    assert frozen["required_core"]["count"] == 2 and frozen["optional_predeclared"]["count"] == 4
    paths = [CURRENT / n for n in ("workflow_contract.json", "signalforge_current_workflow.json",
             "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json")]
    paths.append(ROOT / "artifacts/current_run/workflow_manifest.json")
    documents = {p: read(p) for p in paths}
    ledger_path, lock_path = CURRENT / "workflow_ledger.md", CURRENT / "CURRENT_WORKFLOW.lock.json"
    ledger, lock = ledger_path.read_text(encoding="utf-8-sig"), read(lock_path)
    for name, record in lock["files"].items():
        assert sha(CURRENT / name).upper() == record["sha256"].upper(), name
    for path in paths[1:4]:
        assert documents[path]["next_gate"] == GATE
        assert documents[path]["research_v2_prospective_predictor_authority_persistence_frozen_v100"]["frozen_sha256"] == FROZEN_SHA

    citations = [
        source_evidence("src/signalforge/decision_architecture/pipeline.py", "decide"),
        source_evidence("src/signalforge/decision_architecture/registry.py", "pipeline"),
        source_evidence("src/signalforge/decision_architecture/contracts.py", "DecisionContext"),
        source_evidence("src/signalforge/research/v2/decision_freeze.py", "commit"),
        source_evidence("src/signalforge/research/v2/lineage.py", "bind_real_chain"),
        source_evidence("tools/run_signalforge_daily_core.ps1"),
        source_evidence("src/signalforge/workflows/daily_core_decision_cli.py", "main"),
        source_evidence("src/signalforge/workflows/daily_core_decision.py", "run_daily_core_decision"),
        source_evidence("tools/workflow/research_v2/build_and_execute_bounded_research_v2_no_network_runtime_canary_harness_v100.py", "main"),
        source_evidence("tools/workflow/research_v2/execute_research_v2_wave2_prospective_timing_persistence_full_propagation_v100.py"),
        source_evidence("tools/workflow/research_v2/execute_research_v2_wave3_provenance_completeness_full_propagation_v100.py"),
        source_evidence("tools/workflow/research_v2/design_post_v2_prospective_predictor_authority_persistence_activation_v100.py", "main"),
        source_evidence("src/signalforge/engines/forecasting/state_stage_v100.py", "run_state_stage"),
        source_evidence("src/signalforge/engines/forecasting/forecast_stage_v100.py", "run_forecast_stage"),
    ]
    pipeline = (ROOT / citations[0]["path"]).read_text()
    assert "DecisionFreezeOwner" not in pipeline and "decision_freeze" not in pipeline
    assert pipeline.index("opportunity_engine.characterize") < pipeline.index("construction_engine.construct")
    legacy = (ROOT / citations[7]["path"]).read_text()
    assert "build_signalforge_strategy_family_eligibility(alignment)" in legacy
    assert "build_grouped_ranked_strategy_selection(" in legacy
    binding_path = CURRENT / "SIGNALFORGE_PRODUCTION_STAGE_BINDING_CHAIN_v100.json"
    binding = read(binding_path)
    assert "DECISION_FREEZE" not in binding["stage_order"]
    matrix_path = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
    matrix = read(matrix_path)
    rows = [r for r in matrix["matrix_rows"] if r["canonical_entity"] == "DecisionEvent"
            or r["field_or_evidence_requirement"] in frozen["predictor_blocks"]
            or r["canonical_entity"] == "ForecastTargetObservation"]
    matrix_keys = [{k: r[k] for k in ("research_layer", "canonical_entity", "field_or_evidence_requirement", "priority")} for r in rows]
    prior_design = read(Path(frozen["authoritative_design"]["path"]))
    assert sha(Path(frozen["authoritative_design"]["path"])) == frozen["authoritative_design"]["sha256"]
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    blocker = {
        "id": "ACTIVATION_NORMAL_PATH_OWNER_NOT_ESTABLISHED",
        "seam": "accepted current/prospective invocation -> event identity -> DecisionFreeze -> pre-Construction persistence hook",
        "finding": "No accepted connected normal-runtime owner for this seam is established by the inspected source and workflow evidence.",
        "evidence": [
            "SixLayerDecisionPipeline.decide executes interface calls and goes directly from Opportunity to Construction; it has no DecisionFreeze integration or persistence hook.",
            "EngineRegistry.pipeline constructs the generic pipeline but supplies no concrete accepted producer bindings or executable normal-runtime entry point. Repository references found the pipeline execution in its unit test, not a bound normal runner.",
            "The traceable daily entry is tools/run_signalforge_daily_core.ps1 -> daily_core_decision_cli.main -> run_daily_core_decision. It invokes Strategy Family Eligibility, walk-forward expectancy and grouped ranked selection; substituting it violates the current anti-drift contract.",
            "DecisionFreezeOwner.commit is called by research harness/full-propagation tools. Those prove bounded research execution, not a current-runtime invocation owner; their Construction handoff uses a historical replay adapter.",
            "DecisionContext.decision_id is caller-supplied. The frozen lineage helper derives decision_event_id from decision_date/symbol/horizon_days. No accepted mapping between those identities is established at this proposed seam.",
            "The accepted stage binding chain identifies individual owners but contains no DecisionFreeze stage or executable normal-path integration for the required sequence.",
        ],
        "why_additive_is_not_established": "Accepting the draft would promote an unbound generic interface or a legacy/canary path to runtime authority. A failure-isolated hook cannot be assigned an exact accepted owner without that promotion decision.",
        "required_resolution": "Return the accepted normal invocation, concrete producer bindings, canonical event identity and freeze handoff evidence, or explicitly govern the missing normal-path binding as a separate narrow prerequisite. Do not replace engines or copy canary business logic.",
        "not_a_blocker": "Four optional producers remain unbound under the frozen contract; legitimate optional absence remains permitted and is not reclassified as required.",
    }
    reconciliation = {
        "authority_rule": "The user-pinned physical predecessor hashes, matching latest terminal result and current workflow/stage/provenance entries govern this gate.",
        "lock_verified_before_changes": True,
        "stale_agents_checkpoint": "AGENTS historical Opportunity checkpoint is superseded by the accepted Post-V2 predecessor.",
        "stale_workflow_contract_next_gate": documents[paths[0]].get("next_gate"),
        "stale_current_run_manifest_next_gate": documents[paths[4]].get("next_gate"),
        "stale_ledger_frozen_sha256": "db5c5c054d2b9b16d59b923d3a0988502455bfd1122a33ef30571073e67149b9",
        "stale_ledger_result_sha256": "855f0ba1cd2b49c9499f1dad683060f3a130f95026a2c3e8527d58480f87e8f2",
        "resolution": "Preserve prior ledger text and accepted records; prepend explicit hash reconciliation and blocked design status. Update only active pointers and an additive gate record. Do not retroactively change predecessor decisions.",
        "wave3_scope": "The prior normal_prospective_integration record validates an Opportunity provenance envelope/source. It does not show a normal orchestrator calling DecisionFreeze. Its accepted provenance claim is preserved; it cannot prove this distinct activation claim.",
    }
    safety = {k: 0 for k in (
        "historical_replay", "historical_reconstruction", "historical_backfill", "historical_fabrication",
        "historical_partitions_written", "pre_activation_events_imported", "historical_timing_upgrade",
        "timestamp_fabrication", "proxy_substitution", "new_unfrozen_features", "model_fitting",
        "performance_scoring", "metric_computation", "feature_selection", "target_ranking", "horizon_ranking",
        "option_outcome_reads", "layer_b_response_reads", "production_semantic_mutations", "economic_mutations",
        "network_calls", "external_data", "phase_b", "orders", "activation_markers_written",
        "research_snapshots_written", "target_observations_written", "schedulers_started")}
    safety["holdout"] = False
    report = {
        "artifact_type": "signalforge_post_v2_predictor_activation_design_review_v100",
        "gate": GATE, "decision": DECISION, "is_ready": False, "blocker_count": 1,
        "blockers": [blocker], "design_only": True, "design_accepted": False,
        "activation_owner": {"module": None, "callable": None, "normal_path_seam": None,
            "status": "NOT_ESTABLISHED", "candidate_not_promoted": "SixLayerDecisionPipeline.decide",
            "freeze_component": "signalforge.research.v2.decision_freeze.DecisionFreezeOwner.commit",
            "freeze_relationship": "Required after accepted Opportunity and before Construction; no accepted normal handoff proven."},
        "authoritative_predecessor": {"path": str(frozen_path), "sha256": FROZEN_SHA,
            "result_path": str(result_path), "result_sha256": RESULT_SHA},
        "source_evidence": citations,
        "stage_binding_evidence": {"path": str(binding_path), "sha256": sha(binding_path), "stage_order": binding["stage_order"]},
        "workflow_reconciliation": reconciliation,
        "frozen_six_blocks": frozen["required_core"]["contracts"] + frozen["optional_predeclared"]["contracts"],
        "frozen_contract_preserved": {k: frozen[k] for k in ("snapshot", "completeness_manifest", "timing", "target_lifecycle", "append_only_authority", "fixture_isolation")},
        "accepted_scale_basis": prior_design["stream_and_scale"],
        "unaccepted_draft_disposition": {
            "path": citations[11]["path"], "sha256": citations[11]["sha256"], "executed": False, "modified": False,
            "problems": ["unsubstantiated normal-path owner/identity", "checks collection state at absent frozen top-level keys instead of workflow_state/readiness", "OUT variable undefined", "separate snapshot and manifest promotion lacks a specified reader commit boundary", "restart recovery refers to in-memory evidence after a crash", "matrix mapping uses generic labels instead of exact requirement keys"],
            "authority": "UNACCEPTED_DRAFT_ONLY"},
        "design_items_deferred_at_failing_seam": ["exact runtime execution sequence and insertion callable", "atomic commit and restart/concurrent-worker implementation binding", "activation marker and first eligible runtime identity binding", "durable storage/root and exact resource policy acceptance", "health/checkpoint owner", "version registry and target maturity scanner binding", "actual normal-path activation canary and parity proof"],
        "nonnegotiable_activation_constraints": {
            "single_commit_owner": True, "research_persistence_production_decision_dependency": False,
            "required_failure": "frozen incomplete disposition; production follows its existing contract",
            "optional_absence": "COMPLETE_OPTIONAL_ABSENT only when legitimate; invalid remains one of the frozen invalid states",
            "first_event": "NONE; never assign it from this design or prior fixtures/canaries",
            "collection_marker": "PROSPECTIVE_PREDICTOR_AUTHORITY_COLLECTION_STARTED only after accepted activation",
            "target_observations": "separate append-only linked records; never rewrite predictor snapshot",
            "horizons": [5, 10, 20, 40, 60], "target_authority": "frozen Layer-A market-target contracts only",
            "readiness": "separate read-only evaluator; support/fold authority required; no model fitting or automatic research start",
            "future_research_gate": "DESIGN_POST_V2_PROSPECTIVE_PREDICTIVE_SKILL_PHASE_A_V100"},
        "matrix": {"path": str(matrix_path), "sha256": sha(matrix_path), "grain": matrix["matrix_grain"],
            "exact_related_requirement_keys": matrix_keys, "counts": {"P0": 37, "P1": 76, "P2": 30, "P3": 0},
            "requirements_closed": 0, "infrastructure": "PERSISTENCE_MECHANICS_COMPLETE_ACCEPTED; ACTIVATION_NOT_READY",
            "prospective_evidence_accumulating": False, "research_dataset_ready": False,
            "remaining": frozen["matrix_reconciliation"]["remaining_prospective_requirements"]},
        "workflow_update_contract": {"human_ledger": "one blocked design record; future activation authority/owner/status/root/version recorded only after acceptance",
            "current_and_derived": "same blocked gate reference in workflow contract, current workflow, stage status, provenance and current-run manifest; lock rehashed",
            "per_event_human_stages": False, "historical_stage_ledgers": "unchanged; not owners of prospective collection"},
        "preserved": {"persistence_mechanics": "COMPLETE_ACCEPTED", "long_run_collection": "NOT_STARTED",
            "predictive_research": "NOT_STARTED_PROSPECTIVELY", "first_fully_authoritative_prospective_event": "NONE",
            "layer_b_structure": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "layer_b_response": "COMPLETE_UNIVERSE_RESPONSE_OBSERVATION_NOT_READY",
            "phase_b": "SEALED", "holdout": "UNEXPOSED", "historical_predictive_study": "NOT_AUTHORIZED_DUE_TO_PREDICTOR_AUTHORITY"},
        "safety": safety, "next_gate": NEXT, "updated_utc": now,
    }
    # Snapshot only governance metadata for review/recovery, never production inputs.
    for p in paths + [ledger_path, lock_path]:
        write(OUT / "workflow_before" / ("current_run_" + p.name if p == paths[4] else p.name), p.read_bytes())
    review_path = OUT / "activation_design_review_v100.json"
    write(review_path, encoded(report))
    summary = {
        "artifact_type": "signalforge_post_v2_predictor_activation_design_result_v100", "gate": GATE,
        "is_ready": False, "decision": DECISION, "blocker_count": 1, "blockers": [blocker["id"]],
        "design_artifact": str(review_path), "design_sha256": sha(review_path),
        "frozen_sha256": FROZEN_SHA, "frozen_result_sha256": RESULT_SHA,
        "predictor_blocks": 6, "required_blocks": 2, "optional_blocks": 4,
        "new_producer_contracts": 4, "persistence_only_contracts": 2,
        "matrix_counts": report["matrix"]["counts"], "collection_started": False,
        "long_run_collection": "NOT_STARTED", "predictive_research": "NOT_STARTED_PROSPECTIVELY",
        "first_fully_authoritative_prospective_event": "NONE", "design_accepted": False,
        "safety": safety, "review_module_sha256": sha(Path(__file__)), "next_gate": NEXT, "updated_utc": now,
    }
    result = OUT / "result_v100.json"
    write(result, encoded(summary))
    entry = {**summary, "result_artifact": str(result), "result_sha256": sha(result), "status": "BLOCKED"}
    markdown = f"""# Activation design blocked

`{DECISION}`

is_ready: false; blocker_count: 1. Design is documented but not closed or accepted.

The accepted normal-path owner is not established. `SixLayerDecisionPipeline.decide`
has no DecisionFreeze integration; its registry supplies abstract engines, not an accepted
current-runtime binding. The traceable daily CLI invokes legacy SFE/expectancy/ranking.
Research harness freeze calls do not establish normal-path authority. The proposed
DecisionContext identity also has no accepted mapping to the frozen decision-event key.

Resolve only the current-runtime invocation -> event identity -> DecisionFreeze ->
pre-Construction handoff. Do not promote a generic interface, legacy runner, historical
adapter, or old canary to authority by assertion.

Six frozen blocks remain unchanged: 2 required, 4 optional; 4 new-producer contracts,
2 persistence-only. Missing optional producers are not an additional blocker.
Matrix P0/P1/P2/P3 remains 37/76/30/0; no requirements closed.
Collection remains NOT_STARTED, first authoritative event NONE. Research, Layer-B
response collection, Phase B and holdout remain unstarted/sealed/unexposed.
All safety operation counts are zero. No runtime source or existing draft was changed.

The stale workflow-contract and current-run-manifest pointers are explicitly superseded
by this blocked gate record. The prior ledger's frozen/result hashes are stale; the
user-pinned physical hashes verified here are `{FROZEN_SHA}` and `{RESULT_SHA}`.
Prior ledger text and acceptance history remain preserved.

Evidence, exact matrix keys, source hashes and deferred design items: activation_design_review_v100.json.
Review SHA-256: `{sha(review_path)}`. Result SHA-256: `{sha(result)}`.

Next gate: `{NEXT}`.
"""
    write(OUT / "activation_design_review_v100.md", markdown.encode("utf-8"))
    for p, doc in documents.items():
        doc[KEY] = entry
        doc["next_gate"] = NEXT
        doc["updated_utc"] = now
        if p in paths[1:4]:
            doc["active_next_action"] = NEXT
            doc["active_next_stage_id"] = KEY
            doc["active_next_substage_id"] = "return_exact_post_v2_prospective_predictor_authority_activation_blockers_only"
        if p == paths[3]:
            doc["generated_utc"] = now
        write(p, encoded(doc))
    ledger_entry = f"""## Post-V2 Prospective Predictor Authority Activation Design Blocked

- Decision: `{DECISION}`; is_ready `false`; blocker_count `1`.
- Exact seam: accepted normal-runtime invocation, event identity and DecisionFreeze handoff before Construction are not established. No runtime owner promoted.
- Design documented but not closed/accepted; persistence predecessor remains accepted; collection remains `NOT_STARTED`.
- Explicit reconciliation: old workflow contract pointed to R006; current-run manifest pointed to historical outcome preflight. Current/stage/provenance and terminal predecessor establish this gate instead.
- The older freeze ledger entry below contains stale hashes. Verified governing frozen SHA: `{FROZEN_SHA}`; result SHA: `{RESULT_SHA}`. Preserve old text as history.
- Review: `{review_path}`; SHA-256 `{sha(review_path)}`.
- Result: `{result}`; SHA-256 `{sha(result)}`.
- Next gate: `{NEXT}`. No activation canary authorized by this blocked result.

"""
    write(ledger_path, (ledger_entry + ledger).encode("utf-8"))
    for name in lock["files"]:
        p = CURRENT / name
        lock["files"][name] = {"sha256": sha(p).upper(), "size_bytes": p.stat().st_size}
    lock["generated_utc"] = now
    write(lock_path, encoded(lock))
    package_files = [Path(__file__), review_path, result, OUT / "activation_design_review_v100.md"]
    package = {"files": {str(p.relative_to(ROOT)).replace("\\", "/"): sha(p) for p in package_files}}
    package_path = OUT / "package_manifest_v100.json"
    write(package_path, encoded(package))
    terminal = ROOT / "artifacts/current_run/terminal_output"
    write(terminal / "compact_result.txt", encoded({**entry, "package_manifest_sha256": sha(package_path)}))
    write(terminal / "errors.txt", encoded({"blocker_count": 1, "blockers": [blocker]}))
    write(terminal / "run_console.txt", ("Design-only static review completed. No runtime execution.\n" + markdown).encode("utf-8"))
    assert sha(frozen_path) == FROZEN_SHA and sha(result_path) == RESULT_SHA
    assert all(sha(ROOT / x["path"]) == x["sha256"] for x in citations)
    print(json.dumps({"decision": DECISION, "blocker_count": 1, "result_sha256": sha(result),
                      "package_manifest_sha256": sha(package_path), "next_gate": NEXT}, indent=2))
    return 0  # Review completed successfully; gate readiness is false in the result.


if __name__ == "__main__":
    raise SystemExit(main())
