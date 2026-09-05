
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.162"

SELECTED_SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V161_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_stage04a_producer_disambiguation_v1161/"
    "exact_stage04a_producer_summary_v1161.json"
)
WORKFLOW_STATUS_REL = Path("workflow/current/signalforge_current_stage_status.json")

OUT_DIR_REL = Path(
    "artifacts/current_run/04_stage04a_internal_date_binding_trace_v1162"
)

DATE_LITERALS = (
    "2026-08-27",
    "20260827",
)
DATE_TERMS = (
    "decision_date", "as_of", "as_of_date", "quote_date",
    "trade_date", "target_date", "date",
)
AUTHORITY_TERMS = (
    "thetadata_option_normalized_authority_v1576",
    "option_normalized_authority",
    "source_normalized/options_data",
)
OUTPUT_TERMS = (
    "signalforge_current_option_chain_20260827_v1120",
    "04_current_option_chain",
)
LOADER_WORDS = (
    "load", "read", "scan", "iter", "materialize", "merge",
    "adapt", "normalize", "chain", "authority", "option",
)

MAX_GRAPH_DEPTH = 10
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def function_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, Any]:
    args = []
    pos = list(node.args.posonlyargs) + list(node.args.args)
    defaults = [None] * (len(pos) - len(node.args.defaults)) + list(node.args.defaults)

    for arg, default in zip(pos, defaults):
        try:
            d = ast.unparse(default) if default is not None else None
        except Exception:
            d = None
        args.append({
            "name": arg.arg,
            "kind": "positional",
            "default": d,
        })

    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        try:
            d = ast.unparse(default) if default is not None else None
        except Exception:
            d = None
        args.append({
            "name": arg.arg,
            "kind": "keyword_only",
            "default": d,
        })

    if node.args.vararg:
        args.append({
            "name": node.args.vararg.arg,
            "kind": "vararg",
            "default": None,
        })

    if node.args.kwarg:
        args.append({
            "name": node.args.kwarg.arg,
            "kind": "kwarg",
            "default": None,
        })

    return {
        "name": node.name,
        "arguments": args,
    }


def call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        try:
            return ast.unparse(node.func)
        except Exception:
            return node.func.attr
    return None


def call_record(node: ast.Call) -> dict[str, Any]:
    try:
        src = ast.unparse(node)
    except Exception:
        src = "<unparse_failed>"

    args = []
    for arg in node.args:
        try:
            args.append(ast.unparse(arg))
        except Exception:
            args.append("<unparse_failed>")

    kwargs = {}
    for kw in node.keywords:
        try:
            kwargs[kw.arg or "**"] = ast.unparse(kw.value)
        except Exception:
            kwargs[kw.arg or "**"] = "<unparse_failed>"

    return {
        "callee": call_name(node),
        "line_number": getattr(node, "lineno", None),
        "args": args,
        "kwargs": kwargs,
        "source": src[:5000],
    }


def imports_from_tree(tree: ast.AST) -> dict[str, dict[str, str]]:
    """
    Map local imported name -> {module, symbol}.
    """
    out = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                local = alias.asname or alias.name
                out[local] = {
                    "module": module,
                    "symbol": alias.name,
                }

        elif isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                out[local] = {
                    "module": alias.name,
                    "symbol": None,
                }

    return out


def resolve_module_path(repo: Path, module: str) -> Path | None:
    rel = Path(*module.split("."))

    candidates = [
        repo / (str(rel) + ".py"),
        repo / rel / "__init__.py",
        repo / "src" / (str(rel) + ".py"),
        repo / "src" / rel / "__init__.py",
    ]

    # Common source package layout: signalforge.foo -> src/signalforge/foo.py
    if rel.parts and rel.parts[0] == "signalforge":
        candidates.extend([
            repo / "src" / (str(rel) + ".py"),
            repo / "src" / rel / "__init__.py",
        ])

    for p in candidates:
        if p.is_file():
            return p
    return None


def function_nodes(tree: ast.AST) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = node
    return out


def relevant_strings(node: ast.AST) -> list[str]:
    vals = []
    seen = set()
    for x in ast.walk(node):
        if isinstance(x, ast.Constant) and isinstance(x.value, str):
            s = x.value
            if s in seen:
                continue
            low = s.lower()
            if (
                any(dl.lower() in low for dl in DATE_LITERALS)
                or any(dt in low for dt in DATE_TERMS)
                or any(a.lower() in low for a in AUTHORITY_TERMS)
                or any(o.lower() in low for o in OUTPUT_TERMS)
            ):
                seen.add(s)
                vals.append(s)
    return vals


def date_assignments(node: ast.AST) -> list[dict[str, Any]]:
    rows = []

    for x in ast.walk(node):
        if not isinstance(x, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            continue

        if isinstance(x, ast.Assign):
            targets = x.targets
            value = x.value
        elif isinstance(x, ast.AnnAssign):
            targets = [x.target]
            value = x.value
        else:
            targets = [x.target]
            value = x.value

        try:
            target_src = [ast.unparse(t) for t in targets]
        except Exception:
            target_src = []

        try:
            value_src = ast.unparse(value) if value is not None else None
        except Exception:
            value_src = None

        blob = " ".join(target_src + [value_src or ""]).lower()
        if (
            any(dt in blob for dt in DATE_TERMS)
            or any(dl.lower() in blob for dl in DATE_LITERALS)
        ):
            rows.append({
                "line_number": getattr(x, "lineno", None),
                "targets": target_src,
                "value": value_src,
            })

    return rows


def function_analysis(
    source_rel: str,
    text: str,
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> dict[str, Any]:
    sig = function_signature(node)
    date_args = [
        a["name"]
        for a in sig["arguments"]
        if any(dt in a["name"].lower() for dt in DATE_TERMS)
    ]

    calls = [
        call_record(x)
        for x in ast.walk(node)
        if isinstance(x, ast.Call)
    ]

    try:
        src = ast.get_source_segment(text, node) or ast.unparse(node)
    except Exception:
        src = ""

    low = src.lower()

    authority_hits = [
        term for term in AUTHORITY_TERMS
        if term.lower() in low
    ]
    output_hits = [
        term for term in OUTPUT_TERMS
        if term.lower() in low
    ]
    date_literal_hits = [
        term for term in DATE_LITERALS
        if term.lower() in low
    ]

    return {
        "source_relative": source_rel,
        "function": node.name,
        "line_number": getattr(node, "lineno", None),
        "end_line_number": getattr(node, "end_lineno", None),
        "signature": sig,
        "date_arguments": date_args,
        "date_assignments": date_assignments(node),
        "date_literal_hits": date_literal_hits,
        "authority_hits": authority_hits,
        "output_hits": output_hits,
        "relevant_strings": relevant_strings(node),
        "calls": calls,
    }


class SourceUnit:
    def __init__(self, repo: Path, path: Path):
        self.repo = repo
        self.path = path
        self.relative = str(path.relative_to(repo)).replace("\\", "/")
        self.text = read_text(path)
        self.tree = ast.parse(self.text, filename=str(path))
        self.imports = imports_from_tree(self.tree)
        self.functions = function_nodes(self.tree)


def trace_call_graph(repo: Path, root_path: Path, root_function: str):
    unit_cache: dict[str, SourceUnit] = {}

    def get_unit(path: Path) -> SourceUnit:
        key = str(path.resolve()).lower()
        if key not in unit_cache:
            unit_cache[key] = SourceUnit(repo, path)
        return unit_cache[key]

    root_unit = get_unit(root_path)
    if root_function not in root_unit.functions:
        raise RuntimeError(f"{root_path}: function {root_function} missing")

    nodes = []
    edges = []
    queue = [(root_unit, root_function, 0, [f"{root_unit.relative}::{root_function}"])]
    seen = set()

    while queue:
        unit, fn_name, depth, path = queue.pop(0)
        key = (unit.relative, fn_name)
        if key in seen:
            continue
        seen.add(key)

        node = unit.functions.get(fn_name)
        if node is None:
            continue

        analysis = function_analysis(unit.relative, unit.text, node)
        analysis["depth"] = depth
        analysis["trace_path"] = path
        nodes.append(analysis)

        if depth >= MAX_GRAPH_DEPTH:
            continue

        for call in analysis["calls"]:
            callee = call.get("callee")
            if not callee:
                continue

            terminal = callee.split(".")[-1]

            # Local function.
            if terminal in unit.functions and "." not in callee:
                edges.append({
                    "from": f"{unit.relative}::{fn_name}",
                    "to": f"{unit.relative}::{terminal}",
                    "call": call,
                    "resolution": "local",
                })
                queue.append((
                    unit,
                    terminal,
                    depth + 1,
                    path + [f"{unit.relative}::{terminal}"],
                ))
                continue

            # Direct imported symbol.
            import_rec = unit.imports.get(terminal)
            if import_rec and import_rec["symbol"]:
                module_path = resolve_module_path(repo, import_rec["module"])
                if module_path:
                    imported_unit = get_unit(module_path)
                    symbol = import_rec["symbol"]
                    if symbol in imported_unit.functions:
                        edges.append({
                            "from": f"{unit.relative}::{fn_name}",
                            "to": f"{imported_unit.relative}::{symbol}",
                            "call": call,
                            "resolution": "from_import",
                        })
                        queue.append((
                            imported_unit,
                            symbol,
                            depth + 1,
                            path + [f"{imported_unit.relative}::{symbol}"],
                        ))
                        continue

            # module_alias.function(...)
            if "." in callee:
                prefix, terminal = callee.rsplit(".", 1)
                import_rec = unit.imports.get(prefix)
                if import_rec and import_rec["symbol"] is None:
                    module_path = resolve_module_path(repo, import_rec["module"])
                    if module_path:
                        imported_unit = get_unit(module_path)
                        if terminal in imported_unit.functions:
                            edges.append({
                                "from": f"{unit.relative}::{fn_name}",
                                "to": f"{imported_unit.relative}::{terminal}",
                                "call": call,
                                "resolution": "module_import",
                            })
                            queue.append((
                                imported_unit,
                                terminal,
                                depth + 1,
                                path + [f"{imported_unit.relative}::{terminal}"],
                            ))

    return nodes, edges


def score_date_loader(node: dict[str, Any]) -> tuple[int, list[str]]:
    score = 0
    reasons = []
    fn = node["function"].lower()

    if node["date_arguments"]:
        score += 100
        reasons.append("explicit_date_argument")

    if node["authority_hits"]:
        score += 120
        reasons.append("normalized_authority_reference")

    if node["date_literal_hits"]:
        score += 60
        reasons.append("exact_current_date_literal")

    word_hits = [w for w in LOADER_WORDS if w in fn]
    if word_hits:
        score += min(50, len(word_hits) * 10)
        reasons.append("loader_like_name:" + ",".join(word_hits))

    if node["date_assignments"]:
        score += 30
        reasons.append("date_assignment")

    # A function that consumes a date and sits deeper than main is a strong
    # historical adapter candidate even if authority path is passed from caller.
    if node["depth"] > 0 and node["date_arguments"]:
        score += 30
        reasons.append("internal_date_parameterized_function")

    return score, reasons


def classify_binding(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]):
    candidates = []

    for node in nodes:
        score, reasons = score_date_loader(node)
        candidates.append({
            "source_relative": node["source_relative"],
            "function": node["function"],
            "line_number": node["line_number"],
            "depth": node["depth"],
            "score": score,
            "reasons": reasons,
            "signature": node["signature"],
            "date_arguments": node["date_arguments"],
            "date_assignments": node["date_assignments"],
            "date_literal_hits": node["date_literal_hits"],
            "authority_hits": node["authority_hits"],
            "trace_path": node["trace_path"],
        })

    candidates.sort(
        key=lambda x: (
            -x["score"],
            x["depth"],
            x["source_relative"],
            x["line_number"] or 10**9,
        )
    )

    parameterized = [
        c for c in candidates
        if c["date_arguments"] and c["score"] >= 100
    ]

    hardcoded_nodes = [
        c for c in candidates
        if c["date_literal_hits"] or c["date_assignments"]
    ]

    selected = parameterized[0] if parameterized else None

    if selected:
        decision = "STAGE04A_INTERNAL_HISTORICAL_DATE_BINDING_RECOVERED"
        next_gate = "RUN_BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY"
        ready = True
        blockers = []
    elif hardcoded_nodes:
        decision = "STAGE04A_DATE_IS_HARDCODED_IN_ACCEPTED_PRODUCER_PATH"
        next_gate = "BUILD_NONMUTATING_DATE_PARAMETERIZED_ADAPTER_WRAPPER_FROM_ACCEPTED_LOGIC"
        ready = True
        blockers = []
    else:
        decision = "STAGE04A_INTERNAL_DATE_BINDING_NOT_RECOVERED"
        next_gate = "PIVOT_TO_PROVEN_HISTORICAL_OPTION_FEATURE_AUTHORITY"
        ready = True
        blockers = []

    return {
        "is_ready": ready,
        "decision": decision,
        "next_gate": next_gate,
        "selected_parameterized_loader": selected,
        "parameterized_candidates": parameterized,
        "hardcoded_date_nodes": hardcoded_nodes,
        "all_candidates": candidates,
        "blockers": blockers,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v161_summary": repo / V161_SUMMARY_REL,
        "selected_source": repo / SELECTED_SOURCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v161 = read_json(required["v161_summary"])
    if v161.get("decision") != "EXACT_STAGE04A_PRODUCER_RECOVERED_DATE_BINDING_REQUIRES_INTERNAL_TRACE":
        raise RuntimeError("v1.0.161 did not authorize internal Stage 04a date trace")
    if v161.get("selected_source") != str(SELECTED_SOURCE_REL).replace("\\", "/"):
        raise RuntimeError(
            f"v1.0.161 selected unexpected producer: {v161.get('selected_source')}"
        )
    if v161.get("selected_function") != "main":
        raise RuntimeError(
            f"v1.0.161 selected unexpected function: {v161.get('selected_function')}"
        )

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j_structure_valuation")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    nodes, edges = trace_call_graph(
        repo,
        required["selected_source"],
        "main",
    )
    binding = classify_binding(nodes, edges)

    print("--- Stage 04a internal date-binding trace v1.0.162 ---")
    print(f"selected producer:            {SELECTED_SOURCE_REL}")
    print("selected entrypoint:          main")
    print("source execution:             NO")
    print("dynamic import:               NO")
    print("trace scope:                  exact local/imported call graph from main")
    print("raw authority search:         NONE")
    print("Forecast mutation:            NO")
    print("Construction mutation:        NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- traced functions ---")
    for node in nodes:
        print(
            f"depth={node['depth']} "
            f"{node['source_relative']}:{node['line_number']}::{node['function']}"
        )
        print(f"  signature: {json.dumps(node['signature'], sort_keys=True)}")
        print(f"  date args: {node['date_arguments']}")
        print(f"  date assignments: {node['date_assignments']}")
        print(f"  date literals: {node['date_literal_hits']}")
        print(f"  authority hits: {node['authority_hits']}")
        print(f"  trace path: {node['trace_path']}")
    print()

    print("--- date-parameterized loader candidates ---")
    for c in binding["all_candidates"][:30]:
        print(
            f"{c['source_relative']}:{c['line_number']}::{c['function']} "
            f"score={c['score']} depth={c['depth']}"
        )
        print(f"  reasons: {c['reasons']}")
        print(f"  date args: {c['date_arguments']}")
        print(f"  date assignments: {c['date_assignments']}")
        print(f"  date literals: {c['date_literal_hits']}")
        print(f"  authority hits: {c['authority_hits']}")
        print(f"  path: {c['trace_path']}")
    print()

    selected = binding["selected_parameterized_loader"]
    if selected:
        print("--- selected historical loader ---")
        print(f"source:                       {selected['source_relative']}")
        print(f"function:                     {selected['function']}")
        print(f"line:                         {selected['line_number']}")
        print(f"date arguments:               {selected['date_arguments']}")
        print(f"authority hits:               {selected['authority_hits']}")
        print(f"trace path:                   {selected['trace_path']}")
        print()

    if binding["hardcoded_date_nodes"]:
        print("--- hardcoded current-date evidence ---")
        for c in binding["hardcoded_date_nodes"][:20]:
            print(
                f"{c['source_relative']}:{c['line_number']}::{c['function']} "
                f"date_literals={c['date_literal_hits']} "
                f"date_assignments={c['date_assignments']}"
            )
        print()

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    graph_path = out_dir / "stage04a_internal_call_graph_v1162.json"
    graph_path.write_text(
        json.dumps(
            {
                "nodes": nodes,
                "edges": edges,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    binding_path = out_dir / "stage04a_date_binding_evidence_v1162.json"
    binding_path.write_text(
        json.dumps(binding, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_stage04a_internal_date_binding_trace_contract",
        "runtime_version": VERSION,
        "selected_producer": str(SELECTED_SOURCE_REL).replace("\\", "/"),
        "selected_entrypoint": "main",
        "source_execution_used": False,
        "dynamic_import_used": False,
        "raw_authority_search_used": False,
        "selected_parameterized_loader": selected,
        "hardcoded_date_nodes": binding["hardcoded_date_nodes"],
        "forecast_mutated": False,
        "construction_mutated": False,
        "valuation_rerun": False,
        "strategy_family_eligibility_used": False,
        "decision": binding["decision"],
        "next_gate": binding["next_gate"],
    }

    contract_path = out_dir / "stage04a_internal_date_binding_contract_v1162.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_stage04a_internal_date_binding_trace_summary",
        "runtime_version": VERSION,
        "is_ready": binding["is_ready"],
        "decision": binding["decision"],
        "traced_function_count": len(nodes),
        "traced_edge_count": len(edges),
        "parameterized_candidate_count": len(binding["parameterized_candidates"]),
        "selected_loader_source": (
            selected["source_relative"] if selected else None
        ),
        "selected_loader_function": (
            selected["function"] if selected else None
        ),
        "selected_loader_date_arguments": (
            selected["date_arguments"] if selected else []
        ),
        "hardcoded_date_node_count": len(binding["hardcoded_date_nodes"]),
        "warning_count": 0,
        "warnings": [],
        "blocker_count": len(binding["blockers"]),
        "blockers": binding["blockers"],
        "next_gate": binding["next_gate"],
        "call_graph": str(graph_path),
        "date_binding_evidence": str(binding_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "stage04a_internal_date_binding_summary_v1162.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {summary['is_ready']}")
    print(f"decision:                     {summary['decision']}")
    print(f"traced_function_count:        {summary['traced_function_count']}")
    print(f"traced_edge_count:            {summary['traced_edge_count']}")
    print(f"parameterized_candidates:     {summary['parameterized_candidate_count']}")
    print(f"selected_loader_source:       {summary['selected_loader_source']}")
    print(f"selected_loader_function:     {summary['selected_loader_function']}")
    print(f"selected_loader_date_args:    {summary['selected_loader_date_arguments']}")
    print(f"hardcoded_date_nodes:         {summary['hardcoded_date_node_count']}")
    print(f"blocker_count:                {summary['blocker_count']}")
    for b in summary["blockers"]:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {summary['next_gate']}")
    print(f"call graph:                    {graph_path}")
    print(f"date binding evidence:         {binding_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
