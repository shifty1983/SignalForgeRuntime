
from __future__ import annotations

import argparse
import ast
import importlib
import inspect
import json
import shutil
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.236"

CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
REPLAY_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_replay.py"
)
V1228_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_usable_forecast_history_binding_v1228/"
    "v148_usable_forecast_history_binding_summary_v1228.json"
)
V1233_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_single_load_helper_contract_v1233/"
    "v148_single_load_helper_contract_summary_v1233.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_private_history_contract_v1236"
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


def node_text(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def containing_class_for_line(
    tree: ast.AST,
    line_no: int,
) -> ast.ClassDef | None:
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue

        end = getattr(node, "end_lineno", node.lineno)
        if node.lineno <= line_no <= end:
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


def containing_function_for_line(
    tree: ast.AST,
    line_no: int,
) -> ast.FunctionDef | None:
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue

        end = getattr(node, "end_lineno", node.lineno)
        if node.lineno <= line_no <= end:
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


def source_context(
    path: Path,
    start: int,
    end: int,
) -> list[dict[str, Any]]:
    lines = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    ).splitlines()

    return [
        {
            "line": i,
            "text": lines[i - 1][:3500],
        }
        for i in range(
            max(1, start),
            min(len(lines), end) + 1,
        )
    ]


def class_contract(
    path: Path,
    class_node: ast.ClassDef,
) -> dict[str, Any]:
    methods = {}

    for node in class_node.body:
        if not isinstance(node, ast.FunctionDef):
            continue

        calls = []
        assignments = []
        returns = []

        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                calls.append({
                    "line": getattr(child, "lineno", None),
                    "text": node_text(child)[:5000],
                })
            elif isinstance(child, (ast.Assign, ast.AnnAssign)):
                assignments.append({
                    "line": getattr(child, "lineno", None),
                    "text": node_text(child)[:5000],
                })
            elif isinstance(child, ast.Return):
                returns.append({
                    "line": getattr(child, "lineno", None),
                    "text": node_text(child)[:5000],
                })

        methods[node.name] = {
            "line": node.lineno,
            "end_line": getattr(node, "end_lineno", node.lineno),
            "args": [a.arg for a in node.args.args],
            "calls": calls,
            "assignments": assignments,
            "returns": returns,
        }

    return {
        "name": class_node.name,
        "line": class_node.lineno,
        "end_line": getattr(class_node, "end_lineno", class_node.lineno),
        "methods": methods,
        "source": source_context(
            path,
            class_node.lineno,
            min(
                getattr(class_node, "end_lineno", class_node.lineno),
                class_node.lineno + 260,
            ),
        ),
    }


def all_calls_referencing(
    path: Path,
    needle: str,
) -> list[dict[str, Any]]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(text)
    out = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        txt = node_text(node)
        if needle.lower() not in txt.lower():
            continue

        owner_fn = None
        owner_cls = None

        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            end = getattr(fn, "end_lineno", fn.lineno)
            if fn.lineno <= node.lineno <= end:
                if owner_fn is None or (
                    end - fn.lineno
                    < getattr(owner_fn, "end_lineno", owner_fn.lineno)
                    - owner_fn.lineno
                ):
                    owner_fn = fn

        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef):
                continue
            end = getattr(cls, "end_lineno", cls.lineno)
            if cls.lineno <= node.lineno <= end:
                if owner_cls is None or (
                    end - cls.lineno
                    < getattr(owner_cls, "end_lineno", owner_cls.lineno)
                    - owner_cls.lineno
                ):
                    owner_cls = cls

        out.append({
            "line": node.lineno,
            "call": txt[:5000],
            "function": owner_fn.name if owner_fn else None,
            "class": owner_cls.name if owner_cls else None,
        })

    return out


def engine_contract(
    path: Path,
    engine_name: str,
) -> dict[str, Any] | None:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(text)

    target = None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == engine_name:
            target = node
            break

    if target is None:
        return None

    return class_contract(
        path,
        target,
    )


def runtime_private_binding(
    repo: Path,
    core_path: Path,
    class_name: str,
) -> dict[str, Any]:
    src = str(repo / "src")
    if src not in sys.path:
        sys.path.insert(0, src)

    module_name = ".".join(
        core_path.relative_to(
            repo / "src"
        ).with_suffix("").parts
    )
    module = importlib.import_module(
        module_name
    )

    exists = hasattr(
        module,
        class_name,
    )

    rec = {
        "module": module_name,
        "class_name": class_name,
        "runtime_visible": exists,
        "signature": None,
        "from_jsonl_signature": None,
        "source_file": None,
    }

    if not exists:
        return rec

    obj = getattr(
        module,
        class_name,
    )

    try:
        rec["signature"] = str(
            inspect.signature(obj)
        )
    except Exception:
        pass

    if hasattr(obj, "from_jsonl"):
        try:
            rec["from_jsonl_signature"] = str(
                inspect.signature(
                    getattr(obj, "from_jsonl")
                )
            )
        except Exception:
            pass

    try:
        rec["source_file"] = inspect.getsourcefile(
            obj
        )
    except Exception:
        pass

    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "core": repo / CORE_REL,
        "replay": repo / REPLAY_REL,
        "v1233_summary": repo / V1233_SUMMARY_REL,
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

    s1233 = read_json(
        required["v1233_summary"]
    )
    if (
        s1233.get("decision")
        != "V148_SINGLE_LOAD_HELPER_AND_PERSISTENCE_CONTRACT_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.233 helper contract is not proven"
        )

    core_text = required["core"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    core_tree = ast.parse(
        core_text
    )

    # v1.0.228 established the error at line 162 in this source.
    error_line = 162

    history_class_node = (
        containing_class_for_line(
            core_tree,
            error_line,
        )
    )
    history_fn_node = (
        containing_function_for_line(
            core_tree,
            error_line,
        )
    )

    print("--- v1.4.8 private history contract v1.0.236 ---")
    print(
        f"core source:                  "
        f"{required['core']}"
    )
    print(
        f"bound loader line:            "
        f"{error_line}"
    )
    print(
        f"containing class:             "
        f"{history_class_node.name if history_class_node else None}"
    )
    print(
        f"containing function:          "
        f"{history_fn_node.name if history_fn_node else None}"
    )
    print("Forecast replay:              NO")
    print("history data read:            NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print()

    blockers = []
    warnings = []

    if history_class_node is None:
        blockers.append(
            "no_class_contains_known_from_jsonl_error_line_162"
        )

    if history_fn_node is None:
        blockers.append(
            "no_function_contains_known_from_jsonl_error_line_162"
        )

    history_contract = None
    runtime_binding = None
    constructor_calls = []
    replay_calls = []

    if history_class_node is not None:
        history_contract = class_contract(
            required["core"],
            history_class_node,
        )

        runtime_binding = runtime_private_binding(
            repo,
            required["core"],
            history_class_node.name,
        )

        constructor_calls = all_calls_referencing(
            required["core"],
            history_class_node.name,
        )

        replay_calls = all_calls_referencing(
            required["replay"],
            history_class_node.name,
        )

    engine = engine_contract(
        required["core"],
        "CalibratedMultiTargetForecastingEngine",
    )

    print("--- private history class contract ---")
    if history_contract:
        print(
            f"class:                        "
            f"{history_contract['name']}"
        )
        for name, rec in history_contract["methods"].items():
            print(
                f"  {name} "
                f"line={rec['line']} "
                f"args={rec['args']}"
            )
    print()

    print("--- runtime private binding ---")
    print(
        json.dumps(
            runtime_binding,
            indent=2,
            default=str,
        )
        if runtime_binding
        else "None"
    )
    print()

    print("--- core constructor/reference calls ---")
    for rec in constructor_calls:
        print(
            f"line={rec['line']} "
            f"class={rec['class']} "
            f"function={rec['function']} "
            f"{rec['call']}"
        )
    print()

    print("--- replay references to private history class ---")
    for rec in replay_calls:
        print(
            f"line={rec['line']} "
            f"function={rec['function']} "
            f"{rec['call']}"
        )
    print()

    print("--- engine constructor/forecast contract ---")
    if engine:
        for method in (
            "__init__",
            "forecast",
        ):
            rec = (
                engine["methods"].get(method)
                if engine
                else None
            )
            if rec:
                print(
                    f"{method}: "
                    f"args={rec['args']} "
                    f"line={rec['line']}"
                )
                for call in rec["calls"][:50]:
                    print(
                        f"  call line={call['line']}: "
                        f"{call['text']}"
                    )
                for assignment in rec["assignments"][:50]:
                    print(
                        f"  assign line={assignment['line']}: "
                        f"{assignment['text']}"
                    )
                for ret in rec["returns"][:20]:
                    print(
                        f"  return line={ret['line']}: "
                        f"{ret['text']}"
                    )
    print()

    if (
        runtime_binding
        and not runtime_binding.get(
            "runtime_visible"
        )
    ):
        blockers.append(
            "private_history_class_not_runtime_visible_in_core_module"
        )

    if (
        runtime_binding
        and runtime_binding.get(
            "from_jsonl_signature"
        ) is None
    ):
        blockers.append(
            "private_history_class_has_no_runtime_from_jsonl"
        )

    if engine is None:
        blockers.append(
            "CalibratedMultiTargetForecastingEngine_not_found"
        )

    # We do not require replay.py to reference the private class directly.
    # The engine/core helper may own history loading.
    ready = not blockers

    if ready:
        decision = (
            "V148_PRIVATE_HISTORY_CLASS_AND_ENGINE_CONTRACT_PROVEN"
        )
        next_gate = (
            "BUILD_CORRECTED_THREE_DATE_SINGLE_LOAD_REPLAY_USING_PRIVATE_OWNER"
        )
    else:
        decision = (
            "V148_PRIVATE_HISTORY_CONTRACT_BLOCKED"
        )
        next_gate = (
            "INSPECT_ONLY_CORE_CALL_SITE_USING_PRIVATE_HISTORY_CLASS"
        )

    architecture = {
        "history_class_name": (
            history_class_node.name
            if history_class_node
            else None
        ),
        "history_class_runtime_binding": (
            runtime_binding
        ),
        "engine_class": (
            "CalibratedMultiTargetForecastingEngine"
            if engine
            else None
        ),
        "history_physical_load_target": 1,
        "single_process": True,
        "date_multiprocessing": False,
        "reuse_exact_existing_replay_persistence_path": True,
        "patch_strategy": (
            "cache the exact private history class from_jsonl result and "
            "replace only that classmethod during the three-date proof"
        ),
    }

    out_dir = (
        repo / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_private_history_contract_evidence"
        ),
        "runtime_version": VERSION,
        "known_loader_error_line": error_line,
        "history_class_contract": history_contract,
        "history_function": (
            {
                "name": history_fn_node.name,
                "line": history_fn_node.lineno,
                "end_line": getattr(
                    history_fn_node,
                    "end_lineno",
                    history_fn_node.lineno,
                ),
                "args": [
                    a.arg
                    for a in history_fn_node.args.args
                ],
            }
            if history_fn_node
            else None
        ),
        "runtime_binding": runtime_binding,
        "core_history_class_calls": constructor_calls,
        "replay_history_class_calls": replay_calls,
        "engine_contract": engine,
        "architecture": architecture,
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_private_history_contract_evidence_v1236.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_private_history_contract_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "history_class_name": (
            history_class_node.name
            if history_class_node
            else None
        ),
        "history_method_name": (
            history_fn_node.name
            if history_fn_node
            else None
        ),
        "history_runtime_visible": (
            runtime_binding.get(
                "runtime_visible"
            )
            if runtime_binding
            else False
        ),
        "from_jsonl_signature": (
            runtime_binding.get(
                "from_jsonl_signature"
            )
            if runtime_binding
            else None
        ),
        "engine_found": (
            engine is not None
        ),
        "architecture": architecture,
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
        / "v148_private_history_contract_summary_v1236.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print("--- compact result ---")
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{decision}"
    )
    print(
        f"history_class_name:           "
        f"{summary['history_class_name']}"
    )
    print(
        f"history_method_name:          "
        f"{summary['history_method_name']}"
    )
    print(
        f"history_runtime_visible:      "
        f"{summary['history_runtime_visible']}"
    )
    print(
        f"from_jsonl_signature:         "
        f"{summary['from_jsonl_signature']}"
    )
    print(
        f"engine_found:                 "
        f"{summary['engine_found']}"
    )
    print(
        "history_physical_load_target: 1"
    )
    print(
        "date_multiprocessing:         False"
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
