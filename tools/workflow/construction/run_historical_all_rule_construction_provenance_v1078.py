from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any


KNOWN = [
    Path("src/signalforge/backtesting/all_rule_compliant_structure_universe_sizing.py"),
    Path("src/signalforge/backtesting/all_rule_compliant_structure_universe_materialization.py"),
    Path("src/signalforge/engines/strategy_selection/leg_selection.py"),
    Path("src/signalforge/engines/construction/rule_compliant_universe_v1522.py"),
    Path("src/signalforge/engines/construction/streaming_construction_v1546.py"),
]

TOKENS = {
    "spread": ["max_spread_pct", "spread_pct"],
    "entry_economics": ["validate_selected_structure_against_execution_rules", "net_mid", "debit", "credit"],
    "expiration_dte": ["exit_buffer_days", "holding_period_days", "minimum_front_dte", "dte"],
    "delta": ["delta", "abs_delta"],
    "moneyness": ["moneyness", "atm"],
    "liquidity": ["open_interest", "volume"],
    "vertical_geometry": ["select_vertical_pair", "vertical"],
    "calendar_diagonal": ["term_pair", "calendar", "diagonal"],
    "condor": ["iron_condor", "condor"],
    "butterfly": ["iron_butterfly", "butterfly"],
}

ENUMERATION_WORDS = [
    "enumerat", "materializ", "structure_count", "candidate_count",
    "combinations", "product(", "itertools", "yield", "append(",
]

SELECTOR_WORDS = [
    "select_legs_for_candidate", "_select_", "best_", "rank", "score",
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse(path: Path):
    source = path.read_text(encoding="utf-8", errors="ignore")
    return source, ast.parse(source)


def imports(source: str, tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                out.append({"kind": "import", "module": a.name, "name": None, "as": a.asname})
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                out.append({
                    "kind": "from",
                    "module": node.module,
                    "name": a.name,
                    "as": a.asname,
                })
    return out


def functions(source: str, tree: ast.Module) -> dict[str, dict[str, Any]]:
    out = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        seg = ast.get_source_segment(source, node) or ""
        calls = []
        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                if isinstance(n.func, ast.Name):
                    calls.append(n.func.id)
                elif isinstance(n.func, ast.Attribute):
                    calls.append(n.func.attr)
        out[node.name] = {
            "lineno": node.lineno,
            "end_lineno": getattr(node, "end_lineno", None),
            "calls": sorted(set(calls)),
            "source": seg,
        }
    return out


def token_hits(source: str) -> dict[str, list[dict[str, Any]]]:
    lines = source.splitlines()
    out = {k: [] for k in TOKENS}
    for i, line in enumerate(lines, start=1):
        low = line.lower()
        for dim, toks in TOKENS.items():
            matched = [t for t in toks if t.lower() in low]
            if matched:
                out[dim].append({
                    "lineno": i,
                    "tokens": matched,
                    "line": line.strip(),
                })
    return out


def classify_function(name: str, source: str) -> str:
    low = (name + "\n" + source).lower()
    enum_score = sum(1 for w in ENUMERATION_WORDS if w in low)
    select_score = sum(1 for w in SELECTOR_WORDS if w in low)
    if enum_score >= 2 and enum_score > select_score:
        return "enumeration_or_materialization"
    if select_score >= 1 and select_score >= enum_score:
        return "selector_or_ranker"
    if "valid" in low or "filter" in low or "eligible" in low:
        return "validation_or_filter"
    return "other"


def discover_backtest_sources(repo: Path) -> list[Path]:
    root = repo / "src" / "signalforge" / "backtesting"
    if not root.exists():
        return []
    found = []
    for path in root.rglob("*.py"):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore").lower()
        except OSError:
            continue
        score = sum(
            token in text
            for token in (
                "rule_compliant_structure",
                "structure_universe",
                "estimated_total_structure_count",
                "arbitrary_combination_cap",
                "all_rule_compliant",
            )
        )
        if score:
            found.append(path)
    return sorted(found)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    discovered = discover_backtest_sources(repo)
    targets = []
    seen = set()
    for rel in KNOWN:
        path = repo / rel
        if path.is_file() and path.resolve() not in seen:
            seen.add(path.resolve())
            targets.append(path)
    for path in discovered:
        if path.resolve() not in seen:
            seen.add(path.resolve())
            targets.append(path)

    files = {}
    for path in targets:
        source, tree = parse(path)
        fns = functions(source, tree)
        for rec in fns.values():
            rec["classification"] = classify_function("", rec["source"])
        files[str(path.relative_to(repo))] = {
            "sha256": sha256(path),
            "imports": imports(source, tree),
            "functions": fns,
            "token_hits": token_hits(source),
        }

    # Build a narrow call/reference provenance map for the two historical
    # all-rule-compliant producers.
    provenance = {}
    for rel in (
        "src/signalforge/backtesting/all_rule_compliant_structure_universe_sizing.py",
        "src/signalforge/backtesting/all_rule_compliant_structure_universe_materialization.py",
    ):
        rec = files.get(rel)
        if not rec:
            provenance[rel] = {"exists": False}
            continue

        imported_names = []
        for imp in rec["imports"]:
            module = imp.get("module") or ""
            name = imp.get("name")
            if (
                "leg_selection" in module
                or "construction" in module
                or "structure" in module
                or (name and any(x in name.lower() for x in ("construct", "structure", "leg", "select")))
            ):
                imported_names.append(imp)

        call_rows = []
        for fn_name, fn in rec["functions"].items():
            relevant_calls = [
                c for c in fn["calls"]
                if any(x in c.lower() for x in (
                    "construct", "structure", "leg", "select", "valid",
                    "option", "enumer", "material", "size", "count",
                ))
            ]
            if relevant_calls:
                call_rows.append({
                    "function": fn_name,
                    "classification": fn["classification"],
                    "calls": relevant_calls,
                })

        provenance[rel] = {
            "exists": True,
            "relevant_imports": imported_names,
            "relevant_calls": call_rows,
            "rule_token_hits": rec["token_hits"],
        }

    # Classify each rule dimension according to where it is evidenced.
    rule_provenance = []
    sizing_rel = "src/signalforge/backtesting/all_rule_compliant_structure_universe_sizing.py"
    material_rel = "src/signalforge/backtesting/all_rule_compliant_structure_universe_materialization.py"
    leg_rel = "src/signalforge/engines/strategy_selection/leg_selection.py"

    for dim in TOKENS:
        sizing_hits = files.get(sizing_rel, {}).get("token_hits", {}).get(dim, [])
        material_hits = files.get(material_rel, {}).get("token_hits", {}).get(dim, [])
        leg_hits = files.get(leg_rel, {}).get("token_hits", {}).get(dim, [])

        if sizing_hits or material_hits:
            status = "EVIDENCED_IN_ALL_RULE_PRODUCER"
        elif leg_hits:
            status = "LEG_SELECTOR_ONLY_UNTIL_CALL_PROVEN"
        else:
            status = "NOT_EVIDENCED_HISTORICALLY"

        rule_provenance.append({
            "dimension": dim,
            "status": status,
            "sizing_hits": sizing_hits,
            "materialization_hits": material_hits,
            "leg_selection_hits": leg_hits,
        })

    # Resolve whether historical producers actually call/import leg selection.
    direct_leg_link = False
    leg_link_evidence = []
    for rel, rec in provenance.items():
        if not rec.get("exists"):
            continue
        for imp in rec.get("relevant_imports", []):
            blob = json.dumps(imp).lower()
            if "leg_selection" in blob:
                direct_leg_link = True
                leg_link_evidence.append({"file": rel, "import": imp})
        for row in rec.get("relevant_calls", []):
            if any("select_legs" in c.lower() for c in row["calls"]):
                direct_leg_link = True
                leg_link_evidence.append({"file": rel, "call": row})

    conclusion = (
        "LEG_SELECTION_RULES_PART_OF_ALL_RULE_ENUMERATION"
        if direct_leg_link else
        "LEG_SELECTION_RULES_NOT_YET_PROVEN_AS_ENUMERATION_CONSTRAINTS"
    )

    report = {
        "audit": "signalforge_historical_all_rule_construction_provenance_audit_v1_0_78",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "discovered_backtest_sources": [str(p.relative_to(repo)) for p in discovered],
        "files": files,
        "historical_producer_provenance": provenance,
        "rule_provenance": rule_provenance,
        "direct_leg_selection_link": direct_leg_link,
        "leg_selection_link_evidence": leg_link_evidence,
        "conclusion": conclusion,
        "recommended_next_action": (
            "If leg_selection is not directly part of historical all-rule enumeration, "
            "do not promote selector-only spread/entry/delta/ATM rules into Construction. "
            "Instead identify the actual enumeration generator called by sizing/materialization "
            "and compare that generator directly to current v1.5.46."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_all_rule_construction_provenance_v1078_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_all_rule_construction_provenance_v1078.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print("--- historical all-rule Construction provenance audit v1.0.78 ---")
    print(f"discovered backtest sources: {len(discovered)}")
    print(f"direct leg_selection link:   {direct_leg_link}")
    print(f"conclusion:                  {conclusion}")
    print("mutation:                    none")
    print()

    print("--- historical producer provenance ---")
    for rel, rec in provenance.items():
        print(f"{rel}")
        if not rec.get("exists"):
            print("  ABSENT")
            continue
        print("  relevant imports:")
        if rec["relevant_imports"]:
            for imp in rec["relevant_imports"]:
                print(f"    {imp}")
        else:
            print("    NONE")
        print("  relevant calls:")
        if rec["relevant_calls"]:
            for row in rec["relevant_calls"]:
                print(
                    f"    {row['function']} [{row['classification']}]: "
                    + ", ".join(row["calls"])
                )
        else:
            print("    NONE")
        print()

    print("--- rule provenance ---")
    for row in rule_provenance:
        print(
            f"{row['dimension']:<24} {row['status']:<42} "
            f"sizing={len(row['sizing_hits']):>2} "
            f"material={len(row['materialization_hits']):>2} "
            f"leg_selector={len(row['leg_selection_hits']):>2}"
        )

    print()
    print("--- discovered historical all-rule source files ---")
    for path in discovered:
        print(path.relative_to(repo))

    print()
    print(f"full report: {out_path}")
    print(
        "next action: identify the actual historical enumeration generator before "
        "promoting any selector-only rule into current Construction."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
