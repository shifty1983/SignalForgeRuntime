
from __future__ import annotations

import argparse
import ast
import importlib
import inspect
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.232"

V1231_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_successful_canary_write_path_trace_v1231/"
    "v148_successful_canary_write_path_trace_summary_v1231.json"
)
V1231_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_successful_canary_write_path_trace_v1231/"
    "v148_successful_canary_write_path_trace_evidence_v1231.json"
)
V1224_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_model_map_binding_v1224/"
    "frozen_v148_model_map_binding_summary_v1224.json"
)
V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

REPLAY_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_replay.py"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_single_load_replay_design_v1232"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"
CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"

NEEDLES = [
    "ForecastHistory.from_jsonl",
    "model_map",
    "decision_date",
    "output_root",
    "write",
    "jsonl",
    "forecast",
    "replay",
]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def source_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def source_blocks(path: Path, needles: list[str]) -> list[dict[str, Any]]:
    lines = source_text(path).splitlines()
    blocks = []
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


def ast_design_inventory(path: Path) -> dict[str, Any]:
    text = source_text(path)
    tree = ast.parse(text)

    funcs = []
    classes = []
    calls = []
    assigns = []
    returns = []

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            funcs.append({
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

        elif isinstance(node, ast.Call):
            try:
                txt = ast.unparse(node)
            except Exception:
                continue

            lower = txt.lower()
            if any(
                token.lower() in lower
                for token in NEEDLES
            ):
                calls.append({
                    "line": getattr(node, "lineno", None),
                    "call": txt[:5000],
                })

        elif isinstance(node, ast.Assign):
            try:
                target = ast.unparse(node.targets[0])
                value = ast.unparse(node.value)
            except Exception:
                continue
            lower = f"{target} {value}".lower()

            if any(
                token.lower() in lower
                for token in NEEDLES
            ):
                assigns.append({
                    "line": getattr(node, "lineno", None),
                    "target": target[:1000],
                    "value": value[:5000],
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

    return {
        "functions": funcs,
        "classes": classes,
        "relevant_calls": calls[:1000],
        "relevant_assignments": assigns[:1000],
        "returns": returns[:500],
    }


def public_signatures(module_name: str) -> dict[str, Any]:
    mod = importlib.import_module(module_name)

    out = {
        "module": module_name,
        "file": getattr(mod, "__file__", None),
        "functions": {},
        "classes": {},
    }

    for name in sorted(dir(mod)):
        if name.startswith("_"):
            continue

        obj = getattr(mod, name)

        if inspect.isfunction(obj) and obj.__module__ == module_name:
            try:
                sig = str(inspect.signature(obj))
            except Exception:
                sig = None

            out["functions"][name] = {
                "signature": sig,
                "doc": inspect.getdoc(obj),
            }

        elif inspect.isclass(obj) and obj.__module__ == module_name:
            try:
                sig = str(inspect.signature(obj))
            except Exception:
                sig = None

            methods = {}
            for meth_name in sorted(dir(obj)):
                if meth_name.startswith("_"):
                    continue
                meth = getattr(obj, meth_name)
                if callable(meth):
                    try:
                        methods[meth_name] = str(inspect.signature(meth))
                    except Exception:
                        methods[meth_name] = None

            out["classes"][name] = {
                "signature": sig,
                "doc": inspect.getdoc(obj),
                "methods": methods,
            }

    return out


def choose_persistence_file(ev1231: dict[str, Any]) -> dict[str, Any] | None:
    records = ev1231.get("output_records") or []

    candidates = []
    for rec in records:
        hits = set(rec.get("forecast_field_hits") or [])
        if len(hits) != 3:
            continue

        suffix = rec.get("suffix")
        score = 0
        if suffix == ".jsonl":
            score += 500
        elif suffix == ".json":
            score += 250

        identity = set(rec.get("identity_field_hits") or [])
        score += 50 * len(identity)
        score += min(int(rec.get("size_bytes") or 0) // 1024, 100)

        candidates.append({
            **rec,
            "persistence_score": score,
        })

    if not candidates:
        return None

    candidates.sort(
        key=lambda r: (
            -r["persistence_score"],
            -int(r.get("size_bytes") or 0),
            r["path"],
        )
    )
    return candidates[0]


def infer_lifecycle(
    replay_ast: dict[str, Any],
    core_sig: dict[str, Any],
    replay_sig: dict[str, Any],
    persistence_file: dict[str, Any] | None,
) -> dict[str, Any]:
    calls_text = "\n".join(
        x["call"]
        for x in replay_ast.get("relevant_calls") or []
    )

    assigns_text = "\n".join(
        f"{x['target']}={x['value']}"
        for x in replay_ast.get("relevant_assignments") or []
    )

    combined = (calls_text + "\n" + assigns_text).lower()

    history_once_supported = (
        "forecasthistory.from_jsonl" in combined
        and "forecasthistory" in core_sig.get("classes", {})
    )

    reusable_candidates = []

    for cls_name, rec in core_sig.get("classes", {}).items():
        methods = rec.get("methods") or {}
        method_names = {m.lower() for m in methods}

        if any(
            token in method_names
            for token in (
                "forecast",
                "predict",
                "replay",
                "score",
            )
        ):
            reusable_candidates.append({
                "kind": "class",
                "name": cls_name,
                "signature": rec.get("signature"),
                "methods": methods,
            })

    for fn_name, rec in core_sig.get("functions", {}).items():
        if any(
            token in fn_name.lower()
            for token in (
                "forecast",
                "predict",
                "replay",
                "calibrat",
            )
        ):
            reusable_candidates.append({
                "kind": "function",
                "name": fn_name,
                "signature": rec.get("signature"),
            })

    return {
        "history_load_once_supported": history_once_supported,
        "reusable_core_candidates": reusable_candidates,
        "persistence_file_bound": persistence_file is not None,
        "persistence_file": persistence_file,
        "recommended_execution_plan": [
            "single_python_process",
            "construct_ForecastHistory_once_from_02B_jsonl",
            "load_bound_model_map_once",
            "construct_reusable_core_forecast_objects_once_if_supported",
            "iterate_requested_decision_dates_chronologically_in_process",
            "persist_each_date_using_the_same_bound_persistence_schema_as_v1229",
            "write_partition_to_temp_then_atomic_rename",
            "write_partition_meta_after_success",
            "resume_only_when_both_partition_and_meta_validate",
            "do_not_parallelize_across_dates_if_each_worker_duplicates_history",
            "join_physical_targets_after_forecast_partitions_exist",
        ],
        "three_date_canary_first": True,
        "full_history_materialization_authorized": False,
        "full_history_authorization_condition": (
            "single-load three-date replay must prove exact field/schema parity "
            "against the already-successful July10 persisted output"
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1231_summary": repo / V1231_SUMMARY_REL,
        "v1231_evidence": repo / V1231_EVIDENCE_REL,
        "v1224_summary": repo / V1224_SUMMARY_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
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

    s1231 = read_json(required["v1231_summary"])
    ev1231 = read_json(required["v1231_evidence"])
    s1224 = read_json(required["v1224_summary"])
    ev1229 = read_json(required["v1229_evidence"])

    if s1231.get("decision") != "V148_SUCCESSFUL_CANARY_PERSISTENCE_PATH_BOUND":
        raise RuntimeError("v1.0.231 persistence path is not proven")

    if s1224.get("decision") != "FROZEN_V148_MODEL_MAP_BINDING_PROVEN":
        raise RuntimeError("v1.0.224 model map binding is not proven")

    history = Path(ev1229["history"])
    model_map = Path(s1224["bound_model_map"]["path"])

    if not history.is_file():
        raise RuntimeError(f"history missing: {history}")
    if not model_map.is_file():
        raise RuntimeError(f"model map missing: {model_map}")

    # Make src imports available without touching PYTHONPATH globally.
    src = str(repo / "src")
    if src not in sys.path:
        sys.path.insert(0, src)

    root_text = str(repo)
    if root_text not in sys.path:
        sys.path.insert(0, root_text)

    print("--- v1.4.8 single-load replay design v1.0.232 ---")
    print(f"history:                      {history}")
    print(f"history bytes:                {history.stat().st_size}")
    print(f"model map:                    {model_map}")
    print("Forecast replay:              NO")
    print("Forecast history reread:      NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print()

    replay_ast = ast_design_inventory(required["replay"])
    core_ast = ast_design_inventory(required["core"])

    replay_sig = public_signatures(REPLAY_MODULE)
    core_sig = public_signatures(CORE_MODULE)

    persistence_file = choose_persistence_file(ev1231)

    lifecycle = infer_lifecycle(
        replay_ast,
        core_sig,
        replay_sig,
        persistence_file,
    )

    print("--- bound persistence file ---")
    print(
        f"path:                         "
        f"{persistence_file['path'] if persistence_file else None}"
    )
    if persistence_file:
        print(
            f"suffix:                       "
            f"{persistence_file['suffix']}"
        )
        print(
            f"forecast fields:              "
            f"{persistence_file.get('forecast_field_hits')}"
        )
        print(
            f"identity fields:              "
            f"{persistence_file.get('identity_field_hits')}"
        )
    print()

    print("--- public replay API ---")
    for name, rec in replay_sig.get("functions", {}).items():
        print(
            f"function {name}{rec.get('signature') or ''}"
        )
    for name, rec in replay_sig.get("classes", {}).items():
        print(
            f"class {name}{rec.get('signature') or ''}"
        )
        for meth, sig in rec.get("methods", {}).items():
            print(f"  {meth}{sig or ''}")
    print()

    print("--- public core API ---")
    for name, rec in core_sig.get("functions", {}).items():
        print(
            f"function {name}{rec.get('signature') or ''}"
        )
    for name, rec in core_sig.get("classes", {}).items():
        print(
            f"class {name}{rec.get('signature') or ''}"
        )
        for meth, sig in rec.get("methods", {}).items():
            print(f"  {meth}{sig or ''}")
    print()

    print("--- lifecycle recommendation ---")
    for step in lifecycle["recommended_execution_plan"]:
        print(f"  {step}")
    print()

    blockers = []
    warnings = []

    if persistence_file is None:
        blockers.append(
            "v1231_evidence_has_no_single_persistence_file_with_all_three_forecast_fields"
        )

    if not lifecycle["history_load_once_supported"]:
        blockers.append(
            "source_does_not_prove_reusable_ForecastHistory_load_once_path"
        )

    if not lifecycle["reusable_core_candidates"]:
        warnings.append(
            "no_obvious_public_core_forecast_method_detected;"
            "three_date_runner_may_need_to_reuse_replay_main_internal_helpers"
        )

    ready = not blockers

    if ready:
        decision = "V148_SINGLE_LOAD_MULTI_DATE_REPLAY_DESIGN_PROVEN"
        next_gate = (
            "BUILD_THREE_DATE_SINGLE_LOAD_REPLAY_WITH_JULY10_PERSISTENCE_PARITY"
        )
    else:
        decision = "V148_SINGLE_LOAD_REPLAY_DESIGN_BLOCKED"
        next_gate = (
            "INSPECT_ONLY_REPLAY_INTERNAL_HELPERS_NEEDED_FOR_OBJECT_REUSE"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_single_load_replay_design_evidence"
        ),
        "runtime_version": VERSION,
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "model_map": str(model_map),
        "persistence_file": persistence_file,
        "replay_ast": replay_ast,
        "core_ast": core_ast,
        "replay_public_signatures": replay_sig,
        "core_public_signatures": core_sig,
        "replay_source_blocks": source_blocks(required["replay"], NEEDLES),
        "core_source_blocks": source_blocks(
            required["core"],
            [
                "class ForecastHistory",
                "def forecast",
                "def predict",
                "def replay",
                "def from_jsonl",
                "model_map",
            ],
        ),
        "lifecycle": lifecycle,
        "forecast_replay_used": False,
        "history_reread_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir / "v148_single_load_replay_design_evidence_v1232.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_single_load_replay_design_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "history": str(history),
        "model_map": str(model_map),
        "persistence_file": persistence_file,
        "history_load_once_supported": lifecycle["history_load_once_supported"],
        "reusable_core_candidates": lifecycle["reusable_core_candidates"],
        "recommended_execution_plan": lifecycle["recommended_execution_plan"],
        "full_history_materialization_authorized": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir / "v148_single_load_replay_design_summary_v1232.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"history_load_once_supported:  {lifecycle['history_load_once_supported']}")
    print(
        f"persistence_file:             "
        f"{persistence_file['path'] if persistence_file else None}"
    )
    print(
        f"reusable_core_candidates:     "
        f"{[x['name'] for x in lifecycle['reusable_core_candidates']]}"
    )
    print(f"full_history_authorized:      False")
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
