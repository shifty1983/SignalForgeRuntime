from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any


HIST_REL = Path(
    "src/signalforge/engines/strategy_selection/"
    "all_rule_compliant_structure_universe.py"
)
LEG_REL = Path("src/signalforge/engines/strategy_selection/leg_selection.py")
CURRENT_STREAMING_REL = Path(
    "src/signalforge/engines/construction/streaming_construction_v1546.py"
)
CURRENT_UNIVERSE_REL = Path(
    "src/signalforge/engines/construction/rule_compliant_universe_v1522.py"
)
SIZING_REL = Path(
    "src/signalforge/backtesting/all_rule_compliant_structure_universe_sizing.py"
)
MATERIAL_REL = Path(
    "src/signalforge/backtesting/all_rule_compliant_structure_universe_materialization.py"
)

FOCUS_HIST_FUNCS = [
    "candidate_id",
    "candidate_strategy",
    "control_is_rule_compliant",
    "lifecycle_policy_for_strategy",
    "iter_candidate_structures",
    "summarize_candidate_structures",
    "structure_id",
]

RULES = {
    "quote_integrity": ["bid", "ask", "mid", "quote"],
    "spread": ["max_spread_pct", "spread_pct"],
    "entry_economics": [
        "net_mid", "debit", "credit",
        "validate_selected_structure_against_execution_rules",
        "execution",
    ],
    "expiration_dte": [
        "dte", "holding_period_days", "exit_buffer_days",
        "minimum_front_dte", "expiration",
    ],
    "delta": ["delta", "abs_delta"],
    "moneyness": ["atm", "moneyness", "strike"],
    "liquidity": ["open_interest", "volume"],
    "vertical_geometry": ["vertical", "width", "next_higher", "next_lower"],
    "calendar_diagonal": ["calendar", "diagonal", "front", "back", "term_pair"],
    "condor": ["condor", "iron_condor", "wing"],
    "butterfly": ["butterfly", "iron_butterfly"],
    "holding_lifecycle": [
        "lifecycle", "holding", "exit_buffer", "front_back_available_for_exit",
    ],
}

FAMILY_TERMS = (
    "long_call", "long_put",
    "bull_call", "bear_call", "bull_put", "bear_put",
    "calendar", "diagonal", "iron_condor", "iron_butterfly",
    "straddle", "strangle", "vertical",
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse(path: Path) -> tuple[str, ast.Module]:
    if not path.is_file():
        raise RuntimeError(f"required source absent: {path}")
    src = path.read_text(encoding="utf-8", errors="ignore")
    return src, ast.parse(src)


def expression(src: str, node: ast.AST | None) -> str:
    if node is None:
        return ""
    return ast.get_source_segment(src, node) or ""


def inspect_functions(src: str, tree: ast.Module) -> dict[str, dict[str, Any]]:
    out = {}
    nodes = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            nodes.append((node.name, node))
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    nodes.append((f"{node.name}.{child.name}", child))

    for name, node in nodes:
        seg = expression(src, node)
        calls = []
        ifs = []
        comparisons = []
        loops = []
        returns = []
        constants = []
        assignments = []

        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                if isinstance(n.func, ast.Name):
                    calls.append(n.func.id)
                elif isinstance(n.func, ast.Attribute):
                    calls.append(n.func.attr)
            elif isinstance(n, ast.If):
                t = expression(src, n.test)
                if t:
                    ifs.append(t)
            elif isinstance(n, ast.Compare):
                t = expression(src, n)
                if t:
                    comparisons.append(t)
            elif isinstance(n, (ast.For, ast.comprehension)):
                t = expression(src, n)
                if t:
                    loops.append(t)
            elif isinstance(n, ast.Return):
                t = expression(src, n.value)
                if t:
                    returns.append(t)
            elif isinstance(n, ast.Constant):
                if isinstance(n.value, (str, int, float, bool)):
                    constants.append(n.value)
            elif isinstance(n, (ast.Assign, ast.AnnAssign)):
                t = expression(src, n)
                if t:
                    assignments.append(t)

        profile = {}
        low = (name + "\n" + seg).lower()
        for rule, tokens in RULES.items():
            hits = [tok for tok in tokens if tok.lower() in low]
            if hits:
                profile[rule] = hits

        families = sorted({
            fam for fam in FAMILY_TERMS
            if fam.lower() in low
        })

        out[name] = {
            "lineno": node.lineno,
            "end_lineno": getattr(node, "end_lineno", None),
            "args": [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs],
            "calls": sorted(set(calls)),
            "ifs": ifs,
            "comparisons": comparisons,
            "loops": loops,
            "returns": returns,
            "constants": constants,
            "assignments": assignments,
            "rule_profile": profile,
            "family_terms": families,
            "source": seg,
        }
    return out


def imports(tree: ast.Module) -> list[dict[str, Any]]:
    rows = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                rows.append({
                    "kind": "import", "module": a.name,
                    "name": None, "as": a.asname, "lineno": node.lineno,
                })
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                rows.append({
                    "kind": "from", "module": node.module,
                    "name": a.name, "as": a.asname, "lineno": node.lineno,
                })
    return rows


def inspect(path: Path) -> dict[str, Any]:
    src, tree = parse(path)
    return {
        "path": str(path),
        "sha256": sha256(path),
        "imports": imports(tree),
        "functions": inspect_functions(src, tree),
    }


def aggregate_rule_presence(functions: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    out = {rule: [] for rule in RULES}
    for name, rec in functions.items():
        for rule in rec.get("rule_profile", {}):
            out[rule].append(name)
    return out


def find_function(functions: dict[str, dict[str, Any]], suffix: str) -> dict[str, Any] | None:
    if suffix in functions:
        return functions[suffix]
    for name, rec in functions.items():
        if name.endswith("." + suffix):
            return rec
    return None


def function_summary(name: str, rec: dict[str, Any] | None) -> dict[str, Any]:
    if rec is None:
        return {"name": name, "present": False}
    return {
        "name": name,
        "present": True,
        "lineno": rec["lineno"],
        "args": rec["args"],
        "calls": rec["calls"],
        "ifs": rec["ifs"],
        "comparisons": rec["comparisons"],
        "loops": rec["loops"],
        "rule_profile": rec["rule_profile"],
        "family_terms": rec["family_terms"],
        "source": rec["source"],
    }


def classify_rule(hist_funcs: dict[str, dict[str, Any]], cur_funcs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    hp = aggregate_rule_presence(hist_funcs)
    cp = aggregate_rule_presence(cur_funcs)
    rows = []
    for rule in RULES:
        h = hp[rule]
        c = cp[rule]
        if h and not c:
            status = "HISTORICAL_BOUND_ABSENT_CURRENT"
        elif h and c:
            status = "PRESENT_BOTH_EXACT_LOGIC_REVIEW"
        elif not h and c:
            status = "CURRENT_ONLY"
        else:
            status = "NOT_EVIDENCED"
        rows.append({
            "rule": rule,
            "status": status,
            "historical_functions": h,
            "current_functions": c,
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    paths = {
        "historical_universe": repo / HIST_REL,
        "historical_leg_selection": repo / LEG_REL,
        "current_streaming": repo / CURRENT_STREAMING_REL,
        "current_universe": repo / CURRENT_UNIVERSE_REL,
        "historical_sizing": repo / SIZING_REL,
        "historical_materialization": repo / MATERIAL_REL,
    }

    inspected = {name: inspect(path) for name, path in paths.items()}

    hist = inspected["historical_universe"]["functions"]
    leg = inspected["historical_leg_selection"]["functions"]
    current = {}
    current.update(inspected["current_streaming"]["functions"])
    current.update(inspected["current_universe"]["functions"])

    missing_focus = [f for f in FOCUS_HIST_FUNCS if f not in hist]
    if missing_focus:
        raise RuntimeError(
            "historical all-rule authority missing expected functions: "
            + ",".join(missing_focus)
        )

    hist_focus = {
        name: function_summary(name, hist.get(name))
        for name in FOCUS_HIST_FUNCS
    }

    current_focus_names = [
        "_validated",
        "_family_allowed",
        "iter_candidates",
        "iter_family_candidates",
        "iron_condor_shard_plan",
        "iter_iron_condor_shard",
        "_generate",
        "build",
    ]
    current_focus = {
        name: function_summary(name, find_function(current, name))
        for name in current_focus_names
    }

    # Directly inspect functions called by historical iter/summarize functions
    # if those functions live in this historical module.
    historical_call_closure = {}
    queue = list(FOCUS_HIST_FUNCS)
    seen = set()
    while queue:
        name = queue.pop(0)
        if name in seen or name not in hist:
            continue
        seen.add(name)
        rec = hist[name]
        historical_call_closure[name] = rec
        for call in rec["calls"]:
            if call in hist and call not in seen:
                queue.append(call)

    # Include historical leg-selection callees explicitly referenced by name.
    historical_external_leg_calls = []
    leg_names = set(leg)
    for fn_name, rec in historical_call_closure.items():
        for call in rec["calls"]:
            if call in leg_names:
                historical_external_leg_calls.append({
                    "caller": fn_name,
                    "callee": call,
                    "callee_source": leg[call]["source"],
                    "callee_rule_profile": leg[call]["rule_profile"],
                })

    parity = classify_rule(historical_call_closure, current)

    # Extract explicit policy/control keys and numerical/string constants from
    # the actual historical enumeration functions.
    historical_policy_evidence = []
    for fn_name, rec in historical_call_closure.items():
        blob = rec["source"].lower()
        if any(token in blob for token in (
            "control", "policy", "rule_compliant", "max_spread",
            "holding_period", "exit_buffer", "execution",
        )):
            historical_policy_evidence.append({
                "function": fn_name,
                "lineno": rec["lineno"],
                "assignments": rec["assignments"],
                "ifs": rec["ifs"],
                "comparisons": rec["comparisons"],
                "constants": rec["constants"],
                "source": rec["source"],
            })

    # Surface imports proving which helper modules historical enumeration uses.
    hist_imports = inspected["historical_universe"]["imports"]
    relevant_hist_imports = []
    for row in hist_imports:
        blob = json.dumps(row).lower()
        if any(tok in blob for tok in (
            "leg_selection", "execution", "construction",
            "strategy", "option", "lifecycle",
        )):
            relevant_hist_imports.append(row)

    missing_rules = [r["rule"] for r in parity if r["status"] == "HISTORICAL_BOUND_ABSENT_CURRENT"]
    shared_rules = [r["rule"] for r in parity if r["status"] == "PRESENT_BOTH_EXACT_LOGIC_REVIEW"]

    report = {
        "audit": "signalforge_historical_all_rule_vs_current_construction_exact_parity_audit_v1_0_80",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "authority": {
            "historical": str(paths["historical_universe"]),
            "current_streaming": str(paths["current_streaming"]),
            "current_universe": str(paths["current_universe"]),
        },
        "source_hashes": {
            name: rec["sha256"] for name, rec in inspected.items()
        },
        "historical_relevant_imports": relevant_hist_imports,
        "historical_focus_functions": hist_focus,
        "historical_enumeration_call_closure": historical_call_closure,
        "historical_external_leg_calls": historical_external_leg_calls,
        "historical_policy_evidence": historical_policy_evidence,
        "current_focus_functions": current_focus,
        "rule_parity": parity,
        "missing_current_rule_dimensions": missing_rules,
        "shared_rule_dimensions_requiring_exact_logic_review": shared_rules,
        "conclusion": (
            "HISTORICAL_ENUMERATION_BOUNDS_MISSING_FROM_CURRENT_CONSTRUCTION"
            if missing_rules
            else "NO_RULE_DIMENSION_ABSENCE_BUT_EXACT_LOGIC_PARITY_REQUIRED"
        ),
        "recommended_next_action": (
            "Rebuild current Construction to reproduce the historical all-rule "
            "enumeration contract first, using historical control/policy and family "
            "geometry as semantic authority. Keep expectancy, observed outcomes, "
            "winner selection, and ranking outside Construction."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_all_rule_current_construction_exact_parity_v1080_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_all_rule_current_construction_exact_parity_v1080.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print("--- historical all-rule universe -> current Construction exact parity v1.0.80 ---")
    print(f"historical authority: {paths['historical_universe']}")
    print(f"current streaming:    {paths['current_streaming']}")
    print(f"current universe:     {paths['current_universe']}")
    print(f"historical call closure functions: {len(historical_call_closure)}")
    print(f"historical external leg calls:     {len(historical_external_leg_calls)}")
    print("mutation:             none")
    print()

    print("--- historical all-rule authority imports ---")
    if relevant_hist_imports:
        for row in relevant_hist_imports:
            print(row)
    else:
        print("NONE")
    print()

    print("--- historical focus functions ---")
    for name in FOCUS_HIST_FUNCS:
        rec = hist_focus[name]
        print(
            f"{name}: line={rec.get('lineno')} "
            f"calls={','.join(rec.get('calls', []))}"
        )
        for test in rec.get("ifs", []):
            print(f"  IF {test}")
        for comp in rec.get("comparisons", []):
            print(f"  CMP {comp}")
        print()

    print("--- historical enumeration call closure ---")
    for name in sorted(historical_call_closure):
        rec = historical_call_closure[name]
        print(
            f"{name}: line={rec['lineno']} "
            f"rules={','.join(sorted(rec['rule_profile'])) or 'none'} "
            f"families={','.join(rec['family_terms']) or 'none'}"
        )
        for test in rec["ifs"]:
            print(f"  IF {test}")
        for comp in rec["comparisons"]:
            print(f"  CMP {comp}")
        print()

    print("--- direct historical calls into leg_selection ---")
    if historical_external_leg_calls:
        for row in historical_external_leg_calls:
            print(
                f"{row['caller']} -> {row['callee']} "
                f"rules={','.join(sorted(row['callee_rule_profile'])) or 'none'}"
            )
    else:
        print("NONE")
    print()

    print("--- current focus functions ---")
    for name, rec in current_focus.items():
        if not rec["present"]:
            print(f"{name}: ABSENT")
            continue
        print(
            f"{name}: line={rec['lineno']} "
            f"rules={','.join(sorted(rec['rule_profile'])) or 'none'}"
        )
        for test in rec["ifs"]:
            print(f"  IF {test}")
        for comp in rec["comparisons"]:
            print(f"  CMP {comp}")
        print()

    print("--- rule parity ---")
    for row in parity:
        print(
            f"{row['rule']:<24} {row['status']:<44} "
            f"historical={len(row['historical_functions']):>2} "
            f"current={len(row['current_functions']):>2}"
        )

    print()
    print(
        "missing current dimensions: "
        + (", ".join(missing_rules) if missing_rules else "none")
    )
    print(
        "shared dimensions needing exact logic review: "
        + (", ".join(shared_rules) if shared_rules else "none")
    )
    print(f"conclusion: {report['conclusion']}")
    print(f"full report: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
