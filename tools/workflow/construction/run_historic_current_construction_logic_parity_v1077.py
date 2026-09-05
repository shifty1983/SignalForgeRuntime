from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any


HISTORICAL = Path("src/signalforge/engines/strategy_selection/leg_selection.py")
CURRENT_STREAMING = Path("src/signalforge/engines/construction/streaming_construction_v1546.py")
CURRENT_UNIVERSE = Path("src/signalforge/engines/construction/rule_compliant_universe_v1522.py")
STAGE05 = Path("tools/workflow/construction/run_stage05_construction_preflight_v1074.py")

HISTORICAL_FUNCTIONS = [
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
]

RULE_TOKENS = {
    "quote_presence": ["bid", "ask", "mid", "quote"],
    "spread": ["spread_pct", "max_spread_pct", "bid_ask", "ask - bid", "ask-bid"],
    "expiration": ["expiration", "dte", "holding_period_days", "exit_buffer_days"],
    "delta": ["delta", "abs_delta"],
    "moneyness": ["moneyness", "atm", "strike"],
    "liquidity": ["open_interest", "volume"],
    "entry_economics": ["net_mid", "debit", "credit", "execution_valid", "entry"],
    "vertical_geometry": ["vertical", "width", "next_higher", "next_lower"],
    "calendar_diagonal": ["calendar", "diagonal", "front", "back", "term_pair"],
    "condor": ["condor", "put_spread", "call_spread", "wing"],
    "butterfly": ["butterfly", "iron_butterfly"],
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_file(path: Path) -> tuple[str, ast.Module]:
    if not path.is_file():
        raise RuntimeError(f"required source missing: {path}")
    source = path.read_text(encoding="utf-8", errors="ignore")
    return source, ast.parse(source)


def func_map(source: str, tree: ast.Module) -> dict[str, dict[str, Any]]:
    out = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        seg = ast.get_source_segment(source, node) or ""
        tests = []
        comparisons = []
        constants = []
        calls = []
        returns = []
        for n in ast.walk(node):
            if isinstance(n, ast.If):
                t = ast.get_source_segment(source, n.test)
                if t:
                    tests.append(t)
            elif isinstance(n, ast.Compare):
                c = ast.get_source_segment(source, n)
                if c:
                    comparisons.append(c)
            elif isinstance(n, ast.Constant) and isinstance(n.value, (int, float, str, bool)):
                constants.append(n.value)
            elif isinstance(n, ast.Call):
                if isinstance(n.func, ast.Name):
                    calls.append(n.func.id)
                elif isinstance(n.func, ast.Attribute):
                    calls.append(n.func.attr)
            elif isinstance(n, ast.Return):
                r = ast.get_source_segment(source, n.value) if n.value is not None else "None"
                if r:
                    returns.append(r)
        out[node.name] = {
            "lineno": node.lineno,
            "end_lineno": getattr(node, "end_lineno", None),
            "args": [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs],
            "source": seg,
            "tests": tests,
            "comparisons": comparisons,
            "constants": constants,
            "calls": sorted(set(calls)),
            "returns": returns,
        }
    return out


def all_class_methods(source: str, tree: ast.Module) -> dict[str, dict[str, Any]]:
    out = {}
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef):
            continue
        for node in cls.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            seg = ast.get_source_segment(source, node) or ""
            tests = []
            comparisons = []
            calls = []
            constants = []
            for n in ast.walk(node):
                if isinstance(n, ast.If):
                    t = ast.get_source_segment(source, n.test)
                    if t:
                        tests.append(t)
                elif isinstance(n, ast.Compare):
                    c = ast.get_source_segment(source, n)
                    if c:
                        comparisons.append(c)
                elif isinstance(n, ast.Call):
                    if isinstance(n.func, ast.Name):
                        calls.append(n.func.id)
                    elif isinstance(n.func, ast.Attribute):
                        calls.append(n.func.attr)
                elif isinstance(n, ast.Constant) and isinstance(n.value, (int, float, str, bool)):
                    constants.append(n.value)
            out[f"{cls.name}.{node.name}"] = {
                "class": cls.name,
                "name": node.name,
                "lineno": node.lineno,
                "end_lineno": getattr(node, "end_lineno", None),
                "args": [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs],
                "source": seg,
                "tests": tests,
                "comparisons": comparisons,
                "constants": constants,
                "calls": sorted(set(calls)),
            }
    return out


def token_profile(text: str) -> dict[str, list[str]]:
    low = text.lower()
    out = {}
    for rule, tokens in RULE_TOKENS.items():
        hits = [tok for tok in tokens if tok.lower() in low]
        if hits:
            out[rule] = hits
    return out


def relevant_current_functions(
    funcs: dict[str, dict[str, Any]],
    methods: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    combined = {}
    combined.update(funcs)
    combined.update(methods)
    out = {}
    for name, rec in combined.items():
        profile = token_profile(name + "\n" + rec.get("source", ""))
        if profile or any(k in name.lower() for k in (
            "valid", "family", "iter", "construct", "generate",
            "vertical", "calendar", "diagonal", "condor", "butterfly",
            "spread", "expiration", "contract",
        )):
            rr = dict(rec)
            rr["rule_profile"] = profile
            out[name] = rr
    return out


def rule_presence(functions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    result = {}
    for rule, tokens in RULE_TOKENS.items():
        hits = []
        for name, rec in functions.items():
            blob = name + "\n" + rec.get("source", "")
            low = blob.lower()
            matched = [tok for tok in tokens if tok.lower() in low]
            if matched:
                hits.append({"function": name, "tokens": matched})
        result[rule] = hits
    return result


def extract_candidate_filter_clauses(source: str, tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.If, ast.IfExp, ast.comprehension)):
            continue
        if isinstance(node, ast.If):
            expr = ast.get_source_segment(source, node.test) or ""
            lineno = node.lineno
        elif isinstance(node, ast.IfExp):
            expr = ast.get_source_segment(source, node.test) or ""
            lineno = node.lineno
        else:
            expr = ast.get_source_segment(source, node) or ""
            lineno = getattr(node, "lineno", None)
        low = expr.lower()
        if any(tok in low for tokens in RULE_TOKENS.values() for tok in tokens):
            out.append({"lineno": lineno, "expression": expr})
    return out


def search_historical_summaries(repo: Path) -> list[dict[str, Any]]:
    candidates = []
    patterns = [
        "*all*rule*compliant*structure*summary*.json",
        "*structure*universe*sizing*.json",
        "*structure*universe*materialization*.json",
        "*all*structure*.json",
    ]
    seen = set()
    artifacts = repo / "artifacts"
    if not artifacts.exists():
        return candidates
    for pattern in patterns:
        for path in artifacts.rglob(pattern):
            rp = path.resolve()
            if rp in seen or not path.is_file():
                continue
            seen.add(rp)
            try:
                if path.stat().st_size > 20_000_000:
                    continue
                obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            score = 0
            text = json.dumps(obj)[:100000].lower()
            for token in ("rule_compliant", "structure_universe", "estimated_total_structure_count",
                          "indexed_option_row_count", "materialization"):
                if token in text:
                    score += 1
            if score:
                candidates.append({
                    "path": str(path),
                    "score": score,
                    "is_ready": obj.get("is_ready"),
                    "decision": obj.get("decision"),
                    "estimated_total_structure_count": obj.get("estimated_total_structure_count"),
                    "input_candidate_row_count": obj.get("input_candidate_row_count"),
                    "keys": sorted(obj.keys()),
                })
    candidates.sort(key=lambda x: (-x["score"], x["path"]))
    return candidates[:100]


def compare_rules(hist_presence: dict[str, Any], current_presence: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for rule in RULE_TOKENS:
        h = hist_presence.get(rule, [])
        c = current_presence.get(rule, [])
        if h and not c:
            status = "MISSING_CURRENT"
        elif h and c:
            status = "PRESENT_BOTH_NEEDS_LOGIC_DIFF"
        elif not h and c:
            status = "CURRENT_ONLY"
        else:
            status = "NOT_EVIDENCED"
        rows.append({
            "rule": rule,
            "status": status,
            "historical_hits": h,
            "current_hits": c,
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    hs, ht = parse_file(repo / HISTORICAL)
    cs, ct = parse_file(repo / CURRENT_STREAMING)
    us, ut = parse_file(repo / CURRENT_UNIVERSE)
    ss, st = parse_file(repo / STAGE05)

    hf = func_map(hs, ht)
    cf = func_map(cs, ct)
    cm = all_class_methods(cs, ct)
    uf = func_map(us, ut)
    um = all_class_methods(us, ut)
    sf = func_map(ss, st)

    historical_selected = {
        name: hf[name]
        for name in HISTORICAL_FUNCTIONS
        if name in hf
    }

    current_relevant = relevant_current_functions(
        {**cf, **uf, **sf},
        {**cm, **um},
    )

    hist_presence = rule_presence(historical_selected)
    current_presence = rule_presence(current_relevant)
    parity = compare_rules(hist_presence, current_presence)

    hist_filters = extract_candidate_filter_clauses(hs, ht)
    current_filters = (
        extract_candidate_filter_clauses(cs, ct)
        + extract_candidate_filter_clauses(us, ut)
        + extract_candidate_filter_clauses(ss, st)
    )

    summaries = search_historical_summaries(repo)

    missing_rules = [r["rule"] for r in parity if r["status"] == "MISSING_CURRENT"]
    logic_review_rules = [r["rule"] for r in parity if r["status"] == "PRESENT_BOTH_NEEDS_LOGIC_DIFF"]

    report = {
        "audit": "signalforge_historic_current_construction_logic_parity_audit_v1_0_77",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "source_hashes": {
            "historical_leg_selection": sha256(repo / HISTORICAL),
            "current_streaming": sha256(repo / CURRENT_STREAMING),
            "current_universe": sha256(repo / CURRENT_UNIVERSE),
            "current_stage05": sha256(repo / STAGE05),
        },
        "historical_function_sources": historical_selected,
        "current_relevant_function_sources": current_relevant,
        "historical_rule_presence": hist_presence,
        "current_rule_presence": current_presence,
        "rule_parity": parity,
        "historical_filter_expressions": hist_filters,
        "current_filter_expressions": current_filters,
        "historical_summary_candidates": summaries,
        "missing_current_rule_dimensions": missing_rules,
        "shared_rule_dimensions_requiring_logic_diff": logic_review_rules,
        "conclusion": (
            "CURRENT_CONSTRUCTION_SEMANTIC_GAPS_IDENTIFIED"
            if missing_rules else
            "CURRENT_CONSTRUCTION_REQUIRES_EXACT_LOGIC_PARITY_REVIEW"
        ),
        "recommended_next_action": (
            "Promote only historical construction-entry semantics proven absent or weaker in current "
            "Construction. Do not promote expectancy, outcome, selection-rank, or performance filters."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historic_current_construction_logic_parity_v1077_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historic_current_construction_logic_parity_v1077.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print("--- historic backtest -> current Construction logic parity v1.0.77 ---")
    print(f"historical source: {repo / HISTORICAL}")
    print(f"current streaming:{repo / CURRENT_STREAMING}")
    print(f"current universe: {repo / CURRENT_UNIVERSE}")
    print(f"Stage 05:         {repo / STAGE05}")
    print("mutation:          none")
    print()

    print("--- rule-level parity ---")
    for row in parity:
        print(
            f"{row['rule']:<28} {row['status']:<36} "
            f"historical_hits={len(row['historical_hits']):>2} "
            f"current_hits={len(row['current_hits']):>2}"
        )

    print()
    print("--- historical high-value function logic ---")
    for name in HISTORICAL_FUNCTIONS:
        rec = historical_selected.get(name)
        if not rec:
            print(f"{name}: ABSENT")
            continue
        print(f"{name}: line {rec['lineno']}-{rec['end_lineno']}")
        for test in rec["tests"]:
            print(f"  IF {test}")
        for comp in rec["comparisons"]:
            print(f"  CMP {comp}")
        print(f"  calls: {', '.join(rec['calls'])}")
        print()

    print("--- current relevant functions/methods ---")
    for name in sorted(current_relevant):
        rec = current_relevant[name]
        profile = ",".join(sorted(rec.get("rule_profile", {}).keys()))
        print(f"{name}: line {rec.get('lineno')} rules={profile or 'none'}")
        for test in rec.get("tests", [])[:20]:
            print(f"  IF {test}")
        for comp in rec.get("comparisons", [])[:20]:
            print(f"  CMP {comp}")
        print()

    print("--- historical artifact candidates discovered ---")
    if summaries:
        for item in summaries[:30]:
            print(
                f"score={item['score']} ready={item['is_ready']} "
                f"structures={item['estimated_total_structure_count']} "
                f"path={item['path']}"
            )
    else:
        print("NONE")

    print()
    print(f"missing current rule dimensions: {', '.join(missing_rules) if missing_rules else 'none'}")
    print(
        "shared dimensions requiring exact logic diff: "
        + (", ".join(logic_review_rules) if logic_review_rules else "none")
    )
    print(f"conclusion: {report['conclusion']}")
    print(f"full report: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
