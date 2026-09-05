from __future__ import annotations

import argparse
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.146"
DAY = "2026-08-27"

V145_SUMMARY_REL = Path(
    "artifacts/current_run/04_surface_target_metadata_recovery_v1145/"
    "surface_target_metadata_recovery_summary_v1145.json"
)
V145_INTERPRETATION_REL = Path(
    "artifacts/current_run/04_surface_target_metadata_recovery_v1145/"
    "surface_target_metadata_interpretation_v1145.json"
)
V145_TEXT_REL = Path(
    "artifacts/current_run/04_surface_target_metadata_recovery_v1145/"
    "surface_target_text_config_hits_v1145.jsonl"
)
V145_AST_REL = Path(
    "artifacts/current_run/04_surface_target_metadata_recovery_v1145/"
    "surface_target_builder_ast_events_v1145.jsonl"
)
V142_SKEW_REL = Path(
    "artifacts/current_run/04_surface_binding_semantic_reconciliation_v1142/"
    "current_chain_skew_reference_rows_v1142.jsonl"
)
V142_TERM_REL = Path(
    "artifacts/current_run/04_surface_binding_semantic_reconciliation_v1142/"
    "current_chain_term_reference_rows_v1142.jsonl"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_surface_binding_design_v1146"
)

FIELDS = ("skew_forecast", "term_structure_forecast")
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

SKEW_REFERENCE_PATTERNS = {
    "put_minus_call_25delta_iv": [
        re.compile(r"25[\s_-]*d(?:elta)?", re.I),
        re.compile(r"risk[\s_-]*reversal", re.I),
        re.compile(r"put.*(?:minus|-).*call", re.I),
    ],
    "generic_put_minus_call_iv": [
        re.compile(r"put.*(?:minus|-).*call", re.I),
        re.compile(r"put.*call.*skew", re.I),
    ],
}

TERM_REFERENCE_PATTERNS = {
    "far_minus_near_atm_iv": [
        re.compile(r"far.*(?:minus|-).*near", re.I),
        re.compile(r"back.*(?:minus|-).*front", re.I),
        re.compile(r"far.*near.*(?:iv|vol)", re.I),
    ],
    "annualized_atm_term_slope": [
        re.compile(r"slope", re.I),
        re.compile(r"per[\s_-]*year", re.I),
        re.compile(r"365", re.I),
    ],
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected object")
            rows.append(obj)
    return rows


def evidence_blob(
    field: str,
    interpretation: dict[str, Any],
    text_hits: list[dict[str, Any]],
    ast_events: list[dict[str, Any]],
) -> str:
    identifiers = (
        (interpretation.get("recovered_identifiers") or {}).get(field) or []
    )
    terms = {field.lower(), *(str(x).lower() for x in identifiers)}

    chunks = []

    sem = (interpretation.get("field_semantics") or {}).get(field) or {}
    for examples in (sem.get("examples") or {}).values():
        chunks.extend(str(x) for x in examples)

    for row in text_hits:
        term = str(row.get("term") or "").lower()
        if term in terms:
            chunks.append("\n".join(row.get("context") or []))

    for row in ast_events:
        matched = {str(x).lower() for x in row.get("matched_vocabulary") or []}
        if matched & terms:
            chunks.append(str(row.get("source") or ""))
            chunks.append("\n".join(row.get("context") or []))

    return "\n".join(chunks)


def pattern_score(blob: str, patterns: list[re.Pattern]) -> tuple[int, list[str]]:
    hits = []
    for p in patterns:
        for m in p.finditer(blob):
            start = max(0, m.start() - 100)
            end = min(len(blob), m.end() + 100)
            hits.append(" ".join(blob[start:end].split()))
    return len(hits), hits[:12]


def identify_skew_reference(blob: str) -> dict[str, Any]:
    scores = {}
    examples = {}

    for name, pats in SKEW_REFERENCE_PATTERNS.items():
        s, ex = pattern_score(blob, pats)
        scores[name] = s
        examples[name] = ex

    # Require all three 25d cues or a strong risk-reversal cue to call the
    # exact 25-delta reference. Generic skew wording is not enough.
    low = blob.lower()
    has_25d = bool(re.search(r"25[\s_-]*d(?:elta)?", low, re.I))
    has_put_call = bool(re.search(r"put.*(?:minus|-).*call", low, re.I))
    has_rr = "risk_reversal" in low or "risk reversal" in low

    if (has_25d and has_put_call) or (has_25d and has_rr):
        reference = "put_minus_call_25delta_iv"
        status = "exact_reference_supported"
    elif has_put_call:
        reference = "generic_put_minus_call_iv"
        status = "reference_family_supported_exact_delta_anchor_missing"
    else:
        reference = None
        status = "reference_definition_not_recovered"

    return {
        "status": status,
        "reference": reference,
        "scores": scores,
        "examples": examples,
    }


def identify_term_reference(blob: str) -> dict[str, Any]:
    low = blob.lower()

    has_far_near = bool(
        re.search(r"(?:far.*(?:minus|-).*near|back.*(?:minus|-).*front)", low, re.I)
    )
    has_slope = "slope" in low or "gradient" in low
    has_annualize = (
        "per_year" in low
        or "per year" in low
        or "/ 365" in low
        or "/365" in low
        or "365.0" in low
    )
    has_atm = "atm" in low or "at_the_money" in low or "at-the-money" in low

    scores = {}
    examples = {}
    for name, pats in TERM_REFERENCE_PATTERNS.items():
        s, ex = pattern_score(blob, pats)
        scores[name] = s
        examples[name] = ex

    if has_slope and has_annualize:
        reference = "annualized_atm_term_slope" if has_atm else "annualized_term_slope"
        status = (
            "exact_reference_supported"
            if has_atm
            else "slope_units_supported_atm_anchor_not_explicit"
        )
    elif has_far_near:
        reference = "far_minus_near_atm_iv" if has_atm else "far_minus_near_iv"
        status = (
            "exact_reference_supported"
            if has_atm
            else "spread_units_supported_atm_anchor_not_explicit"
        )
    else:
        reference = None
        status = "reference_definition_not_recovered"

    return {
        "status": status,
        "reference": reference,
        "scores": scores,
        "examples": examples,
    }


def semantic_binding_mode(semantic_class: str | None) -> dict[str, Any]:
    if semantic_class == "future_minus_current_change":
        return {
            "mode": "change_from_current_reference",
            "target_at_horizon": "current_reference + forecast_value",
            "intermediate_time": "current_reference + time_fraction * forecast_value",
            "authorized": True,
        }
    if semantic_class in {
        "raw_difference_or_spread",
        "absolute_future_level",
        "slope_or_curve_shape",
    }:
        return {
            "mode": "future_reference_level",
            "target_at_horizon": "forecast_value",
            "intermediate_time": (
                "linear interpolation from current_reference to forecast_value"
            ),
            "authorized": True,
        }
    if semantic_class == "normalized_factor":
        return {
            "mode": "requires_inverse_transform",
            "authorized": False,
            "reason": (
                "normalized/model-factor target cannot be bound to IV without "
                "the recovered inverse transform and scale"
            ),
        }
    return {
        "mode": None,
        "authorized": False,
        "reason": f"unsupported or missing semantic class: {semantic_class}",
    }


def skew_deformation_policy(reference: str | None) -> dict[str, Any]:
    if reference != "put_minus_call_25delta_iv":
        return {
            "authorized": False,
            "reason": (
                "exact 25-delta skew reference not recovered; cannot define "
                "contract-level smile tilt without choosing an arbitrary delta anchor"
            ),
        }

    return {
        "authorized": True,
        "policy_name": "minimal_atm_anchored_delta_linear_skew_deformation",
        "description": (
            "Preserve ATM IV level from the separate IV-level scenario coordinate. "
            "Apply the smallest linear-in-signed-delta residual tilt needed so the "
            "25-delta put IV minus 25-delta call IV equals the scenario skew target."
        ),
        "delta_coordinate": (
            "signed wing coordinate x = -delta for puts and +delta for calls; "
            "ATM anchor x=0"
        ),
        "reference_constraint": (
            "IV_put(delta=-0.25) - IV_call(delta=+0.25) = scenario_skew_target"
        ),
        "atm_anchor": "skew residual adjustment is zero at ATM",
        "extrapolation": "linear only inside canary; later bounded/clamped policy required",
    }


def term_deformation_policy(reference: str | None) -> dict[str, Any]:
    if reference == "annualized_atm_term_slope":
        return {
            "authorized": True,
            "policy_name": "minimal_atm_term_linear_slope_deformation",
            "description": (
                "Anchor the scenario ATM IV level at the chosen reference maturity "
                "and apply a linear-in-time residual so the annualized ATM term slope "
                "matches the scenario target."
            ),
            "time_coordinate": "year fraction from reference maturity",
            "reference_constraint": "d(ATM_IV)/dT = scenario_term_target",
            "anchor": "zero residual at reference maturity",
        }

    if reference == "far_minus_near_atm_iv":
        return {
            "authorized": True,
            "policy_name": "minimal_two_expiry_atm_term_spread_deformation",
            "description": (
                "Apply the smallest linear-in-time ATM IV residual between a near "
                "and far reference expiry so far ATM IV minus near ATM IV equals "
                "the scenario term target."
            ),
            "reference_constraint": "far_ATM_IV - near_ATM_IV = scenario_term_target",
            "anchor": "zero-mean residual across near/far reference pair",
        }

    return {
        "authorized": False,
        "reason": (
            "term reference units/anchors not recovered strongly enough to define "
            "a contract-level maturity deformation"
        ),
    }


def summarize_reference_rows(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    vals = sorted(
        float(r[key])
        for r in rows
        if r.get(key) is not None and math.isfinite(float(r[key]))
    )
    if not vals:
        return {"count": 0}
    return {
        "count": len(vals),
        "min": vals[0],
        "median": vals[len(vals)//2],
        "max": vals[-1],
        "mean": sum(vals)/len(vals),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v145_summary": repo / V145_SUMMARY_REL,
        "v145_interpretation": repo / V145_INTERPRETATION_REL,
        "v145_text": repo / V145_TEXT_REL,
        "v145_ast": repo / V145_AST_REL,
        "v142_skew": repo / V142_SKEW_REL,
        "v142_term": repo / V142_TERM_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v145_summary = read_json(required["v145_summary"])
    if v145_summary.get("decision") != "SURFACE_TARGET_SEMANTICS_RECOVERED_FROM_STATIC_METADATA":
        raise RuntimeError("v1.0.145 did not recover surface target semantics")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    interpretation = read_json(required["v145_interpretation"])
    text_hits = read_jsonl(required["v145_text"])
    ast_events = read_jsonl(required["v145_ast"])
    skew_rows = read_jsonl(required["v142_skew"])
    term_rows = read_jsonl(required["v142_term"])

    skew_class = v145_summary.get("skew_semantic_class")
    term_class = v145_summary.get("term_semantic_class")

    print("--- contract-level surface binding design v1.0.146 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print(f"skew semantic class:         {skew_class}")
    print(f"term semantic class:         {term_class}")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("candidate ranking:           NOT RUN")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    skew_blob = evidence_blob(
        "skew_forecast", interpretation, text_hits, ast_events
    )
    term_blob = evidence_blob(
        "term_structure_forecast", interpretation, text_hits, ast_events
    )

    skew_ref = identify_skew_reference(skew_blob)
    term_ref = identify_term_reference(term_blob)
    skew_mode = semantic_binding_mode(skew_class)
    term_mode = semantic_binding_mode(term_class)

    skew_policy = skew_deformation_policy(skew_ref["reference"])
    term_policy = term_deformation_policy(term_ref["reference"])

    print("--- recovered binding references ---")
    print(f"skew reference status:        {skew_ref['status']}")
    print(f"skew reference:               {skew_ref['reference']}")
    print(f"term reference status:        {term_ref['status']}")
    print(f"term reference:               {term_ref['reference']}")
    print()

    print("--- semantic time behavior ---")
    print("skew:")
    print(json.dumps(skew_mode, indent=2, sort_keys=True))
    print("term:")
    print(json.dumps(term_mode, indent=2, sort_keys=True))
    print()

    print("--- minimal deformation design ---")
    print("skew:")
    print(json.dumps(skew_policy, indent=2, sort_keys=True))
    print("term:")
    print(json.dumps(term_policy, indent=2, sort_keys=True))
    print()

    design_authorized = all([
        skew_mode.get("authorized") is True,
        term_mode.get("authorized") is True,
        skew_policy.get("authorized") is True,
        term_policy.get("authorized") is True,
    ])

    warnings = []
    blockers = []

    if not skew_mode.get("authorized"):
        blockers.append("skew_semantic_time_binding_not_authorized")
    if not term_mode.get("authorized"):
        blockers.append("term_semantic_time_binding_not_authorized")
    if not skew_policy.get("authorized"):
        blockers.append("skew_contract_deformation_not_authorized")
    if not term_policy.get("authorized"):
        blockers.append("term_contract_deformation_not_authorized")

    if design_authorized:
        decision = "CONTRACT_LEVEL_SURFACE_BINDING_DESIGN_PROVEN"
        next_gate = "RUN_CONTRACT_LEVEL_SURFACE_BINDING_CANARY"
    else:
        decision = "CONTRACT_LEVEL_SURFACE_BINDING_DESIGN_BLOCKED"
        next_gate = "RESOLVE_EXACT_SURFACE_REFERENCE_OR_INVERSE_TRANSFORM"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence_path = out_dir / "surface_binding_reference_evidence_v1146.json"
    evidence_path.write_text(
        json.dumps(
            {
                "skew_reference": skew_ref,
                "term_reference": term_ref,
                "skew_evidence_excerpt": skew_blob[:40000],
                "term_evidence_excerpt": term_blob[:40000],
                "observable_reference_scale": {
                    "skew_25d_put_minus_call_iv": summarize_reference_rows(
                        skew_rows, "put_minus_call_iv"
                    ),
                    "term_far_minus_near_iv": summarize_reference_rows(
                        term_rows, "far_minus_near_iv"
                    ),
                    "term_slope_per_year": summarize_reference_rows(
                        term_rows, "slope_per_year"
                    ),
                },
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_contract_level_surface_binding_design",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "semantic_contracts": {
            "skew_forecast": {
                "semantic_class": skew_class,
                "time_binding": skew_mode,
                "reference": skew_ref,
            },
            "term_structure_forecast": {
                "semantic_class": term_class,
                "time_binding": term_mode,
                "reference": term_ref,
            },
        },
        "contract_deformation_policies": {
            "skew": skew_policy,
            "term_structure": term_policy,
        },
        "design_principle": (
            "minimal deformation of the observed current IV surface subject to "
            "the recovered Forecast target constraints; preserve the separate "
            "IV-level coordinate and do not invent additional surface factors"
        ),
        "surface_formula_applied": False,
        "valuation_metrics_changed": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "design_authorized": design_authorized,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "contract_level_surface_binding_design_v1146.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_contract_level_surface_binding_design_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": design_authorized,
        "decision": decision,
        "skew_semantic_class": skew_class,
        "term_semantic_class": term_class,
        "skew_reference_status": skew_ref["status"],
        "skew_reference": skew_ref["reference"],
        "term_reference_status": term_ref["status"],
        "term_reference": term_ref["reference"],
        "surface_binding_design_authorized": design_authorized,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "reference_evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "contract_level_surface_binding_design_summary_v1146.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- surface binding design compact ---")
    print(f"skew class:                   {skew_class}")
    print(f"skew reference:               {skew_ref['reference']}")
    print(f"term class:                   {term_class}")
    print(f"term reference:               {term_ref['reference']}")
    print(f"design authorized:            {design_authorized}")
    print("surface formula applied:      False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {design_authorized}")
    print(f"decision:                     {decision}")
    print(f"warning_count:                {len(warnings)}")
    print(f"blocker_count:                 {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"reference evidence:            {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    # A blocked design is a valid diagnostic result, not a runtime failure.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
