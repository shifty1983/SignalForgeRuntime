
from __future__ import annotations

import argparse
import ast
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.238"

V1237_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_three_date_single_load_replay_v1237/"
    "v148_three_date_single_load_replay_evidence_v1237.json"
)
V1237_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_three_date_single_load_replay_v1237/"
    "v148_three_date_single_load_replay_summary_v1237.json"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_rowpath_and_chronology_hotpath_audit_v1238"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGET_FIELDS = (
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
)

HISTORY_CLASS = "ChronologySafeForecastHistoryStore"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def scalar_paths(
    value: Any,
    prefix: str = "$",
    out: dict[str, Any] | None = None,
    depth: int = 0,
) -> dict[str, Any]:
    if out is None:
        out = {}
    if depth > 12:
        return out

    if isinstance(value, dict):
        for key, child in value.items():
            scalar_paths(
                child,
                f"{prefix}.{key}",
                out,
                depth + 1,
            )
    elif isinstance(value, list):
        for i, child in enumerate(value[:5]):
            scalar_paths(
                child,
                f"{prefix}[{i}]",
                out,
                depth + 1,
            )
    else:
        out[prefix] = value
    return out


def first_jsonl_rows(path: Path, limit: int = 5) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if isinstance(obj, dict):
                rows.append(obj)
            if len(rows) >= limit:
                break
    return rows


def bind_field_paths(path: Path) -> dict[str, Any]:
    rows = first_jsonl_rows(path, 5)
    observations = []

    for idx, row in enumerate(rows):
        paths = scalar_paths(row)
        field_hits = {}

        for field in TARGET_FIELDS:
            exact = []
            suffix = "." + field
            for p, value in paths.items():
                if p == "$." + field or p.endswith(suffix):
                    exact.append({
                        "path": p,
                        "value": value,
                        "value_type": type(value).__name__,
                    })

            field_hits[field] = exact

        observations.append({
            "row_index": idx,
            "top_level_keys": sorted(row.keys()),
            "field_hits": field_hits,
        })

    stable_paths = {}
    for field in TARGET_FIELDS:
        path_sets = []
        for obs in observations:
            paths = {
                x["path"]
                for x in obs["field_hits"][field]
            }
            path_sets.append(paths)

        common = set.intersection(*path_sets) if path_sets else set()
        stable_paths[field] = sorted(common)

    return {
        "path": str(path),
        "sample_row_count": len(rows),
        "observations": observations,
        "stable_target_paths": stable_paths,
    }


def get_class_node(tree: ast.AST, name: str) -> ast.ClassDef | None:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    return None


def method_contract(
    source: str,
    cls: ast.ClassDef,
    method_name: str,
) -> dict[str, Any] | None:
    target = None
    for node in cls.body:
        if isinstance(node, ast.FunctionDef) and node.name == method_name:
            target = node
            break

    if target is None:
        return None

    calls = []
    loops = []
    returns = []
    subscripts = []
    assignments = []
    attributes = []

    for node in ast.walk(target):
        if isinstance(node, ast.Call):
            try:
                txt = ast.unparse(node)
            except Exception:
                txt = ""
            calls.append({
                "line": node.lineno,
                "text": txt[:5000],
            })
        elif isinstance(node, (ast.For, ast.While)):
            loops.append({
                "line": node.lineno,
                "kind": type(node).__name__,
                "text": ast.get_source_segment(source, node)[:8000]
                if ast.get_source_segment(source, node)
                else None,
            })
        elif isinstance(node, ast.Return):
            try:
                txt = ast.unparse(node)
            except Exception:
                txt = ""
            returns.append({
                "line": node.lineno,
                "text": txt[:5000],
            })
        elif isinstance(node, ast.Subscript):
            try:
                txt = ast.unparse(node)
            except Exception:
                txt = ""
            subscripts.append({
                "line": node.lineno,
                "text": txt[:3000],
            })
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            try:
                txt = ast.unparse(node)
            except Exception:
                txt = ""
            assignments.append({
                "line": getattr(node, "lineno", None),
                "text": txt[:5000],
            })
        elif isinstance(node, ast.Attribute):
            try:
                attributes.append(ast.unparse(node))
            except Exception:
                pass

    return {
        "method": method_name,
        "line": target.lineno,
        "end_line": getattr(target, "end_lineno", target.lineno),
        "args": [a.arg for a in target.args.args],
        "calls": calls,
        "loops": loops,
        "returns": returns,
        "subscripts": subscripts,
        "assignments": assignments,
        "attributes": sorted(set(attributes)),
        "source": ast.get_source_segment(source, target),
    }


def class_methods(source: str, cls: ast.ClassDef) -> dict[str, dict[str, Any]]:
    out = {}
    for node in cls.body:
        if isinstance(node, ast.FunctionDef):
            out[node.name] = method_contract(source, cls, node.name)
    return out


def caller_map(methods: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    tracked = {
        "_completed",
        "_summarize",
    }
    out = {name: [] for name in tracked}

    for method_name, rec in methods.items():
        if not rec:
            continue
        for call in rec["calls"]:
            text = call["text"]
            for tracked_name in tracked:
                if tracked_name in text:
                    out[tracked_name].append({
                        "caller": method_name,
                        "line": call["line"],
                        "call": text,
                    })
    return out


def characterize_hotpath(
    completed: dict[str, Any] | None,
    summarize: dict[str, Any] | None,
    callers: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    completed_text = (completed or {}).get("source") or ""
    summarize_text = (summarize or {}).get("source") or ""

    completed_lower = completed_text.lower()
    summarize_lower = summarize_text.lower()

    has_bisect = "bisect" in completed_lower
    returns_prefix_slice = (
        "[:stop]" in completed_text
        or "rows[:stop]" in completed_text.replace(" ", "")
    )

    summarize_has_row_loop = bool((summarize or {}).get("loops"))
    summarize_uses_sum_like = (
        "sums" in summarize_lower
        and "counts" in summarize_lower
    )
    summarize_uses_counter = "counter(" in summarize_lower

    # A prefix-statistics optimization is only a candidate when the current
    # summary is additive (sum/count) over the chronology-safe prefix.
    prefix_stats_candidate = all([
        has_bisect,
        returns_prefix_slice,
        summarize_has_row_loop,
        summarize_uses_sum_like,
    ])

    return {
        "completed_uses_bisect": has_bisect,
        "completed_returns_prefix_slice": returns_prefix_slice,
        "summarize_iterates_rows": summarize_has_row_loop,
        "summarize_uses_sum_and_count_accumulators": summarize_uses_sum_like,
        "summarize_uses_Counter": summarize_uses_counter,
        "completed_callers": callers.get("_completed", []),
        "summarize_callers": callers.get("_summarize", []),
        "prefix_cumulative_statistics_candidate": prefix_stats_candidate,
        "interpretation": (
            "Current chronology-safe lookup slices all completed rows then "
            "re-summarizes the prefix. If summary semantics are strictly "
            "additive sum/count, equivalent cumulative sufficient statistics "
            "can replace repeated prefix scans after parity proof."
            if prefix_stats_candidate
            else
            "Static source does not yet prove a pure additive prefix-summary path."
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1237_evidence": repo / V1237_EVIDENCE_REL,
        "v1237_summary": repo / V1237_SUMMARY_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    ev1237 = read_json(required["v1237_evidence"])
    s1237 = read_json(required["v1237_summary"])

    if not ev1237.get("july10_persistence_parity"):
        raise RuntimeError("v1.0.237 evidence lacks July10 parity record")

    parity = ev1237["july10_persistence_parity"]
    if not parity.get("semantic_multiset_parity"):
        raise RuntimeError("v1.0.237 July10 semantic parity is not proven")

    if not parity.get("exact_file_sha256_parity"):
        raise RuntimeError("v1.0.237 July10 exact byte parity is not proven")

    print("--- v1.4.8 row-path + chronology hot-path audit v1.0.238 ---")
    print("Forecast replay:              NO")
    print("1.35GB history read:          NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print(f"v1237 semantic parity:        {parity.get('semantic_multiset_parity')}")
    print(f"v1237 exact byte parity:      {parity.get('exact_file_sha256_parity')}")
    print()

    date_results = ev1237.get("results") or []
    row_path_records = []

    print("--- persisted Forecast row-path binding ---")
    for rec in date_results:
        replay_file = rec.get("replay_file")
        if not replay_file:
            continue

        path = Path(replay_file)
        if not path.is_file():
            continue

        bound = bind_field_paths(path)
        row_path_records.append({
            "decision_date": rec.get("decision_date"),
            **bound,
        })

        print(f"{rec.get('decision_date')}: {path}")
        for field, paths in bound["stable_target_paths"].items():
            print(f"  {field}: {paths}")
    print()

    core_source = required["core"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(core_source)
    cls = get_class_node(tree, HISTORY_CLASS)

    blockers = []
    warnings = []

    if cls is None:
        blockers.append(f"{HISTORY_CLASS}_class_not_found")
        methods = {}
        callers = {}
        completed = None
        summarize = None
        hotpath = {}
    else:
        methods = class_methods(core_source, cls)
        callers = caller_map(methods)
        completed = methods.get("_completed")
        summarize = methods.get("_summarize")
        hotpath = characterize_hotpath(
            completed,
            summarize,
            callers,
        )

    print("--- chronology hot-path characterization ---")
    print(json.dumps(hotpath, indent=2, default=str))
    print()

    stable_across_dates = {}
    for field in TARGET_FIELDS:
        per_date = []
        for rec in row_path_records:
            per_date.append(
                tuple(rec["stable_target_paths"].get(field) or [])
            )
        stable_across_dates[field] = (
            per_date[0]
            if per_date and all(x == per_date[0] for x in per_date)
            else None
        )

    if len(row_path_records) != 3:
        blockers.append(
            f"expected_three_replay_files_for_rowpath_binding:{len(row_path_records)}"
        )

    for field in TARGET_FIELDS:
        if stable_across_dates[field] is None:
            blockers.append(
                f"no_stable_persisted_path_across_three_dates:{field}"
            )

    if completed is None:
        blockers.append("_completed_method_not_found")

    if summarize is None:
        blockers.append("_summarize_method_not_found")

    if not hotpath.get("prefix_cumulative_statistics_candidate"):
        blockers.append(
            "additive_prefix_summary_hotpath_not_statically_proven"
        )

    runtimes = {}
    for rec in date_results:
        invoke = rec.get("invoke") or {}
        elapsed = invoke.get("elapsed_seconds")
        if elapsed is not None:
            runtimes[rec.get("decision_date")] = elapsed

    history_load_seconds = ev1237.get("history_load_seconds")

    ready = not blockers

    if ready:
        decision = (
            "V148_PERSISTED_FIELD_PATHS_AND_PREFIX_SUMMARY_HOTPATH_PROVEN"
        )
        next_gate = (
            "BUILD_CUMULATIVE_HISTORY_SUMMARY_SHADOW_PARITY_CANARY"
        )
    else:
        decision = (
            "V148_ROWPATH_OR_CHRONOLOGY_HOTPATH_AUDIT_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_PERSISTED_FIELD_PATH_OR_HISTORY_SUMMARY_METHOD"
        )

    architecture = {
        "single_load_replay_semantics_already_proven": True,
        "three_date_rerun_required": False,
        "full_1285_date_replay_authorized": False,
        "reason_full_replay_not_authorized": (
            "date runtime rises sharply with chronology; optimize exact "
            "history-summary hot path before scaling"
        ),
        "observed_date_runtimes_seconds": runtimes,
        "history_load_seconds": history_load_seconds,
        "stable_persisted_field_paths": {
            field: list(paths) if paths is not None else None
            for field, paths in stable_across_dates.items()
        },
        "hotpath": hotpath,
        "preferred_next_architecture": (
            "shadow adapter around ChronologySafeForecastHistoryStore that "
            "precomputes chronology-safe cumulative sum/count sufficient "
            "statistics for each existing index key and returns the exact "
            "same TargetSummary values; frozen v1.4.8 source remains unchanged"
        ),
        "parity_requirement_before_use": (
            "exact TargetSummary parity against original store over sampled "
            "dates/scopes plus exact July10 Forecast output parity"
        ),
        "do_not_modify_frozen_forecast_source": True,
    }

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_rowpath_and_chronology_hotpath_audit_evidence"
        ),
        "runtime_version": VERSION,
        "v1237_summary_decision": s1237.get("decision"),
        "v1237_semantic_parity": parity.get("semantic_multiset_parity"),
        "v1237_exact_byte_parity": parity.get("exact_file_sha256_parity"),
        "row_path_records": row_path_records,
        "stable_persisted_field_paths": architecture[
            "stable_persisted_field_paths"
        ],
        "history_class": HISTORY_CLASS,
        "history_methods": methods,
        "caller_map": callers,
        "hotpath": hotpath,
        "architecture": architecture,
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_rowpath_and_chronology_hotpath_audit_evidence_v1238.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_rowpath_and_chronology_hotpath_audit_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "single_load_replay_semantics_proven": True,
        "three_date_rerun_required": False,
        "stable_persisted_field_paths": architecture[
            "stable_persisted_field_paths"
        ],
        "history_load_seconds": history_load_seconds,
        "observed_date_runtimes_seconds": runtimes,
        "prefix_cumulative_statistics_candidate": hotpath.get(
            "prefix_cumulative_statistics_candidate"
        ),
        "full_history_materialization_authorized": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_rowpath_and_chronology_hotpath_audit_summary_v1238.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print("single_load_semantics_proven: True")
    print("three_date_rerun_required:    False")
    print(
        f"history_load_seconds:         {history_load_seconds}"
    )
    print(
        f"date_runtimes_seconds:        {runtimes}"
    )
    print(
        f"stable_field_paths:           "
        f"{architecture['stable_persisted_field_paths']}"
    )
    print(
        f"prefix_stats_candidate:       "
        f"{hotpath.get('prefix_cumulative_statistics_candidate')}"
    )
    print("full_history_authorized:      False")
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
