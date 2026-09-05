
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.231"

V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
V1230_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_output_schema_and_architecture_review_v1230/"
    "v148_output_schema_and_architecture_review_evidence_v1230.json"
)
V1230_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_output_schema_and_architecture_review_v1230/"
    "v148_output_schema_and_architecture_review_summary_v1230.json"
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
    "artifacts/current_run/04_v148_successful_canary_write_path_trace_v1231"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
MAX_TEXT_BYTES = 40 * 1024 * 1024

TARGET_TERMS = [
    "skew_forecast",
    "term_structure_forecast",
    "implied_volatility_change",
    "forecast",
    "output",
    "jsonl",
    "json",
    "summary",
    "write",
    "dump",
]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def safe_text(path: Path) -> str:
    if not path.is_file():
        return ""
    if path.stat().st_size > MAX_TEXT_BYTES:
        return ""
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def collect_output_records(output_root: Path) -> list[dict[str, Any]]:
    records = []

    if not output_root.exists():
        return records

    for path in sorted(output_root.rglob("*")):
        if not path.is_file():
            continue

        rec: dict[str, Any] = {
            "path": str(path),
            "name": path.name,
            "suffix": path.suffix.lower(),
            "size_bytes": path.stat().st_size,
            "preview": None,
            "json_top_level_type": None,
            "json_top_level_keys": [],
            "jsonl_first_rows": [],
        }

        suffix = path.suffix.lower()

        try:
            if suffix == ".json":
                obj = read_json(path)
                rec["json_top_level_type"] = type(obj).__name__
                if isinstance(obj, dict):
                    rec["json_top_level_keys"] = sorted(obj.keys())
                    rec["preview"] = obj
                elif isinstance(obj, list):
                    rec["preview"] = obj[:5]

            elif suffix == ".jsonl":
                rows = []
                with path.open("rb") as fh:
                    for _ in range(5):
                        raw = fh.readline()
                        if not raw:
                            break
                        try:
                            obj = json.loads(raw.decode("utf-8-sig"))
                        except Exception:
                            continue
                        rows.append(obj)
                rec["jsonl_first_rows"] = rows
                rec["preview"] = rows

            elif suffix in {".txt", ".log", ".csv", ".tsv"}:
                text = safe_text(path)
                rec["preview"] = "\n".join(text.splitlines()[:200])

        except Exception as exc:
            rec["inspection_error"] = str(exc)

        records.append(rec)

    return records


def source_blocks(path: Path, terms: list[str]) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    lines = text.splitlines()
    blocks = []
    seen = set()

    for i, line in enumerate(lines, 1):
        lower = line.lower()
        if not any(term.lower() in lower for term in terms):
            continue

        start = max(1, i - 10)
        end = min(len(lines), i + 20)
        key = (start, end)
        if key in seen:
            continue
        seen.add(key)

        blocks.append({
            "anchor_line": i,
            "start_line": start,
            "end_line": end,
            "lines": [
                {
                    "line": j,
                    "text": lines[j - 1][:3500],
                }
                for j in range(start, end + 1)
            ],
        })

    return blocks


def ast_inventory(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    tree = ast.parse(text)

    functions = []
    classes = []
    returns = []
    writes = []
    calls = []
    names = set()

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

        elif isinstance(node, ast.Return):
            try:
                expr = ast.unparse(node.value) if node.value is not None else None
            except Exception:
                expr = None
            returns.append({
                "line": getattr(node, "lineno", None),
                "expr": expr,
            })

        elif isinstance(node, ast.Call):
            try:
                txt = ast.unparse(node)
            except Exception:
                continue

            lower = txt.lower()

            if any(
                token in lower
                for token in (
                    "write_text",
                    "write_bytes",
                    "json.dump",
                    "json.dumps",
                    "open(",
                    ".write(",
                    "mkdir",
                    "output",
                )
            ):
                writes.append({
                    "line": getattr(node, "lineno", None),
                    "call": txt[:5000],
                })

            if any(
                token in lower
                for token in (
                    "forecast",
                    "replay",
                    "predict",
                    "score",
                    "model",
                    "history",
                )
            ):
                calls.append({
                    "line": getattr(node, "lineno", None),
                    "call": txt[:5000],
                })

        elif isinstance(node, ast.Name):
            names.add(node.id)

    return {
        "functions": functions,
        "classes": classes,
        "returns": returns[:500],
        "write_calls": writes[:1000],
        "forecast_related_calls": calls[:1000],
        "names": sorted(names),
    }


def find_field_occurrences(path: Path, fields: list[str]) -> dict[str, list[dict[str, Any]]]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    lines = text.splitlines()
    result: dict[str, list[dict[str, Any]]] = {}

    for field in fields:
        hits = []
        for i, line in enumerate(lines, 1):
            if field.lower() in line.lower():
                hits.append({
                    "line": i,
                    "text": line[:4000],
                })
        result[field] = hits

    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "v1230_evidence": repo / V1230_EVIDENCE_REL,
        "v1230_summary": repo / V1230_SUMMARY_REL,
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

    s1230 = read_json(required["v1230_summary"])
    if s1230.get("decision") != "V148_OUTPUT_SCHEMA_ARCHITECTURE_REVIEW_BLOCKED":
        raise RuntimeError("v1.0.230 is not in expected blocked state")

    ev1229 = read_json(required["v1229_evidence"])
    canary = ev1229.get("canary") or {}

    if canary.get("returncode") != 0:
        raise RuntimeError("v1.0.229 canary did not succeed")

    output_root = Path(canary["output_root"])
    stdout = canary.get("stdout_tail") or ""
    stderr = canary.get("stderr_tail") or ""

    print("--- v1.4.8 successful-canary write-path trace v1.0.231 ---")
    print(f"canary output root:           {output_root}")
    print(f"canary returncode:            {canary.get('returncode')}")
    print("Forecast replay:              NO")
    print("Forecast history reread:      NO")
    print("source mutation:              NO")
    print()

    print("--- captured successful canary stdout ---")
    print(stdout if stdout else "<empty>")
    print()

    if stderr:
        print("--- captured successful canary stderr ---")
        print(stderr)
        print()

    outputs = collect_output_records(output_root)

    print("--- exact successful-canary output files ---")
    print(f"file count:                   {len(outputs)}")
    for rec in outputs:
        print(
            f"{rec['path']} "
            f"bytes={rec['size_bytes']} "
            f"suffix={rec['suffix']}"
        )
        if rec["json_top_level_keys"]:
            print(f"  keys={rec['json_top_level_keys']}")
        if rec["preview"] is not None:
            print("  preview:")
            preview = json.dumps(
                rec["preview"],
                indent=2,
                default=str,
            )
            for line in preview.splitlines()[:160]:
                print(f"    {line}")
    print()

    replay_blocks = source_blocks(
        required["replay"],
        TARGET_TERMS,
    )
    core_blocks = source_blocks(
        required["core"],
        [
            "skew_forecast",
            "term_structure_forecast",
            "implied_volatility_change",
            "ForecastResult",
            "ForecastOutput",
            "return",
            "to_dict",
            "asdict",
        ],
    )

    replay_ast = ast_inventory(required["replay"])
    core_ast = ast_inventory(required["core"])

    replay_fields = find_field_occurrences(
        required["replay"],
        [
            "skew_forecast",
            "term_structure_forecast",
            "implied_volatility_change",
        ],
    )
    core_fields = find_field_occurrences(
        required["core"],
        [
            "skew_forecast",
            "term_structure_forecast",
            "implied_volatility_change",
        ],
    )

    print("--- replay source field occurrences ---")
    for field, hits in replay_fields.items():
        print(f"{field}: {len(hits)}")
        for hit in hits[:30]:
            print(f"  {hit['line']:5d}: {hit['text']}")
    print()

    print("--- core source field occurrences ---")
    for field, hits in core_fields.items():
        print(f"{field}: {len(hits)}")
        for hit in hits[:30]:
            print(f"  {hit['line']:5d}: {hit['text']}")
    print()

    print("--- replay write/return calls ---")
    for rec in replay_ast["write_calls"][:120]:
        print(
            f"line={rec['line']} "
            f"{rec['call']}"
        )
    print()

    print("--- replay forecast-related calls ---")
    for rec in replay_ast["forecast_related_calls"][:120]:
        print(
            f"line={rec['line']} "
            f"{rec['call']}"
        )
    print()

    # Determine whether the successful CLI appears to serialize rows directly,
    # serialize only summaries, or simply print a path/reference.
    output_text = "\n".join(
        [
            stdout,
            json.dumps(outputs, default=str),
        ]
    ).lower()

    replay_write_text = "\n".join(
        rec["call"]
        for rec in replay_ast["write_calls"]
    ).lower()

    field_in_output_files = {
        field: field.lower() in output_text
        for field in (
            "skew_forecast",
            "term_structure_forecast",
            "implied_volatility_change",
        )
    }

    field_in_replay_source = {
        field: bool(replay_fields[field])
        for field in replay_fields
    }

    field_in_core_source = {
        field: bool(core_fields[field])
        for field in core_fields
    }

    writes_jsonl = ".jsonl" in replay_write_text or "jsonl" in safe_text(required["replay"]).lower()
    writes_summary = "summary" in replay_write_text or "summary" in safe_text(required["replay"]).lower()

    blockers = []
    warnings = []

    all_fields_in_core = all(field_in_core_source.values())
    any_fields_in_replay = any(field_in_replay_source.values())
    all_fields_in_files = all(field_in_output_files.values())

    if all_fields_in_files:
        persistence_mode = "forecast_fields_persisted_but_validator_path_binding_failed"
        ready = True
        decision = "V148_SUCCESSFUL_CANARY_PERSISTENCE_PATH_BOUND"
        next_gate = "DESIGN_SINGLE_LOAD_MULTI_DATE_REPLAY_FROM_BOUND_PERSISTENCE_PATH"
    elif all_fields_in_core and not any_fields_in_replay:
        persistence_mode = "forecast_fields_exist_in_core_but_cli_does_not_serialize_them_directly"
        ready = True
        decision = "V148_CORE_FORECAST_RESULT_AVAILABLE_CLI_PERSISTENCE_INCOMPLETE"
        next_gate = "DESIGN_SINGLE_LOAD_IN_PROCESS_MULTI_DATE_MATERIALIZER"
    elif all_fields_in_core:
        persistence_mode = "forecast_fields_exist_in_core_and_replay_source_but_not_successful_output_files"
        ready = True
        decision = "V148_FORECAST_RESULT_AVAILABLE_WRITE_PATH_NEEDS_IN_PROCESS_BINDING"
        next_gate = "DESIGN_SINGLE_LOAD_IN_PROCESS_MULTI_DATE_MATERIALIZER"
    else:
        persistence_mode = "surface_forecast_fields_not_found_in_current_replay_or_core_serialization_path"
        ready = False
        decision = "V148_SUCCESSFUL_CANARY_WRITE_PATH_TRACE_BLOCKED"
        blockers.append(
            "surface_forecast_fields_not_bound_in_successful_output_or_core_result_path"
        )
        next_gate = "INSPECT_ONLY_FORECAST_RESULT_OBJECT_AND_TARGET_NAME_MAPPING"

    architecture = {
        "preferred": [
            "single_python_process",
            "ForecastHistory.from_jsonl_once",
            "model_map_once",
            "reuse_engine_objects",
            "call_core_forecast_api_directly_per_decision_date",
            "serialize_required_forecast_rows_ourselves_if_cli_only_writes_summary",
            "atomic_per_date_partitions",
            "resume_from_partition_metadata",
            "no_worker_level_history_reload",
        ],
        "persistence_mode": persistence_mode,
        "full_history_runner_authorized": False,
        "reason": (
            "first build and prove a bounded in-process multi-date materializer "
            "against the successful July10 core forecast result"
        ),
    }

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_successful_canary_write_path_trace_evidence"
        ),
        "runtime_version": VERSION,
        "canary_output_root": str(output_root),
        "canary_stdout": stdout,
        "canary_stderr": stderr,
        "output_records": outputs,
        "replay_field_occurrences": replay_fields,
        "core_field_occurrences": core_fields,
        "replay_ast_inventory": replay_ast,
        "core_ast_inventory": core_ast,
        "replay_source_blocks": replay_blocks,
        "core_source_blocks": core_blocks,
        "field_in_output_files": field_in_output_files,
        "field_in_replay_source": field_in_replay_source,
        "field_in_core_source": field_in_core_source,
        "writes_jsonl": writes_jsonl,
        "writes_summary": writes_summary,
        "persistence_mode": persistence_mode,
        "architecture": architecture,
        "forecast_replay_used": False,
        "history_reread_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_successful_canary_write_path_trace_evidence_v1231.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_successful_canary_write_path_trace_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "canary_output_file_count": len(outputs),
        "field_in_output_files": field_in_output_files,
        "field_in_replay_source": field_in_replay_source,
        "field_in_core_source": field_in_core_source,
        "persistence_mode": persistence_mode,
        "architecture": architecture,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_successful_canary_write_path_trace_summary_v1231.json"
    )
    write_json(summary_path, summary)

    print("--- architecture synthesis ---")
    print(f"persistence_mode:             {persistence_mode}")
    print(f"field_in_output_files:        {field_in_output_files}")
    print(f"field_in_replay_source:       {field_in_replay_source}")
    print(f"field_in_core_source:         {field_in_core_source}")
    print()
    for item in architecture["preferred"]:
        print(f"  {item}")
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"canary_output_file_count:     {len(outputs)}")
    print(f"persistence_mode:             {persistence_mode}")
    print(f"field_in_output_files:        {field_in_output_files}")
    print(f"field_in_replay_source:       {field_in_replay_source}")
    print(f"field_in_core_source:         {field_in_core_source}")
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
