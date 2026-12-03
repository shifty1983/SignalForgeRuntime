from __future__ import annotations

"""Bounded corrected-unit comparison for the existing 2021/2026 Stage 15 samples.

This reads accepted Stage 15/16 research artifacts and exact multiplier evidence;
it writes a separate comparison package and never rewrites source artifacts.
"""

import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any

from signalforge.engines.execution.execution_cost_dollarization_v101 import (
    dollarize_execution_costs,
)


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/514_stage15_stage16_execution_cost_unit_boundary_v101"
INPUTS = {
    "2021_stage15": ROOT / "artifacts/current_run/208_2021_08_03_historical_execution_fill_v100/execution_fill.jsonl",
    "2021_stage17": ROOT / "artifacts/current_run/209_2021_08_03_historical_expected_attempt_exact_max_loss_v100/decision_data_pass1.jsonl",
    "2021_multiplier_authority": ROOT / "artifacts/current_run/196_date_generic_historical_multiplier_authority_resolver_v100/authority_slice_2021-08-03.jsonl",
    "2021_multiplier_result": ROOT / "artifacts/current_run/196_date_generic_historical_multiplier_authority_resolver_v100/result_v100.json",
    "2026_stage15": ROOT / "artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl",
    "2026_stage17": ROOT / "artifacts/current_run/149_materialize_20260710_canonical_exact_max_loss_v100/exact_max_loss.jsonl",
    "2026_multiplier_authority": ROOT / "artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl",
}
IMPLEMENTATION_FILES = [
    "src/signalforge/engines/execution/execution_cost_dollarization_v101.py",
    "src/signalforge/engines/execution/paper_execution_observation_handoff_v100.py",
    "src/signalforge/engines/portfolio_construction/existing_position_action_generator_v100.py",
    "src/signalforge/engines/portfolio_construction/portfolio_decision_field_transforms_v100.py",
    "src/signalforge/runtime/historical_replay/historical_physical_multiplier_authority_v100.py",
    "src/signalforge/runtime/historical_replay/single_date_execution_fill_adapter_v100.py",
    "src/signalforge/runtime/historical_replay/stage16_acceptance_core_v100.py",
    "src/signalforge/runtime/historical_replay/stage18_final_assembly_core_v100.py",
    "tools/workflow/valuation/run_current_date_expected_attempt_transform_v100.py",
    "tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v100.py",
    "tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v101.py",
    "tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v102.py",
    "tests/test_execution_cost_dollarization_v101.py",
    "tests/test_existing_position_action_generator_v100.py",
    "tools/workflow/research_v2/compare_stage15_stage16_execution_cost_unit_boundary_v101.py",
]
HURDLE_RATE = 0.05


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _key(row: dict[str, Any]) -> tuple[str, int, str]:
    return str(row["candidate_key"]), int(row["horizon_days"]), str(row["operator_id"])


def _normalized_contract(value: str) -> str:
    parts = str(value).strip().split("|")
    if len(parts) != 4:
        raise ValueError("MALFORMED_CONTRACT_IDENTIFIER")
    strike = format(Decimal(parts[3]), "f").rstrip("0").rstrip(".") or "0"
    return f"{parts[0].upper()}|{parts[1]}|{parts[2].upper()}|{strike}"


def _sample(rows: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    families: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        families[str(row["operator_id"])].append(row)
    if len(families) != 16 or any(len(group) < 3 for group in families.values()):
        raise ValueError("SAMPLE_FAMILY_COVERAGE_MISMATCH")
    selected: list[tuple[str, dict[str, Any]]] = []
    for family in sorted(families):
        ordered = sorted(families[family], key=lambda row: (float(row["objectives"]["expected_pnl"]), _key(row)))
        for label, index in (("LOW", 0), ("MEDIAN", len(ordered) // 2), ("HIGH", len(ordered) - 1)):
            selected.append((label, ordered[index]))
    if len(selected) != 48 or len({_key(row) for _, row in selected}) != 48:
        raise ValueError("SAMPLE_IDENTITY_COUNT_MISMATCH")
    return selected


def _average_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    cursor = 0
    while cursor < len(order):
        end = cursor + 1
        while end < len(order) and values[order[end]] == values[order[cursor]]:
            end += 1
        average = (cursor + 1 + end) / 2.0
        for position in range(cursor, end):
            ranks[order[position]] = average
        cursor = end
    return ranks


def _spearman(left: list[float], right: list[float]) -> float | None:
    if len(left) < 2:
        return None
    a, b = _average_ranks(left), _average_ranks(right)
    mean_a, mean_b = sum(a) / len(a), sum(b) / len(b)
    numerator = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b))
    denominator = math.sqrt(sum((x - mean_a) ** 2 for x in a) * sum((y - mean_b) ** 2 for y in b))
    return numerator / denominator if denominator else 1.0


def _authority_for_2026(row: dict[str, Any], registry: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {}
    legs = row["execution_fill"]["preallocation_observation_handoff"]["legs"]
    for leg in legs:
        contract = str(leg["contract_identifier"])
        key = _normalized_contract(contract)
        authority = registry.get(key)
        if authority is None:
            continue
        result[contract] = {
            "contract_identifier": contract,
            "multiplier": authority["multiplier"],
            "deliverable_semantics": authority["deliverable_semantics"],
            "standard_adjusted_classification": authority["standard_adjusted_classification"],
            "authority_source": authority["authority_source"],
            "source_sha256": authority["authority_sha256"],
        }
    return result


def _authority_for_2021(row: dict[str, Any], risk: dict[str, Any], authority_rows: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if risk.get("derive", {}).get("contract_multiplier_authority_complete") is not True:
        return {}
    legs = row["execution_fill"]["preallocation_observation_handoff"]["legs"]
    result = {}
    for leg in legs:
        contract = str(leg["contract_identifier"])
        authority = authority_rows.get(_normalized_contract(contract))
        if authority is not None:
            result[contract] = {**authority, "contract_identifier": contract}
    return result


def _comparison_row(era: str, sample_label: str, row: dict[str, Any], authority: dict[str, dict[str, Any]], risk_row: dict[str, Any] | None) -> dict[str, Any]:
    fill = row["execution_fill"]
    handoff = fill["preallocation_observation_handoff"]
    legs = [
        {
            "contract_id": leg["contract_identifier"],
            "side": "long" if str(leg["action"]).upper() == "BUY" else "short",
            "quantity": leg["structure_leg_quantity"],
        }
        for leg in handoff["legs"]
    ]
    dollarized = dollarize_execution_costs(
        candidate_legs=legs,
        marketable_quote_cost=fill["marketable_quote_cost"],
        structural_execution_prior=fill["structural_execution_prior"],
        multiplier_authority_by_contract=authority,
    )
    prior = fill["structural_execution_prior"]
    structural = dollarized["structural_costs"]
    gross = float(row["objectives"]["expected_pnl"])
    premium_slip = float(prior["expected_entry_slippage"])
    premium_legging = float(prior["expected_legging_cost_proxy"])
    probability = float(prior["structure_full_fill_probability_independence_prior"])
    legacy_attempt = float(fill["expected_attempt_pnl_after_modeled_execution"])
    legacy_conditional = float(fill["conditional_filled_expected_pnl_after_modeled_execution"])
    corrected_conditional = None
    corrected_attempt = None
    if structural.get("status") == "VERIFIED_DOLLARS":
        corrected_conditional = gross - float(structural["expected_entry_slippage_dollars"])
        corrected_attempt = probability * corrected_conditional - float(structural["expected_legging_cost_proxy_dollars"])
    max_loss = None
    if risk_row is not None:
        value = risk_row.get("exact_max_loss_dollars", risk_row.get("exact_max_loss_dollars"))
        if isinstance(value, (int, float)) and math.isfinite(float(value)) and float(value) >= 0:
            max_loss = float(value)
    return {
        "era": era,
        "sample_selection": sample_label,
        "candidate_key": row["candidate_key"],
        "horizon_days": row["horizon_days"],
        "strategy_family": row["operator_id"],
        "symbol": row["symbol"],
        "decision_date": row["decision_date"],
        "source_execution_date": fill.get("execution_date", fill.get("decision_date")),
        "source_quote_date_class": "DECISION_DATE_QUOTES_NO_NEXT_SESSION_FILL_EVIDENCE",
        "contract_authority_status": dollarized["status"],
        "unresolved_contract_identifiers": dollarized["unresolved_contract_identifiers"],
        "gross_expected_pnl_dollars": gross,
        "marketable_cost_premium_points_times_contracts": dollarized["marketable_quote_cost_premium_points_times_contracts"],
        "marketable_cost_dollars": dollarized["marketable_quote_cost_dollars"],
        "legacy_marketable_adjusted_expected_pnl": fill.get("marketable_quote_cost_adjusted_expected_pnl"),
        "corrected_marketable_adjusted_expected_pnl_dollars": (gross - dollarized["marketable_quote_cost_dollars"] if dollarized["marketable_quote_cost_dollars"] is not None else None),
        "legacy_conditional_filled_pnl_value": legacy_conditional,
        "corrected_conditional_filled_pnl_dollars": corrected_conditional,
        "legacy_expected_attempt_value": legacy_attempt,
        "corrected_expected_attempt_pnl_dollars": corrected_attempt,
        "structural_full_fill_probability_assumption": probability,
        "fill_probability_status": "UNCALIBRATED_STRUCTURAL_PRIOR_ASSUMPTION",
        "legacy_structural_entry_slippage_premium_units": premium_slip,
        "corrected_structural_entry_slippage_dollars": structural.get("expected_entry_slippage_dollars"),
        "legacy_legging_proxy_premium_units": premium_legging,
        "corrected_legging_proxy_dollars": structural.get("expected_legging_cost_proxy_dollars"),
        "fees_dollars": None,
        "fee_status": "NOT_MODELED_NO_AUTHORIZED_FEE_INPUT",
        "exact_max_loss_dollars": max_loss,
        "study_hurdle_rate": HURDLE_RATE,
        "legacy_expected_attempt_meets_hurdle": (legacy_attempt >= HURDLE_RATE * max_loss if max_loss is not None else None),
        "corrected_expected_attempt_meets_hurdle": (corrected_attempt >= HURDLE_RATE * max_loss if corrected_attempt is not None and max_loss is not None else None),
        "per_leg_dollarization": dollarized["per_leg"],
    }


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    valued = [r for r in rows if r["corrected_expected_attempt_pnl_dollars"] is not None]
    legacy = [float(r["legacy_expected_attempt_value"]) for r in valued]
    corrected = [float(r["corrected_expected_attempt_pnl_dollars"]) for r in valued]
    max_losses = [r for r in valued if r["exact_max_loss_dollars"] is not None]
    old_positive = sum(v > 0 for v in legacy)
    new_positive = sum(v > 0 for v in corrected)
    old_hurdle = sum(bool(r["legacy_expected_attempt_meets_hurdle"]) for r in max_losses)
    new_hurdle = sum(bool(r["corrected_expected_attempt_meets_hurdle"]) for r in max_losses)
    marketable_rows = [r for r in rows if r["corrected_marketable_adjusted_expected_pnl_dollars"] is not None]
    old_marketable = [float(r["legacy_marketable_adjusted_expected_pnl"]) for r in marketable_rows]
    new_marketable = [float(r["corrected_marketable_adjusted_expected_pnl_dollars"]) for r in marketable_rows]
    conditional_rows = [r for r in valued if r["corrected_conditional_filled_pnl_dollars"] is not None]
    old_conditional = [float(r["legacy_conditional_filled_pnl_value"]) for r in conditional_rows]
    new_conditional = [float(r["corrected_conditional_filled_pnl_dollars"]) for r in conditional_rows]
    gross_all = [float(r["gross_expected_pnl_dollars"]) for r in rows]
    market_premium = [float(r["marketable_cost_premium_points_times_contracts"]) for r in rows]
    order = sorted(range(len(valued)), key=lambda i: str(valued[i]["candidate_key"]) + f"|{valued[i]['horizon_days']}")
    left = [legacy[i] for i in order]
    right = [corrected[i] for i in order]
    return {
        "candidate_rows": len(rows),
        "gross_expected_pnl_mean_dollars_all_rows": sum(gross_all) / len(gross_all) if gross_all else None,
        "gross_expected_pnl_median_dollars_all_rows": statistics.median(gross_all) if gross_all else None,
        "dollar_valued_rows": len(valued),
        "unvalued_rows": len(rows) - len(valued),
        "marketable_cost_mean_premium_points_times_contracts_all_rows": sum(market_premium) / len(market_premium) if market_premium else None,
        "marketable_cost_mean_dollars_valued_rows": sum(float(r["marketable_cost_dollars"]) for r in marketable_rows) / len(marketable_rows) if marketable_rows else None,
        "legacy_expected_attempt_mean": sum(legacy) / len(legacy) if legacy else None,
        "corrected_expected_attempt_mean_dollars": sum(corrected) / len(corrected) if corrected else None,
        "mean_correction_dollars": (sum(corrected) - sum(legacy)) / len(legacy) if legacy else None,
        "legacy_positive_count": old_positive,
        "corrected_positive_count": new_positive,
        "positive_sign_flips": sum((a > 0) != (b > 0) for a, b in zip(legacy, corrected)),
        "legacy_hurdle_pass_count": old_hurdle,
        "corrected_hurdle_pass_count": new_hurdle,
        "hurdle_eligible_rows": len(max_losses),
        "hurdle_pass_flips": sum(r["legacy_expected_attempt_meets_hurdle"] != r["corrected_expected_attempt_meets_hurdle"] for r in max_losses),
        "spearman_legacy_to_corrected_candidate_order": _spearman(left, right),
        "marketable_adjusted_pnl_rows": len(marketable_rows),
        "legacy_marketable_adjusted_expected_pnl_mean": sum(old_marketable) / len(old_marketable) if old_marketable else None,
        "corrected_marketable_adjusted_expected_pnl_mean_dollars": sum(new_marketable) / len(new_marketable) if new_marketable else None,
        "marketable_positive_sign_flips": sum((a > 0) != (b > 0) for a, b in zip(old_marketable, new_marketable)),
        "conditional_filled_rows": len(conditional_rows),
        "legacy_conditional_filled_pnl_mean": sum(old_conditional) / len(old_conditional) if old_conditional else None,
        "corrected_conditional_filled_pnl_mean_dollars": sum(new_conditional) / len(new_conditional) if new_conditional else None,
        "conditional_positive_sign_flips": sum((a > 0) != (b > 0) for a, b in zip(old_conditional, new_conditional)),
        "legacy_order": [valued[i]["candidate_key"] for i in sorted(range(len(valued)), key=lambda i: legacy[i], reverse=True)],
        "corrected_order": [valued[i]["candidate_key"] for i in sorted(range(len(valued)), key=lambda i: corrected[i], reverse=True)],
    }


def run() -> dict[str, Any]:
    for path in INPUTS.values():
        if not path.is_file():
            raise FileNotFoundError(path)
    records = {name: _read(path) for name, path in INPUTS.items() if name != "2021_multiplier_result"}
    multiplier_2021_result = json.loads(INPUTS["2021_multiplier_result"].read_text(encoding="utf-8-sig"))
    if _sha(INPUTS["2026_multiplier_authority"]) != "ff309e4095a8ad73029ae396dde3e5f47d9d7cded43b0deec3d71e290baafd2f":
        raise ValueError("2026_ACCEPTED_MULTIPLIER_REGISTRY_HASH_MISMATCH")
    if _sha(INPUTS["2021_multiplier_authority"]) != multiplier_2021_result.get("slice_sha256"):
        raise ValueError("2021_ACCEPTED_MULTIPLIER_SLICE_HASH_MISMATCH")
    authority_2021 = {_normalized_contract(str(item["contract_identifier"])): item for item in records["2021_multiplier_authority"]}
    stage17_2021 = {_key(row): row for row in records["2021_stage17"]}
    stage17_2026 = {_key(row): row for row in records["2026_stage17"]}
    multiplier_registry = {}
    for authority in records["2026_multiplier_authority"]:
        key = str(authority["contract_key"])
        if key in multiplier_registry:
            raise ValueError("DUPLICATE_2026_MULTIPLIER_CONTRACT_KEY")
        multiplier_registry[key] = authority
    all_output = []
    summaries = {}
    for era, stage15_name, risk_index, authority_mode in (
        ("2021", "2021_stage15", stage17_2021, "CANDIDATE_LEVEL_STAGE17_MULTIPLIER"),
        ("2026", "2026_stage15", stage17_2026, "EXACT_CONTRACT_SUCCESSOR_REGISTRY"),
    ):
        all_rows = records[stage15_name]
        sample = _sample(all_rows)
        era_rows = []
        for label, row in sample:
            risk = risk_index.get(_key(row))
            if era == "2021":
                authority = _authority_for_2021(row, risk or {}, authority_2021) if risk else {}
            else:
                authority = _authority_for_2026(row, multiplier_registry)
            compared = _comparison_row(era, label, row, authority, risk)
            compared["authority_mode"] = authority_mode
            era_rows.append(compared)
        if len(era_rows) != 48:
            raise ValueError("ERA_SAMPLE_SIZE_MISMATCH")
        all_output.extend(era_rows)
        summaries[era] = _summarize(era_rows)

    OUT.mkdir(parents=True, exist_ok=True)
    inventory = {
        "artifact_type": "signalforge_execution_cost_unit_boundary_source_inventory",
        "version": "v101",
        "sources": [
            {"path": path, "sha256": _sha(ROOT / path)}
            for path in IMPLEMENTATION_FILES
        ],
    }
    inventory_path = OUT / "implementation_source_inventory_v101.json"
    inventory_path.write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    output_path = OUT / "corrected_stage15_stage16_comparison.jsonl"
    digest = hashlib.sha256()
    with output_path.open("wb") as stream:
        for row in all_output:
            line = (json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
            stream.write(line)
            digest.update(line)
    report = {
        "artifact_type": "signalforge_stage15_stage16_execution_cost_unit_boundary_comparison",
        "version": "v101",
        "decision": "BOUNDED_CORRECTED_UNIT_COMPARISON_COMPLETE",
        "production_or_historical_result": False,
        "sample_method": "For each of 16 strategy families, select rows at minimum, median-index, and maximum gross expected PnL; deterministic candidate/horizon tie-break.",
        "sample_rows_per_era": 48,
        "expected_attempt_equation": "p_full * (gross_expected_pnl_USD - expected_entry_slippage_USD) - expected_legging_cost_USD",
        "conditional_filled_equation": "gross_expected_pnl_USD - expected_entry_slippage_USD",
        "unit_contract": {
            "marketable_quote_cost.per_unit_cost": "OPTION_PREMIUM_POINTS_PER_CONTRACT",
            "marketable_quote_cost.total_cost_and_package_total": "OPTION_PREMIUM_POINTS_TIMES_CONTRACTS",
            "structural_prior.expected_entry_slippage_per_unit": "OPTION_PREMIUM_POINTS_PER_CONTRACT",
            "structural_prior.expected_entry_slippage_total": "OPTION_PREMIUM_POINTS_TIMES_CONTRACTS",
            "structural_prior.full_spread_unwind_proxy_and_expected_legging_cost_proxy": "OPTION_PREMIUM_POINTS_TIMES_CONTRACTS",
            "valuation_objectives.expected_pnl_and_p05_pnl": "USD_PER_STRUCTURE",
            "exact_max_loss": "USD_PER_STRUCTURE_WHEN_AUTHORIZED",
        },
        "conversion_contract": {
            "marketable_quote_cost_dollars": "sum(each leg premium cost times that exact contract multiplier)",
            "expected_entry_slippage_dollars": "sum(each leg expected-entry premium slippage times that exact contract multiplier)",
            "expected_legging_cost_proxy_dollars": "partial-fill-prior times configured half-spread fraction times sum(each leg spread times contracts times exact multiplier)",
            "multiplier_fallback": "NONE; unresolved contract or adjusted-deliverable authority remains unvalued",
        },
        "structural_probability_disposition": "UNCALIBRATED_STRUCTURAL_PRIOR_ASSUMPTION_NOT_OBSERVED_FILL_RATE",
        "fees": "NOT_MODELED_NO_AUTHORIZED_FEE_INPUT",
        "hurdle_rate": HURDLE_RATE,
        "hurdle_interpretation": "Research comparison only; 5% of exact max loss, never a production filter.",
        "source_inputs": {name: {"path": str(path.relative_to(ROOT)).replace("\\", "/"), "sha256": _sha(path), "rows": len(records[name]) if name in records else None} for name, path in INPUTS.items()},
        "implementation_source_inventory": {
            "path": str(inventory_path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": _sha(inventory_path),
            "source_count": len(inventory["sources"]),
        },
        "output": {"path": str(output_path.relative_to(ROOT)).replace("\\", "/"), "rows": len(all_output), "sha256": digest.hexdigest()},
        "summaries": summaries,
        "limitation": "The sampled quotes are decision-date observations. They do not establish next-session order submission, fill, partial-fill, cancellation, or nonfill outcomes.",
    }
    report_path = OUT / "result_v101.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
