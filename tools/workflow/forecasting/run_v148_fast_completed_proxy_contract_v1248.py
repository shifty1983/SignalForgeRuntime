
from __future__ import annotations

import argparse
import ast
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.248"

V1247_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_completed_indirect_usage_trace_v1247/"
    "v148_completed_indirect_usage_trace_evidence_v1247.json"
)
V1247_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_completed_indirect_usage_trace_v1247/"
    "v148_completed_indirect_usage_trace_summary_v1247.json"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_fast_completed_proxy_contract_v1248"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def source_segment(source: str, node: ast.AST) -> str:
    try:
        return ast.get_source_segment(source, node) or ast.unparse(node)
    except Exception:
        return ""


def parent_map(root: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for node in ast.walk(root):
        for child in ast.iter_child_nodes(node):
            out[child] = node
    return out


def containing_function(
    tree: ast.AST,
    lineno: int,
) -> ast.FunctionDef | None:
    matches = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        end = getattr(node, "end_lineno", node.lineno)
        if node.lineno <= lineno <= end:
            matches.append(node)

    if not matches:
        return None

    matches.sort(
        key=lambda n: (
            getattr(n, "end_lineno", n.lineno) - n.lineno,
            n.lineno,
        )
    )
    return matches[0]


def classify_use_from_source(use_type: str, parent_source: str | None) -> dict[str, Any]:
    parent_source = parent_source or ""
    lower = parent_source.lower()

    required_ops = set()
    semantics = []

    if use_type == "passed_to_summarize":
        required_ops.add("summary_token")
        semantics.append("must be consumable by patched _summarize")

    elif use_type == "iteration":
        required_ops.add("__iter__")
        semantics.append("iterate eligible history rows in accepted order")

    elif use_type == "subscript":
        required_ops.add("__getitem__")
        semantics.append("support observed indexing/slicing semantics")

    elif use_type in {"truth_test_not", "if_condition", "boolean_expression"}:
        required_ops.add("__bool__")
        semantics.append("truthiness must equal bool(original_completed_rows)")

    elif use_type.startswith("passed_to_call:"):
        fn = use_type.split(":", 1)[1]

        if fn == "len" or "len(" in lower:
            required_ops.add("__len__")
            semantics.append("length must equal eligible prefix row count")
        elif fn in {"list", "tuple"}:
            required_ops.add("__iter__")
            required_ops.add("__len__")
            semantics.append(f"must support conversion via {fn}(proxy)")
        else:
            required_ops.add(f"call_contract:{fn}")
            semantics.append(
                f"exact downstream call {fn}(completed_result) must be preserved"
            )

    elif use_type == "comparison":
        required_ops.add("comparison_contract")
        semantics.append("match observed comparison semantics")

    elif use_type.startswith("attribute:"):
        attr = use_type.split(":", 1)[1]
        required_ops.add(f"attribute:{attr}")
        semantics.append(f"expose observed attribute {attr}")

    elif use_type == "returned":
        required_ops.add("escape_contract")
        semantics.append("proxy escapes helper; inspect all downstream consumers")

    else:
        required_ops.add(f"unclassified:{use_type}")
        semantics.append("requires exact use-site inspection")

    return {
        "use_type": use_type,
        "parent_source": parent_source,
        "required_ops": sorted(required_ops),
        "semantics": semantics,
    }


def extract_unsafe_contract(ev1247: dict[str, Any]) -> list[dict[str, Any]]:
    unsafe = (
        (ev1247.get("classification") or {}).get("unsafe")
        or []
    )

    out = []

    for rec in unsafe:
        reason = str(rec.get("reason", ""))
        use = rec.get("use") or {}
        call = rec.get("call") or {}

        use_type = use.get("use_type")
        parent_source = use.get("parent_source")

        if not use_type:
            # Fall back to reason encoding:
            marker = "assigned_name_non_summarize_use:"
            if marker in reason:
                tail = reason.split(marker, 1)[1]
                parts = tail.split(":", 1)
                if len(parts) == 2:
                    use_type = parts[1]

        classified = classify_use_from_source(
            str(use_type),
            parent_source,
        )

        out.append({
            "file": rec.get("file"),
            "completed_call_line": rec.get("line"),
            "reason": reason,
            "completed_call_source": call.get("call_source"),
            "function": call.get("function"),
            "assigned_names": call.get("assigned_names"),
            "unsafe_use": use,
            "classified_contract": classified,
        })

    return out


def inspect_exact_function_sources(
    core_path: Path,
    unsafe_contracts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    source = core_path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source)

    wanted = {
        (
            rec.get("function"),
            rec.get("completed_call_line"),
        )
        for rec in unsafe_contracts
        if rec.get("function")
    }

    out = []
    seen = set()

    for fn_name, line in sorted(wanted):
        fn = containing_function(tree, int(line))
        if fn is None:
            continue

        key = (
            fn.name,
            fn.lineno,
        )
        if key in seen:
            continue
        seen.add(key)

        out.append({
            "function": fn.name,
            "line": fn.lineno,
            "end_line": getattr(fn, "end_lineno", fn.lineno),
            "source": source_segment(source, fn),
        })

    return out


def derive_proxy_contract(
    unsafe_contracts: list[dict[str, Any]],
) -> dict[str, Any]:
    required_ops = {"summary_token"}
    per_use = []

    for rec in unsafe_contracts:
        classified = rec["classified_contract"]
        required_ops.update(
            classified.get("required_ops") or []
        )
        per_use.append(classified)

    # Minimal proxy design:
    # - store kind/key/as_of + reference to history store
    # - do NOT materialize prefix
    # - __len__ can use bisect stop O(log n)
    # - __bool__ can derive from len
    # - __iter__/__getitem__ only if actually required; they may expose rows
    #   lazily from mapping up to stop, but should be avoided if not required.
    ops = sorted(required_ops)

    requires_row_exposure = any(
        op in {
            "__iter__",
            "__getitem__",
            "escape_contract",
        }
        or op.startswith("attribute:")
        or op.startswith("call_contract:")
        or op == "comparison_contract"
        for op in ops
    )

    cheap_only = all(
        op in {
            "summary_token",
            "__len__",
            "__bool__",
        }
        for op in ops
    )

    return {
        "required_operations": ops,
        "cheap_metadata_only_proxy_possible": cheap_only,
        "requires_row_exposure": requires_row_exposure,
        "recommended_proxy_state": [
            "store reference",
            "kind",
            "key",
            "as_of",
            "precomputed bisect stop",
        ],
        "recommended_operation_implementations": {
            "summary_token": (
                "patched _summarize detects proxy and uses corrected rolling summary"
            ),
            "__len__": (
                "return precomputed bisect stop; do not slice/materialize rows"
            ),
            "__bool__": (
                "return stop > 0"
            ),
            "__iter__": (
                "only if required: iter(mapping[key][:stop]) or index-yield lazily"
            ),
            "__getitem__": (
                "only if required: delegate index/slice against mapping[key] bounded to stop"
            ),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1247_evidence": repo / V1247_EVIDENCE_REL,
        "v1247_summary": repo / V1247_SUMMARY_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(
        required["workflow"]
    )

    if (
        wf.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free
        / (1024 ** 3)
    )

    if (
        free_gib - DISK_RESERVE_GIB
        < DISK_FLOOR_GIB
    ):
        raise RuntimeError(
            "disk safety floor failed"
        )

    s1247 = read_json(
        required["v1247_summary"]
    )
    ev1247 = read_json(
        required["v1247_evidence"]
    )

    if (
        s1247.get("decision")
        != "V148_COMPLETED_INDIRECT_USAGE_NOT_SUMMARY_ONLY"
    ):
        raise RuntimeError(
            "v1.0.247 is not in expected proxy-design state"
        )

    if (
        s1247.get("unsafe_call_count")
        != 3
    ):
        raise RuntimeError(
            f"expected exactly three unsafe consumers; "
            f"found {s1247.get('unsafe_call_count')}"
        )

    print(
        "--- v1.4.8 fast completed-proxy contract v1.0.248 ---"
    )
    print(
        "Forecast replay:              NO"
    )
    print(
        "history read:                 NO"
    )
    print(
        "model load:                   NO"
    )
    print(
        "source mutation:              NO"
    )
    print(
        "unsafe downstream uses:       3"
    )
    print()

    unsafe_contracts = extract_unsafe_contract(
        ev1247
    )

    print(
        "--- exact unsafe consumer contracts ---"
    )

    for i, rec in enumerate(
        unsafe_contracts,
        1,
    ):
        print(
            f"[{i}] line={rec['completed_call_line']} "
            f"function={rec['function']}"
        )
        print(
            f"  completed: {rec['completed_call_source']}"
        )
        print(
            f"  use_type:  "
            f"{rec['classified_contract']['use_type']}"
        )
        print(
            f"  use:       "
            f"{rec['classified_contract']['parent_source']}"
        )
        print(
            f"  required:  "
            f"{rec['classified_contract']['required_ops']}"
        )
    print()

    function_sources = (
        inspect_exact_function_sources(
            required["core"],
            unsafe_contracts,
        )
    )

    print(
        "--- containing accepted function sources ---"
    )
    for rec in function_sources:
        print(
            f"--- {rec['function']} "
            f"lines {rec['line']}-{rec['end_line']} ---"
        )
        print(
            rec["source"]
        )
        print()

    proxy_contract = (
        derive_proxy_contract(
            unsafe_contracts
        )
    )

    print(
        "--- minimal fast proxy design ---"
    )
    print(
        json.dumps(
            proxy_contract,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )
    print()

    blockers = []
    warnings = []

    if len(
        unsafe_contracts
    ) != 3:
        blockers.append(
            f"expected_three_unsafe_contracts:{len(unsafe_contracts)}"
        )

    unclassified_ops = [
        op
        for op in proxy_contract[
            "required_operations"
        ]
        if (
            op.startswith("unclassified:")
            or op.startswith("call_contract:")
            or op == "comparison_contract"
            or op == "escape_contract"
            or op.startswith("attribute:")
        )
    ]

    if unclassified_ops:
        blockers.append(
            "minimal_proxy_contract_contains_unbounded_operation:"
            + ",".join(
                unclassified_ops
            )
        )

    ready = not blockers

    if ready:
        decision = (
            "V148_MINIMAL_COMPLETED_PROXY_CONTRACT_PROVEN"
        )
        next_gate = (
            "BUILD_JULY10_FAST_HISTORY_FORECAST_CANARY_WITH_MINIMAL_PROXY"
        )
    else:
        decision = (
            "V148_MINIMAL_COMPLETED_PROXY_CONTRACT_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_UNBOUNDED_COMPLETED_RESULT_CONSUMER"
        )

    out_dir = (
        repo
        / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_fast_completed_proxy_contract_evidence"
        ),
        "runtime_version": VERSION,
        "unsafe_contracts": unsafe_contracts,
        "containing_function_sources": function_sources,
        "proxy_contract": proxy_contract,
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_fast_completed_proxy_contract_evidence_v1248.json"
    )

    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_fast_completed_proxy_contract_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "unsafe_consumer_count": len(
            unsafe_contracts
        ),
        "required_operations": (
            proxy_contract[
                "required_operations"
            ]
        ),
        "cheap_metadata_only_proxy_possible": (
            proxy_contract[
                "cheap_metadata_only_proxy_possible"
            ]
        ),
        "requires_row_exposure": (
            proxy_contract[
                "requires_row_exposure"
            ]
        ),
        "full_history_materialization_authorized": False,
        "warning_count": len(
            warnings
        ),
        "warnings": warnings,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(
            evidence_path
        ),
    }

    summary_path = (
        out_dir
        / "v148_fast_completed_proxy_contract_summary_v1248.json"
    )

    write_json(
        summary_path,
        summary,
    )

    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{decision}"
    )
    print(
        f"unsafe_consumer_count:        "
        f"{len(unsafe_contracts)}"
    )
    print(
        f"required_operations:          "
        f"{proxy_contract['required_operations']}"
    )
    print(
        f"cheap_metadata_only_proxy:    "
        f"{proxy_contract['cheap_metadata_only_proxy_possible']}"
    )
    print(
        f"requires_row_exposure:        "
        f"{proxy_contract['requires_row_exposure']}"
    )
    print(
        "Forecast replay used:         False"
    )
    print(
        "history read used:            False"
    )
    print(
        "full_history_authorized:      False"
    )
    print(
        f"warning_count:                "
        f"{len(warnings)}"
    )
    for warning in warnings:
        print(
            f"  WARNING: {warning}"
        )
    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )
    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )
    print(
        f"next_gate:                    "
        f"{next_gate}"
    )
    print(
        f"evidence:                     "
        f"{evidence_path}"
    )
    print(
        f"summary:                      "
        f"{summary_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
