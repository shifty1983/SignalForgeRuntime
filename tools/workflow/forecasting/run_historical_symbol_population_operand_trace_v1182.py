
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.182"
TARGET_DATE = "2026-07-10"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V181_ATTRIBUTION_REL = Path(
    "artifacts/current_run/04_historical_v1180_failure_attribution_v1181/"
    "historical_v1180_failure_attribution_v1181.json"
)
V181_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_v1180_failure_attribution_v1181/"
    "historical_v1180_failure_attribution_summary_v1181.json"
)
V179_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_req_summary_reconstruction_v1179/"
    "historical_req_summary_reconstruction_summary_v1179.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_symbol_population_operand_trace_v1182"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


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


def find_assertion_contract(source_path: Path, failure_line: int) -> dict[str, Any]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))
    parents = parent_map(tree)

    # Choose the smallest statement/call covering the attributed line.
    candidates = []
    for node in ast.walk(tree):
        start = getattr(node, "lineno", None)
        end = getattr(node, "end_lineno", None)
        if start is None or end is None or not (start <= failure_line <= end):
            continue
        if isinstance(node, (ast.Call, ast.Expr, ast.If, ast.Assert, ast.Raise)):
            candidates.append(node)

    if not candidates:
        raise RuntimeError(f"no assertion statement found at line {failure_line}")

    candidates.sort(
        key=lambda n: (
            getattr(n, "end_lineno") - getattr(n, "lineno"),
            0 if isinstance(n, ast.Call) else 1,
        )
    )
    selected = candidates[0]

    stmt = enclosing(selected, parents, (ast.Expr, ast.If, ast.Assert, ast.Raise))
    fn = enclosing(selected, parents, (ast.FunctionDef, ast.AsyncFunctionDef))

    # Gather all names/constants participating in the smallest selected call/statement.
    names = sorted({
        n.id for n in ast.walk(selected)
        if isinstance(n, ast.Name)
    })
    constants = [
        n.value for n in ast.walk(selected)
        if isinstance(n, ast.Constant)
    ]

    return {
        "failure_line": failure_line,
        "selected_node_type": type(selected).__name__,
        "selected_source": node_source(text, selected),
        "statement_source": node_source(text, stmt),
        "function": getattr(fn, "name", None),
        "function_line": getattr(fn, "lineno", None) if fn else None,
        "function_end_line": getattr(fn, "end_lineno", None) if fn else None,
        "operand_names": names,
        "constants": constants,
    }


def assignment_targets(node: ast.AST) -> list[str]:
    raw = []
    if isinstance(node, ast.Assign):
        raw = node.targets
    elif isinstance(node, ast.AnnAssign):
        raw = [node.target]
    elif isinstance(node, ast.NamedExpr):
        raw = [node.target]

    out = []
    for target in raw:
        try:
            out.append(ast.unparse(target))
        except Exception:
            pass
    return out


def trace_assignments(
    source_path: Path,
    function_name: str | None,
    operand_names: list[str],
) -> list[dict[str, Any]]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))

    scope: ast.AST = tree
    if function_name:
        matches = [
            n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == function_name
        ]
        if matches:
            scope = matches[0]

    rows = []

    for node in ast.walk(scope):
        if not isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            continue

        targets = assignment_targets(node)
        flat = set()
        for t in targets:
            flat.add(t)
            flat.add(t.split(".")[0])
            # Also index destructuring textual names.
            for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", t):
                flat.add(token)

        if not flat.intersection(operand_names):
            continue

        rows.append({
            "line": getattr(node, "lineno", None),
            "end_line": getattr(node, "end_lineno", None),
            "targets": targets,
            "source": node_source(text, node),
        })

    return sorted(rows, key=lambda x: x["line"] or 10**9)


def trace_name_reads(source_path: Path, function_name: str | None, names: list[str]) -> list[dict[str, Any]]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))

    scope: ast.AST = tree
    if function_name:
        matches = [
            n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == function_name
        ]
        if matches:
            scope = matches[0]

    rows = []
    for node in ast.walk(scope):
        if not isinstance(node, ast.Name) or node.id not in names:
            continue
        parent_src = None
        # Find nearest expression by line containment.
        line = getattr(node, "lineno", None)
        exprs = []
        for cand in ast.walk(scope):
            if not isinstance(cand, (ast.Call, ast.Compare, ast.If, ast.Assign, ast.Expr, ast.SetComp, ast.ListComp, ast.DictComp)):
                continue
            start = getattr(cand, "lineno", None)
            end = getattr(cand, "end_lineno", None)
            if line is not None and start is not None and end is not None and start <= line <= end:
                exprs.append(cand)
        if exprs:
            exprs.sort(key=lambda n: getattr(n, "end_lineno") - getattr(n, "lineno"))
            parent_src = node_source(text, exprs[0])

        rows.append({
            "name": node.id,
            "line": line,
            "ctx": type(node.ctx).__name__,
            "expression": parent_src,
        })

    # stable dedupe
    seen = set()
    deduped = []
    for rec in sorted(rows, key=lambda x: (x["line"] or 10**9, x["name"], x["ctx"])):
        key = json.dumps(rec, sort_keys=True, default=str)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(rec)
    return deduped


def source_context(path: Path, line_no: int, radius: int = 40) -> dict[str, Any]:
    lines = read_text(path).splitlines()
    start = max(1, line_no - radius)
    end = min(len(lines), line_no + radius)
    return {
        "path": str(path),
        "line": line_no,
        "start_line": start,
        "end_line": end,
        "lines": [
            {
                "line": i,
                "text": lines[i - 1],
                "is_failure_line": i == line_no,
            }
            for i in range(start, end + 1)
        ],
    }


def classify(
    contract: dict[str, Any],
    assignments: list[dict[str, Any]],
    reads: list[dict[str, Any]],
    source: str,
) -> dict[str, Any]:
    blob = "\n".join(
        [contract.get("selected_source") or "", contract.get("statement_source") or ""]
        + [x.get("source") or "" for x in assignments]
        + [x.get("expression") or "" for x in reads]
    ).lower()

    hardcoded_193 = "193" in blob
    mentions_req_rows = any(tok in blob for tok in (
        "req_rows",
        "search_requests",
        "request_rows",
        "symbols",
    ))
    mentions_day = "day" in blob or "decision_date" in blob
    mentions_current = "current" in blob

    if hardcoded_193 and mentions_req_rows:
        recommended = "REPLACE_ONLY_CURRENT_POPULATION_INVARIANT_WITH_HISTORICAL_REQUEST_POPULATION"
        interpretation = (
            "The assertion appears to compare a request-derived symbol population "
            "against a current-only constant/invariant. Historical execution should "
            "bind that expected population to the genuine historical request (123), "
            "not the current 193."
        )
    elif hardcoded_193 and not mentions_req_rows:
        recommended = "TRACE_HARDCODED_193_TO_ITS_ACCEPTED_CURRENT_POPULATION_SOURCE"
        interpretation = (
            "A current-only 193 invariant is present, but the source of the observed "
            "symbol count is not yet proven to be the historical request rows."
        )
    elif mentions_day and mentions_req_rows:
        recommended = "REPAIR_ONLY_HISTORICAL_REQUEST_ROW_FILTER_PRODUCING_ZERO_SYMBOLS"
        interpretation = (
            "The observed zero likely comes from filtering the genuine July 10 rows "
            "with a still-current or mismatched field predicate. Repair the filter, "
            "not the expected historical population."
        )
    else:
        recommended = "TRACE_EXACT_SYMBOL_COUNT_PRODUCER_AND_EXPECTED_POPULATION_SOURCE"
        interpretation = (
            "The compact exception alone is insufficient to choose between a bad "
            "historical row filter and a current-only expected-population invariant."
        )

    return {
        "hardcoded_193_in_trace": hardcoded_193,
        "request_population_referenced": mentions_req_rows,
        "date_filter_referenced": mentions_day,
        "current_semantics_referenced": mentions_current,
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
        "v181_attribution": repo / V181_ATTRIBUTION_REL,
        "v181_summary": repo / V181_SUMMARY_REL,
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
        raise RuntimeError("v1.0.181 did not establish exact v1.0.180 failure")
    if v181.get("exception_message") != "current symbol count 0 != 193":
        raise RuntimeError(
            f"unexpected v1.0.181 exception: {v181.get('exception_message')}"
        )

    v179 = read_json(required["v179_summary"])
    if v179.get("decision") != "20260710_REQ_SUMMARY_RECONSTRUCTION_PROVEN":
        raise RuntimeError("v1.0.179 req_summary reconstruction is not proven")
    if v179.get("historical_symbols") != 123:
        raise RuntimeError(
            f"unexpected v1.0.179 historical symbol count: {v179.get('historical_symbols')}"
        )

    source_path = required["source"]
    source = read_text(source_path)
    failure_line = int(v181["failure_line"])

    contract = find_assertion_contract(source_path, failure_line)
    assignments = trace_assignments(
        source_path,
        contract["function"],
        contract["operand_names"],
    )
    reads = trace_name_reads(
        source_path,
        contract["function"],
        contract["operand_names"],
    )
    context = source_context(source_path, failure_line)
    classification = classify(contract, assignments, reads, source)

    print("--- historical symbol-population operand trace v1.0.182 ---")
    print(f"target date:                  {TARGET_DATE}")
    print("v1.0.179 historical symbols: 123")
    print("v1.0.181 failure:             current symbol count 0 != 193")
    print("new Stage 04a run:            NO")
    print("source mutation:              NO")
    print("population assertion bypass: NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- exact population assertion contract ---")
    print(f"failure line:                 {failure_line}")
    print(f"node type:                    {contract['selected_node_type']}")
    print(f"selected source:              {contract['selected_source']}")
    print(f"statement source:             {contract['statement_source']}")
    print(f"operand names:                {contract['operand_names']}")
    print(f"constants:                    {contract['constants']}")
    print()

    print("--- operand assignment trace ---")
    for rec in assignments:
        print(
            f"line={rec['line']}..{rec['end_line']} targets={rec['targets']}"
        )
        print(f"  {rec['source']}")
    print()

    print("--- operand reads / expressions ---")
    for rec in reads:
        print(
            f"line={rec['line']} name={rec['name']} ctx={rec['ctx']} "
            f"expr={rec['expression']}"
        )
    print()

    print("--- accepted producer source context ---")
    for rec in context["lines"]:
        marker = ">>" if rec["is_failure_line"] else "  "
        print(f"{marker} {rec['line']:5d}: {rec['text']}")
    print()

    print("--- population interpretation ---")
    print(f"hardcoded_193_in_trace:       {classification['hardcoded_193_in_trace']}")
    print(f"request_population_ref:       {classification['request_population_referenced']}")
    print(f"date_filter_ref:              {classification['date_filter_referenced']}")
    print(f"current_semantics_ref:        {classification['current_semantics_referenced']}")
    print(f"interpretation:               {classification['interpretation']}")
    print(f"recommended_repair:           {classification['recommended_repair']}")
    print()

    blockers = []
    warnings = []

    if not contract["selected_source"]:
        blockers.append("population_assertion_source_not_recovered")

    if not assignments:
        warnings.append("no direct assignments to assertion operand names recovered")

    ready = not blockers
    decision = (
        "EXACT_HISTORICAL_SYMBOL_POPULATION_ASSERTION_TRACED"
        if ready
        else "HISTORICAL_SYMBOL_POPULATION_ASSERTION_TRACE_INCOMPLETE"
    )
    next_gate = (
        classification["recommended_repair"]
        if ready
        else "USE_ACCEPTED_SOURCE_CONTEXT_FOR_MANUAL_SYMBOL_POPULATION_TRACE"
    )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_historical_symbol_population_operand_trace",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "v181_exception": v181.get("exception_message"),
        "v179_historical_symbol_count": v179.get("historical_symbols"),
        "assertion_contract": contract,
        "operand_assignments": assignments,
        "operand_reads": reads,
        "source_context": context,
        "classification": classification,
    }
    evidence_path = out_dir / "historical_symbol_population_operand_trace_evidence_v1182.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract_obj = {
        "artifact_type": "signalforge_historical_symbol_population_operand_trace_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "genuine_historical_request_symbol_count": 123,
        "population_assertion_bypass_allowed": False,
        "new_stage04a_run_used": False,
        "accepted_source_mutation_allowed": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
        "construction_mutated": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "historical_symbol_population_operand_trace_contract_v1182.json"
    contract_path.write_text(
        json.dumps(contract_obj, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_historical_symbol_population_operand_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "historical_request_symbol_count": 123,
        "v1180_observed_symbol_count": 0,
        "accepted_current_expected_symbol_count": 193,
        "failure_line": failure_line,
        "assertion_source": contract["selected_source"],
        "operand_names": contract["operand_names"],
        "hardcoded_193_in_trace": classification["hardcoded_193_in_trace"],
        "request_population_referenced": classification["request_population_referenced"],
        "date_filter_referenced": classification["date_filter_referenced"],
        "recommended_repair": classification["recommended_repair"],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "historical_symbol_population_operand_trace_summary_v1182.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"historical_request_symbols:   123")
    print(f"observed_stage04a_symbols:    0")
    print(f"accepted_expected_symbols:    193")
    print(f"failure_line:                 {failure_line}")
    print(f"assertion_source:             {contract['selected_source']}")
    print(f"operand_names:                {contract['operand_names']}")
    print(f"hardcoded_193_in_trace:       {classification['hardcoded_193_in_trace']}")
    print(f"request_population_ref:       {classification['request_population_referenced']}")
    print(f"date_filter_ref:              {classification['date_filter_referenced']}")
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
