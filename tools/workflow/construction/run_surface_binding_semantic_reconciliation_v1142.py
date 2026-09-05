from __future__ import annotations

import argparse
import ast
import json
import math
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import Any

VERSION = "1.0.142"
DAY = "2026-08-27"

V134_EVIDENCE_REL = Path(
    "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134/"
    "producer_native_forecast_source_evidence_v1134.json"
)
V134_SUMMARY_REL = Path(
    "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134/"
    "producer_native_forecast_semantic_summary_v1134.json"
)
V141_SUMMARY_REL = Path(
    "artifacts/current_run/04_structure_valuation_v1141/"
    "structure_valuation_summary_v1141.json"
)
REQUEST_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125/"
    "signalforge_structure_search_request_rows_v1125.jsonl"
)
CHAIN_ROWS_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
CANARY_ROWS_REL = Path(
    "artifacts/current_run/04_validator_canary_mismatch_reconciliation_v1131/"
    "validator_canary_reconciled_rows_v1131.jsonl"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_surface_binding_semantic_reconciliation_v1142"
)

SOURCE_ROOTS = (
    Path("src/signalforge/engines/forecasting"),
    Path("src/signalforge/decision_architecture"),
    Path("src/signalforge/engines/opportunity"),
    Path("artifacts/current_run/02_forecast"),
)

FIELDS = ("skew_forecast", "term_structure_forecast")

MAX_FILE_BYTES = 6_000_000
MAX_CONTEXTS = 80
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected object: {path}")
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


def right_token(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in {"c", "call"}:
        return "call"
    if s in {"p", "put"}:
        return "put"
    return None


def current_spot(r: dict[str, Any]) -> float | None:
    for key in ("underlying_price", "underlying_spot", "spot"):
        x = finite(r.get(key))
        if x is not None and x > 0:
            return x
    return None


def exact_source_evidence(repo: Path) -> dict[str, list[dict[str, Any]]]:
    out = {f: [] for f in FIELDS}

    for relroot in SOURCE_ROOTS:
        root = repo / relroot
        if not root.exists():
            continue

        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix.lower() not in {
                ".py", ".json", ".md", ".txt", ".yaml", ".yml", ".toml"
            }:
                continue
            try:
                if p.stat().st_size > MAX_FILE_BYTES:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            lines = text.splitlines()
            for i, line in enumerate(lines):
                low = line.lower()
                for field in FIELDS:
                    if field not in low:
                        continue
                    if len(out[field]) >= MAX_CONTEXTS:
                        continue
                    start = max(0, i - 6)
                    end = min(len(lines), i + 7)
                    out[field].append({
                        "relative": str(p.relative_to(repo)).replace("\\", "/"),
                        "line_number": i + 1,
                        "context": lines[start:end],
                    })

    return out


def ast_assignment_evidence(repo: Path) -> dict[str, list[dict[str, Any]]]:
    out = {f: [] for f in FIELDS}

    for relroot in SOURCE_ROOTS:
        root = repo / relroot
        if not root.exists():
            continue

        for p in root.rglob("*.py"):
            try:
                if p.stat().st_size > MAX_FILE_BYTES:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
                tree = ast.parse(text, filename=str(p))
            except (OSError, SyntaxError):
                continue

            lines = text.splitlines()

            for node in ast.walk(tree):
                matched_field = None
                if isinstance(node, ast.Assign):
                    targets = node.targets
                    value_node = node.value
                elif isinstance(node, ast.AnnAssign):
                    targets = [node.target]
                    value_node = node.value
                else:
                    continue

                for target in targets:
                    names = []
                    if isinstance(target, ast.Name):
                        names.append(target.id)
                    elif isinstance(target, ast.Subscript):
                        try:
                            key = ast.literal_eval(target.slice)
                            if isinstance(key, str):
                                names.append(key)
                        except Exception:
                            pass
                    for f in FIELDS:
                        if f in names:
                            matched_field = f
                            break
                    if matched_field:
                        break

                if not matched_field:
                    continue

                lineno = getattr(node, "lineno", 0)
                end_lineno = getattr(node, "end_lineno", lineno)
                source = "\n".join(lines[max(0, lineno - 3):min(len(lines), end_lineno + 2)])
                try:
                    expr = ast.unparse(value_node) if value_node is not None else None
                except Exception:
                    expr = None

                out[matched_field].append({
                    "relative": str(p.relative_to(repo)).replace("\\", "/"),
                    "line_number": lineno,
                    "expression": expr,
                    "context": source,
                })

    return out


def flatten_text(items: list[dict[str, Any]]) -> str:
    chunks = []
    for item in items:
        if item.get("expression"):
            chunks.append(str(item["expression"]))
        c = item.get("context")
        if isinstance(c, list):
            chunks.extend(str(x) for x in c)
        elif c:
            chunks.append(str(c))
    return "\n".join(chunks).lower()


def classify_semantics(
    field: str,
    exact: list[dict[str, Any]],
    assignments: list[dict[str, Any]],
) -> dict[str, Any]:
    text = flatten_text(exact + assignments)

    change_terms = [
        "change", "delta", "shift", "difference", "diff",
        "next -", "future -", "forward -", "minus current",
    ]
    level_terms = [
        "level", "absolute", "target level", "future level",
        "forecast level",
    ]
    coordinate_terms = [
        "coordinate", "descriptor", "score", "factor",
        "latent", "normalized", "standardized", "zscore", "z-score",
    ]

    change_hits = sorted({t for t in change_terms if t in text})
    level_hits = sorted({t for t in level_terms if t in text})
    coordinate_hits = sorted({t for t in coordinate_terms if t in text})

    assignment_exprs = [
        x.get("expression")
        for x in assignments
        if x.get("expression")
    ]

    # Conservative classification. Source phrase hits are advisory unless an
    # assignment expression itself strongly signals a difference/level.
    expr_text = "\n".join(assignment_exprs).lower()

    expr_change = any(
        token in expr_text
        for token in (
            "change", "delta", "diff", " - current", "future_",
            "forward_",
        )
    )
    expr_coordinate = any(
        token in expr_text
        for token in ("score", "factor", "zscore", "normalized", "standardized")
    )

    if expr_change and not expr_coordinate:
        status = "change_like_semantics_supported"
    elif expr_coordinate:
        status = "coordinate_or_model_score_semantics_supported"
    elif change_hits and not level_hits and not coordinate_hits:
        status = "change_like_semantics_suggested_not_proven"
    elif level_hits and not change_hits and not coordinate_hits:
        status = "level_like_semantics_suggested_not_proven"
    elif coordinate_hits and not change_hits and not level_hits:
        status = "coordinate_semantics_suggested_not_proven"
    else:
        status = "semantics_ambiguous"

    return {
        "field": field,
        "status": status,
        "assignment_expression_count": len(assignment_exprs),
        "assignment_expressions": assignment_exprs[:20],
        "change_phrase_hits": change_hits,
        "level_phrase_hits": level_hits,
        "coordinate_phrase_hits": coordinate_hits,
    }


def forecast_stats(requests: list[dict[str, Any]]) -> dict[str, Any]:
    out = {}
    for field in FIELDS:
        vals = [
            finite((r.get("forecast") or {}).get(field))
            for r in requests
        ]
        vals = sorted(x for x in vals if x is not None)
        if not vals:
            out[field] = {"count": 0}
            continue

        def q(frac: float) -> float:
            pos = frac * (len(vals) - 1)
            lo = int(math.floor(pos))
            hi = int(math.ceil(pos))
            if lo == hi:
                return vals[lo]
            w = pos - lo
            return vals[lo] * (1-w) + vals[hi] * w

        out[field] = {
            "count": len(vals),
            "min": vals[0],
            "median": q(0.5),
            "p95": q(0.95),
            "max": vals[-1],
            "mean": sum(vals) / len(vals),
        }
    return out


def build_surface_inventory(chain: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Build observable current-chain surface descriptors without claiming they
    are the Forecast target semantics.

    Skew candidates:
      - 25-delta put IV - 25-delta call IV, same symbol/expiry where possible
      - OTM put IV - OTM call IV using closest |delta| to 0.25

    Term candidates:
      - ATM-ish IV change per year between consecutive expiries
      - raw ATM-ish far IV - near IV

    These are empirical reference units only.
    """
    by_sym_exp_right: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    by_sym_exp: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for r in chain:
        symbol = str(r.get("symbol") or "")
        exp = str(r.get("expiration") or "")
        right = right_token(r.get("right") or r.get("option_type"))
        iv = finite(r.get("implied_volatility") or r.get("iv"))
        delta = finite(r.get("delta"))
        strike = finite(r.get("strike"))
        spot = current_spot(r)
        dte = finite(r.get("dte"))

        if not symbol or not exp or right is None or iv is None or strike is None or spot is None:
            continue

        item = {
            "symbol": symbol,
            "expiration": exp,
            "right": right,
            "iv": iv,
            "delta": delta,
            "strike": strike,
            "spot": spot,
            "dte": dte,
            "abs_log_moneyness": abs(math.log(strike / spot)),
        }
        by_sym_exp_right[(symbol, exp, right)].append(item)
        by_sym_exp[(symbol, exp)].append(item)

    skew_rows = []
    for (symbol, exp, _right) in list(by_sym_exp_right):
        calls = by_sym_exp_right.get((symbol, exp, "call"), [])
        puts = by_sym_exp_right.get((symbol, exp, "put"), [])
        if not calls or not puts:
            continue

        calls_d = [x for x in calls if x["delta"] is not None]
        puts_d = [x for x in puts if x["delta"] is not None]
        if not calls_d or not puts_d:
            continue

        c25 = min(calls_d, key=lambda x: abs(abs(x["delta"]) - 0.25))
        p25 = min(puts_d, key=lambda x: abs(abs(x["delta"]) - 0.25))

        skew_rows.append({
            "symbol": symbol,
            "expiration": exp,
            "dte": c25["dte"],
            "call_delta": c25["delta"],
            "put_delta": p25["delta"],
            "call_iv": c25["iv"],
            "put_iv": p25["iv"],
            "put_minus_call_iv": p25["iv"] - c25["iv"],
        })

    atm_rows = []
    for (symbol, exp), rows in by_sym_exp.items():
        atm = min(rows, key=lambda x: x["abs_log_moneyness"])
        atm_rows.append({
            "symbol": symbol,
            "expiration": exp,
            "dte": atm["dte"],
            "atm_like_iv": atm["iv"],
            "strike": atm["strike"],
            "spot": atm["spot"],
            "abs_log_moneyness": atm["abs_log_moneyness"],
        })

    by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in atm_rows:
        if r["dte"] is not None:
            by_symbol[r["symbol"]].append(r)

    term_rows = []
    for symbol, rows in by_symbol.items():
        rows = sorted(rows, key=lambda x: x["dte"])
        for a, b in zip(rows, rows[1:]):
            if b["dte"] <= a["dte"]:
                continue
            raw = b["atm_like_iv"] - a["atm_like_iv"]
            year_gap = (b["dte"] - a["dte"]) / 365.0
            term_rows.append({
                "symbol": symbol,
                "near_expiration": a["expiration"],
                "far_expiration": b["expiration"],
                "near_dte": a["dte"],
                "far_dte": b["dte"],
                "near_atm_like_iv": a["atm_like_iv"],
                "far_atm_like_iv": b["atm_like_iv"],
                "far_minus_near_iv": raw,
                "slope_per_year": raw / year_gap if year_gap > 0 else None,
            })

    def numeric_summary(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
        vals = sorted(
            x for x in (finite(r.get(key)) for r in rows)
            if x is not None
        )
        if not vals:
            return {"count": 0}
        return {
            "count": len(vals),
            "min": vals[0],
            "median": median(vals),
            "max": vals[-1],
            "mean": sum(vals) / len(vals),
        }

    return {
        "skew_reference_definition": "25-delta put IV minus 25-delta call IV, nearest observed deltas",
        "skew_reference_summary": numeric_summary(skew_rows, "put_minus_call_iv"),
        "term_raw_reference_definition": "far ATM-like IV minus near ATM-like IV for consecutive expiries",
        "term_raw_reference_summary": numeric_summary(term_rows, "far_minus_near_iv"),
        "term_slope_reference_definition": "(far IV - near IV) / year gap for consecutive expiries",
        "term_slope_reference_summary": numeric_summary(term_rows, "slope_per_year"),
        "skew_rows": skew_rows,
        "term_rows": term_rows,
        "atm_rows": atm_rows,
    }


def canary_surface_context(
    canary: list[dict[str, Any]],
    chain_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    for s in canary:
        family = str(s["family_id"])
        request_id = str(s["request_id"])
        legs = (s.get("structure") or {}).get("legs") or []

        leg_rows = []
        for leg in legs:
            cid = str(leg["contract_id"])
            physical = chain_by_id.get(cid)
            if physical is None:
                continue
            leg_rows.append({
                "contract_id": cid,
                "expiration": physical.get("expiration"),
                "dte": finite(physical.get("dte")),
                "right": right_token(physical.get("right") or physical.get("option_type")),
                "strike": finite(physical.get("strike")),
                "delta": finite(physical.get("delta")),
                "iv": finite(physical.get("implied_volatility") or physical.get("iv")),
                "spot": current_spot(physical),
            })

        rows.append({
            "family_id": family,
            "request_id": request_id,
            "legs": leg_rows,
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    paths = {
        "v134_evidence": repo / V134_EVIDENCE_REL,
        "v134_summary": repo / V134_SUMMARY_REL,
        "v141_summary": repo / V141_SUMMARY_REL,
        "requests": repo / REQUEST_ROWS_REL,
        "chain": repo / CHAIN_ROWS_REL,
        "canary": repo / CANARY_ROWS_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in paths.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    if read_json(paths["v134_summary"]).get("decision") != "PRODUCER_NATIVE_FORECAST_SEMANTIC_CONTRACT_PROVEN":
        raise RuntimeError("v1.0.134 Forecast semantic contract not accepted")
    if read_json(paths["v141_summary"]).get("decision") != "MULTI_TIME_STRUCTURE_VALUATION_PLUMBING_PROVEN":
        raise RuntimeError("v1.0.141 valuation plumbing not accepted")

    status = read_json(paths["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    requests = read_jsonl(paths["requests"])
    chain = read_jsonl(paths["chain"])
    canary = read_jsonl(paths["canary"])
    chain_by_id = {
        str(r["contract_id"]): r
        for r in chain
        if r.get("contract_id")
    }

    print("--- skew / term surface-binding semantic reconciliation v1.0.142 ---")
    print(f"decision date:               {DAY}")
    print("active workflow stage:       04j_structure_valuation")
    print("active substage:             04j_surface_binding")
    print("surface formula applied:     NO")
    print("valuation metrics changed:   NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    exact = exact_source_evidence(repo)
    assignments = ast_assignment_evidence(repo)
    prior_evidence = read_json(paths["v134_evidence"])

    semantics = {}
    for field in FIELDS:
        combined_exact = list(exact[field])
        prior = (prior_evidence.get("source_evidence") or {}).get(field) or []
        for item in prior:
            if item not in combined_exact:
                combined_exact.append(item)

        semantics[field] = classify_semantics(
            field,
            combined_exact,
            assignments[field],
        )
        semantics[field]["exact_context_count"] = len(combined_exact)
        semantics[field]["ast_assignment_count"] = len(assignments[field])

    print("--- Forecast producer semantics ---")
    for field in FIELDS:
        s = semantics[field]
        print(f"{field}:")
        print(f"  status:                    {s['status']}")
        print(f"  AST assignments:           {s['ast_assignment_count']}")
        for expr in s["assignment_expressions"][:8]:
            print(f"    expr: {expr}")
        print(f"  change hits:               {s['change_phrase_hits']}")
        print(f"  level hits:                {s['level_phrase_hits']}")
        print(f"  coordinate hits:           {s['coordinate_phrase_hits']}")
    print()

    fstats = forecast_stats(requests)
    surface = build_surface_inventory(chain)

    print("--- current Forecast field scale ---")
    for field in FIELDS:
        print(f"{field}: {json.dumps(fstats[field], sort_keys=True)}")
    print()

    print("--- observable current-chain surface reference scale ---")
    print(
        "skew 25d put-call IV:       "
        + json.dumps(surface["skew_reference_summary"], sort_keys=True)
    )
    print(
        "term far-near IV:           "
        + json.dumps(surface["term_raw_reference_summary"], sort_keys=True)
    )
    print(
        "term slope/year:            "
        + json.dumps(surface["term_slope_reference_summary"], sort_keys=True)
    )
    print()

    blockers = []
    warnings = []

    # Conservative authorization: only clear source-supported change-like or
    # coordinate semantics may proceed to mapping. Level-like could also be
    # bindable, but requires a dedicated absolute-surface target contract.
    ambiguous = [
        f for f, s in semantics.items()
        if s["status"] in {
            "semantics_ambiguous",
            "change_like_semantics_suggested_not_proven",
            "level_like_semantics_suggested_not_proven",
            "coordinate_semantics_suggested_not_proven",
        }
    ]

    if ambiguous:
        decision = "SURFACE_BINDING_PRODUCER_SEMANTICS_NOT_YET_PROVEN"
        next_gate = "RECOVER_EXACT_SKEW_TERM_FORECAST_TARGET_DEFINITIONS"
        warnings.append(
            "surface_binding_not_authorized_until_exact_producer_semantics_are_recovered"
        )
    else:
        decision = "SURFACE_BINDING_PRODUCER_SEMANTICS_CHARACTERIZED"
        next_gate = "DESIGN_CONTRACT_LEVEL_SKEW_TERM_IV_BINDING_CANARY"

    # This diagnostic is considered ready if it ran cleanly, even if it
    # intentionally concludes that binding is not yet authorized.
    is_ready = True

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    semantics_path = out_dir / "surface_forecast_semantic_evidence_v1142.json"
    semantics_path.write_text(
        json.dumps({
            "semantics": semantics,
            "exact_source_evidence": exact,
            "ast_assignment_evidence": assignments,
        }, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    skew_path = out_dir / "current_chain_skew_reference_rows_v1142.jsonl"
    with skew_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in surface["skew_rows"]:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    term_path = out_dir / "current_chain_term_reference_rows_v1142.jsonl"
    with term_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in surface["term_rows"]:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    canary_context = canary_surface_context(canary, chain_by_id)
    canary_path = out_dir / "construction_canary_surface_context_v1142.jsonl"
    with canary_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in canary_context:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    contract = {
        "artifact_type": "signalforge_surface_binding_semantic_reconciliation",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "forecast_semantics": semantics,
        "forecast_field_scale": fstats,
        "observable_chain_reference_geometry": {
            "skew_reference_definition": surface["skew_reference_definition"],
            "skew_reference_summary": surface["skew_reference_summary"],
            "term_raw_reference_definition": surface["term_raw_reference_definition"],
            "term_raw_reference_summary": surface["term_raw_reference_summary"],
            "term_slope_reference_definition": surface["term_slope_reference_definition"],
            "term_slope_reference_summary": surface["term_slope_reference_summary"],
        },
        "authorization": {
            "contract_level_surface_binding_applied": False,
            "current_v1141_valuation_metrics_authoritative_for_ranking": False,
            "historical_expectancy_filter_applied": False,
            "execution_adjustment_applied": False,
            "strategy_family_eligibility_used": False,
        },
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "surface_binding_semantic_contract_v1142.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_surface_binding_semantic_reconciliation_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": is_ready,
        "decision": decision,
        "skew_semantic_status": semantics["skew_forecast"]["status"],
        "term_semantic_status": semantics["term_structure_forecast"]["status"],
        "surface_binding_authorized": decision == "SURFACE_BINDING_PRODUCER_SEMANTICS_CHARACTERIZED",
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "surface_formula_applied": False,
            "v1141_metrics_reinterpreted": False,
            "candidate_retention_run": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
        },
        "next_gate": next_gate,
        "semantic_evidence": str(semantics_path),
        "contract": str(contract_path),
        "skew_reference_rows": str(skew_path),
        "term_reference_rows": str(term_path),
        "canary_surface_context": str(canary_path),
    }

    summary_path = out_dir / "surface_binding_semantic_reconciliation_summary_v1142.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- surface-binding authorization ---")
    print(f"skew semantic status:         {semantics['skew_forecast']['status']}")
    print(f"term semantic status:         {semantics['term_structure_forecast']['status']}")
    print(f"binding authorized:           {summary['surface_binding_authorized']}")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {is_ready}")
    print(f"decision:                     {decision}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                 {len(blockers)}")
    print(f"next_gate:                     {next_gate}")
    print(f"semantic evidence:             {semantics_path}")
    print(f"contract:                      {contract_path}")
    print(f"skew reference rows:           {skew_path}")
    print(f"term reference rows:           {term_path}")
    print(f"canary surface context:        {canary_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
