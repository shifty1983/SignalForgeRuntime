from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any


SIZING_REL = "src/signalforge/backtesting/all_rule_compliant_structure_universe_sizing.py"
MATERIAL_REL = "src/signalforge/backtesting/all_rule_compliant_structure_universe_materialization.py"
LEG_REL = "src/signalforge/engines/strategy_selection/leg_selection.py"
CURRENT_UNIVERSE_REL = "src/signalforge/engines/construction/rule_compliant_universe_v1522.py"
CURRENT_STREAMING_REL = "src/signalforge/engines/construction/streaming_construction_v1546.py"

TOKENS = {
    "spread": ["max_spread_pct", "spread_pct"],
    "entry_economics": [
        "validate_selected_structure_against_execution_rules",
        "net_mid", "debit", "credit",
    ],
    "expiration_dte": [
        "exit_buffer_days", "holding_period_days",
        "minimum_front_dte", "dte",
    ],
    "delta": ["delta", "abs_delta"],
    "moneyness": ["moneyness", "atm"],
    "liquidity": ["open_interest", "volume"],
    "vertical_geometry": ["select_vertical_pair", "vertical"],
    "calendar_diagonal": ["term_pair", "calendar", "diagonal"],
    "condor": ["iron_condor", "condor"],
    "butterfly": ["iron_butterfly", "butterfly"],
}

TRACE_CALL_TOKENS = (
    "construct", "structure", "universe", "enumer", "material",
    "option", "candidate", "leg", "select", "valid", "count",
    "generate", "iter",
)


def rel_key(repo: Path, path: Path) -> str:
    return path.resolve().relative_to(repo.resolve()).as_posix()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse(path: Path) -> tuple[str, ast.Module]:
    source = path.read_text(encoding="utf-8", errors="ignore")
    return source, ast.parse(source)


def import_rows(tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                out.append({
                    "kind": "import",
                    "module": a.name,
                    "name": None,
                    "as": a.asname,
                    "lineno": node.lineno,
                })
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                out.append({
                    "kind": "from",
                    "module": node.module,
                    "name": a.name,
                    "as": a.asname,
                    "lineno": node.lineno,
                })
    return out


def function_rows(source: str, tree: ast.Module) -> dict[str, dict[str, Any]]:
    out = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        seg = ast.get_source_segment(source, node) or ""
        calls = []
        conditions = []
        assignments = []

        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                if isinstance(n.func, ast.Name):
                    calls.append(n.func.id)
                elif isinstance(n.func, ast.Attribute):
                    calls.append(n.func.attr)
            elif isinstance(n, ast.If):
                expr = ast.get_source_segment(source, n.test)
                if expr:
                    conditions.append(expr)
            elif isinstance(n, (ast.Assign, ast.AnnAssign)):
                expr = ast.get_source_segment(source, n)
                if expr:
                    assignments.append(expr)

        out[node.name] = {
            "lineno": node.lineno,
            "end_lineno": getattr(node, "end_lineno", None),
            "args": [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs],
            "calls": sorted(set(calls)),
            "conditions": conditions,
            "assignments": assignments,
            "source": seg,
        }
    return out


def token_hits(source: str) -> dict[str, list[dict[str, Any]]]:
    lines = source.splitlines()
    out = {dim: [] for dim in TOKENS}
    for lineno, line in enumerate(lines, start=1):
        low = line.lower()
        for dim, tokens in TOKENS.items():
            hits = [tok for tok in tokens if tok.lower() in low]
            if hits:
                out[dim].append({
                    "lineno": lineno,
                    "tokens": hits,
                    "line": line.strip(),
                })
    return out


def inspect_file(repo: Path, path: Path) -> dict[str, Any]:
    source, tree = parse(path)
    return {
        "path": rel_key(repo, path),
        "sha256": sha256(path),
        "imports": import_rows(tree),
        "functions": function_rows(source, tree),
        "token_hits": token_hits(source),
    }


def discover_backtest_sources(repo: Path) -> list[Path]:
    root = repo / "src" / "signalforge" / "backtesting"
    if not root.is_dir():
        return []

    found = []
    for path in root.rglob("*.py"):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore").lower()
        except OSError:
            continue
        if any(token in text for token in (
            "rule_compliant_structure",
            "structure_universe",
            "estimated_total_structure_count",
            "arbitrary_combination_cap",
            "all_rule_compliant",
        )):
            found.append(path)
    return sorted(found)


def relevant_calls(functions: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for fn_name, rec in functions.items():
        calls = [
            c for c in rec["calls"]
            if any(tok in c.lower() for tok in TRACE_CALL_TOKENS)
        ]
        if calls:
            rows.append({
                "function": fn_name,
                "lineno": rec["lineno"],
                "calls": calls,
            })
    return rows


def relevant_imports(imports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for imp in imports:
        blob = " ".join(str(imp.get(k) or "") for k in ("module", "name", "as")).lower()
        if any(tok in blob for tok in (
            "construction", "structure", "universe", "leg_selection",
            "strategy_selection", "option", "execution",
        )):
            rows.append(imp)
    return rows


def direct_reference_evidence(
    source_rec: dict[str, Any],
    target_terms: tuple[str, ...],
) -> list[dict[str, Any]]:
    evidence = []

    for imp in source_rec["imports"]:
        blob = " ".join(
            str(imp.get(k) or "")
            for k in ("module", "name", "as")
        ).lower()
        if any(term.lower() in blob for term in target_terms):
            evidence.append({"type": "import", "detail": imp})

    for fn_name, fn in source_rec["functions"].items():
        for call in fn["calls"]:
            if any(term.lower() in call.lower() for term in target_terms):
                evidence.append({
                    "type": "call",
                    "function": fn_name,
                    "lineno": fn["lineno"],
                    "call": call,
                })
        low_source = fn["source"].lower()
        for term in target_terms:
            if term.lower() in low_source:
                evidence.append({
                    "type": "source_reference",
                    "function": fn_name,
                    "lineno": fn["lineno"],
                    "term": term,
                })

    # Stable de-dupe.
    seen = set()
    out = []
    for item in evidence:
        marker = json.dumps(item, sort_keys=True)
        if marker not in seen:
            seen.add(marker)
            out.append(item)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    mandatory = {
        SIZING_REL: repo / SIZING_REL,
        MATERIAL_REL: repo / MATERIAL_REL,
        LEG_REL: repo / LEG_REL,
        CURRENT_UNIVERSE_REL: repo / CURRENT_UNIVERSE_REL,
        CURRENT_STREAMING_REL: repo / CURRENT_STREAMING_REL,
    }

    missing = [rel for rel, path in mandatory.items() if not path.is_file()]
    if missing:
        raise RuntimeError(
            "required semantic source files absent: " + ",".join(missing)
        )

    discovered = discover_backtest_sources(repo)

    all_paths = list(mandatory.values())
    seen = {p.resolve() for p in all_paths}
    for path in discovered:
        if path.resolve() not in seen:
            seen.add(path.resolve())
            all_paths.append(path)

    files = {
        rel_key(repo, path): inspect_file(repo, path)
        for path in all_paths
    }

    # Critical v1.0.78 regression guard: canonical POSIX keys must resolve.
    for rel in mandatory:
        if rel not in files:
            raise RuntimeError(
                f"canonical source key lookup failed after normalization: {rel}; "
                f"available_sample={list(files)[:10]}"
            )

    sizing = files[SIZING_REL]
    material = files[MATERIAL_REL]
    leg = files[LEG_REL]

    sizing_leg_evidence = direct_reference_evidence(
        sizing,
        ("leg_selection", "select_legs_for_candidate",
         "build_historical_strategy_leg_selection_rows"),
    )
    material_leg_evidence = direct_reference_evidence(
        material,
        ("leg_selection", "select_legs_for_candidate",
         "build_historical_strategy_leg_selection_rows"),
    )
    direct_leg_link = bool(sizing_leg_evidence or material_leg_evidence)

    construction_terms = (
        "rule_compliant_universe",
        "construction",
        "generate_rule_compliant",
        "streaming",
        "iter_candidates",
        "iter_family_candidates",
    )
    sizing_construction_evidence = direct_reference_evidence(sizing, construction_terms)
    material_construction_evidence = direct_reference_evidence(material, construction_terms)

    rule_provenance = []
    for dim in TOKENS:
        sizing_hits = sizing["token_hits"][dim]
        material_hits = material["token_hits"][dim]
        leg_hits = leg["token_hits"][dim]

        if sizing_hits or material_hits:
            status = "EVIDENCED_IN_ALL_RULE_PRODUCER"
        elif direct_leg_link and leg_hits:
            status = "INHERITED_VIA_DIRECT_LEG_SELECTION_LINK"
        elif leg_hits:
            status = "LEG_SELECTOR_ONLY_NOT_ENUMERATION_PROVEN"
        else:
            status = "NOT_EVIDENCED_HISTORICALLY"

        rule_provenance.append({
            "dimension": dim,
            "status": status,
            "sizing_hits": sizing_hits,
            "materialization_hits": material_hits,
            "leg_selection_hits": leg_hits,
        })

    if sizing_construction_evidence or material_construction_evidence:
        producer_route = "DIRECT_CONSTRUCTION_OR_UNIVERSE_GENERATOR_REFERENCE_FOUND"
    elif direct_leg_link:
        producer_route = "DIRECT_LEG_SELECTION_ROUTE_FOUND"
    else:
        producer_route = "ENUMERATION_IMPLEMENTED_LOCALLY_OR_VIA_OTHER_HELPER"

    conclusion = (
        "LEG_SELECTION_RULES_PART_OF_ALL_RULE_ENUMERATION"
        if direct_leg_link
        else "LEG_SELECTION_RULES_NOT_PART_OF_PROVEN_ALL_RULE_PATH"
    )

    report = {
        "audit": "signalforge_historical_all_rule_construction_provenance_audit_v1_0_79",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "v1078_bug_fixed": (
            "Windows relative paths were stored with backslashes but looked up "
            "with forward-slash keys. v1.0.79 normalizes all repository-relative "
            "keys with Path.as_posix()."
        ),
        "discovered_backtest_sources": [
            rel_key(repo, p) for p in discovered
        ],
        "files": files,
        "historical_producer_provenance": {
            SIZING_REL: {
                "relevant_imports": relevant_imports(sizing["imports"]),
                "relevant_calls": relevant_calls(sizing["functions"]),
                "leg_selection_reference_evidence": sizing_leg_evidence,
                "construction_reference_evidence": sizing_construction_evidence,
            },
            MATERIAL_REL: {
                "relevant_imports": relevant_imports(material["imports"]),
                "relevant_calls": relevant_calls(material["functions"]),
                "leg_selection_reference_evidence": material_leg_evidence,
                "construction_reference_evidence": material_construction_evidence,
            },
        },
        "rule_provenance": rule_provenance,
        "direct_leg_selection_link": direct_leg_link,
        "producer_route": producer_route,
        "conclusion": conclusion,
        "recommended_next_action": (
            "Trace the concrete enumeration function(s) printed in relevant calls. "
            "Compare only those functions against current Construction v1.5.46. "
            "Do not promote selector-only rules unless the historical all-rule path "
            "actually invokes them."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_all_rule_construction_provenance_v1079_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_all_rule_construction_provenance_v1079.json"
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("--- historical all-rule Construction provenance audit v1.0.79 ---")
    print("v1.0.78 path-key defect:      FIXED")
    print(f"sizing source exists:         {SIZING_REL in files}")
    print(f"materialization source exists:{MATERIAL_REL in files}")
    print(f"discovered backtest sources:  {len(discovered)}")
    print(f"direct leg_selection link:    {direct_leg_link}")
    print(f"producer route:               {producer_route}")
    print(f"conclusion:                   {conclusion}")
    print("mutation:                     none")
    print()

    print("--- sizing producer provenance ---")
    sp = report["historical_producer_provenance"][SIZING_REL]
    print("relevant imports:")
    if sp["relevant_imports"]:
        for row in sp["relevant_imports"]:
            print(f"  {row}")
    else:
        print("  NONE")
    print("relevant calls:")
    if sp["relevant_calls"]:
        for row in sp["relevant_calls"]:
            print(f"  {row['function']} line={row['lineno']}: {', '.join(row['calls'])}")
    else:
        print("  NONE")
    print("leg-selection evidence:")
    if sp["leg_selection_reference_evidence"]:
        for row in sp["leg_selection_reference_evidence"]:
            print(f"  {row}")
    else:
        print("  NONE")
    print("Construction/universe evidence:")
    if sp["construction_reference_evidence"]:
        for row in sp["construction_reference_evidence"]:
            print(f"  {row}")
    else:
        print("  NONE")
    print()

    print("--- materialization producer provenance ---")
    mp = report["historical_producer_provenance"][MATERIAL_REL]
    print("relevant imports:")
    if mp["relevant_imports"]:
        for row in mp["relevant_imports"]:
            print(f"  {row}")
    else:
        print("  NONE")
    print("relevant calls:")
    if mp["relevant_calls"]:
        for row in mp["relevant_calls"]:
            print(f"  {row['function']} line={row['lineno']}: {', '.join(row['calls'])}")
    else:
        print("  NONE")
    print("leg-selection evidence:")
    if mp["leg_selection_reference_evidence"]:
        for row in mp["leg_selection_reference_evidence"]:
            print(f"  {row}")
    else:
        print("  NONE")
    print("Construction/universe evidence:")
    if mp["construction_reference_evidence"]:
        for row in mp["construction_reference_evidence"]:
            print(f"  {row}")
    else:
        print("  NONE")
    print()

    print("--- rule provenance ---")
    for row in rule_provenance:
        print(
            f"{row['dimension']:<24} {row['status']:<44} "
            f"sizing={len(row['sizing_hits']):>2} "
            f"material={len(row['materialization_hits']):>2} "
            f"leg_selector={len(row['leg_selection_hits']):>2}"
        )

    print()
    print("--- discovered historical all-rule source files ---")
    for path in discovered:
        print(rel_key(repo, path))

    print()
    print(f"full report: {out_path}")
    print(
        "next action: use the actual sizing/materialization call path shown above "
        "as the historical Construction authority."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
