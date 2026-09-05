from __future__ import annotations

import argparse
import ast
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.134"
DAY = "2026-08-27"

FORECAST_ROWS_REL = Path(
    "artifacts/current_run/02_forecast/02C_frozen_v148/"
    "signalforge_calibrated_forecast_replay_v148.jsonl"
)
V133_SUMMARY_REL = Path(
    "artifacts/current_run/04_forecast_semantics_repricing_reconciliation_v1133/"
    "forecast_semantics_repricing_summary_v1133.json"
)
V133_SEMANTIC_REL = Path(
    "artifacts/current_run/04_forecast_semantics_repricing_reconciliation_v1133/"
    "forecast_semantic_source_evidence_v1133.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134"
)

FIELDS = (
    "probability_up",
    "expected_return",
    "expected_absolute_move",
    "realized_volatility",
    "implied_volatility_change",
    "iv_realized_spread",
    "skew_forecast",
    "term_structure_forecast",
    "upside_tail",
    "downside_tail",
    "drawdown_before_upside",
)

# Only field-local constraints are allowed here.
# No cross-field mathematical identities are imposed.
FIELD_LOCAL_RULES = {
    "probability_up": {
        "rule": "closed_unit_interval",
        "description": "probability-like forecast must remain in [0,1]",
    },
    "expected_return": {
        "rule": "finite_numeric",
        "description": "standalone calibrated return forecast; no cross-field identity imposed",
    },
    "expected_absolute_move": {
        "rule": "nonnegative_finite_numeric",
        "description": (
            "producer-native standalone move forecast; explicitly NOT interpreted "
            "as E[|R|] for scoring-contract validation"
        ),
    },
    "realized_volatility": {
        "rule": "nonnegative_finite_numeric",
        "description": "volatility-like forecast must be nonnegative",
    },
    "implied_volatility_change": {
        "rule": "finite_numeric",
        "description": "signed IV-change forecast",
    },
    "iv_realized_spread": {
        "rule": "finite_numeric",
        "description": "signed IV-minus-realized spread forecast",
    },
    "skew_forecast": {
        "rule": "finite_numeric",
        "description": "signed skew forecast",
    },
    "term_structure_forecast": {
        "rule": "finite_numeric",
        "description": "signed term-structure forecast",
    },
    "upside_tail": {
        "rule": "nonnegative_finite_numeric",
        "description": "upper-tail return descriptor",
    },
    "downside_tail": {
        "rule": "nonpositive_finite_numeric",
        "description": "lower-tail return descriptor",
    },
    "drawdown_before_upside": {
        "rule": "nonpositive_finite_numeric",
        "description": "drawdown return descriptor",
    },
}

SOURCE_ROOTS = (
    Path("src/signalforge/engines/forecasting"),
    Path("src/signalforge/engines/opportunity"),
    Path("artifacts/current_run/02_forecast"),
)

MAX_TEXT_BYTES = 8_000_000
MAX_EVIDENCE_PER_FIELD = 40


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: row not object")
            rows.append(obj)
    return rows


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def summarize(vals: list[float]) -> dict[str, Any]:
    if not vals:
        return {
            "count": 0, "min": None, "median": None,
            "p95": None, "max": None, "mean": None,
        }
    xs = sorted(vals)
    n = len(xs)

    def q(frac: float) -> float:
        if n == 1:
            return xs[0]
        pos = frac * (n - 1)
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        if lo == hi:
            return xs[lo]
        w = pos - lo
        return xs[lo] * (1 - w) + xs[hi] * w

    return {
        "count": n,
        "min": xs[0],
        "median": q(0.5),
        "p95": q(0.95),
        "max": xs[-1],
        "mean": sum(xs) / n,
    }


def check_rule(field: str, value: Any) -> tuple[bool, str | None]:
    x = finite(value)
    if x is None:
        return False, "not_finite_numeric"

    rule = FIELD_LOCAL_RULES[field]["rule"]

    if rule == "finite_numeric":
        return True, None
    if rule == "closed_unit_interval":
        return (0.0 <= x <= 1.0), (
            None if 0.0 <= x <= 1.0 else "outside_[0,1]"
        )
    if rule == "nonnegative_finite_numeric":
        return x >= 0.0, (None if x >= 0.0 else "negative")
    if rule == "nonpositive_finite_numeric":
        return x <= 0.0, (None if x <= 0.0 else "positive")

    raise RuntimeError(f"unknown field-local rule: {rule}")


def source_evidence(repo: Path) -> dict[str, list[dict[str, Any]]]:
    out = {field: [] for field in FIELDS}

    for rel in SOURCE_ROOTS:
        root = repo / rel
        if not root.exists():
            continue

        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix.lower() not in {
                ".py", ".ps1", ".json", ".md", ".txt", ".yaml", ".yml", ".toml"
            }:
                continue
            try:
                if p.stat().st_size > MAX_TEXT_BYTES:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            lines = text.splitlines()
            for idx, line in enumerate(lines):
                low = line.lower()
                for field in FIELDS:
                    if field not in low:
                        continue
                    if len(out[field]) >= MAX_EVIDENCE_PER_FIELD:
                        continue

                    start = max(0, idx - 4)
                    end = min(len(lines), idx + 5)
                    out[field].append({
                        "relative": str(p.relative_to(repo)),
                        "line_number": idx + 1,
                        "context": lines[start:end],
                    })

    return out


def ast_field_sites(repo: Path) -> dict[str, list[dict[str, Any]]]:
    out = {field: [] for field in FIELDS}

    for rel in SOURCE_ROOTS:
        root = repo / rel
        if not root.exists():
            continue

        for p in root.rglob("*.py"):
            if not p.is_file():
                continue
            try:
                if p.stat().st_size > MAX_TEXT_BYTES:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
                tree = ast.parse(text, filename=str(p))
            except (OSError, SyntaxError):
                continue

            lines = text.splitlines()

            for node in ast.walk(tree):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                if node.value not in FIELDS:
                    continue

                field = node.value
                lineno = getattr(node, "lineno", 0)
                if len(out[field]) >= MAX_EVIDENCE_PER_FIELD:
                    continue

                start = max(0, lineno - 4)
                end = min(len(lines), lineno + 3)
                out[field].append({
                    "relative": str(p.relative_to(repo)),
                    "line_number": lineno,
                    "context": lines[start:end],
                })

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    forecast_path = repo / FORECAST_ROWS_REL
    v133_summary_path = repo / V133_SUMMARY_REL
    v133_semantic_path = repo / V133_SEMANTIC_REL

    for p in (forecast_path, v133_summary_path, v133_semantic_path):
        if not p.is_file():
            raise RuntimeError(f"missing required input: {p}")

    v133 = read_json(v133_summary_path)
    if v133.get("decision") != "FORECAST_SEMANTICS_REPRICING_PATH_CHARACTERIZED":
        raise RuntimeError("v1.0.133 semantic/repricing reconciliation not accepted")
    if (
        v133.get("expected_absolute_move_semantics", {}).get("status")
        != "nonliteral_or_conflicting_semantics_present"
    ):
        raise RuntimeError(
            "v1.0.134 expects v1.0.133 to have rejected literal E[|R|] semantics"
        )

    rows = [
        r for r in read_jsonl(forecast_path)
        if str(r.get("decision_date") or "")[:10] == DAY
    ]
    if len(rows) != 965:
        raise RuntimeError(f"forecast rows {len(rows)} != 965")

    print("--- producer-native Forecast semantic contract v1.0.134 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"frozen v1.4.8 rows:          {len(rows)}", flush=True)
    print("v1.0.132 moment gate:        RETIRED", flush=True)
    print("cross-field identities:      NOT AUTHORIZED", flush=True)
    print("Forecast mutation:           NONE", flush=True)
    print("candidate ranking:           NOT RUN", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print()

    evidence = source_evidence(repo)
    ast_sites = ast_field_sites(repo)

    field_results = {}
    violations = []

    print("--- producer-native field-local validation ---", flush=True)
    for field in FIELDS:
        vals = []
        bad = []

        for r in rows:
            fc = r.get("forecast")
            if not isinstance(fc, dict):
                bad.append({
                    "symbol": r.get("symbol"),
                    "horizon_days": r.get("horizon_days"),
                    "reason": "missing_forecast_object",
                })
                continue

            raw = fc.get(field)
            x = finite(raw)
            if x is not None:
                vals.append(x)

            ok, reason = check_rule(field, raw)
            if not ok:
                bad.append({
                    "symbol": r.get("symbol"),
                    "horizon_days": r.get("horizon_days"),
                    "value": raw,
                    "reason": reason,
                })

        if bad:
            violations.extend(
                [{"field": field, **item} for item in bad]
            )

        field_results[field] = {
            "rule": FIELD_LOCAL_RULES[field],
            "numeric_stats": summarize(vals),
            "numeric_coverage": len(vals),
            "violation_count": len(bad),
            "source_evidence_count": len(evidence[field]),
            "ast_field_site_count": len(ast_sites[field]),
        }

        print(
            f"{field:<28} "
            f"coverage={len(vals):>3}/965 "
            f"violations={len(bad):>3} "
            f"source_hits={len(evidence[field]):>2} "
            f"ast_sites={len(ast_sites[field]):>2}",
            flush=True,
        )

    # The only cross-field finding carried from v1.0.133 is a NEGATIVE
    # authorization: do not impose E[|R|] >= |E[R]| because the producer
    # semantics are nonliteral/conflicting.
    relation_contract = {
        "expected_absolute_move_equals_E_abs_return": False,
        "expected_absolute_move_jensen_gate_authorized": False,
        "probability_up_expected_return_expected_absolute_move_joint_moment_model_authorized": False,
        "expected_return_sign_must_match_probability_up_side": False,
        "forecast_fields_may_be_used_as_independent_calibrated_descriptors": True,
        "production_joint_distribution_requires_separate_scenario_model": True,
    }

    blockers = []
    warnings = []

    if violations:
        blockers.append("producer_native_field_local_rule_violations")

    missing_evidence = [
        field for field in FIELDS
        if not evidence[field] and not ast_sites[field]
    ]
    if missing_evidence:
        warnings.append(
            "fields_without_direct_bounded_source_evidence:"
            + ",".join(missing_evidence)
        )

    if blockers:
        is_ready = False
        decision = "PRODUCER_NATIVE_FORECAST_SEMANTIC_CONTRACT_BLOCKED"
        next_gate = "RESOLVE_PRODUCER_NATIVE_FORECAST_FIELD_VIOLATIONS"
    else:
        is_ready = True
        decision = "PRODUCER_NATIVE_FORECAST_SEMANTIC_CONTRACT_PROVEN"
        next_gate = "VALIDATE_POSSIBLE_HORIZON_REPRICER_API_ON_CANARY"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    violation_path = out_dir / "producer_native_forecast_rule_violations_v1134.jsonl"
    with violation_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in violations:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    evidence_path = out_dir / "producer_native_forecast_source_evidence_v1134.json"
    evidence_path.write_text(
        json.dumps({
            "source_evidence": evidence,
            "ast_field_sites": ast_sites,
        }, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_producer_native_forecast_semantic_contract",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "producer": "frozen calibrated Forecast v1.4.8",
        "source_rows": str(forecast_path),
        "field_contracts": field_results,
        "cross_field_relation_contract": relation_contract,
        "retired_diagnostics": {
            "v1132_two_point_moment_consistency_hard_gate": True,
            "reason": (
                "v1.0.133 proved nonliteral or conflicting semantics for "
                "expected_absolute_move; it is not authorized as literal E[|R|]"
            ),
            "v1133_abs_move_exception_count": int(
                v133.get("jensen_invariant_exception_count", 17)
            ),
            "exceptions_are_forecast_defects": False,
        },
        "scoring_implication": {
            "do_not_reconstruct_joint_return_distribution_from_three_moments": True,
            "treat_forecast_fields_as_calibrated_descriptors": True,
            "joint_scenario_distribution_must_be_an_explicit_downstream_model": True,
            "candidate_score_must_use_mark_to_market_repricing_at_forecast_horizon": True,
        },
        "strategy_family_eligibility_used": False,
    }

    contract_path = out_dir / "producer_native_forecast_semantic_contract_v1134.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_producer_native_forecast_semantic_contract_validation",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "forecast_row_count": len(rows),
        "field_results": field_results,
        "relation_contract": relation_contract,
        "v1132_moment_gate_retired": True,
        "v1133_abs_move_exception_count": int(
            v133.get("jensen_invariant_exception_count", 17)
        ),
        "forecast_mutation": "none",
        "is_ready": is_ready,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "cross_field_moment_identity_imposed": False,
            "producer_native_field_local_rules_only": True,
            "candidate_ranking_run": False,
            "construction_materialization_run": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
        },
        "next_gate": next_gate,
        "contract": str(contract_path),
        "evidence": str(evidence_path),
        "violations": str(violation_path),
    }

    summary_path = out_dir / "producer_native_forecast_semantic_summary_v1134.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- retired cross-field diagnostics ---", flush=True)
    print("expected_absolute_move = E[|R|]: False", flush=True)
    print("Jensen gate authorized:            False", flush=True)
    print("three-field moment model:          False", flush=True)
    print("17 rows treated as defects:        False", flush=True)
    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {is_ready}", flush=True)
    print(f"decision:                     {decision}", flush=True)
    print(f"field-local violations:       {len(violations)}", flush=True)
    print(f"warning_count:                {len(warnings)}", flush=True)
    for w in warnings:
        print(f"  WARNING: {w}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"next_gate:                     {next_gate}", flush=True)
    print(f"contract:                      {contract_path}", flush=True)
    print(f"evidence:                      {evidence_path}", flush=True)
    print(f"violations:                    {violation_path}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Producer-native Forecast semantic contract blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
