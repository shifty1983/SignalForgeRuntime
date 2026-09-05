
from __future__ import annotations

import argparse
import ast
import collections
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.183"
TARGET_DATE = "2026-07-10"
CURRENT_DATE = "2026-08-27"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V181_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_v1180_failure_attribution_v1181/"
    "historical_v1180_failure_attribution_summary_v1181.json"
)
V182_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_symbol_population_operand_trace_v1182/"
    "historical_symbol_population_operand_trace_summary_v1182.json"
)
V179_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_req_summary_reconstruction_v1179/"
    "historical_req_summary_reconstruction_summary_v1179.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_load_symbols_population_source_trace_v1183"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def norm_key(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def node_source(text: str, node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.get_source_segment(text, node) or ast.unparse(node)
    except Exception:
        return None


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            out[child] = parent
    return out


def enclosing(node: ast.AST, parents: dict[ast.AST, ast.AST], types: tuple[type, ...]) -> ast.AST | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, types):
            return cur
    return None


def find_function(source_path: Path, name: str) -> dict[str, Any]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))

    matches = [
        n for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        and n.name == name
    ]

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one function {name!r}; found {len(matches)}"
        )

    fn = matches[0]

    returns = []
    calls = []
    literals = []
    names = []

    for node in ast.walk(fn):
        if isinstance(node, ast.Return):
            returns.append({
                "line": getattr(node, "lineno", None),
                "source": node_source(text, node),
            })
        elif isinstance(node, ast.Call):
            calls.append({
                "line": getattr(node, "lineno", None),
                "source": node_source(text, node),
            })
        elif isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float)):
            literals.append({
                "line": getattr(node, "lineno", None),
                "value": node.value,
            })
        elif isinstance(node, ast.Name):
            names.append({
                "line": getattr(node, "lineno", None),
                "name": node.id,
                "ctx": type(node.ctx).__name__,
            })

    return {
        "name": name,
        "line": fn.lineno,
        "end_line": fn.end_lineno,
        "args": [a.arg for a in fn.args.args],
        "source": node_source(text, fn),
        "returns": sorted(returns, key=lambda x: x["line"] or 10**9),
        "calls": sorted(calls, key=lambda x: x["line"] or 10**9),
        "literals": sorted(literals, key=lambda x: (x["line"] or 10**9, str(x["value"]))),
        "names": sorted(names, key=lambda x: (x["line"] or 10**9, x["name"], x["ctx"])),
    }


def find_call_sites(source_path: Path, function_name: str) -> list[dict[str, Any]]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))
    parents = parent_map(tree)
    out = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        called = None
        if isinstance(node.func, ast.Name):
            called = node.func.id
        elif isinstance(node.func, ast.Attribute):
            called = node.func.attr

        if called != function_name:
            continue

        assign = enclosing(node, parents, (ast.Assign, ast.AnnAssign, ast.NamedExpr))
        stmt = enclosing(node, parents, (ast.Expr, ast.Assign, ast.AnnAssign, ast.If, ast.Assert, ast.Raise))
        fn = enclosing(node, parents, (ast.FunctionDef, ast.AsyncFunctionDef))

        out.append({
            "line": getattr(node, "lineno", None),
            "call_source": node_source(text, node),
            "assignment_source": node_source(text, assign),
            "statement_source": node_source(text, stmt),
            "enclosing_function": getattr(fn, "name", None),
        })

    return sorted(out, key=lambda x: x["line"] or 10**9)


def find_population_raise(source_path: Path) -> dict[str, Any]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))
    parents = parent_map(tree)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise):
            continue
        src = node_source(text, node) or ""
        if "current symbol count" not in src:
            continue

        if_node = enclosing(node, parents, (ast.If,))
        fn = enclosing(node, parents, (ast.FunctionDef, ast.AsyncFunctionDef))

        test = if_node.test if isinstance(if_node, ast.If) else None

        constants = [
            n.value for n in ast.walk(test)
            if isinstance(n, ast.Constant)
        ] if test is not None else []

        names = sorted({
            n.id for n in ast.walk(test)
            if isinstance(n, ast.Name)
        }) if test is not None else []

        calls = sorted({
            node_source(text, n)
            for n in ast.walk(test)
            if isinstance(n, ast.Call)
        }) if test is not None else []

        matches.append({
            "raise_line": node.lineno,
            "raise_source": src,
            "if_line": getattr(if_node, "lineno", None) if if_node else None,
            "if_end_line": getattr(if_node, "end_lineno", None) if if_node else None,
            "if_source": node_source(text, if_node),
            "test_source": node_source(text, test),
            "constants": constants,
            "names": names,
            "calls": [x for x in calls if x],
            "function": getattr(fn, "name", None),
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one current-symbol-count raise; found {len(matches)}"
        )

    return matches[0]


def trace_assignments_to_names(
    source_path: Path,
    function_name: str | None,
    names: list[str],
) -> list[dict[str, Any]]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))

    scope: ast.AST = tree
    if function_name:
        fns = [
            n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == function_name
        ]
        if fns:
            scope = fns[0]

    out = []

    for node in ast.walk(scope):
        if not isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            continue

        targets = []
        raw_targets = []
        if isinstance(node, ast.Assign):
            raw_targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            raw_targets = [node.target]
        else:
            raw_targets = [node.target]

        for target in raw_targets:
            try:
                src = ast.unparse(target)
            except Exception:
                src = ""
            targets.append(src)

        target_tokens = set()
        for target in targets:
            target_tokens.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", target))

        if not target_tokens.intersection(names):
            continue

        out.append({
            "line": getattr(node, "lineno", None),
            "end_line": getattr(node, "end_lineno", None),
            "targets": targets,
            "source": node_source(text, node),
        })

    return sorted(out, key=lambda x: x["line"] or 10**9)


def function_static_path_candidates(fn: dict[str, Any], repo: Path) -> list[dict[str, Any]]:
    candidates = []
    seen = set()

    for rec in fn["literals"]:
        value = rec["value"]
        if not isinstance(value, str):
            continue

        low = value.lower().replace("\\", "/")

        # Only strings that look like repository/artifact/file dependencies.
        if not (
            low.startswith(("artifacts/", "workflow/", "data/", "src/", "tools/"))
            or low.endswith((".json", ".jsonl", ".csv", ".parquet"))
        ):
            continue

        p = Path(value)
        if not p.is_absolute():
            p = repo / value

        key = str(p).lower()
        if key in seen:
            continue
        seen.add(key)

        candidates.append({
            "line": rec["line"],
            "literal": value,
            "resolved": str(p),
            "exists": p.exists(),
            "is_file": p.is_file(),
            "is_dir": p.is_dir(),
        })

    return candidates


def inspect_jsonl_symbols(path: Path) -> dict[str, Any]:
    rows = 0
    symbols = set()
    dates = collections.Counter()
    fields = None

    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            rows += 1
            if fields is None:
                fields = list(obj.keys())

            for key, value in obj.items():
                nk = norm_key(key)
                if nk in {"symbol", "ticker", "underlying"} and value is not None:
                    symbols.add(str(value).upper().strip())
                if nk in {
                    "decision_date",
                    "date",
                    "quote_date",
                    "as_of",
                    "as_of_date",
                    "trade_date",
                } and value is not None:
                    dates[str(value)[:10]] += 1

    return {
        "row_count": rows,
        "symbol_count": len(symbols),
        "date_counts": dict(sorted(dates.items())),
        "fields": fields or [],
    }


def resolve_historical_rows_from_v179(v179: dict[str, Any], repo: Path) -> Path:
    # v179 evidence summary only exposes counts, but the reconstructed summary
    # is in the same branch as the genuine rows from v171. Recover the rows
    # path from its reconstruction evidence if available through summary path.
    evidence_path = Path(v179["evidence"])
    if not evidence_path.is_absolute():
        evidence_path = repo / evidence_path

    evidence = read_json(evidence_path)
    hist = evidence.get("historical_rows") or {}
    rel = hist.get("relative_path")
    if not rel:
        raise RuntimeError("v1.0.179 evidence has no historical rows relative_path")

    p = repo / rel
    if not p.is_file():
        raise RuntimeError(f"historical request rows missing: {p}")

    return p


def extract_function_filter_signals(fn_source: str) -> dict[str, Any]:
    low = fn_source.lower()
    return {
        "mentions_decision_date": "decision_date" in low,
        "mentions_day": re.search(r"\bday\b", low) is not None,
        "mentions_current_date_literal": (
            CURRENT_DATE in fn_source or CURRENT_DATE.replace("-", "") in fn_source
        ),
        "mentions_symbol": "symbol" in low,
        "mentions_search_request": "search_request" in low,
        "mentions_jsonl": ".jsonl" in low,
        "mentions_set": "set(" in low or "{" in fn_source,
    }


def local_emulation_support(fn: dict[str, Any]) -> dict[str, Any]:
    """
    We intentionally do not execute accepted producer code. This reports whether
    load_symbols is simple enough to emulate from source in a later bounded step.
    """
    src = fn["source"] or ""
    unsupported = []

    for token in (
        "subprocess",
        "multiprocessing",
        "ProcessPool",
        "ThreadPool",
        "requests.",
        "urllib",
        "pickle",
        "joblib",
    ):
        if token.lower() in src.lower():
            unsupported.append(token)

    return {
        "safe_to_consider_bounded_emulation": not unsupported,
        "unsupported_signals": unsupported,
    }


def classify(
    fn: dict[str, Any],
    population: dict[str, Any],
    assignments: list[dict[str, Any]],
    paths: list[dict[str, Any]],
    hist_rows: dict[str, Any],
) -> dict[str, Any]:
    fn_src = fn["source"] or ""
    blob = "\n".join([
        fn_src,
        population.get("if_source") or "",
        population.get("raise_source") or "",
        *[a.get("source") or "" for a in assignments],
    ]).lower()

    expected_193_proven = 193 in population.get("constants", [])
    load_symbols_filters_date = (
        "decision_date" in fn_src.lower()
        or re.search(r"\bday\b", fn_src.lower()) is not None
        or CURRENT_DATE in fn_src
        or CURRENT_DATE.replace("-", "") in fn_src
    )

    static_existing_files = [p for p in paths if p["is_file"]]

    request_rows_path_referenced = any(
        "search_request" in p["literal"].lower()
        and p["literal"].lower().endswith(".jsonl")
        for p in paths
    )

    if expected_193_proven and load_symbols_filters_date:
        recommended = "PARAMETERIZE_LOAD_SYMBOLS_DATE_FILTER_AND_HISTORICAL_EXPECTED_POPULATION"
        interpretation = (
            "Both sides are current-bound: load_symbols contains date-sensitive "
            "logic and the caller explicitly expects 193. Repair must derive symbols "
            "from the July 10 rows and compare against the genuine historical count 123."
        )
    elif expected_193_proven and request_rows_path_referenced:
        recommended = "REPRODUCE_LOAD_SYMBOLS_ON_JULY10_ROWS_THEN_REPLACE_ONLY_EXPECTED_POPULATION_IF_COUNT_IS_123"
        interpretation = (
            "The caller explicitly expects current population 193. load_symbols reads "
            "a search-request JSONL but no date predicate is statically proven. First "
            "reproduce its extraction against the genuine July 10 rows; only if that "
            "yields 123 should the expected population be parameterized."
        )
    elif expected_193_proven:
        recommended = "TRACE_LOAD_SYMBOLS_DATA_SOURCE_THEN_BIND_EXPECTED_POPULATION_TO_SOURCE"
        interpretation = (
            "The caller-side current expectation 193 is proven, but load_symbols' "
            "physical data source is not yet statically resolved."
        )
    elif load_symbols_filters_date:
        recommended = "REPAIR_ONLY_LOAD_SYMBOLS_HISTORICAL_FILTER_PRODUCING_ZERO"
        interpretation = (
            "load_symbols itself is date-sensitive, while a hardcoded expected 193 "
            "was not proven in the enclosing assertion AST."
        )
    else:
        recommended = "REPRODUCE_EXACT_LOAD_SYMBOLS_EXTRACTION_AGAINST_JULY10_REQUEST_ROWS"
        interpretation = (
            "Neither a date filter nor a caller-side 193 constant is sufficiently "
            "proven from the recovered source trace. Reproduce only load_symbols' "
            "symbol extraction against the genuine July 10 rows."
        )

    return {
        "expected_193_proven_in_assertion": expected_193_proven,
        "load_symbols_date_sensitive": load_symbols_filters_date,
        "request_rows_path_referenced": request_rows_path_referenced,
        "static_existing_file_dependency_count": len(static_existing_files),
        "historical_rows_symbol_count": hist_rows["symbol_count"],
        "recommended_repair": recommended,
        "interpretation": interpretation,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v181_summary": repo / V181_SUMMARY_REL,
        "v182_summary": repo / V182_SUMMARY_REL,
        "v179_summary": repo / V179_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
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

    v181 = read_json(required["v181_summary"])
    if v181.get("decision") != "EXACT_V1180_HISTORICAL_FAILURE_ATTRIBUTED":
        raise RuntimeError("v1.0.181 did not establish exact failure")
    if v181.get("exception_message") != "current symbol count 0 != 193":
        raise RuntimeError(
            f"unexpected v1.0.181 exception: {v181.get('exception_message')}"
        )

    v182 = read_json(required["v182_summary"])
    if v182.get("decision") != "EXACT_HISTORICAL_SYMBOL_POPULATION_ASSERTION_TRACED":
        raise RuntimeError("v1.0.182 did not establish population assertion trace")

    v179 = read_json(required["v179_summary"])
    if v179.get("decision") != "20260710_REQ_SUMMARY_RECONSTRUCTION_PROVEN":
        raise RuntimeError("v1.0.179 reconstruction is not proven")

    hist_rows_path = resolve_historical_rows_from_v179(v179, repo)
    hist_rows = inspect_jsonl_symbols(hist_rows_path)

    if hist_rows["symbol_count"] != 123:
        raise RuntimeError(
            f"historical request rows no longer prove 123 symbols: {hist_rows['symbol_count']}"
        )

    if TARGET_DATE not in hist_rows["date_counts"]:
        raise RuntimeError(
            "historical request rows do not physically contain 2026-07-10"
        )

    source_path = required["source"]

    load_fn = find_function(source_path, "load_symbols")
    call_sites = find_call_sites(source_path, "load_symbols")
    population = find_population_raise(source_path)
    assignments = trace_assignments_to_names(
        source_path,
        population["function"],
        population["names"],
    )
    paths = function_static_path_candidates(load_fn, repo)
    signals = extract_function_filter_signals(load_fn["source"] or "")
    emulation = local_emulation_support(load_fn)
    classification = classify(
        load_fn,
        population,
        assignments,
        paths,
        hist_rows,
    )

    print("--- load_symbols population source trace v1.0.183 ---")
    print(f"target date:                  {TARGET_DATE}")
    print(f"historical request rows:      {hist_rows_path}")
    print(f"historical request rows count:{hist_rows['row_count']}")
    print(f"historical request symbols:   {hist_rows['symbol_count']}")
    print("v1.0.181 observed symbols:    0")
    print("accepted expectation:         193")
    print("new Stage 04a run:            NO")
    print("accepted source execution:    NO")
    print("population bypass:            NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- exact load_symbols definition ---")
    print(f"lines:                        {load_fn['line']}..{load_fn['end_line']}")
    print(load_fn["source"])
    print()

    print("--- load_symbols return statements ---")
    for rec in load_fn["returns"]:
        print(f"line={rec['line']} source={rec['source']}")
    print()

    print("--- load_symbols call sites ---")
    for rec in call_sites:
        print(
            f"line={rec['line']} function={rec['enclosing_function']} "
            f"call={rec['call_source']}"
        )
        print(f"  assignment={rec['assignment_source']}")
        print(f"  statement={rec['statement_source']}")
    print()

    print("--- exact symbol-population assertion ---")
    print(f"if line:                      {population['if_line']}..{population['if_end_line']}")
    print(f"condition:                    {population['test_source']}")
    print(f"constants:                    {population['constants']}")
    print(f"names:                        {population['names']}")
    print(f"calls:                        {population['calls']}")
    print(f"raise:                        {population['raise_source']}")
    print()

    print("--- caller operand assignments ---")
    for rec in assignments:
        print(
            f"line={rec['line']}..{rec['end_line']} "
            f"targets={rec['targets']}"
        )
        print(f"  {rec['source']}")
    print()

    print("--- load_symbols static file/path dependencies ---")
    if paths:
        for rec in paths:
            print(
                f"line={rec['line']} exists={rec['exists']} "
                f"file={rec['is_file']} dir={rec['is_dir']} "
                f"literal={rec['literal']!r}"
            )
            print(f"  resolved={rec['resolved']}")
    else:
        print("none")
    print()

    print("--- load_symbols filter signals ---")
    for key, value in signals.items():
        print(f"{key}: {value}")
    print()

    print("--- bounded emulation readiness ---")
    print(json.dumps(emulation, indent=2, sort_keys=True))
    print()

    print("--- population interpretation ---")
    print(f"expected_193_proven:          {classification['expected_193_proven_in_assertion']}")
    print(f"load_symbols_date_sensitive:  {classification['load_symbols_date_sensitive']}")
    print(f"request_rows_path_ref:        {classification['request_rows_path_referenced']}")
    print(f"interpretation:               {classification['interpretation']}")
    print(f"recommended_repair:           {classification['recommended_repair']}")
    print()

    blockers = []
    warnings = []

    if not load_fn["source"]:
        blockers.append("load_symbols_definition_not_recovered")
    if not call_sites:
        blockers.append("load_symbols_call_site_not_recovered")
    if not population["test_source"]:
        blockers.append("population_assertion_condition_not_recovered")

    ready = not blockers

    if ready:
        decision = "LOAD_SYMBOLS_AND_EXPECTED_POPULATION_SOURCE_TRACED"
        next_gate = classification["recommended_repair"]
    else:
        decision = "LOAD_SYMBOLS_POPULATION_SOURCE_TRACE_INCOMPLETE"
        next_gate = "USE_ACCEPTED_SOURCE_CONTEXT_FOR_MANUAL_LOAD_SYMBOLS_TRACE"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_load_symbols_population_source_trace",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "historical_request_rows": str(hist_rows_path),
        "historical_request_rows_inspection": hist_rows,
        "load_symbols": load_fn,
        "load_symbols_call_sites": call_sites,
        "population_assertion": population,
        "caller_assignments": assignments,
        "static_path_dependencies": paths,
        "filter_signals": signals,
        "bounded_emulation_readiness": emulation,
        "classification": classification,
    }
    evidence_path = out_dir / "load_symbols_population_source_trace_evidence_v1183.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_load_symbols_population_source_trace_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "genuine_historical_request_symbol_count": 123,
        "v1180_observed_symbol_count": 0,
        "accepted_current_expected_symbol_count": 193,
        "new_stage04a_run_used": False,
        "accepted_source_execution_used": False,
        "population_assertion_bypass_allowed": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
        "construction_mutated": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "load_symbols_population_source_trace_contract_v1183.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_load_symbols_population_source_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "historical_request_rows": str(hist_rows_path),
        "historical_request_rows_count": hist_rows["row_count"],
        "historical_request_symbol_count": hist_rows["symbol_count"],
        "v1180_observed_symbol_count": 0,
        "accepted_expected_symbol_count": 193,
        "load_symbols_line": load_fn["line"],
        "load_symbols_end_line": load_fn["end_line"],
        "load_symbols_date_sensitive": classification["load_symbols_date_sensitive"],
        "request_rows_path_referenced": classification["request_rows_path_referenced"],
        "expected_193_proven_in_assertion": classification["expected_193_proven_in_assertion"],
        "static_path_dependency_count": len(paths),
        "safe_bounded_emulation": emulation["safe_to_consider_bounded_emulation"],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "recommended_repair": classification["recommended_repair"],
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "load_symbols_population_source_trace_summary_v1183.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"historical_request_rows:      {hist_rows['row_count']}")
    print(f"historical_request_symbols:   {hist_rows['symbol_count']}")
    print(f"observed_stage04a_symbols:    0")
    print(f"accepted_expected_symbols:    193")
    print(f"load_symbols_lines:           {load_fn['line']}..{load_fn['end_line']}")
    print(f"load_symbols_date_sensitive:  {classification['load_symbols_date_sensitive']}")
    print(f"request_rows_path_ref:        {classification['request_rows_path_referenced']}")
    print(f"expected_193_proven:          {classification['expected_193_proven_in_assertion']}")
    print(f"static_path_dependencies:     {len(paths)}")
    print(f"safe_bounded_emulation:       {emulation['safe_to_consider_bounded_emulation']}")
    print(f"recommended_repair:           {classification['recommended_repair']}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
