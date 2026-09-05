
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.230"

V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
V1229_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_summary_v1229.json"
)
REPLAY_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_replay.py"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_output_schema_and_architecture_review_v1230"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

MAX_JSON_BYTES = 25 * 1024 * 1024
MAX_SAMPLE_LINES = 8

TARGET_FORECAST_FIELDS = {
    "skew_forecast",
    "term_structure_forecast",
    "implied_volatility_change",
}

LIKELY_IDENTITY_FIELDS = {
    "symbol",
    "decision_date",
    "as_of",
    "as_of_date",
    "date",
    "horizon",
    "horizon_days",
    "forecast_horizon",
    "forecast_horizon_days",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def flatten_keys(value: Any, prefix: str = "", out: set[str] | None = None, depth: int = 0) -> set[str]:
    if out is None:
        out = set()
    if depth > 8:
        return out

    if isinstance(value, dict):
        for k, v in value.items():
            key = str(k)
            path = f"{prefix}.{key}" if prefix else key
            out.add(path)
            flatten_keys(v, path, out, depth + 1)
    elif isinstance(value, list):
        for item in value[:5]:
            flatten_keys(item, prefix + "[]", out, depth + 1)
    return out


def inspect_jsonl(path: Path) -> dict[str, Any]:
    samples = []
    parse_errors = 0

    with path.open("rb") as fh:
        for _ in range(MAX_SAMPLE_LINES):
            raw = fh.readline()
            if not raw:
                break
            try:
                obj = json.loads(raw.decode("utf-8-sig"))
            except Exception:
                parse_errors += 1
                continue
            samples.append(obj)

    flat = set()
    top = set()
    for obj in samples:
        if isinstance(obj, dict):
            top.update(str(k) for k in obj.keys())
            flatten_keys(obj, out=flat)

    return {
        "type": "jsonl",
        "sample_count": len(samples),
        "parse_errors": parse_errors,
        "top_level_keys": sorted(top),
        "flattened_keys": sorted(flat),
        "samples": samples[:3],
    }


def inspect_json(path: Path) -> dict[str, Any]:
    if path.stat().st_size > MAX_JSON_BYTES:
        return {
            "type": "json",
            "sample_error": "too_large_for_bounded_json_inspection",
            "size_bytes": path.stat().st_size,
        }

    try:
        obj = read_json(path)
    except Exception as exc:
        return {
            "type": "json",
            "sample_error": str(exc),
        }

    flat = sorted(flatten_keys(obj))
    top = sorted(obj.keys()) if isinstance(obj, dict) else []

    return {
        "type": "json",
        "top_level_type": type(obj).__name__,
        "top_level_keys": top,
        "flattened_keys": flat,
        "preview": obj if path.stat().st_size < 250000 else None,
    }


def inspect_text(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8-sig", errors="ignore")
    except Exception as exc:
        return {"type": "text", "sample_error": str(exc)}

    return {
        "type": "text",
        "line_count": len(text.splitlines()),
        "preview": "\n".join(text.splitlines()[:120]),
    }


def inspect_output_file(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()

    if suffix == ".jsonl":
        detail = inspect_jsonl(path)
    elif suffix == ".json":
        detail = inspect_json(path)
    elif suffix in {".txt", ".log", ".csv", ".tsv"}:
        detail = inspect_text(path)
    else:
        detail = {"type": "other"}

    flat_lower = {
        x.lower()
        for x in detail.get("flattened_keys", [])
    }
    top_lower = {
        x.lower()
        for x in detail.get("top_level_keys", [])
    }

    forecast_hits = sorted(
        field
        for field in TARGET_FORECAST_FIELDS
        if field.lower() in flat_lower or field.lower() in top_lower
    )

    identity_hits = sorted(
        field
        for field in LIKELY_IDENTITY_FIELDS
        if field.lower() in flat_lower or field.lower() in top_lower
    )

    return {
        "path": str(path),
        "name": path.name,
        "suffix": suffix,
        "size_bytes": path.stat().st_size,
        "forecast_field_hits": forecast_hits,
        "identity_field_hits": identity_hits,
        "detail": detail,
    }


def inspect_output_root(root: Path) -> list[dict[str, Any]]:
    if not root.exists():
        return []

    records = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            records.append(inspect_output_file(path))

    records.sort(
        key=lambda r: (
            -len(r["forecast_field_hits"]),
            -len(r["identity_field_hits"]),
            -r["size_bytes"],
            r["path"],
        )
    )
    return records


def ast_source_inventory(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    tree = ast.parse(text)

    functions = []
    classes = []
    imports = []
    calls = []
    path_writes = []

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            functions.append({
                "name": node.name,
                "line": node.lineno,
                "end_line": getattr(node, "end_lineno", None),
                "args": [a.arg for a in node.args.args],
            })
        elif isinstance(node, ast.ClassDef):
            classes.append({
                "name": node.name,
                "line": node.lineno,
                "end_line": getattr(node, "end_lineno", None),
            })
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            try:
                imports.append({
                    "line": node.lineno,
                    "text": ast.unparse(node),
                })
            except Exception:
                pass
        elif isinstance(node, ast.Call):
            try:
                txt = ast.unparse(node)
            except Exception:
                continue

            lower = txt.lower()
            if any(
                token in lower
                for token in (
                    "from_jsonl",
                    "forecast",
                    "predict",
                    "replay",
                    "model_map",
                    "write_text",
                    "open(",
                    "json.dumps",
                    "json.dump",
                )
            ):
                calls.append({
                    "line": getattr(node, "lineno", None),
                    "text": txt[:4000],
                })

            if any(
                token in lower
                for token in (
                    "write_text",
                    "open(",
                    ".write(",
                )
            ):
                path_writes.append({
                    "line": getattr(node, "lineno", None),
                    "text": txt[:4000],
                })

    return {
        "path": str(path),
        "functions": functions,
        "classes": classes,
        "imports": imports,
        "relevant_calls": calls[:1000],
        "write_calls": path_writes[:500],
    }


def source_context_for_needles(path: Path, needles: list[str]) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
    out = []
    seen = set()

    for i, line in enumerate(lines, 1):
        lower = line.lower()
        if not any(n.lower() in lower for n in needles):
            continue

        start = max(1, i - 8)
        end = min(len(lines), i + 14)
        key = (start, end)
        if key in seen:
            continue
        seen.add(key)

        out.append({
            "anchor_line": i,
            "range": [start, end],
            "lines": [
                {
                    "line": j,
                    "text": lines[j - 1][:3000],
                }
                for j in range(start, end + 1)
            ],
        })

    return out


def infer_architecture(
    replay_inv: dict[str, Any],
    core_inv: dict[str, Any],
) -> dict[str, Any]:
    replay_calls = "\n".join(
        x["text"]
        for x in replay_inv["relevant_calls"]
    ).lower()

    core_calls = "\n".join(
        x["text"]
        for x in core_inv["relevant_calls"]
    ).lower()

    has_from_jsonl = "from_jsonl" in replay_calls
    has_forecast_history_class = any(
        c["name"] == "ForecastHistory"
        for c in core_inv["classes"]
    )

    # We do not authorize a full runner here. This records the preferred shape
    # if the source lifecycle confirms it.
    preferred = [
        "single_python_process",
        "load_forecast_history_once",
        "load_model_map_once",
        "reuse_forecast_engine_objects_across_dates",
        "iterate_decision_dates_chronologically",
        "write_atomic_per_date_partitions",
        "resume_from_valid_partition_metadata",
        "avoid_one_process_per_date",
        "avoid_one_history_parse_per_worker",
    ]

    cautions = [
        "do_not_parallelize_by_date_if_each_worker_reloads_1.35GB_history",
        "do_not_materialize_full_cartesian_symbol_date_horizon_panel_in_memory_if_streaming_is_available",
        "validate_the_actual_output_schema_before_building_join_logic",
    ]

    return {
        "forecast_history_from_jsonl_seen_in_replay_source": has_from_jsonl,
        "forecast_history_class_present": has_forecast_history_class,
        "preferred_execution_shape": preferred,
        "cautions": cautions,
        "full_history_runner_authorized": False,
        "authorization_reason": (
            "first bind actual canary output schema and confirm reusable "
            "forecast-engine lifecycle from source"
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "v1229_summary": repo / V1229_SUMMARY_REL,
        "replay": repo / REPLAY_REL,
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

    summary = read_json(required["v1229_summary"])
    evidence = read_json(required["v1229_evidence"])

    if summary.get("decision") != "CORRECT_FORECAST_HISTORY_V148_REPLAY_BLOCKED":
        raise RuntimeError("v1.0.229 is not in expected output-profile blocked state")

    if summary.get("canary_returncode") != 0:
        raise RuntimeError("v1.0.229 producer did not complete successfully")

    canary = evidence.get("canary") or {}
    output_root_raw = canary.get("output_root")
    if not output_root_raw:
        raise RuntimeError("v1.0.229 evidence missing canary output_root")

    output_root = Path(output_root_raw)

    print("--- v1.4.8 output-schema + architecture review v1.0.230 ---")
    print(f"canary returncode:            {summary.get('canary_returncode')}")
    print(f"canary output root:           {output_root}")
    print("Forecast replay:              NO")
    print("1.35GB history reread:        NO")
    print("source mutation:              NO")
    print()

    outputs = inspect_output_root(output_root)

    print("--- existing canary output inventory ---")
    print(f"file count:                   {len(outputs)}")

    for rec in outputs:
        print(
            f"bytes={rec['size_bytes']} "
            f"forecast={rec['forecast_field_hits']} "
            f"identity={rec['identity_field_hits']} "
            f"{rec['path']}"
        )
        detail = rec["detail"]
        if detail.get("top_level_keys"):
            print(f"  top_keys={detail['top_level_keys'][:120]}")
        if detail.get("flattened_keys"):
            print(f"  flat_keys={detail['flattened_keys'][:180]}")
    print()

    replay_inv = ast_source_inventory(required["replay"])
    core_inv = ast_source_inventory(required["core"])

    replay_context = source_context_for_needles(
        required["replay"],
        [
            "ForecastHistory",
            "from_jsonl",
            "model_map",
            "decision_date",
            "output",
            "jsonl",
            "write",
        ],
    )

    core_context = source_context_for_needles(
        required["core"],
        [
            "class ForecastHistory",
            "def forecast",
            "def predict",
            "def replay",
            "Model",
            "model_map",
            "Target",
        ],
    )

    architecture = infer_architecture(
        replay_inv,
        core_inv,
    )

    # Select best output purely from the files that the successful canary
    # actually wrote.
    usable_outputs = [
        r for r in outputs
        if len(r["forecast_field_hits"]) == len(TARGET_FORECAST_FIELDS)
    ]

    usable_outputs.sort(
        key=lambda r: (
            -len(r["identity_field_hits"]),
            -r["size_bytes"],
            r["path"],
        )
    )

    bound_output = usable_outputs[0] if usable_outputs else None

    blockers = []
    warnings = []

    if bound_output is None:
        blockers.append(
            "successful_canary_wrote_no_file_with_all_three_surface_forecast_fields"
        )

    if not outputs:
        blockers.append(
            "successful_canary_output_root_contains_no_files"
        )

    ready = not blockers

    if ready:
        decision = "V148_ACTUAL_OUTPUT_SCHEMA_AND_REUSABLE_ARCHITECTURE_BOUND"
        next_gate = (
            "DESIGN_SINGLE_LOAD_THREE_DATE_REPLAY_USING_ACTUAL_OUTPUT_SCHEMA"
        )
    else:
        decision = "V148_OUTPUT_SCHEMA_ARCHITECTURE_REVIEW_BLOCKED"
        next_gate = (
            "INSPECT_ONLY_SUCCESSFUL_CANARY_STDOUT_AND_REPLAY_WRITE_PATH"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence_out = {
        "artifact_type": (
            "signalforge_v148_output_schema_and_architecture_review_evidence"
        ),
        "runtime_version": VERSION,
        "v1229_canary_returncode": summary.get("canary_returncode"),
        "canary_output_root": str(output_root),
        "output_records": outputs,
        "bound_output": bound_output,
        "replay_source_inventory": replay_inv,
        "core_source_inventory": core_inv,
        "replay_source_context": replay_context,
        "core_source_context": core_context,
        "architecture_review": architecture,
        "forecast_replay_used": False,
        "history_reread_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_output_schema_and_architecture_review_evidence_v1230.json"
    )
    write_json(evidence_path, evidence_out)

    summary_out = {
        "artifact_type": (
            "signalforge_v148_output_schema_and_architecture_review_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "canary_output_file_count": len(outputs),
        "bound_output": bound_output,
        "architecture_review": architecture,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_output_schema_and_architecture_review_summary_v1230.json"
    )
    write_json(summary_path, summary_out)

    print("--- architecture review ---")
    for item in architecture["preferred_execution_shape"]:
        print(f"  {item}")
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"canary_output_file_count:     {len(outputs)}")
    print(
        f"bound_output:                 "
        f"{bound_output['path'] if bound_output else None}"
    )
    if bound_output:
        print(
            f"bound_forecast_fields:        "
            f"{bound_output['forecast_field_hits']}"
        )
        print(
            f"bound_identity_fields:        "
            f"{bound_output['identity_field_hits']}"
        )
        detail = bound_output["detail"]
        print(
            f"bound_top_level_keys:         "
            f"{detail.get('top_level_keys')}"
        )
        print(
            f"bound_flattened_keys:         "
            f"{detail.get('flattened_keys')}"
        )

    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")

    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
