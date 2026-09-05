
from __future__ import annotations

import argparse
import ast
import collections
import csv
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.202"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V1201_EVIDENCE_REL = Path(
    "artifacts/current_run/04_reconciled_raw_time_calendar_v1201/"
    "reconciled_raw_time_calendar_evidence_v1201.json"
)
V1201_SUMMARY_REL = Path(
    "artifacts/current_run/04_reconciled_raw_time_calendar_v1201/"
    "reconciled_raw_time_calendar_summary_v1201.json"
)
V1200_EVIDENCE_REL = Path(
    "artifacts/current_run/04_exact_reader_schema_trace_v1200/"
    "exact_reader_schema_trace_evidence_v1200.json"
)
V1199_EVIDENCE_REL = Path(
    "artifacts/current_run/04_exact_partition_calendar_enumerator_v1199/"
    "exact_loader_partition_calendar_evidence_v1199.json"
)
V190_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_chain_loader_extraction_trace_v1190/"
    "stage04a_chain_loader_extraction_trace_evidence_v1190.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_exact_x_xt_positional_binding_trace_v1202"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGETS = {"x", "xt"}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(v: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(v).strip().lower()).strip("_")


def node_source(source: str, node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.get_source_segment(source, node) or ast.unparse(node)
    except Exception:
        return None


def build_parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def enclosing(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
    kinds,
) -> ast.AST | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, kinds):
            return cur
    return None


def function_map(tree: ast.Module) -> dict[str, ast.AST]:
    return {
        n.name: n
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        parts = [call.func.attr]
        value = call.func.value
        while isinstance(value, ast.Attribute):
            parts.append(value.attr)
            value = value.value
        if isinstance(value, ast.Name):
            parts.append(value.id)
        return ".".join(reversed(parts))
    return None


def assigned_names(target: ast.AST) -> list[tuple[str, tuple[int, ...]]]:
    """
    Return each assigned name with its tuple/list position path.

    Example:
        x, a, (xt, b) = row
    -> x:(0,), a:(1,), xt:(2,0), b:(2,1)
    """
    out = []

    def walk(node: ast.AST, path: tuple[int, ...]):
        if isinstance(node, ast.Name):
            out.append((node.id, path))
        elif isinstance(node, (ast.Tuple, ast.List)):
            for idx, elt in enumerate(node.elts):
                walk(elt, path + (idx,))
        elif isinstance(node, ast.Starred):
            walk(node.value, path + (-1,))

    walk(target, ())
    return out


def constant_index(node: ast.AST) -> int | str | None:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, str)):
            return node.value
    if isinstance(node, ast.Index):  # py<3.9 compatibility in AST shape
        return constant_index(node.value)
    return None


def extract_rhs_binding(
    source: str,
    rhs: ast.AST,
    target_path: tuple[int, ...],
) -> dict[str, Any]:
    rec = {
        "rhs_source": node_source(source, rhs),
        "target_path": list(target_path),
        "binding_type": None,
        "base_name": None,
        "position": None,
        "key": None,
        "callee": None,
    }

    # x = row[5] / row["timestamp"]
    if isinstance(rhs, ast.Subscript):
        rec["binding_type"] = "subscript"
        rec["base_name"] = (
            rhs.value.id if isinstance(rhs.value, ast.Name)
            else node_source(source, rhs.value)
        )
        idx = constant_index(rhs.slice)
        if isinstance(idx, int):
            rec["position"] = idx
        elif isinstance(idx, str):
            rec["key"] = idx
        return rec

    # x = row.get("timestamp")
    if isinstance(rhs, ast.Call):
        rec["callee"] = call_name(rhs)
        if (
            isinstance(rhs.func, ast.Attribute)
            and rhs.func.attr == "get"
            and rhs.args
            and isinstance(rhs.args[0], ast.Constant)
            and isinstance(rhs.args[0].value, str)
        ):
            rec["binding_type"] = "mapping_get"
            rec["base_name"] = (
                rhs.func.value.id
                if isinstance(rhs.func.value, ast.Name)
                else node_source(source, rhs.func.value)
            )
            rec["key"] = rhs.args[0].value
            return rec

        rec["binding_type"] = "call_result"
        return rec

    # x, xt, ... = row
    if target_path and isinstance(rhs, ast.Name):
        rec["binding_type"] = "tuple_unpack_from_name"
        rec["base_name"] = rhs.id
        if len(target_path) == 1 and target_path[0] >= 0:
            rec["position"] = target_path[0]
        return rec

    # x, xt = func(...)
    if target_path and isinstance(rhs, ast.Call):
        rec["binding_type"] = "tuple_unpack_from_call"
        rec["callee"] = call_name(rhs)
        if len(target_path) == 1 and target_path[0] >= 0:
            rec["position"] = target_path[0]
        return rec

    # x = other_name
    if isinstance(rhs, ast.Name):
        rec["binding_type"] = "name_alias"
        rec["base_name"] = rhs.id
        return rec

    rec["binding_type"] = type(rhs).__name__
    return rec


def trace_target_bindings(
    source: str,
    tree: ast.Module,
    closure: set[str],
) -> dict[str, Any]:
    fmap = function_map(tree)
    parents = build_parent_map(tree)

    target_stores = []
    reader_assignments = []
    loop_bindings = []
    row_subscripts = []
    reader_calls = []

    reader_tokens = (
        "csv.reader",
        "csv.DictReader",
        "read_csv",
        "open",
        "split",
        "reader",
    )

    for fn_name in sorted(closure):
        fn = fmap.get(fn_name)
        if fn is None:
            continue

        # Reader creation and row indexing inventory.
        for node in ast.walk(fn):
            if isinstance(node, ast.Call):
                cname = call_name(node)
                if cname and any(tok in cname for tok in reader_tokens):
                    reader_calls.append({
                        "function": fn_name,
                        "line": getattr(node, "lineno", None),
                        "callee": cname,
                        "source": node_source(source, node),
                    })

            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and isinstance(node.value, ast.Call):
                        cname = call_name(node.value)
                        if cname and any(tok in cname for tok in reader_tokens):
                            reader_assignments.append({
                                "function": fn_name,
                                "line": getattr(node, "lineno", None),
                                "reader_variable": tgt.id,
                                "callee": cname,
                                "source": node_source(source, node),
                            })

            if isinstance(node, ast.Subscript):
                idx = constant_index(node.slice)
                if idx is not None:
                    row_subscripts.append({
                        "function": fn_name,
                        "line": getattr(node, "lineno", None),
                        "base": (
                            node.value.id if isinstance(node.value, ast.Name)
                            else node_source(source, node.value)
                        ),
                        "index_or_key": idx,
                        "source": node_source(source, node),
                    })

        # Exact x/xt Store occurrences.
        for node in ast.walk(fn):
            if not (
                isinstance(node, ast.Name)
                and isinstance(node.ctx, ast.Store)
                and node.id in TARGETS
            ):
                continue

            stmt = enclosing(node, parents, ast.stmt)
            assignment = enclosing(
                node,
                parents,
                (ast.Assign, ast.AnnAssign, ast.For, ast.AsyncFor),
            )

            rec = {
                "target": node.id,
                "function": fn_name,
                "line": getattr(node, "lineno", None),
                "statement_type": type(stmt).__name__ if stmt else None,
                "statement_source": node_source(source, stmt),
                "binding": None,
            }

            if isinstance(assignment, ast.Assign):
                # Determine which target contains this Name.
                found = False
                for tgt in assignment.targets:
                    for name, path in assigned_names(tgt):
                        if name == node.id:
                            rec["binding"] = extract_rhs_binding(
                                source,
                                assignment.value,
                                path,
                            )
                            found = True
                            break
                    if found:
                        break

            elif isinstance(assignment, ast.AnnAssign):
                if isinstance(assignment.target, ast.Name):
                    rec["binding"] = extract_rhs_binding(
                        source,
                        assignment.value,
                        (),
                    )

            elif isinstance(assignment, (ast.For, ast.AsyncFor)):
                positions = {
                    name: path
                    for name, path in assigned_names(assignment.target)
                }
                path = positions.get(node.id, ())
                rec["binding"] = {
                    "binding_type": "for_target_unpack",
                    "iter_source": node_source(source, assignment.iter),
                    "target_path": list(path),
                    "position": (
                        path[0]
                        if len(path) == 1 and path[0] >= 0
                        else None
                    ),
                }
                loop_bindings.append({
                    "function": fn_name,
                    "line": getattr(assignment, "lineno", None),
                    "target_source": node_source(source, assignment.target),
                    "iter_source": node_source(source, assignment.iter),
                    "positions": [
                        {"name": name, "path": list(path)}
                        for name, path in assigned_names(assignment.target)
                    ],
                    "source": node_source(source, assignment),
                })

            target_stores.append(rec)

    def dedupe(rows):
        seen = set()
        out = []
        for r in rows:
            key = (
                r.get("function"),
                r.get("line"),
                r.get("target"),
                r.get("source") or r.get("statement_source"),
            )
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    return {
        "target_stores": dedupe(target_stores),
        "reader_assignments": dedupe(reader_assignments),
        "reader_calls": dedupe(reader_calls),
        "loop_bindings": dedupe(loop_bindings),
        "row_subscripts": dedupe(row_subscripts),
    }


def bounded_header(path: Path) -> dict[str, Any]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
        newline="",
    ) as f:
        sample = f.read(32768)

    try:
        delimiter = csv.Sniffer().sniff(
            sample,
            delimiters=",\t|;",
        ).delimiter
    except Exception:
        counts = {d: sample.count(d) for d in [",", "\t", "|", ";"]}
        delimiter = max(counts, key=counts.get)

    first_line = sample.splitlines()[0] if sample.splitlines() else ""
    try:
        header = next(csv.reader([first_line], delimiter=delimiter))
    except Exception:
        header = []

    return {
        "path": str(path),
        "delimiter": delimiter,
        "header": header,
        "normalized_header": [nk(x) for x in header],
        "column_count": len(header),
    }


def resolved_positions(trace: dict[str, Any]) -> dict[str, Any]:
    by_target = collections.defaultdict(list)

    for rec in trace["target_stores"]:
        binding = rec.get("binding") or {}
        pos = binding.get("position")
        if isinstance(pos, int) and pos >= 0:
            by_target[rec["target"]].append({
                "position": pos,
                "binding_type": binding.get("binding_type"),
                "function": rec["function"],
                "line": rec["line"],
                "statement_source": rec["statement_source"],
                "base_name": binding.get("base_name"),
                "rhs_source": binding.get("rhs_source"),
            })

    result = {}
    for target in sorted(TARGETS):
        rows = by_target.get(target, [])
        positions = sorted({x["position"] for x in rows})
        result[target] = {
            "positions": positions,
            "unique_position": positions[0] if len(positions) == 1 else None,
            "evidence": rows,
        }

    return result


def headers_at_positions(
    header_records: list[dict[str, Any]],
    positions: dict[str, Any],
) -> dict[str, Any]:
    out = {}

    for target in sorted(TARGETS):
        pos = positions[target]["unique_position"]
        if pos is None:
            out[target] = {
                "resolved": False,
                "position": None,
                "raw_header_counts": {},
                "missing_position_file_count": len(header_records),
            }
            continue

        counts = collections.Counter()
        missing = 0
        examples = collections.defaultdict(list)

        for rec in header_records:
            header = rec["header"]
            if pos >= len(header):
                missing += 1
                continue
            raw = header[pos]
            counts[raw] += 1
            if len(examples[raw]) < 5:
                examples[raw].append(rec["path"])

        out[target] = {
            "resolved": True,
            "position": pos,
            "raw_header_counts": dict(counts),
            "raw_header_examples": dict(examples),
            "missing_position_file_count": missing,
        }

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v1201_evidence": repo / V1201_EVIDENCE_REL,
        "v1201_summary": repo / V1201_SUMMARY_REL,
        "v1200_evidence": repo / V1200_EVIDENCE_REL,
        "v1199_evidence": repo / V1199_EVIDENCE_REL,
        "v190_evidence": repo / V190_EVIDENCE_REL,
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

    s1201 = read_json(required["v1201_summary"])
    if (
        s1201.get("decision")
        != "RECONCILED_RAW_TIME_OBSERVATION_CALENDAR_BLOCKED"
    ):
        raise RuntimeError("v1.0.201 is not in the expected blocked state")

    if s1201.get("literal_raw_field_file_count") != 3:
        raise RuntimeError(
            "v1.0.201 literal raw field count changed: "
            f"{s1201.get('literal_raw_field_file_count')} != 3"
        )

    if s1201.get("header_blocked_file_count") != 51:
        raise RuntimeError(
            "v1.0.201 header-blocked file count changed: "
            f"{s1201.get('header_blocked_file_count')} != 51"
        )

    ev1200 = read_json(required["v1200_evidence"])
    candidate_files = [
        Path(p) for p in (ev1200.get("candidate_files") or [])
    ]
    if len(candidate_files) != 54:
        raise RuntimeError(f"candidate file count changed: {len(candidate_files)} != 54")

    for path in candidate_files:
        if not path.is_file():
            raise RuntimeError(f"missing loader-selected file: {path}")

    ev190 = read_json(required["v190_evidence"])
    closure = set(ev190.get("merge_symbol_closure") or [])
    if len(closure) != 9:
        raise RuntimeError(f"clean merge closure changed: {len(closure)} != 9")

    source = required["source"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source, filename=str(required["source"]))

    trace = trace_target_bindings(
        source,
        tree,
        closure,
    )
    positions = resolved_positions(trace)
    headers = [bounded_header(path) for path in candidate_files]
    mapped_headers = headers_at_positions(headers, positions)

    print("--- exact x/xt positional binding trace v1.0.202 ---")
    print("loader-selected files:        54")
    print("literal x/xt header files:    3")
    print("nonliteral header files:      51")
    print("clean merge closure:          9 functions")
    print("full file scans:              NO")
    print("header/sample scans:          BOUNDED")
    print()

    print("--- x / xt store bindings in clean loader ---")
    for rec in trace["target_stores"]:
        print(
            f"{rec['target']} "
            f"{rec['function']}:{rec['line']} "
            f"{rec['statement_source']}"
        )
        if rec.get("binding"):
            print(f"    binding={rec['binding']}")
    print()

    print("--- reader creation / loop bindings ---")
    for rec in trace["reader_assignments"]:
        print(
            f"{rec['function']}:{rec['line']} "
            f"reader={rec['reader_variable']} "
            f"callee={rec['callee']} "
            f"source={rec['source']}"
        )
    for rec in trace["loop_bindings"]:
        print(
            f"{rec['function']}:{rec['line']} "
            f"target={rec['target_source']} "
            f"iter={rec['iter_source']}"
        )
    print()

    print("--- resolved positions ---")
    for target in sorted(TARGETS):
        info = positions[target]
        print(
            f"{target}: positions={info['positions']} "
            f"unique={info['unique_position']}"
        )
        mapped = mapped_headers[target]
        if mapped["resolved"]:
            print(
                f"    raw headers @ position {mapped['position']}: "
                f"{mapped['raw_header_counts']}"
            )
            print(
                f"    files missing position: "
                f"{mapped['missing_position_file_count']}"
            )
    print()

    blockers = []
    warnings = []

    for target in sorted(TARGETS):
        if positions[target]["unique_position"] is None:
            blockers.append(
                f"{target}_positional_binding_not_uniquely_resolved"
            )
        elif mapped_headers[target]["missing_position_file_count"] != 0:
            blockers.append(
                f"{target}_position_missing_from_"
                f"{mapped_headers[target]['missing_position_file_count']}_files"
            )

    if (
        positions["x"]["unique_position"] is not None
        and positions["xt"]["unique_position"] is not None
        and positions["x"]["unique_position"]
        == positions["xt"]["unique_position"]
    ):
        blockers.append("x_and_xt_resolve_to_same_raw_position")

    ready = not blockers

    if ready:
        decision = "EXACT_X_XT_POSITIONAL_BINDING_PROVEN"
        next_gate = "DERIVE_CALENDAR_FROM_EXACT_X_XT_POSITIONS"
    else:
        decision = "EXACT_X_XT_POSITIONAL_BINDING_BLOCKED"
        next_gate = "TRACE_ONLY_X_XT_ASSIGNMENT_HELPER_ONE_LEVEL_DEEPER"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_exact_x_xt_positional_binding_trace_evidence",
        "runtime_version": VERSION,
        "candidate_file_count": len(candidate_files),
        "candidate_files": [str(p) for p in candidate_files],
        "clean_merge_closure": sorted(closure),
        "source_trace": trace,
        "resolved_positions": positions,
        "header_records": headers,
        "raw_headers_at_resolved_positions": mapped_headers,
        "full_file_scan_used": False,
        "calendar_derivation_used": False,
    }
    evidence_path = out_dir / "exact_x_xt_positional_binding_trace_evidence_v1202.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_exact_x_xt_positional_binding_trace_contract",
        "runtime_version": VERSION,
        "partition_authority": "v1.0.199 54 loader-selected files",
        "reader_schema_authority": "v1.0.200",
        "blocked_calendar_authority": "v1.0.201",
        "positional_binding_must_come_from_clean_loader_source": True,
        "header_position_guessing_allowed": False,
        "full_file_scan_allowed": False,
        "calendar_derivation_allowed_in_this_stage": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "exact_x_xt_positional_binding_trace_contract_v1202.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_exact_x_xt_positional_binding_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "x_positions": positions["x"]["positions"],
        "x_unique_position": positions["x"]["unique_position"],
        "xt_positions": positions["xt"]["positions"],
        "xt_unique_position": positions["xt"]["unique_position"],
        "x_raw_header_counts": mapped_headers["x"].get("raw_header_counts", {}),
        "xt_raw_header_counts": mapped_headers["xt"].get("raw_header_counts", {}),
        "reader_assignment_count": len(trace["reader_assignments"]),
        "loop_binding_count": len(trace["loop_bindings"]),
        "target_store_count": len(trace["target_stores"]),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "exact_x_xt_positional_binding_trace_summary_v1202.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"x_positions:                  {summary['x_positions']}")
    print(f"x_unique_position:            {summary['x_unique_position']}")
    print(f"xt_positions:                 {summary['xt_positions']}")
    print(f"xt_unique_position:           {summary['xt_unique_position']}")
    print(f"x_raw_header_counts:          {summary['x_raw_header_counts']}")
    print(f"xt_raw_header_counts:         {summary['xt_raw_header_counts']}")
    print(f"reader_assignments:           {summary['reader_assignment_count']}")
    print(f"loop_bindings:                {summary['loop_binding_count']}")
    print(f"target_stores:                {summary['target_store_count']}")
    print(f"warning_count:                {len(warnings)}")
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
