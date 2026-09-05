from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any


FILES = {
    "historical_leg_selection":
        Path("src/signalforge/engines/strategy_selection/leg_selection.py"),
    "historical_sizing":
        Path("src/signalforge/backtesting/all_rule_compliant_structure_universe_sizing.py"),
    "historical_materialization":
        Path("src/signalforge/backtesting/all_rule_compliant_structure_universe_materialization.py"),
    "current_streaming":
        Path("src/signalforge/engines/construction/streaming_construction_v1546.py"),
    "current_universe":
        Path("src/signalforge/engines/construction/rule_compliant_universe_v1522.py"),
    "current_stage05":
        Path("tools/workflow/construction/run_stage05_construction_preflight_v1074.py"),
}

HISTORICAL_SIZING_CANDIDATES = [
    Path("artifacts/sfarsu/20260721T173705Z/o/signalforge_all_rule_compliant_structure_universe_sizing_summary.json"),
]

CURRENT_PREFLIGHT = Path(
    "artifacts/current_run/05_construction/preflight/construction_preflight_summary.json"
)

DIMENSIONS = {
    "candidate_scope": [
        "qualified_candidate", "candidate_key", "holding_period_days",
        "decision_date", "strategy", "horizon",
    ],
    "option_index_scope": [
        "needed_symbol_date", "option_index", "quote_date", "underlying_symbol",
        "symbol_date", "build_option_index",
    ],
    "quote_completeness": [
        "bid", "ask", "mid", "quote_complete", "_valid_option",
    ],
    "spread_constraint": [
        "spread_pct", "max_spread_pct", "spread",
    ],
    "expiration_dte": [
        "dte", "expiration", "exit_buffer_days", "holding_period_days",
        "front_back_available_for_exit", "select_expiration",
    ],
    "delta_moneyness": [
        "delta", "abs_delta", "moneyness", "atm", "best_delta", "best_atm",
    ],
    "liquidity": [
        "open_interest", "volume", "liquidity_tier",
    ],
    "execution_validation": [
        "execution_valid", "execution", "entry", "debit", "credit",
        "net_mid", "valid_selection",
    ],
    "vertical_geometry": [
        "vertical", "next_higher", "next_lower", "width",
    ],
    "calendar_diagonal_geometry": [
        "calendar", "diagonal", "term_pair", "front", "back",
    ],
    "condor_geometry": [
        "condor", "iron_condor", "wing", "put_spread", "call_spread",
    ],
    "butterfly_geometry": [
        "butterfly", "iron_butterfly",
    ],
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected object: {path}")
    return obj


def source_segment(source: str, node: ast.AST) -> str:
    return ast.get_source_segment(source, node) or ""


def inspect_python(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"exists": False, "path": str(path)}

    source = path.read_text(encoding="utf-8", errors="ignore")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {
            "exists": True, "path": str(path), "sha256": sha256(path),
            "parse_error": str(exc),
        }

    functions = {}
    conditionals = []
    assignments = []
    imports = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = source_segment(source, node)
            calls = []
            names = set()
            attrs = set()
            for n in ast.walk(node):
                if isinstance(n, ast.Call):
                    if isinstance(n.func, ast.Name):
                        calls.append(n.func.id)
                    elif isinstance(n.func, ast.Attribute):
                        calls.append(n.func.attr)
                elif isinstance(n, ast.Name):
                    names.add(n.id)
                elif isinstance(n, ast.Attribute):
                    attrs.add(n.attr)
            functions[node.name] = {
                "lineno": node.lineno,
                "end_lineno": getattr(node, "end_lineno", None),
                "args": [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs],
                "calls": sorted(set(calls)),
                "names": sorted(names),
                "attributes": sorted(attrs),
                "source": body,
            }
        elif isinstance(node, ast.If):
            test = source_segment(source, node.test)
            low = test.lower()
            if any(tok in low for toks in DIMENSIONS.values() for tok in toks):
                conditionals.append({
                    "lineno": node.lineno,
                    "test": test,
                    "context": source_segment(source, node)[:5000],
                })
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            seg = source_segment(source, node)
            low = seg.lower()
            if any(tok in low for toks in DIMENSIONS.values() for tok in toks):
                assignments.append({"lineno": getattr(node, "lineno", None), "source": seg})
        elif isinstance(node, ast.Import):
            imports.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")

    dimensions = {}
    low_source = source.lower()
    for dim, tokens in DIMENSIONS.items():
        token_hits = {tok: low_source.count(tok.lower()) for tok in tokens if tok.lower() in low_source}
        fn_hits = []
        for name, rec in functions.items():
            blob = (name + "\n" + rec["source"]).lower()
            if any(tok.lower() in blob for tok in tokens):
                fn_hits.append(name)
        dimensions[dim] = {
            "token_hits": token_hits,
            "functions": sorted(fn_hits),
        }

    return {
        "exists": True,
        "path": str(path),
        "sha256": sha256(path),
        "bytes": path.stat().st_size,
        "imports": sorted(set(imports)),
        "functions": functions,
        "conditionals": conditionals,
        "assignments": assignments,
        "dimensions": dimensions,
    }


def latest_sizing_summary(repo: Path) -> Path | None:
    for rel in HISTORICAL_SIZING_CANDIDATES:
        p = repo / rel
        if p.is_file():
            return p
    candidates = list(repo.glob(
        "artifacts/**/signalforge_all_rule_compliant_structure_universe_sizing_summary.json"
    ))
    ready = []
    for p in candidates:
        try:
            obj = read_json(p)
        except Exception:
            continue
        if obj.get("is_ready") is True and int(obj.get("estimated_total_structure_count") or 0) > 0:
            ready.append(p)
    if not ready:
        return None
    ready.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return ready[0]


def dim_sources(info: dict[str, Any], dim: str) -> list[str]:
    rec = info.get("dimensions", {}).get(dim, {})
    return rec.get("functions", []) if isinstance(rec, dict) else []


def specific_function(info: dict[str, Any], names: list[str]) -> dict[str, Any]:
    funcs = info.get("functions", {})
    return {name: funcs[name] for name in names if name in funcs}


def classify_dimension(
    dim: str,
    historical: dict[str, Any],
    current: dict[str, Any],
) -> dict[str, Any]:
    hfuncs = dim_sources(historical, dim)
    cfuncs = dim_sources(current, dim)
    htokens = historical.get("dimensions", {}).get(dim, {}).get("token_hits", {})
    ctokens = current.get("dimensions", {}).get(dim, {}).get("token_hits", {})

    h_present = bool(hfuncs or htokens)
    c_present = bool(cfuncs or ctokens)

    if h_present and not c_present:
        status = "HISTORICAL_SEMANTIC_ABSENT_CURRENT"
    elif h_present and c_present:
        status = "PRESENT_BOTH_REQUIRES_LOGIC_PARITY"
    elif not h_present and c_present:
        status = "CURRENT_ONLY"
    else:
        status = "NOT_EVIDENCED"

    return {
        "dimension": dim,
        "status": status,
        "historical_functions": hfuncs,
        "current_functions": cfuncs,
        "historical_token_hits": htokens,
        "current_token_hits": ctokens,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    inspected = {}
    for key, rel in FILES.items():
        inspected[key] = inspect_python(repo / rel)

    sizing_path = latest_sizing_summary(repo)
    sizing = read_json(sizing_path) if sizing_path else {}
    current_path = repo / CURRENT_PREFLIGHT
    current = read_json(current_path) if current_path.is_file() else {}

    hist_leg = inspected["historical_leg_selection"]
    hist_sizing = inspected["historical_sizing"]
    hist_materialization = inspected["historical_materialization"]
    current_streaming = inspected["current_streaming"]
    current_universe = inspected["current_universe"]
    current_stage05 = inspected["current_stage05"]

    historical_composite = {
        "dimensions": {},
        "functions": {},
    }
    current_composite = {
        "dimensions": {},
        "functions": {},
    }

    for dim in DIMENSIONS:
        hf = set()
        ht = {}
        for src in (hist_leg, hist_sizing, hist_materialization):
            rec = src.get("dimensions", {}).get(dim, {})
            hf.update(rec.get("functions", []))
            for k, v in rec.get("token_hits", {}).items():
                ht[k] = ht.get(k, 0) + int(v)
        historical_composite["dimensions"][dim] = {
            "functions": sorted(hf),
            "token_hits": ht,
        }

        cf = set()
        ct = {}
        for src in (current_streaming, current_universe, current_stage05):
            rec = src.get("dimensions", {}).get(dim, {})
            cf.update(rec.get("functions", []))
            for k, v in rec.get("token_hits", {}).items():
                ct[k] = ct.get(k, 0) + int(v)
        current_composite["dimensions"][dim] = {
            "functions": sorted(cf),
            "token_hits": ct,
        }

    dimensions = [
        classify_dimension(dim, historical_composite, current_composite)
        for dim in DIMENSIONS
    ]

    historical_indexed = int((sizing.get("option_index") or {}).get("indexed_option_row_count") or 0)
    historical_symbol_dates = int(sizing.get("needed_symbol_date_count") or 0)
    historical_source = int((sizing.get("option_index") or {}).get("source_option_row_count") or 0)
    historical_candidates = int(sizing.get("input_candidate_row_count") or 0)
    historical_structures = int(sizing.get("estimated_total_structure_count") or 0)

    current_contracts = int(
        current.get("adapted_option_contract_count")
        or current.get("adapted option contracts")
        or 0
    )
    current_symbols = int(current.get("candidate_symbol_count") or 0)
    current_candidates = int(current.get("stage04_candidate_row_count") or 0)
    current_structures = int(current.get("total_rule_compliant_structure_count") or 0)

    historical_contracts_per_symbol_date = (
        historical_indexed / historical_symbol_dates if historical_symbol_dates else None
    )
    current_contracts_per_symbol_date = (
        current_contracts / current_symbols if current_symbols else None
    )
    scope_ratio = (
        current_contracts_per_symbol_date / historical_contracts_per_symbol_date
        if current_contracts_per_symbol_date and historical_contracts_per_symbol_date
        else None
    )

    hist_enum = sizing.get("enumeration_contract") or {}
    hist_params = sizing.get("parameters") or {}

    high_value_functions = {
        "historical_leg_selection": specific_function(hist_leg, [
            "_valid_option",
            "_select_expiration_group",
            "_execution_valid_selection",
            "_term_pair_candidates",
            "_front_back_available_for_exit",
            "_select_vertical_debit",
            "_select_vertical_credit",
            "_select_iron_condor",
            "_select_iron_butterfly",
            "_select_calendar",
            "_select_diagonal",
            "_build_option_index",
            "select_legs_for_candidate",
            "build_historical_strategy_leg_selection_rows",
        ]),
        "historical_sizing": specific_function(hist_sizing, [
            "run_sizing",
            "discover_construction_source",
        ]),
        "historical_materialization": specific_function(hist_materialization, [
            "run_materialization",
            "discover_sizing_source",
        ]),
        "current_streaming": specific_function(current_streaming, [
            "_validated",
            "_family_allowed",
            "iter_rule_compliant",
            "iter_iron_condor_shard",
            "plan_iron_condor_shards",
            "family_execution_order",
        ]),
        "current_universe": specific_function(current_universe, [
            "_valid_contracts",
            "_generate_family",
            "generate_rule_compliant_structure_universe",
        ]),
        "current_stage05": specific_function(current_stage05, [
            "canonical_stream_paths",
            "construction_payload_from_stage04_chain",
            "worker",
            "main",
        ]),
    }

    findings = []
    if historical_contracts_per_symbol_date and current_contracts_per_symbol_date:
        findings.append({
            "id": "OPTION_CONTRACT_SCOPE_DENSITY",
            "historical_contracts_per_symbol_date": historical_contracts_per_symbol_date,
            "current_contracts_per_symbol_date": current_contracts_per_symbol_date,
            "current_vs_historical_ratio": scope_ratio,
            "interpretation": (
                "Current Stage 05 presents a materially denser contract universe per decision key "
                "than the historical all-rule construction workflow."
            ),
        })

    if hist_enum:
        findings.append({
            "id": "HISTORICAL_RULE_COMPLIANT_DEFINITION",
            "historical_enumeration_contract": hist_enum,
            "interpretation": (
                "Historical exhaustive enumeration had no arbitrary combination cap, "
                "but its universe was bounded by current strategy geometry AND base execution entry rules."
            ),
        })

    if "max_spread_pct" in hist_params or "exit_buffer_days" in hist_params:
        findings.append({
            "id": "HISTORICAL_EXPLICIT_ENTRY_PARAMETERS",
            "parameters": hist_params,
            "interpretation": (
                "Historical structure sizing/materialization carried explicit execution/lifecycle "
                "parameters into enumeration."
            ),
        })

    hist_qualified = ((sizing.get("inputs") or {}).get("qualified_candidate_rows_path"))
    if hist_qualified:
        findings.append({
            "id": "HISTORICAL_QUALIFIED_CANDIDATE_SCOPE",
            "qualified_candidate_rows_path": hist_qualified,
            "interpretation": (
                "Historical all-rule enumeration was downstream of an execution-qualified "
                "candidate producer, rather than directly downstream of raw strategy-family eligibility."
            ),
        })

    likely_mismatch = (
        scope_ratio is not None and scope_ratio >= 5
        and bool(hist_params)
    )

    conclusion = (
        "PROBABLE_PRE_ENUMERATION_SCOPE_AND_EXECUTION_RULE_PARITY_GAP"
        if likely_mismatch
        else "SOURCE_PARITY_REQUIRES_REVIEW"
    )

    report = {
        "audit": "signalforge_historic_backtest_to_current_construction_semantic_parity_audit_v1_0_76",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "historical_sizing_summary": str(sizing_path) if sizing_path else None,
        "current_preflight_summary": str(current_path) if current_path.is_file() else None,
        "population_comparison": {
            "historical_candidate_rows": historical_candidates,
            "historical_option_source_rows": historical_source,
            "historical_indexed_option_rows": historical_indexed,
            "historical_symbol_dates": historical_symbol_dates,
            "historical_contracts_per_symbol_date": historical_contracts_per_symbol_date,
            "historical_rule_compliant_structures": historical_structures,
            "current_candidate_rows": current_candidates,
            "current_adapted_option_contracts": current_contracts,
            "current_symbol_dates": current_symbols,
            "current_contracts_per_symbol_date": current_contracts_per_symbol_date,
            "current_rule_compliant_structures": current_structures,
            "current_vs_historical_contract_density_ratio": scope_ratio,
        },
        "historical_enumeration_contract": hist_enum,
        "historical_parameters": hist_params,
        "semantic_dimensions": dimensions,
        "findings": findings,
        "high_value_function_sources": high_value_functions,
        "source_inspection": inspected,
        "conclusion": conclusion,
        "recommended_next_action": (
            "Reconcile historical _valid_option/_build_option_index/"
            "_execution_valid_selection and strategy-specific leg geometry against "
            "current Construction _validated/family generators. Promote only true "
            "construction-entry semantics into core; do not import performance or expectancy filters."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historic_backtest_current_construction_semantic_parity_v1076_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historic_backtest_current_construction_semantic_parity_v1076.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print("--- historic backtest Construction -> current Construction semantic parity v1.0.76 ---")
    print(f"historical sizing: {sizing_path or 'NOT FOUND'}")
    print(f"current preflight: {current_path if current_path.is_file() else 'NOT FOUND'}")
    print("mutation:          none")
    print()

    print("--- population shape ---")
    print(f"historical candidates:             {historical_candidates:,}")
    print(f"historical source option rows:     {historical_source:,}")
    print(f"historical indexed option rows:    {historical_indexed:,}")
    print(f"historical symbol-dates:           {historical_symbol_dates:,}")
    if historical_contracts_per_symbol_date is not None:
        print(f"historical contracts/symbol-date:  {historical_contracts_per_symbol_date:,.3f}")
    print(f"historical structures:             {historical_structures:,}")
    print()
    print(f"current candidates:                {current_candidates:,}")
    print(f"current adapted option contracts:  {current_contracts:,}")
    print(f"current symbol-dates:              {current_symbols:,}")
    if current_contracts_per_symbol_date is not None:
        print(f"current contracts/symbol-date:     {current_contracts_per_symbol_date:,.3f}")
    print(f"current structures:                {current_structures:,}")
    if scope_ratio is not None:
        print(f"contract-density ratio current/historical: {scope_ratio:,.3f}x")
    print()

    print("--- historical enumeration contract ---")
    print(json.dumps(hist_enum, indent=2, sort_keys=True))
    print("--- historical parameters ---")
    print(json.dumps(hist_params, indent=2, sort_keys=True))
    print()

    print("--- semantic dimension screen ---")
    for d in dimensions:
        print(
            f"{d['dimension']:<30} {d['status']:<42} "
            f"historical_fn={len(d['historical_functions']):>2} "
            f"current_fn={len(d['current_functions']):>2}"
        )

    print()
    print("--- high-value historical functions present ---")
    for name in high_value_functions["historical_leg_selection"]:
        print(f"historical: {name}")
    print("--- high-value current functions present ---")
    for group in ("current_streaming", "current_universe", "current_stage05"):
        for name in high_value_functions[group]:
            print(f"{group}: {name}")

    print()
    print(f"conclusion: {conclusion}")
    print("next action: reconcile pre-enumeration contract semantics before any Stage 05 rewrite")
    print(f"full report: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
