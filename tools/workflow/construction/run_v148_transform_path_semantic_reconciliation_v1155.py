
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.155"
DAY = "2026-08-27"

V148_CALLS_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_output_transform_calls_v1148.jsonl"
)
V148_OUTPUT_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_output_path_ast_events_v1148.jsonl"
)
V148_SUMMARY_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_inverse_transform_provenance_closure_summary_v1148.json"
)
V154_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_structured_schema_interpretation_v1154/"
    "exact_structured_schema_interpretation_summary_v1154.json"
)
V154_EVIDENCE_REL = Path(
    "artifacts/current_run/04_exact_structured_schema_interpretation_v1154/"
    "exact_structured_schema_interpretation_evidence_v1154.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_transform_path_semantic_reconciliation_v1155"
)

FIELDS = {
    "skew_forecast": ("skew_forecast", "forward_skew", "skew"),
    "term_structure_forecast": (
        "term_structure_forecast",
        "forward_term_structure",
        "term_structure",
        "term",
    ),
}

TRANSFORM_METHODS = {
    "inverse_transform",
    "transform",
    "fit_transform",
    "standardize",
    "normalize",
    "denormalize",
    "destandardize",
}

MAX_BACKWARD_HOPS = 8
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected object")
            rows.append(obj)
    return rows


def norm(v: Any) -> str:
    return str(v).strip().lower()


def field_aliases(field: str) -> tuple[str, ...]:
    return FIELDS[field]


def field_in_text(text: str, field: str) -> bool:
    low = str(text).lower()
    return any(alias.lower() in low for alias in field_aliases(field))


def names_in_expr(node: ast.AST | None) -> set[str]:
    if node is None:
        return set()
    out = set()
    for x in ast.walk(node):
        if isinstance(x, ast.Name):
            out.add(x.id)
    return out


def attrs_in_expr(node: ast.AST | None) -> set[str]:
    if node is None:
        return set()
    out = set()
    for x in ast.walk(node):
        if isinstance(x, ast.Attribute):
            try:
                out.add(ast.unparse(x))
            except Exception:
                out.add(x.attr)
    return out


def call_descriptors(node: ast.AST | None) -> list[dict[str, Any]]:
    if node is None:
        return []
    rows = []
    for x in ast.walk(node):
        if not isinstance(x, ast.Call):
            continue
        try:
            call_src = ast.unparse(x)
        except Exception:
            call_src = "<unparse_failed>"
        method = None
        receiver = None
        if isinstance(x.func, ast.Attribute):
            method = x.func.attr
            try:
                receiver = ast.unparse(x.func.value)
            except Exception:
                receiver = None
        elif isinstance(x.func, ast.Name):
            method = x.func.id
        rows.append({
            "call_source": call_src,
            "method": method,
            "receiver": receiver,
            "is_transform_method": method in TRANSFORM_METHODS,
            "is_inverse_transform": method == "inverse_transform",
            "argument_names": sorted(
                {
                    n
                    for arg in list(x.args) + [kw.value for kw in x.keywords]
                    for n in names_in_expr(arg)
                }
            ),
        })
    return rows


def assignment_targets(node: ast.AST) -> list[str]:
    targets = []
    raw_targets = []

    if isinstance(node, ast.Assign):
        raw_targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        raw_targets = [node.target]
    elif isinstance(node, ast.NamedExpr):
        raw_targets = [node.target]

    for t in raw_targets:
        try:
            targets.append(ast.unparse(t))
        except Exception:
            if isinstance(t, ast.Name):
                targets.append(t.id)
    return targets


def assignment_value(node: ast.AST) -> ast.AST | None:
    if isinstance(node, ast.Assign):
        return node.value
    if isinstance(node, ast.AnnAssign):
        return node.value
    if isinstance(node, ast.NamedExpr):
        return node.value
    return None


def target_mentions_field(target: str, field: str) -> bool:
    low = target.lower()
    for alias in field_aliases(field):
        a = alias.lower()
        if low == a:
            return True
        if f"['{a}']" in low or f'["{a}"]' in low:
            return True
        if low.endswith("." + a):
            return True
    return False


def source_files_from_v148(
    calls: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
) -> list[str]:
    vals = []
    seen = set()
    for rec in calls + outputs:
        rel = rec.get("relative")
        if not rel or not str(rel).lower().endswith(".py"):
            continue
        rel = str(rel).replace("\\", "/")
        if rel.lower() in seen:
            continue
        seen.add(rel.lower())
        vals.append(rel)
    return vals


def functions_of_interest(
    tree: ast.AST,
    source_rel: str,
    calls: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
) -> set[str]:
    names = set()
    for rec in calls + outputs:
        if str(rec.get("relative") or "").replace("\\", "/") != source_rel:
            continue
        fn = rec.get("function")
        if fn:
            names.add(str(fn))

    # If v148 did not preserve a function name, include functions that mention
    # either surface field.
    if not names:
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            try:
                src = ast.unparse(node)
            except Exception:
                continue
            if any(field_in_text(src, f) for f in FIELDS):
                names.add(node.name)

    return names


def collect_function_assignments(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[dict[str, Any]]:
    rows = []
    seq = 0

    for node in ast.walk(fn):
        if not isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            continue
        value = assignment_value(node)
        targets = assignment_targets(node)
        if not targets:
            continue

        try:
            value_src = ast.unparse(value) if value is not None else None
        except Exception:
            value_src = None

        rows.append({
            "seq": seq,
            "line_number": getattr(node, "lineno", None),
            "end_line_number": getattr(node, "end_lineno", None),
            "targets": targets,
            "value_source": value_src,
            "value_names": sorted(names_in_expr(value)),
            "value_attrs": sorted(attrs_in_expr(value)),
            "calls": call_descriptors(value),
            "node": node,
            "value_node": value,
        })
        seq += 1

    rows.sort(key=lambda x: (
        x["line_number"] if x["line_number"] is not None else 10**9,
        x["seq"],
    ))
    return rows


def assignment_index(assignments: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    idx = defaultdict(list)
    for rec in assignments:
        for target in rec["targets"]:
            # Index exact target and simple terminal name.
            idx[target].append(rec)
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", target):
                idx[target].append(rec)
    return idx


def latest_assignment_before(
    assignments: list[dict[str, Any]],
    name: str,
    before_line: int | None,
) -> dict[str, Any] | None:
    candidates = []
    for rec in assignments:
        if name not in rec["targets"]:
            continue
        line = rec.get("line_number")
        if before_line is None or line is None or line <= before_line:
            candidates.append(rec)
    if not candidates:
        return None
    return sorted(
        candidates,
        key=lambda x: (
            x["line_number"] if x["line_number"] is not None else -1,
            x["seq"],
        )
    )[-1]


def trace_from_output_assignment(
    field: str,
    output_rec: dict[str, Any],
    assignments: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Trace only simple local-name dependencies backwards.

    This deliberately does not infer dataflow through arbitrary method side
    effects or containers. It answers the narrow question: is an
    inverse_transform call explicitly on the RHS ancestry of the surface
    output assignment?
    """
    visited = set()
    queue = []
    lineage = []

    start_line = output_rec.get("line_number")
    for name in output_rec.get("value_names") or []:
        queue.append((name, start_line, 1, f"output:{field}"))

    # Include transform calls directly on the output RHS.
    direct_calls = output_rec.get("calls") or []
    inverse_calls = [
        {
            **c,
            "line_number": output_rec.get("line_number"),
            "hop": 0,
            "via": f"direct_output_rhs:{field}",
        }
        for c in direct_calls if c.get("is_inverse_transform")
    ]
    transform_calls = [
        {
            **c,
            "line_number": output_rec.get("line_number"),
            "hop": 0,
            "via": f"direct_output_rhs:{field}",
        }
        for c in direct_calls if c.get("is_transform_method")
    ]

    while queue:
        name, before_line, hop, via = queue.pop(0)
        if hop > MAX_BACKWARD_HOPS:
            continue
        key = (name, before_line)
        if key in visited:
            continue
        visited.add(key)

        rec = latest_assignment_before(assignments, name, before_line)
        if rec is None:
            continue

        lineage_entry = {
            "symbol": name,
            "hop": hop,
            "via": via,
            "line_number": rec.get("line_number"),
            "targets": rec.get("targets"),
            "value_source": rec.get("value_source"),
            "value_names": rec.get("value_names"),
            "calls": rec.get("calls"),
        }
        lineage.append(lineage_entry)

        for c in rec.get("calls") or []:
            if c.get("is_transform_method"):
                transform_calls.append({
                    **c,
                    "line_number": rec.get("line_number"),
                    "hop": hop,
                    "via": name,
                })
            if c.get("is_inverse_transform"):
                inverse_calls.append({
                    **c,
                    "line_number": rec.get("line_number"),
                    "hop": hop,
                    "via": name,
                })

        for dep in rec.get("value_names") or []:
            queue.append((dep, rec.get("line_number"), hop + 1, name))

    return {
        "field": field,
        "output_assignment": {
            k: v for k, v in output_rec.items()
            if k not in {"node", "value_node"}
        },
        "lineage": lineage,
        "transform_calls_on_lineage": transform_calls,
        "inverse_transform_calls_on_lineage": inverse_calls,
        "inverse_transform_proven_on_output_lineage": bool(inverse_calls),
    }


def inspect_function(
    source_rel: str,
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
) -> dict[str, Any]:
    assignments = collect_function_assignments(fn)
    field_results = {}

    for field in FIELDS:
        outputs = []
        for rec in assignments:
            if any(target_mentions_field(t, field) for t in rec["targets"]):
                outputs.append(rec)

        traces = [
            trace_from_output_assignment(field, rec, assignments)
            for rec in outputs
        ]

        field_results[field] = {
            "output_assignment_count": len(outputs),
            "traces": traces,
            "any_inverse_transform_on_output_lineage": any(
                t["inverse_transform_proven_on_output_lineage"]
                for t in traces
            ),
        }

    # Also inventory every transform call in the function, regardless of
    # whether it feeds the surface outputs.
    all_transform_calls = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        desc = call_descriptors(node)
        if not desc:
            continue
        d = desc[0]
        if d.get("is_transform_method"):
            d = {
                **d,
                "line_number": getattr(node, "lineno", None),
            }
            all_transform_calls.append(d)

    try:
        fn_src = ast.unparse(fn)
    except Exception:
        fn_src = None

    return {
        "source_relative": source_rel,
        "function": fn.name,
        "line_number": getattr(fn, "lineno", None),
        "end_line_number": getattr(fn, "end_lineno", None),
        "field_results": field_results,
        "all_transform_calls_in_function": all_transform_calls,
        "function_source": fn_src,
    }


def classify_field_across_functions(
    field: str,
    function_reports: list[dict[str, Any]],
) -> dict[str, Any]:
    traces = []
    all_transform_calls = []

    for fr in function_reports:
        fres = (fr.get("field_results") or {}).get(field) or {}
        for t in fres.get("traces") or []:
            traces.append({
                **t,
                "source_relative": fr["source_relative"],
                "function": fr["function"],
            })
        for c in fr.get("all_transform_calls_in_function") or []:
            all_transform_calls.append({
                **c,
                "source_relative": fr["source_relative"],
                "function": fr["function"],
            })

    lineage_inverse = [
        t for t in traces
        if t["inverse_transform_proven_on_output_lineage"]
    ]

    co_located_inverse = [
        c for c in all_transform_calls
        if c.get("is_inverse_transform")
    ]

    if lineage_inverse:
        status = "inverse_transform_explicitly_on_surface_output_lineage"
        interpretation = (
            "v1.0.148 recoverable transform path is semantically confirmed; "
            "recover the exact inverse_transform receiver/provenance rather than "
            "the metadata artifact selected by v1.0.149"
        )
        next_action = "TRACE_EXACT_INVERSE_TRANSFORM_RECEIVER_TO_PHYSICAL_PARAMETER_SOURCE"
    elif co_located_inverse:
        status = "inverse_transform_co_located_but_not_on_surface_output_lineage"
        interpretation = (
            "v1.0.148 over-attributed a co-located inverse_transform call to the "
            "surface outputs; no physical inverse transform is proven for this field"
        )
        next_action = "RECLASSIFY_V148_AS_FALSE_POSITIVE_FOR_THIS_FIELD"
    else:
        status = "no_inverse_transform_in_referenced_surface_output_functions"
        interpretation = (
            "v1.0.148 transform-path conclusion is unsupported for this field; "
            "the metadata-only artifact should not be treated as a scaler source"
        )
        next_action = "RECLASSIFY_V148_AS_FALSE_POSITIVE_FOR_THIS_FIELD"

    receivers = []
    seen = set()
    for t in lineage_inverse:
        for c in t["inverse_transform_calls_on_lineage"]:
            recv = c.get("receiver")
            if recv and recv not in seen:
                seen.add(recv)
                receivers.append({
                    "receiver": recv,
                    "call_source": c.get("call_source"),
                    "source_relative": t["source_relative"],
                    "function": t["function"],
                    "line_number": c.get("line_number"),
                    "hop": c.get("hop"),
                    "via": c.get("via"),
                })

    return {
        "field": field,
        "status": status,
        "interpretation": interpretation,
        "next_action": next_action,
        "output_trace_count": len(traces),
        "lineage_inverse_transform_trace_count": len(lineage_inverse),
        "co_located_inverse_transform_call_count": len(co_located_inverse),
        "inverse_transform_receivers": receivers,
        "traces": traces,
        "all_inverse_transform_calls_in_referenced_functions": co_located_inverse,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v148_calls": repo / V148_CALLS_REL,
        "v148_outputs": repo / V148_OUTPUT_REL,
        "v148_summary": repo / V148_SUMMARY_REL,
        "v154_summary": repo / V154_SUMMARY_REL,
        "v154_evidence": repo / V154_EVIDENCE_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    summary148 = read_json(required["v148_summary"])
    if summary148.get("decision") != "FROZEN_V148_OUTPUT_TRANSFORM_PATH_RECOVERABLE":
        raise RuntimeError("v1.0.148 did not claim a recoverable transform path")

    summary154 = read_json(required["v154_summary"])
    if summary154.get("decision") != "EXACT_SCHEMA_IS_NOT_A_PHYSICAL_SCALER_PARAMETER_SOURCE":
        raise RuntimeError("v1.0.154 did not establish metadata-only/nonphysical scaler source")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    calls = read_jsonl(required["v148_calls"])
    outputs = read_jsonl(required["v148_outputs"])
    evidence154 = read_json(required["v154_evidence"])

    source_rels = source_files_from_v148(calls, outputs)
    if not source_rels:
        raise RuntimeError("v1.0.148 contains no Python source references")

    print("--- v1.0.148 transform-path semantic reconciliation v1.0.155 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("v1.0.148 prior claim:        OUTPUT TRANSFORM PATH RECOVERABLE")
    print("v1.0.154 finding:            SELECTED ARTIFACT NOT PHYSICAL PARAM SOURCE")
    print("source search:               NONE")
    print("scope:                       exact v1.0.148 referenced Python files/functions")
    print("dataflow criterion:          inverse_transform must be on RHS ancestry")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    function_reports = []

    for rel in source_rels:
        path = repo / rel
        if not path.is_file():
            raise RuntimeError(f"v1.0.148 referenced source missing: {path}")

        text = path.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = ast.parse(text, filename=str(path))
        except SyntaxError as exc:
            raise RuntimeError(f"cannot parse v1.0.148 referenced source {path}: {exc}")

        fn_names = functions_of_interest(tree, rel, calls, outputs)

        print(f"--- source {rel} ---")
        print(f"functions of interest:        {sorted(fn_names)}")

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name not in fn_names:
                continue

            report = inspect_function(rel, node)
            function_reports.append(report)

            print(f"function:                     {node.name}")
            print(f"lines:                        {report['line_number']}..{report['end_line_number']}")
            print(f"transform calls in function:  {len(report['all_transform_calls_in_function'])}")
            for c in report["all_transform_calls_in_function"]:
                print(
                    f"  TRANSFORM line={c.get('line_number')} "
                    f"method={c.get('method')} receiver={c.get('receiver')} "
                    f"call={c.get('call_source')}"
                )

            for field in FIELDS:
                fr = report["field_results"][field]
                print(
                    f"  {field}: outputs={fr['output_assignment_count']} "
                    f"inverse_on_lineage={fr['any_inverse_transform_on_output_lineage']}"
                )
                for trace in fr["traces"]:
                    oa = trace["output_assignment"]
                    print(
                        f"    OUTPUT line={oa.get('line_number')} "
                        f"targets={oa.get('targets')} rhs={oa.get('value_source')}"
                    )
                    for inv in trace["inverse_transform_calls_on_lineage"]:
                        print(
                            f"      LINEAGE INVERSE hop={inv.get('hop')} "
                            f"line={inv.get('line_number')} receiver={inv.get('receiver')} "
                            f"call={inv.get('call_source')}"
                        )
        print()

    field_results = {
        field: classify_field_across_functions(field, function_reports)
        for field in FIELDS
    }

    print("--- reconciled field conclusions ---")
    for field, result in field_results.items():
        print(f"{field}:")
        print(f"  status:                     {result['status']}")
        print(f"  output traces:              {result['output_trace_count']}")
        print(f"  lineage inverse traces:     {result['lineage_inverse_transform_trace_count']}")
        print(f"  co-located inverse calls:   {result['co_located_inverse_transform_call_count']}")
        print(f"  next action:                {result['next_action']}")
        print(f"  interpretation:             {result['interpretation']}")
        for recv in result["inverse_transform_receivers"]:
            print(
                f"    RECEIVER {recv['receiver']} "
                f"{recv['source_relative']}:{recv['line_number']} "
                f"call={recv['call_source']}"
            )
        print()

    statuses = {field_results[f]["status"] for f in FIELDS}

    both_lineage = all(
        field_results[f]["status"]
        == "inverse_transform_explicitly_on_surface_output_lineage"
        for f in FIELDS
    )
    neither_lineage = all(
        field_results[f]["status"]
        != "inverse_transform_explicitly_on_surface_output_lineage"
        for f in FIELDS
    )

    if both_lineage:
        decision = "V148_SURFACE_OUTPUT_INVERSE_TRANSFORM_LINEAGE_CONFIRMED"
        next_gate = "TRACE_EXACT_INVERSE_TRANSFORM_RECEIVERS_TO_PARAMETER_SOURCE"
        ready = True
    elif neither_lineage:
        decision = "V148_RECOVERABLE_TRANSFORM_PATH_WAS_FALSE_POSITIVE_FOR_SURFACE_OUTPUTS"
        next_gate = "RECLASSIFY_SKEW_TERM_AS_NONPHYSICAL_FORECAST_FACTORS_FOR_V148"
        ready = True
    else:
        decision = "V148_SURFACE_TRANSFORM_LINEAGE_MIXED_BY_FIELD"
        next_gate = "HANDLE_SKEW_TERM_TRANSFORM_LINEAGE_SEPARATELY"
        ready = True

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    function_path = out_dir / "v148_referenced_function_dataflow_v1155.json"
    function_path.write_text(
        json.dumps(function_reports, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    field_path = out_dir / "v148_surface_transform_lineage_reconciliation_v1155.json"
    field_path.write_text(
        json.dumps(field_results, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_v148_surface_transform_path_semantic_reconciliation",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": field_results,
        "v148_prior_decision": summary148.get("decision"),
        "v154_prior_decision": summary154.get("decision"),
        "dataflow_contract": {
            "inverse_transform_counts_as_surface_output_transform_only_if_on_rhs_ancestry": True,
            "co_location_in_same_function_is_not_sufficient": True,
            "metadata_transform_vocabulary_is_not_sufficient": True,
        },
        "surface_binding_authorized": False,
        "surface_formula_applied": False,
        "valuation_metrics_changed": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "v148_transform_path_semantic_reconciliation_contract_v1155.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_v148_surface_transform_path_semantic_reconciliation_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": ready,
        "decision": decision,
        "skew_transform_lineage_status": field_results["skew_forecast"]["status"],
        "term_transform_lineage_status": field_results["term_structure_forecast"]["status"],
        "surface_binding_authorized": False,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": 0,
        "blockers": [],
        "next_gate": next_gate,
        "function_dataflow": str(function_path),
        "field_reconciliation": str(field_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "v148_transform_path_semantic_reconciliation_summary_v1155.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- transform lineage compact ---")
    print(f"skew lineage:                 {summary['skew_transform_lineage_status']}")
    print(f"term lineage:                 {summary['term_transform_lineage_status']}")
    print("surface binding authorized:   False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print("is_ready:                     True")
    print(f"decision:                     {decision}")
    print("warning_count:                0")
    print("blocker_count:                 0")
    print(f"next_gate:                     {next_gate}")
    print(f"function dataflow:             {function_path}")
    print(f"field reconciliation:          {field_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
