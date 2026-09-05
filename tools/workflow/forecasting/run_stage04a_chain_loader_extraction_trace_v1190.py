
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

VERSION = "1.0.190"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)
V168_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_multiprocessing_shadow_parity_v1168/"
    "stage04a_multiprocessing_shadow_parity_summary_v1168.json"
)
V189_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_expected_population_operand_final_canary_v1189/"
    "historical_expected_population_operand_final_canary_summary_v1189.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_stage04a_chain_loader_extraction_trace_v1190"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def node_source(text: str, node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.get_source_segment(text, node) or ast.unparse(node)
    except Exception:
        return None


def module_functions(tree: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = node
    return out


def module_imports(tree: ast.Module, source: str) -> list[dict[str, Any]]:
    out = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            out.append({
                "line": getattr(node, "lineno", None),
                "source": node_source(source, node),
            })
    return out


def module_assignments(tree: ast.Module, source: str) -> dict[str, dict[str, Any]]:
    out = {}
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        else:
            targets = [node.target]
            value = node.value

        for target in targets:
            if isinstance(target, ast.Name):
                out[target.id] = {
                    "line": getattr(node, "lineno", None),
                    "source": node_source(source, node),
                    "value_source": node_source(source, value),
                    "literal_value": (
                        value.value if isinstance(value, ast.Constant) else None
                    ),
                }
    return out


def called_function_names(fn: ast.AST, known_functions: set[str]) -> set[str]:
    out = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id in known_functions:
            out.add(node.func.id)
    return out


def loaded_names(fn: ast.AST) -> set[str]:
    return {
        node.id
        for node in ast.walk(fn)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }


def local_names(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    out = {a.arg for a in fn.args.args}
    out.update(a.arg for a in fn.args.kwonlyargs)
    if fn.args.vararg:
        out.add(fn.args.vararg.arg)
    if fn.args.kwarg:
        out.add(fn.args.kwarg.arg)

    for node in ast.walk(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            out.add(node.id)
    return out


def referenced_module_globals(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    functions: set[str],
    assignments: set[str],
) -> set[str]:
    reads = loaded_names(fn)
    locals_ = local_names(fn)
    return (reads - locals_ - functions) & assignments


def function_strings(fn: ast.AST) -> list[dict[str, Any]]:
    rows = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            rows.append({
                "line": getattr(node, "lineno", None),
                "value": node.value,
            })
    return sorted(rows, key=lambda x: (x["line"] or 10**9, x["value"]))


def function_summary(
    name: str,
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    source: str,
    functions: dict[str, ast.AST],
    assignments: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    known_functions = set(functions)
    globals_ = referenced_module_globals(
        fn,
        known_functions,
        set(assignments),
    )

    args = [a.arg for a in fn.args.args]
    calls = called_function_names(fn, known_functions)
    strings = function_strings(fn)

    return {
        "name": name,
        "line": fn.lineno,
        "end_line": fn.end_lineno,
        "args": args,
        "called_functions": sorted(calls),
        "module_globals": sorted(globals_),
        "string_literals": strings,
        "source": node_source(source, fn),
    }


def classify_function(rec: dict[str, Any]) -> dict[str, Any]:
    name = rec["name"].lower()
    src = (rec.get("source") or "").lower()
    strings = "\n".join(
        str(x.get("value", "")).lower()
        for x in rec.get("string_literals", [])
    )
    blob = "\n".join([name, src, strings])

    loader_hits = []
    orchestration_hits = []

    loader_terms = {
        "merge_symbol": "merge_symbol",
        "quote": "quote",
        "greek": "greek",
        "open_interest": "open_interest",
        "oi": "open interest / OI",
        "expiration": "expiration",
        "strike": "strike",
        "implied_volatility": "implied volatility",
        "delta": "delta",
        "bid": "bid",
        "ask": "ask",
        "underlying_price": "underlying price",
        "parquet": "parquet",
        "jsonl": "jsonl",
        "csv": "csv",
        "normalized_authority": "normalized authority",
        "thetadata": "ThetaData",
    }
    orchestration_terms = {
        "search_request": "search request",
        "req_summary": "request summary",
        "expected_symbols": "expected symbols",
        "current symbol count": "current population assertion",
        "current_run": "current run",
        "workflow/current": "workflow current",
        "decision date mismatch": "decision-date orchestration check",
    }

    for term, label in loader_terms.items():
        if term in blob:
            loader_hits.append(label)

    for term, label in orchestration_terms.items():
        if term in blob:
            orchestration_hits.append(label)

    if loader_hits and not orchestration_hits:
        role = "loader_or_merge_candidate"
    elif loader_hits and orchestration_hits:
        role = "mixed_loader_and_orchestration"
    elif orchestration_hits:
        role = "current_run_orchestration"
    else:
        role = "generic_helper"

    return {
        "role": role,
        "loader_hits": sorted(set(loader_hits)),
        "orchestration_hits": sorted(set(orchestration_hits)),
    }


def build_call_graph(
    functions: dict[str, ast.AST],
) -> dict[str, list[str]]:
    known = set(functions)
    return {
        name: sorted(called_function_names(fn, known))
        for name, fn in functions.items()
    }


def reverse_graph(graph: dict[str, list[str]]) -> dict[str, list[str]]:
    rev = defaultdict(list)
    for caller, callees in graph.items():
        for callee in callees:
            rev[callee].append(caller)
    return {k: sorted(v) for k, v in rev.items()}


def closure_from_roots(
    graph: dict[str, list[str]],
    roots: list[str],
) -> list[str]:
    seen = set()
    q = deque(roots)
    while q:
        cur = q.popleft()
        if cur in seen:
            continue
        seen.add(cur)
        for nxt in graph.get(cur, []):
            if nxt not in seen:
                q.append(nxt)
    return sorted(seen)


def paths_to_target(
    graph: dict[str, list[str]],
    start: str,
    target: str,
    max_depth: int = 12,
) -> list[list[str]]:
    out = []
    q = deque([[start]])

    while q:
        path = q.popleft()
        cur = path[-1]

        if len(path) > max_depth:
            continue

        if cur == target:
            out.append(path)
            continue

        for nxt in graph.get(cur, []):
            if nxt in path:
                continue
            q.append(path + [nxt])

    return out


def function_external_dependencies(
    rec: dict[str, Any],
    assignments: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    out = []
    for name in rec.get("module_globals", []):
        arec = assignments.get(name)
        if not arec:
            continue

        literal = arec.get("literal_value")
        category = "nonliteral_global"

        if isinstance(literal, str):
            low = literal.lower().replace("\\", "/")
            if low.startswith(("artifacts/", "data/", "workflow/", "tools/", "src/")):
                category = "repo_path"
            elif re.match(r"^\d{4}-\d{2}-\d{2}$", literal):
                category = "date_literal"
            else:
                category = "string_global"
        elif isinstance(literal, (int, float, bool)):
            category = "scalar_global"

        out.append({
            "name": name,
            "category": category,
            "assignment": arec,
        })

    return out


def choose_loader_roots(
    summaries: dict[str, dict[str, Any]],
) -> list[str]:
    roots = []

    if "merge_symbol" in summaries:
        roots.append("merge_symbol")

    # Add exact functions whose names strongly imply physical authority loading.
    for name, rec in summaries.items():
        low = name.lower()
        if name in roots:
            continue
        if any(token in low for token in (
            "load_quote",
            "load_greek",
            "load_oi",
            "load_open_interest",
            "find_quote",
            "find_greek",
            "find_oi",
            "discover",
            "authority",
        )):
            cls = rec["classification"]
            if cls["role"] != "current_run_orchestration":
                roots.append(name)

    return sorted(set(roots))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
        "v168_summary": repo / V168_SUMMARY_REL,
        "v189_summary": repo / V189_SUMMARY_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v168 = read_json(required["v168_summary"])
    if v168.get("decision") != "MULTIPROCESSING_SAFE_STAGE04A_SHADOW_PARITY_PROVEN":
        raise RuntimeError("v1.0.168 accepted Stage 04a parity is not proven")

    v189 = read_json(required["v189_summary"])
    if v189.get("decision") != "HISTORICAL_EXPECTED_POPULATION_OPERAND_FINAL_CANARY_BLOCKED":
        raise RuntimeError(
            "v1.0.189 did not reach the agreed chain-loader extraction pivot"
        )

    source = read_text(required["source"])
    tree = ast.parse(source, filename=str(required["source"]))

    functions = module_functions(tree)
    assignments = module_assignments(tree, source)
    imports = module_imports(tree, source)
    graph = build_call_graph(functions)
    rev = reverse_graph(graph)

    summaries = {}
    for name, fn in functions.items():
        rec = function_summary(
            name,
            fn,
            source,
            functions,
            assignments,
        )
        rec["classification"] = classify_function(rec)
        rec["external_dependencies"] = function_external_dependencies(
            rec,
            assignments,
        )
        summaries[name] = rec

    if "merge_symbol" not in summaries:
        raise RuntimeError(
            "accepted Stage 04a producer contains no merge_symbol function"
        )

    merge_paths = paths_to_target(graph, "main", "merge_symbol")
    if not merge_paths:
        # multiprocessing may reference merge_symbol as callable rather than
        # direct function call. Inspect main source and still retain the exact
        # function as root.
        main_src = summaries.get("main", {}).get("source", "")
        if "merge_symbol" not in main_src:
            raise RuntimeError(
                "merge_symbol is neither called nor referenced from main"
            )

    loader_roots = choose_loader_roots(summaries)
    loader_closure = closure_from_roots(graph, loader_roots)

    # We want the dependency slice needed by merge_symbol. Any helper reachable
    # FROM merge_symbol is automatically in its pure implementation closure.
    merge_closure = closure_from_roots(graph, ["merge_symbol"])

    # Identify helpers on the loader closure that still carry current-run
    # orchestration semantics. These should NOT be copied into the standalone
    # adapter without a deliberate interface cut.
    orchestration_in_merge_closure = [
        name for name in merge_closure
        if summaries[name]["classification"]["role"]
        in {"current_run_orchestration", "mixed_loader_and_orchestration"}
    ]

    pure_merge_slice = [
        name for name in merge_closure
        if summaries[name]["classification"]["role"]
        not in {"current_run_orchestration"}
    ]

    # Module globals required by the merge slice.
    global_requirements = {}
    for name in merge_closure:
        for dep in summaries[name]["external_dependencies"]:
            global_requirements[dep["name"]] = dep

    # Direct references to orchestration concepts in merge_symbol itself are a
    # critical extraction blocker.
    merge_cls = summaries["merge_symbol"]["classification"]
    blockers = []
    warnings = []

    if merge_cls["orchestration_hits"]:
        blockers.append(
            "merge_symbol_itself_contains_current_run_orchestration_semantics"
        )

    if orchestration_in_merge_closure:
        warnings.append(
            "merge_symbol dependency closure contains mixed/orchestration helpers; "
            "standalone extraction must cut or parameterize those dependencies"
        )

    decision = (
        "ACCEPTED_STAGE04A_CHAIN_LOADER_EXTRACTION_SLICE_PROVEN"
        if not blockers
        else "STAGE04A_CHAIN_LOADER_EXTRACTION_REQUIRES_INTERFACE_CUT"
    )

    next_gate = (
        "BUILD_DATE_PARAMETERIZED_STANDALONE_CHAIN_LOADER_PARITY_PILOT"
        if not blockers
        else "ISOLATE_MERGE_SYMBOL_FROM_CURRENT_RUN_ORCHESTRATION_HELPERS"
    )

    print("--- Stage 04a chain-loader extraction trace v1.0.190 ---")
    print("accepted Stage 04a parity:    PROVEN v1.0.168")
    print("historical current-producer:  STOPPED after v1.0.189")
    print("Search Request in new path:   NO")
    print("req_summary in new path:      NO")
    print("EXPECTED_SYMBOLS in new path: NO")
    print("Strategy Family Eligibility: NOT USED")
    print("new historical chain run:     NO")
    print("accepted source mutation:     NO")
    print()

    print("--- accepted producer inventory ---")
    print(f"function_count:                {len(functions)}")
    print(f"module_assignment_count:       {len(assignments)}")
    print(f"import_count:                  {len(imports)}")
    print(f"merge_symbol_lines:            {summaries['merge_symbol']['line']}..{summaries['merge_symbol']['end_line']}")
    print(f"merge_symbol_args:             {summaries['merge_symbol']['args']}")
    print(f"merge_symbol_calls:            {summaries['merge_symbol']['called_functions']}")
    print(f"merge_symbol_globals:          {summaries['merge_symbol']['module_globals']}")
    print(f"merge_symbol_role:             {merge_cls['role']}")
    print(f"merge_symbol_loader_hits:      {merge_cls['loader_hits']}")
    print(f"merge_symbol_orch_hits:        {merge_cls['orchestration_hits']}")
    print()

    print("--- main -> merge_symbol paths ---")
    if merge_paths:
        for path in merge_paths:
            print(" -> ".join(path))
    else:
        print("merge_symbol is referenced by main through callable/executor mechanics")
    print()

    print("--- loader roots ---")
    for name in loader_roots:
        print(name)
    print()

    print("--- merge_symbol dependency closure ---")
    for name in merge_closure:
        rec = summaries[name]
        cls = rec["classification"]
        print(
            f"{name}: lines={rec['line']}..{rec['end_line']} "
            f"role={cls['role']} "
            f"calls={rec['called_functions']} "
            f"globals={rec['module_globals']}"
        )
        if cls["loader_hits"]:
            print(f"  loader_hits={cls['loader_hits']}")
        if cls["orchestration_hits"]:
            print(f"  orchestration_hits={cls['orchestration_hits']}")
    print()

    print("--- merge-slice module globals ---")
    for name in sorted(global_requirements):
        dep = global_requirements[name]
        print(
            f"{name}: category={dep['category']} "
            f"value={dep['assignment'].get('value_source')}"
        )
    print()

    print("--- orchestration contamination in merge closure ---")
    print(f"count:                         {len(orchestration_in_merge_closure)}")
    for name in orchestration_in_merge_closure:
        print(
            f"{name}: "
            f"{summaries[name]['classification']['orchestration_hits']}"
        )
    print()

    print("--- proposed standalone adapter boundary ---")
    print("INPUTS:")
    print("  repo")
    print("  target_date")
    print("  symbol set OR discoverable authority symbol set")
    print("  workers")
    print()
    print("REUSED ACCEPTED LOGIC:")
    for name in pure_merge_slice:
        print(f"  {name}")
    print()
    print("EXCLUDED CURRENT ORCHESTRATION:")
    print("  load_symbols")
    print("  Structure Search Request")
    print("  req_summary")
    print("  EXPECTED_SYMBOLS/current population assertions")
    print("  current-run readiness checks")
    print()
    print("OUTPUT:")
    print("  date-parameterized merged historical option chain")
    print()

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_stage04a_chain_loader_extraction_trace",
        "runtime_version": VERSION,
        "accepted_source": SOURCE_REL.as_posix(),
        "accepted_parity_authority": "v1.0.168",
        "historical_current_producer_pivot_authority": "v1.0.189",
        "imports": imports,
        "module_assignments": assignments,
        "call_graph": graph,
        "reverse_call_graph": rev,
        "functions": summaries,
        "main_to_merge_symbol_paths": merge_paths,
        "loader_roots": loader_roots,
        "loader_closure": loader_closure,
        "merge_symbol_closure": merge_closure,
        "pure_merge_slice": pure_merge_slice,
        "orchestration_in_merge_closure": orchestration_in_merge_closure,
        "merge_slice_global_requirements": global_requirements,
    }
    evidence_path = out_dir / "stage04a_chain_loader_extraction_trace_evidence_v1190.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_stage04a_chain_loader_extraction_contract",
        "runtime_version": VERSION,
        "accepted_stage04a_parity_proven": True,
        "historical_current_producer_compatibility_loop_closed": True,
        "standalone_adapter_must_not_require_search_request": True,
        "standalone_adapter_must_not_require_req_summary": True,
        "standalone_adapter_must_not_require_expected_symbols": True,
        "standalone_adapter_must_not_require_strategy_family_eligibility": True,
        "accepted_source_mutation_allowed": False,
        "date_parameterization_required": True,
        "authority_loading_and_merge_logic_reuse_required": True,
        "new_historical_chain_run_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "stage04a_chain_loader_extraction_contract_v1190.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_stage04a_chain_loader_extraction_summary",
        "runtime_version": VERSION,
        "is_ready": not blockers,
        "decision": decision,
        "function_count": len(functions),
        "merge_symbol_line": summaries["merge_symbol"]["line"],
        "merge_symbol_end_line": summaries["merge_symbol"]["end_line"],
        "merge_symbol_role": merge_cls["role"],
        "merge_symbol_orchestration_hits": merge_cls["orchestration_hits"],
        "main_to_merge_symbol_path_count": len(merge_paths),
        "loader_root_count": len(loader_roots),
        "merge_symbol_closure_count": len(merge_closure),
        "pure_merge_slice_count": len(pure_merge_slice),
        "orchestration_in_merge_closure_count": len(orchestration_in_merge_closure),
        "orchestration_in_merge_closure": orchestration_in_merge_closure,
        "global_requirement_count": len(global_requirements),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "stage04a_chain_loader_extraction_summary_v1190.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {summary['is_ready']}")
    print(f"decision:                     {decision}")
    print(f"merge_symbol_role:            {summary['merge_symbol_role']}")
    print(f"merge_symbol_orch_hits:       {summary['merge_symbol_orchestration_hits']}")
    print(f"main_to_merge_paths:          {summary['main_to_merge_symbol_path_count']}")
    print(f"loader_roots:                 {summary['loader_root_count']}")
    print(f"merge_closure_functions:      {summary['merge_symbol_closure_count']}")
    print(f"pure_merge_slice_functions:   {summary['pure_merge_slice_count']}")
    print(f"orchestration_in_closure:     {summary['orchestration_in_merge_closure_count']}")
    print(f"global_requirements:          {summary['global_requirement_count']}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
