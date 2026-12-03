from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/312_design_full_candidate_universe_realized_outcome_materialization_contract_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
PARENT = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def main() -> int:
    parent_sha = sha256(PARENT)
    now = datetime.now(timezone.utc).isoformat()
    contract = {
        "artifact_type": "signalforge_full_candidate_universe_realized_outcome_materialization_contract",
        "schema_version": "1.0.0",
        "decision": "FULL_CANDIDATE_UNIVERSE_REALIZED_OUTCOME_MATERIALIZATION_CONTRACT_DESIGNED",
        "designed_utc": now,
        "design_only": True,
        "materialization_executed": False,
        "parent": {
            "run_id": "historical_full_rerun_v100_20260912",
            "freeze_manifest": str(PARENT),
            "freeze_manifest_sha256": parent_sha,
            "grain": ["decision_date", "candidate_key", "horizon_days"],
            "date_range": ["2021-08-03", "2026-08-21"],
            "stage18_rows": 1832225,
            "immutable": True,
        },
        "outcome_grain": {
            "base_key": ["decision_date", "candidate_key", "horizon_days"],
            "policy_key_required": True,
            "policy_key": "outcome_policy_id",
            "policy_ids": ["NATURAL_HORIZON", "EXPIRATION", "STANDARDIZED_HOLD", "PROFIT_TARGET", "STOP_LOSS", "TRAILING_DEFENSIVE", "TIME_BASED"],
            "separate_results_required": True,
            "natural_horizon": "Observation at the frozen row horizon using the contract and underlying path available through that horizon.",
            "expiration": "Observation at expiration or the last valid expiration settlement observation for every leg.",
            "standardized_holding_period": "Explicit policy parameter; never substituted for natural horizon.",
            "threshold_policies": "Target, stop, trailing, and defensive thresholds are policy parameters and are not historical truth until prespecified.",
            "path_metrics": "MFE, MAE, time-to-MFE, time-to-MAE, first-positive, first-threshold events, profitable time, and underwater time are path fields, not a replacement for terminal outcome.",
        },
        "artifacts": {
            "raw_observed_future_path": "artifacts/outcomes/raw_future_path/<decision_date>/raw_future_path.jsonl.zst",
            "realized_economic_outcomes": "artifacts/outcomes/realized/<decision_date>/realized_outcomes_<outcome_policy_id>.jsonl",
            "future_expectancy_labels": "artifacts/outcomes/labels/future_expectancy/<cohort_or_date>/labels.jsonl",
            "future_training_labels": "artifacts/outcomes/labels/model_training/<cohort_or_date>/labels.jsonl",
            "checkpoint": "artifacts/outcomes/checkpoints/<decision_date>/<outcome_policy_id>.COMPLETE.json",
            "manifest": "artifacts/outcomes/manifests/realized_outcome_materialization_manifest_v100.json",
            "stage18_untouched": True,
        },
        "raw_path_fields": {
            "required": ["decision_date", "candidate_key", "leg_identity", "observation_timestamp", "observation_date", "underlying_value", "option_bid", "option_ask", "option_midpoint", "contract_identity_status", "source_authority", "source_row_hash"],
            "path_order": "timestamp ascending; one row per leg observation; no forward filling across missing observations",
            "units": "prices in source currency per share; timestamps timezone-aware; dates ISO-8601",
        },
        "realized_economic_fields": {
            "fields": ["realized_gross_pnl", "realized_net_pnl", "return_on_exact_max_loss", "outcome_classification", "terminal_value", "time_to_terminal_observation", "outcome_completeness_status"],
            "units": {"pnl": "source currency for the full structure", "return_on_exact_max_loss": "dimensionless fraction", "time_to_terminal_observation": "elapsed calendar/trading time as separately recorded"},
            "entry_semantics": "Use frozen Stage15 execution/fill fields only as decision-time entry reference; never reuse Stage16 expected-attempt P&L as realized P&L.",
            "valuation": "Policy-specific observed executable-side quote convention, declared per policy; midpoint is an explicit alternative, never implicit.",
            "missing_data": "Fail closed to a completeness classification; do not impute P&L, zero, or loss.",
            "classification": ["POSITIVE", "NEGATIVE", "BREAKEVEN"],
        },
        "path_dependent_fields": {
            "fields": ["maximum_favorable_excursion", "maximum_adverse_excursion", "time_to_mfe", "time_to_mae", "first_positive_pnl_timestamp", "first_loss_threshold_breach_timestamp", "first_profit_threshold_hit_timestamp", "time_profitable", "time_underwater"],
            "thresholds": "No arbitrary threshold is baked into the substrate; policy records carry explicit threshold values and units.",
            "aggregation": "Structure-level path metrics require complete leg observations for the relevant timestamp; missing-leg intervals are not silently treated as flat prices.",
        },
        "quote_and_price_authority": {
            "option_source": "Frozen Stage02 compressed historical option-chain authority and its accepted physical contract identity mapping.",
            "underlying_source": "Accepted historical underlying/market-price authority bound by date and timestamp; no new external fetch under this gate.",
            "timestamp_convention": "Source timestamp preserved; decision date and observation date remain distinct.",
            "quote_policy": ["bid", "ask", "midpoint", "conservative_executable_mark", "modeled_close", "liquidation_side"],
            "identity": "Exact symbol/root, expiration, strike, right, multiplier, adjusted/nonstandard status, and series identity are required.",
            "expiration_and_disappearance": "Use authoritative expiration settlement where present; early disappearance is a missing/partial observation unless an accepted settlement or corporate-action mapping resolves it.",
            "fallbacks": "No latest-quote fallback, default multiplier, fabricated quote, or cross-date substitution.",
        },
        "multi_leg_policy": {
            "required_leg_fields": ["leg_identity", "long_short_sign", "quantity", "multiplier", "expiration", "strike", "right", "adjusted_contract_status"],
            "structure_value": "Sum signed leg values after identity and multiplier validation; preserve leg-level observations and structure-level disposition.",
            "missing_leg": "PARTIAL_STRUCTURE_OBSERVATION and fail closed for complete realized P&L.",
            "contract_disappearance": "CONTRACT_IDENTITY_UNRESOLVED unless an accepted expiration, settlement, delisting, or corporate-action authority resolves the leg.",
            "corporate_action": "Adjusted/nonstandard contracts require explicit accepted mapping; otherwise fail closed.",
        },
        "censoring": {
            "classifications": ["COMPLETE_OUTCOME", "RIGHT_CENSORED", "MISSING_FUTURE_MARKET_DATA", "CONTRACT_IDENTITY_UNRESOLVED", "PARTIAL_STRUCTURE_OBSERVATION"],
            "rules": "Candidates beyond 2026-08-21 or beyond the available source span are RIGHT_CENSORED when the boundary is known; unavailable observations are missing-data classifications. Censored candidates are never losses or zeros.",
            "required_status_fields": ["outcome_completeness_status", "censor_boundary_timestamp", "last_observed_timestamp", "missing_observation_reason"],
        },
        "immutability": {
            "parent_manifest_required": True,
            "parent_manifest_sha256": parent_sha,
            "row_identity": ["decision_date", "candidate_key", "horizon_days"],
            "row_hash": "Hash the canonical decision-time fields and store the parent row hash in every outcome row.",
            "write_rule": "Outcome artifacts reference the parent and add future namespaces only; Stage18 is never rewritten, replaced, or enriched in place.",
        },
        "materialization_architecture": {
            "partitioning": "Chronological decision-date partitions, with independent outcome_policy_id outputs.",
            "resume": "Validate parent freeze SHA, date manifest, prior checkpoint, and disk floor; resume first incomplete date/policy only.",
            "atomicity": "Write .tmp, validate schema/grain/provenance, fsync/rename to final artifact, then promote COMPLETE checkpoint.",
            "memory": "Stream raw observations and bounded leg/structure groups; never load the full universe into memory.",
            "disk_controls": {"before_each_date_gib": 75, "hard_floor_gib": 70, "reserve_gib": 5},
            "determinism": "Pinned source hashes, explicit policy parameters, stable ordering, and replay hash equality.",
            "provenance": "Every row records parent row identity, future source authority, quote convention, policy id, and materializer version.",
        },
        "validation_plan": {
            "control_dates": ["2021-08-03", "2024-06-24", "2026-08-21"],
            "tests": ["multi_leg_reconstruction", "expiration_settlement", "right_censor_boundary", "adjusted_contract_identity", "missing_quote_fail_closed", "duplicate_outcome_key", "path_metric_parity", "deterministic_replay", "parent_hash_immutability", "leakage_and_cross_date_binding"],
            "acceptance": "Zero duplicate keys, null required identities, parent mutations, cross-date substitutions, fabricated values, unauthorized fallbacks, or leakage; deterministic replay hashes equal; every disposition is explicit.",
            "fail_closed": "Any unresolved identity, missing required leg, invalid timestamp order, source hash drift, or incomplete checkpoint blocks promotion.",
        },
        "research_support": {"future_expectancy": "Schema supports later probability, P&L, risk-return, loss severity, tails, calibration, cohorts, hierarchical estimates, and ranking metrics; none are computed here.", "grouping_keys": ["decision_date", "underlying_or_root", "strategy_family", "expiration", "horizon_days", "sector_or_group_if_present", "correlated_underlying_group_if_present", "candidate_lineage"]},
        "workflow": {"layer": "REALIZED_FUTURE_OUTCOMES", "stage_name": "FULL_CANDIDATE_UNIVERSE_REALIZED_OUTCOME_MATERIALIZATION", "parent": "FINAL_HISTORICAL_DECISION_DATA_MATERIALIZATION_FROZEN_ACCEPTED", "next_gate": "BUILD_BOUNDED_REALIZED_OUTCOME_MATERIALIZATION_CANARY", "economic_execution": False, "expectancy_execution": False, "portfolio_execution": False, "walk_forward_execution": False, "orders": False},
        "blocker_count": 0,
    }
    contract_path = OUT / "realized_outcome_materialization_contract_v100.json"
    write_json(contract_path, contract)
    result = {"is_ready": True, "decision": contract["decision"], "blocker_count": 0, "next_gate": contract["workflow"]["next_gate"], "contract": str(contract_path), "contract_sha256": sha256(contract_path), "outcome_materialization_executed": False}
    write_json(OUT / "result_v100.json", result)
    for relative in ("workflow/current/workflow_contract.json", "artifacts/current_run/workflow_manifest.json", "workflow/current/signalforge_current_workflow.json"):
        path = ROOT / relative
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["realized_outcome_materialization_contract"] = result
        payload["next_gate"] = contract["workflow"]["next_gate"]
        payload["updated_utc"] = now
        write_json(path, payload)
    ledger_path = ROOT / "workflow/current/workflow_ledger.md"
    marker = "<!-- SIGNALFORGE_REALIZED_OUTCOME_CONTRACT_DESIGN_BEGIN -->"
    if marker not in ledger_path.read_text(encoding="utf-8"):
        ledger_path.write_text(ledger_path.read_text(encoding="utf-8") + f"\n\n{marker}\n## Full Candidate Universe Realized Outcome Contract - Designed\n\n- Updated UTC: `{now}`\n- Decision: `FULL_CANDIDATE_UNIVERSE_REALIZED_OUTCOME_MATERIALIZATION_CONTRACT_DESIGNED`\n- Parent: `FINAL_HISTORICAL_DECISION_DATA_MATERIALIZATION_FROZEN_ACCEPTED`\n- Contract: `{contract_path}`\n- Contract SHA-256: `{result['contract_sha256']}`\n- Design-only: `true`; outcome materialization executed: `false`\n- Stage18 mutation: `false`; expectancy, portfolio, walk-forward, and orders: `false`\n- Next gate: `BUILD_BOUNDED_REALIZED_OUTCOME_MATERIALIZATION_CANARY`\n<!-- SIGNALFORGE_REALIZED_OUTCOME_CONTRACT_DESIGN_END -->\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    TERM.joinpath("compact_result.txt").write_text(f"is_ready: true\ndecision: {contract['decision']}\ncontract_sha256: {result['contract_sha256']}\nblocker_count: 0\nNetwork: false\nThetaData: false\nAlpaca: false\nexpectancy: false\nportfolio: false\nwalk_forward: false\norders: false\nnext_gate: {contract['workflow']['next_gate']}\n", encoding="utf-8")
    TERM.joinpath("errors.txt").write_text("", encoding="utf-8")
    TERM.joinpath("run_console.txt").write_text("Design-only realized future outcome contract created; no outcome materialization or economic execution performed.\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
