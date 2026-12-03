import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "artifacts/current_run/410_design_research_v2_identity_and_evidence_contract_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/411_build_research_v2_data_gap_matrix_v100"

HIST = {
    "full": "HISTORICAL_FULL_AUTHORITY",
    "partial": "HISTORICAL_PARTIAL_AUTHORITY",
    "derivable": "HISTORICAL_DERIVABLE_FROM_ACCEPTED_AUTHORITY",
    "wrong_grain": "HISTORICAL_AUTHORITY_PRESENT_WRONG_GRAIN",
    "missing_lineage": "HISTORICAL_AUTHORITY_PRESENT_MISSING_LINEAGE",
    "irrecoverable": "HISTORICALLY_IRRECOVERABLE",
    "na": "NOT_APPLICABLE",
}
PROS = {
    "compliant": "PROSPECTIVELY_PERSISTED_AND_COMPLIANT",
    "available": "PROSPECTIVELY_AVAILABLE_NOT_PERSISTED",
    "wrong_grain": "PROSPECTIVELY_PERSISTED_WRONG_GRAIN",
    "missing_lineage": "PROSPECTIVELY_PERSISTED_MISSING_LINEAGE",
    "persistence": "NEW_PERSISTENCE_REQUIRED",
    "producer": "NEW_PRODUCER_REQUIRED",
    "na": "NOT_APPLICABLE",
}
BACKFILL = {
    "exact": "EXACTLY_REPLAYABLE_FROM_ACCEPTED_AUTHORITY",
    "partial": "PARTIALLY_REPLAYABLE",
    "impossible": "IMPOSSIBLE_UNDER_ACCEPTED_PROVENANCE",
    "na": "NOT_NEEDED_FOR_HISTORICAL_V2",
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main():
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    rows = []

    def add(family, fields, historical, prospective, source, owner, grain, timing, identity, provenance, backfill, remediation, priority, stages, notes, availability=False):
        for field in fields:
            rows.append({
                "field_id": f"{family.lower()}__{field}",
                "field_family": family,
                "required_by_contract": True,
                "required_by_research_stage": stages,
                "historical_status": historical,
                "prospective_status": prospective,
                "historical_source": source,
                "prospective_owner": owner,
                "native_grain": grain,
                "timing_class": timing,
                "availability_timestamp_persisted": availability,
                "identity_complete": identity,
                "provenance_complete": provenance,
                "historical_backfill_status": backfill,
                "remediation_class": remediation,
                "priority": priority,
                "notes": notes,
            })

    add("Identity", ["decision_event_id"], HIST["missing_lineage"], PROS["persistence"], "R003/R019 decision-date rows; no durable event identity", "prospective decision-event owner", "decision event", "DECISION_TIME", False, False, BACKFILL["impossible"], "PERSISTENCE_ONLY", "P0_IDENTITY_BLOCKER", "Create once at opportunity creation and carry unchanged.", ["V2-B", "V2-C", "V2-D"])
    add("Identity", ["state_snapshot_id"], HIST["missing_lineage"], PROS["missing_lineage"], "R003 feature authority and State artifacts without V2 snapshot lineage", "src/signalforge/engines/forecasting/state_stage_v100.py", "state snapshot", "DECISION_TIME", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P0_IDENTITY_BLOCKER", "State values exist, snapshot identity and source binding are not accepted at candidate grain.", ["V2-B", "V2-D"])
    add("Identity", ["forecast_request_id", "forecast_output_id"], HIST["missing_lineage"], PROS["missing_lineage"], "Historical Forecast rows and accepted Forecast artifacts", "src/signalforge/engines/forecasting/forecast_stage_v100.py", "underlying + horizon forecast", "DECISION_TIME", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P0_IDENTITY_BLOCKER", "Forecast values exist; request/output lineage and availability metadata are not fully persisted.", ["V2-B", "V2-D"])
    add("Identity", ["opportunity_request_id", "opportunity_output_id"], HIST["irrecoverable"], PROS["missing_lineage"], "R016 frozen authority-gap finding", "src/signalforge/engines/opportunity/forecast_native.py", "opportunity request/output", "DECISION_TIME", False, False, BACKFILL["impossible"], "PERSISTENCE_ONLY", "P1_RESEARCH_BLOCKER", "Historical Opportunity intent is not recoverable; future persistence is mandatory.", ["V2-C", "V2-D"])
    add("Identity", ["construction_request_id"], HIST["missing_lineage"], PROS["missing_lineage"], "Historical candidate rows lack exact request lineage", "src/signalforge/engines/construction/bounded_candidate_generator.py", "construction request", "CONSTRUCTION_TIME", False, False, BACKFILL["impossible"], "LINEAGE_BINDING_ONLY", "P0_IDENTITY_BLOCKER", "Must bind Opportunity output to candidate creation.", ["V2-C", "V2-D"])
    add("Identity", ["candidate_key"], HIST["partial"], PROS["missing_lineage"], "R017 candidate view and root319 raw paths", "src/signalforge/engines/construction/bounded_candidate_generator.py", "candidate + date + horizon in historical sources", "CONSTRUCTION_TIME", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P0_IDENTITY_BLOCKER", "Candidate keys survive in places but do not establish complete cross-layer identity.", ["V2-B", "V2-C", "V2-D", "V2-E"])
    add("Identity", ["system_id"], HIST["wrong_grain"], PROS["missing_lineage"], "R019 frozen authority; system identity lost at feature grain", "prospective system registry and all downstream owners", "system", "CONSTRUCTION_TIME", False, False, BACKFILL["impossible"], "PERSISTENCE_ONLY", "P0_IDENTITY_BLOCKER", "No downstream inference or operator proxy is allowed.", ["V2-C", "V2-D", "V2-E"])
    add("Identity", ["operator_id"], HIST["partial"], PROS["missing_lineage"], "R017 view and Construction operator fields; absent from root319", "src/signalforge/engines/construction/bounded_candidate_generator.py", "operator + candidate", "CONSTRUCTION_TIME", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P0_IDENTITY_BLOCKER", "Operator and system remain separate identities.", ["V2-C", "V2-D"])
    add("Identity", ["valuation_request_id"], HIST["missing_lineage"], PROS["persistence"], "Stage08-12 outputs without frozen V2 request identity", "src/signalforge/engines/valuation/valuation_stage_v100.py", "candidate valuation request", "VALUATION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P1_RESEARCH_BLOCKER", "Every valuation layer must retain the same request identity.", ["V2-C", "V2-D"])
    add("Identity", ["execution_attempt_id", "trade_instance_id"], HIST["irrecoverable"], PROS["persistence"], "No accepted historical attempt/trade identity", "src/signalforge/engines/execution/paper_execution_observation_handoff_v100.py", "candidate execution/trade", "ENTRY_EXECUTION_TIME", False, False, BACKFILL["impossible"], "PERSISTENCE_ONLY", "P1_RESEARCH_BLOCKER", "Separate modeled entry from actual/paper evidence.", ["V2-C", "V2-E"])
    add("Identity", ["realized_path_id"], HIST["wrong_grain"], PROS["persistence"], "Root319 path authority; path identity contract insufficient", "future realized path materializer", "candidate-bound path", "POST_ENTRY_OBSERVATION", False, False, BACKFILL["impossible"], "PERSISTENCE_ONLY", "P0_IDENTITY_BLOCKER", "Directly addresses the R019B binding failure.", ["V2-C", "V2-E"])
    add("Identity", ["structure_hash"], HIST["derivable"], PROS["missing_lineage"], "Root319 legs and accepted structure descriptors", "src/signalforge/engines/construction/bounded_candidate_generator.py", "canonical structure", "CONSTRUCTION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P0_IDENTITY_BLOCKER", "Derivation does not repair missing parent identity.", ["V2-C", "V2-D"])

    add("Opportunity", ["underlying", "horizon_days", "directional_intent", "timestamp"], HIST["partial"], PROS["missing_lineage"], "Forecast/Opportunity artifacts and raw candidate dates", "src/signalforge/engines/opportunity/forecast_native.py", "underlying + horizon opportunity", "DECISION_TIME", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P1_RESEARCH_BLOCKER", "Only fields actually produced may be persisted; no historical intent reconstruction.", ["V2-C", "V2-D"])
    add("Opportunity", ["forecast_lineage", "state_lineage", "opportunity_request_id", "opportunity_output_id", "construction_intent", "availability_timestamp", "producer_version", "semantic_hash"], HIST["irrecoverable"], PROS["persistence"], "R016 authority gap; no accepted historical intent lineage", "src/signalforge/engines/opportunity/forecast_native.py", "opportunity output", "DECISION_TIME", False, False, BACKFILL["impossible"], "PERSISTENCE_ONLY", "P1_RESEARCH_BLOCKER", "Mandatory future persistence; producer ownership remains unchanged.", ["V2-C", "V2-D"])
    add("State", ["state_snapshot_id", "state_timestamp", "availability_timestamp", "source_authority", "producer_version", "semantic_hash", "decision_event_binding"], HIST["partial"], PROS["missing_lineage"], "R003 decision-time feature authority and State artifacts", "src/signalforge/engines/forecasting/state_stage_v100.py", "state snapshot", "DECISION_TIME", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P1_RESEARCH_BLOCKER", "State values exist but V2 snapshot/timing lineage is not fully proven.", ["V2-B", "V2-D"])
    add("Forecast", ["forecast_request_id", "forecast_output_id", "state_lineage", "decision_event_lineage", "underlying", "horizon_days", "direction", "producer_version", "semantic_hash"], HIST["partial"], PROS["missing_lineage"], "R003 feature authority and accepted Forecast artifacts", "src/signalforge/engines/forecasting/forecast_stage_v100.py", "underlying + horizon forecast", "DECISION_TIME", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P1_RESEARCH_BLOCKER", "Forecast research can proceed only after independent lineage/timing is persisted.", ["V2-B", "V2-D"])
    add("Forecast", ["magnitude", "confidence_uncertainty", "availability_timestamp"], HIST["partial"], PROS["available"], "Present only where legitimately produced; not universal", "src/signalforge/engines/forecasting/forecast_stage_v100.py", "forecast output", "DECISION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P2_EXPLANATORY_ENHANCEMENT", "Do not invent magnitude/confidence semantics.", ["V2-B", "V2-D"])

    add("Construction", ["construction_request_id", "opportunity_output_id", "decision_event_id", "candidate_key", "system_id", "operator_id", "candidate_creation_timestamp", "producer_version", "structure_identity"], HIST["partial"], PROS["missing_lineage"], "R017 candidate view, root319 legs, current Construction owner", "src/signalforge/engines/construction/bounded_candidate_generator.py", "construction request -> candidate", "CONSTRUCTION_TIME", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P0_IDENTITY_BLOCKER", "Current bounded search must emit the full V2 lineage record.", ["V2-C", "V2-D"])

    add("Structure", ["leg_count", "leg_index", "underlying", "right", "side", "strike", "expiration", "dte", "quantity", "multiplier", "debit_credit_role", "geometry", "directional_neutral_geometry", "defined_risk_identity", "canonical_strategy_id"], HIST["full"], PROS["missing_lineage"], "Root319 leg payload and accepted structure descriptors", "src/signalforge/engines/construction/bounded_candidate_generator.py", "candidate -> ordered legs", "CONSTRUCTION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P0_IDENTITY_BLOCKER", "Values exist in accepted sources but cross-layer lineage and canonical ordering are not durable everywhere.", ["V2-C", "V2-D"])
    add("Structure", ["structure_hash"], HIST["derivable"], PROS["missing_lineage"], "Deterministic hash can be derived from exact legs where present", "src/signalforge/engines/construction/bounded_candidate_generator.py", "canonical structure", "CONSTRUCTION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P0_IDENTITY_BLOCKER", "Hash must include strike, expiration, right, side, quantity, and multiplier.", ["V2-C", "V2-D"])

    add("Surface/IV", ["surface_snapshot_id", "atm_iv", "skew", "term_slope", "expiration_specific_iv", "surface_timestamp", "availability_timestamp", "producer_version", "source_hash", "candidate_binding"], HIST["partial"], PROS["missing_lineage"], "Accepted valuation/scenario artifacts; exact snapshot lineage not universal", "src/signalforge/engines/valuation/production_current_iv_market_anchor_v100.py", "surface snapshot + candidate reference", "VALUATION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P1_RESEARCH_BLOCKER", "No IV recomputation in this matrix.", ["V2-C", "V2-D"])
    add("Surface/IV", ["scenario_iv"], HIST["partial"], PROS["missing_lineage"], "Forecast-conditioned scenario valuation artifacts", "src/signalforge/engines/valuation/production_contract_specific_scenario_iv_v100.py", "candidate scenario valuation", "VALUATION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P2_EXPLANATORY_ENHANCEMENT", "Scenario fields are producer-owned and must retain surface lineage.", ["V2-C"])

    add("Greeks", ["delta", "gamma", "theta", "vega", "rho", "payoff_sensitivities"], HIST["irrecoverable"], PROS["producer"], "No accepted persisted historical Greek values; strategy config ranges are not observations", "new Greeks producer after contract review", "contract/surface snapshot", "VALUATION_TIME", False, False, BACKFILL["impossible"], "NEW_PRODUCER_REQUIRED", "P2_EXPLANATORY_ENHANCEMENT", "Do not calculate or backfill in this gate.", ["V2-C"])
    add("Greeks", ["calculation_timestamp", "model", "assumptions", "surface_authority", "rate_inputs", "dividend_inputs", "producer_version"], HIST["irrecoverable"], PROS["producer"], "No accepted historical calculation lineage", "new Greeks producer after contract review", "Greek calculation record", "VALUATION_TIME", False, False, BACKFILL["impossible"], "NEW_PRODUCER_REQUIRED", "P2_EXPLANATORY_ENHANCEMENT", "Required only when genuinely produced.", ["V2-C"])

    add("Valuation", ["valuation_request_id", "candidate_identity", "surface_snapshot_id", "leg_repricing_identity", "multiplier_identity", "canonical_valuation", "entry_debit_credit", "scenario_valuation", "aggregation_identity", "producer_version", "semantic_hash"], HIST["partial"], PROS["missing_lineage"], "Stage08-12 accepted valuation artifacts and current valuation owners", "src/signalforge/engines/valuation/valuation_stage_v100.py", "candidate valuation row", "VALUATION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P1_RESEARCH_BLOCKER", "Every Stage08-12 equivalent must carry the V2 candidate identity.", ["V2-C", "V2-D"])

    add("Execution", ["execution_attempt_id", "candidate_identity", "decision_timestamp", "quote_timestamp", "bid", "ask", "mid", "spread", "executable_value", "fill_assumption", "liquidity_descriptors", "quote_source", "producer_version", "availability_timestamp"], HIST["partial"], PROS["missing_lineage"], "Root319 leg quotes and accepted execution modules; no historical attempt identity", "src/signalforge/engines/execution/paper_execution_observation_handoff_v100.py", "execution attempt + quote", "ENTRY_EXECUTION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P1_RESEARCH_BLOCKER", "Modeled entry economics must remain distinct from observed execution.", ["V2-C", "V2-E"])
    add("Liquidity", ["bid_ask_spread", "quote_width", "quote_depth", "volume", "open_interest", "capacity", "stale_quote_indicator", "quote_age"], HIST["partial"], PROS["available"], "Root319 has bid/ask, sizes, exchanges, and conditions; depth/volume/OI coverage is not accepted as complete", "src/signalforge/engines/execution/capacity_policy.py", "quote/structure liquidity", "ENTRY_EXECUTION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P2_EXPLANATORY_ENHANCEMENT", "Do not invent feed fields; mark unsupported explicitly.", ["V2-C"])

    add("Risk", ["exact_max_loss", "capital_at_risk", "multiplier", "defined_risk_status", "denominator_convention", "normalized_risk", "risk_producer_version", "semantic_hash"], HIST["partial"], PROS["missing_lineage"], "R018 exact-risk fields and Stage17 accepted authority", "src/signalforge/engines/portfolio_construction/defined_risk_capital_authority_v100.py", "candidate exact-risk row", "VALUATION_TIME", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P1_RESEARCH_BLOCKER", "Exact values exist, but R018 identity ambiguity prevents full V2 bindability.", ["V2-C", "V2-D"])

    add("Path", ["realized_path_id", "candidate_identity", "system_id", "operator_id", "trade_instance_id", "horizon_days", "observation_timestamp", "sequence_index", "underlying_observation", "option_structure_observation", "executable_observation", "quote_provenance", "source_authority", "producer_version"], HIST["wrong_grain"], PROS["persistence"], "Root319 rich path authority; exact R018 binding not preserved", "future realized path materializer", "candidate-bound ordered path", "POST_ENTRY_OBSERVATION", False, False, BACKFILL["impossible"], "PERSISTENCE_ONLY", "P0_IDENTITY_BLOCKER", "Historical root319 remains valuable but is not V2-bindable to the frozen population.", ["V2-C", "V2-E"])
    add("Outcome", ["candidate_identity", "realized_path_id", "terminal_timestamp", "terminal_option_value", "realized_pnl", "realized_ror", "outcome_status", "censoring_status", "completeness_state", "source_authority", "semantic_hash"], HIST["partial"], PROS["missing_lineage"], "Root319 policy results and R018/R019 accepted outcomes", "src/signalforge/engines/outcomes/multi_expiration_exact_date_coordinator_v100.py", "candidate + policy terminal outcome", "OUTCOME_ONLY", False, False, BACKFILL["partial"], "LINEAGE_BINDING_ONLY", "P1_RESEARCH_BLOCKER", "Outcome must remain separate from pre-trade records and path observations.", ["V2-C", "V2-E"])

    add("Timing", ["event_timestamp"], HIST["partial"], PROS["missing_lineage"], "Some source timestamps exist by artifact family", "all layer owners", "native source grain", "DECISION_TIME", False, False, BACKFILL["partial"], "SCHEMA_ONLY", "P1_RESEARCH_BLOCKER", "Must be field-specific and not inferred from names.", ["V2-B", "V2-C", "V2-D", "V2-E"])
    add("Timing", ["availability_timestamp"], HIST["irrecoverable"], PROS["persistence"], "Not consistently persisted in accepted historical authorities", "all layer owners", "native source grain", "PRE_DECISION", False, False, BACKFILL["impossible"], "PERSISTENCE_ONLY", "P0_IDENTITY_BLOCKER", "Required for predictor eligibility.", ["V2-B", "V2-D"])
    add("Timing", ["timing_class"], HIST["missing_lineage"], PROS["persistence"], "Not frozen per field in accepted historical rows", "all layer owners", "field", "DECISION_TIME", False, False, BACKFILL["partial"], "SCHEMA_ONLY", "P1_RESEARCH_BLOCKER", "Exactly one timing class per persisted field.", ["V2-B", "V2-C", "V2-D", "V2-E"])

    add("Provenance", ["producer", "producer_version", "schema_version", "physical_sha", "semantic_hash", "source_paths", "source_shas", "row_grain", "row_count", "date_coverage"], HIST["partial"], PROS["missing_lineage"], "Artifact-specific manifests are uneven; root319 physical provenance is stronger than identity lineage", "every artifact owner", "artifact manifest", "DECISION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P1_RESEARCH_BLOCKER", "Accepted artifacts must expose the complete V2 metadata set.", ["V2-B", "V2-C", "V2-D", "V2-E"])

    add("Semantic Hash", ["state_semantic_hash", "forecast_semantic_hash", "opportunity_semantic_hash", "construction_semantic_hash", "candidate_semantic_hash", "structure_semantic_hash", "surface_semantic_hash", "valuation_semantic_hash", "execution_semantic_hash", "risk_semantic_hash", "path_semantic_hash", "outcome_semantic_hash"], HIST["partial"], PROS["persistence"], "Physical SHAs exist for many artifacts; V2 semantic row hashes are not uniformly persisted", "each layer owner", "semantic row/content", "DECISION_TIME", False, False, BACKFILL["partial"], "PERSISTENCE_ONLY", "P1_RESEARCH_BLOCKER", "Physical file SHA and semantic hash remain separate.", ["V2-B", "V2-C", "V2-D", "V2-E"])

    family_owner = {
        "Identity": "identity contract owner",
        "Opportunity": "src/signalforge/engines/opportunity/forecast_native.py",
        "State": "src/signalforge/engines/forecasting/state_stage_v100.py",
        "Forecast": "src/signalforge/engines/forecasting/forecast_stage_v100.py",
        "Construction": "src/signalforge/engines/construction/bounded_candidate_generator.py",
        "Structure": "src/signalforge/engines/construction/bounded_candidate_generator.py",
        "Surface/IV": "src/signalforge/engines/valuation/production_current_iv_market_anchor_v100.py",
        "Greeks": "new producer required",
        "Valuation": "src/signalforge/engines/valuation/valuation_stage_v100.py",
        "Execution": "src/signalforge/engines/execution/paper_execution_observation_handoff_v100.py",
        "Liquidity": "src/signalforge/engines/execution/capacity_policy.py",
        "Risk": "src/signalforge/engines/portfolio_construction/defined_risk_capital_authority_v100.py",
        "Path": "future realized path materializer",
        "Outcome": "src/signalforge/engines/outcomes/multi_expiration_exact_date_coordinator_v100.py",
        "Timing": "all layer owners",
        "Provenance": "all artifact owners",
        "Semantic Hash": "all layer owners",
    }
    # Attach explicit owner lookup and stable row numbering without changing source semantics.
    for index, row in enumerate(rows, 1):
        row["matrix_row"] = index
        row["prospective_owner"] = row["prospective_owner"] or family_owner[row["field_family"]]

    hist_counts = Counter(row["historical_status"] for row in rows)
    pros_counts = Counter(row["prospective_status"] for row in rows)
    family_counts = defaultdict(Counter)
    for row in rows:
        family_counts[row["field_family"]]["fields"] += 1
        family_counts[row["field_family"]]["p0"] += row["priority"] == "P0_IDENTITY_BLOCKER"
        family_counts[row["field_family"]]["p1"] += row["priority"] == "P1_RESEARCH_BLOCKER"
        family_counts[row["field_family"]]["p2"] += row["priority"] == "P2_EXPLANATORY_ENHANCEMENT"
        family_counts[row["field_family"]]["p3"] += row["priority"] == "P3_OPTIONAL_ENRICHMENT"
    remediation = Counter(row["remediation_class"] for row in rows)
    priority = Counter(row["priority"] for row in rows)
    report_lines = [
        "# Research V2 Data-Gap Matrix",
        "",
        "This is an authority inventory only. No persistence, replay, producer, Greeks, or economics work was executed.",
        "",
        f"- Matrix rows: {len(rows)}",
        f"- Historical statuses: {dict(hist_counts)}",
        f"- Prospective statuses: {dict(pros_counts)}",
        f"- Remediation classes: {dict(remediation)}",
        f"- Priorities: {dict(priority)}",
        "",
        "## Key Boundaries",
        "- Opportunity intent: historically irrecoverable under accepted provenance; mandatory future persistence.",
        "- System identity: partially lost at historical decision-time feature grain; mandatory through all downstream artifacts.",
        "- Root319 paths: authority present, identity contract insufficient for frozen R018 population.",
        "- Explicit Greeks: no accepted historical values; new producer required; no calculation performed.",
        "- Predictor eligibility: unavailable until availability timestamps and timing classes are persisted per field.",
        "",
        "## Family Summary",
    ]
    for family in sorted(family_counts):
        report_lines.append(f"- {family}: {dict(family_counts[family])}")
    report_lines += [
        "",
        "## Zero-Economic-Mutation First Wave",
        "- Persist immutable IDs and parent references.",
        "- Add timing and availability metadata.",
        "- Add physical/semantic hashes and durable source manifests.",
        "- Retain exact structure, risk, quote, path, and outcome identities.",
        "",
        "## New Producer/Data Needs",
        "- Explicit Greeks and sensitivity observations when genuinely produced.",
        "- Any missing quote-depth, volume, open-interest, or live observation fields only where the source actually provides them.",
        "",
        "## Historical Salvageability",
        "- Exact replayable: only fields whose accepted source already contains the exact value and identity.",
        "- Partial: leg quotes, structure fields, valuation, exact risk, and terminal outcomes where identity lineage is incomplete.",
        "- Impossible under accepted provenance: Opportunity intent, complete system identity, exact R018/root319 path binding, and historical Greeks.",
    ]
    OUT.mkdir(parents=True, exist_ok=True)
    matrix = {
        "artifact_type": "signalforge_research_v2_data_gap_matrix_v100",
        "schema_version": "2.0.0",
        "decision": "RESEARCH_V2_DATA_GAP_MATRIX_V100_BUILT",
        "blocker_count": 0,
        "is_ready": True,
        "next_gate": "REVIEW_RESEARCH_V2_DATA_GAP_MATRIX_AND_FREEZE_IMPLEMENTATION_PLAN_V100",
        "contract_sha256": sha(CONTRACT),
        "field_count": len(rows),
        "fields": rows,
        "historical_status_counts": dict(hist_counts),
        "prospective_status_counts": dict(pros_counts),
        "remediation_counts": dict(remediation),
        "priority_counts": dict(priority),
        "timing_summary": {"availability_timestamp_v2_compliant_fields": 0, "timing_class_required_fields": len(rows), "status": "NOT_COMPLIANT_UNTIL_PROSPECTIVELY_PERSISTED"},
        "provenance_summary": {"complete_v2_metadata_fields": 0, "status": "NOT_COMPLIANT_UNTIL_ARTIFACT_MANIFESTS_ARE_COMPLETE"},
        "research_readiness": {
            "V2-B Forecast skill": "BLOCKED_BY_P0_IDENTITY_AND_TIMING_GAPS",
            "V2-C Conditional monetization": "BLOCKED_BY_P0_PATH_AND_OPPORTUNITY_LINEAGE_GAPS",
            "V2-D Prospective decision quality": "BLOCKED_BY_P0_TIMING_AND_LINEAGE_GAPS",
            "V2-E Post-entry state": "BLOCKED_BY_P0_PATH_IDENTITY_GAP",
        },
        "zero_economic_mutation_fixes": ["immutable IDs", "lineage references", "timing metadata", "availability metadata", "semantic hashes", "durable provenance manifests", "path identity retention"],
        "new_producer_or_data_needs": ["explicit Greeks when genuinely produced", "new quote depth/liquidity fields only when source-backed", "new live observations where unavailable"],
        "safety": {"new_economics": False, "model_fitting": False, "historical_reconstruction": False, "data_fabrication": False, "phase_b_accesses": 0, "holdout_exposed": False, "production_logic_changed": False, "external_data": False},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    matrix_path = OUT / "research_v2_data_gap_matrix_v100.json"
    write(matrix_path, matrix)
    report_path = OUT / "research_v2_data_gap_matrix_v100.md"
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    result = {
        "artifact_type": "signalforge_research_v2_data_gap_matrix_result_v100",
        "decision": matrix["decision"],
        "blocker_count": 0,
        "is_ready": True,
        "next_gate": matrix["next_gate"],
        "field_count": len(rows),
        "historical_status_counts": dict(hist_counts),
        "prospective_status_counts": dict(pros_counts),
        "priority_counts": dict(priority),
        "matrix_path": str(matrix_path),
        "matrix_sha256": sha(matrix_path),
        "human_report_path": str(report_path),
        "human_report_sha256": sha(report_path),
        "contract_path": str(CONTRACT),
        "contract_sha256": sha(CONTRACT),
        "safety": matrix["safety"],
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    result["result_sha256"] = sha(result_path)
    write(OUT / "r2_data_gap_matrix_summary_v100.json", result)
    terminal = ROOT / "artifacts/current_run/terminal_output"
    terminal.joinpath("compact_result.txt").write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
    terminal.joinpath("errors.txt").write_text("No execution error. V2 data-gap authority inventory built; no implementation, replay, economics, or producer changes performed.\n", encoding="utf-8")
    terminal.joinpath("run_console.txt").write_text("v2_data_gap decision=%s fields=%d blocker_count=%d next_gate=%s\n" % (result["decision"], result["field_count"], result["blocker_count"], result["next_gate"]), encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
