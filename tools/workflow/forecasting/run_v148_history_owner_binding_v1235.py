
from __future__ import annotations

import argparse
import ast
import importlib
import inspect
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.235"

V1233_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_single_load_helper_contract_v1233/"
    "v148_single_load_helper_contract_summary_v1233.json"
)
V1233_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_single_load_helper_contract_v1233/"
    "v148_single_load_helper_contract_evidence_v1233.json"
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
    "artifacts/current_run/04_v148_history_owner_binding_v1235"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

HISTORY_NEEDLES = [
    "from_jsonl",
    "history",
    "ForecastHistory",
    "CalibratedMultiTargetForecastingEngine",
]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def module_name_from_path(repo: Path, path: Path) -> str:
    src = repo / "src"
    rel = path.relative_to(src).with_suffix("")
    return ".".join(rel.parts)


def source_imports(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(text)
    out = []

    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            out.append({
                "kind": "from",
                "line": node.lineno,
                "module": node.module,
                "level": node.level,
                "names": [
                    {
                        "name": alias.name,
                        "asname": alias.asname,
                    }
                    for alias in node.names
                ],
                "text": ast.unparse(node),
            })
        elif isinstance(node, ast.Import):
            out.append({
                "kind": "import",
                "line": node.lineno,
                "names": [
                    {
                        "name": alias.name,
                        "asname": alias.asname,
                    }
                    for alias in node.names
                ],
                "text": ast.unparse(node),
            })

    return out


def function_blocks_with_needles(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    lines = text.splitlines()
    tree = ast.parse(text)

    out = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue

        segment = ast.get_source_segment(text, node) or ""
        lower = segment.lower()

        if not any(
            needle.lower() in lower
            for needle in HISTORY_NEEDLES
        ):
            continue

        calls = []
        assignments = []

        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                try:
                    calls.append({
                        "line": child.lineno,
                        "text": ast.unparse(child)[:5000],
                    })
                except Exception:
                    pass
            elif isinstance(child, (ast.Assign, ast.AnnAssign)):
                try:
                    assignments.append({
                        "line": child.lineno,
                        "text": ast.unparse(child)[:5000],
                    })
                except Exception:
                    pass

        start = node.lineno
        end = getattr(node, "end_lineno", node.lineno)

        out.append({
            "function": node.name,
            "line": start,
            "end_line": end,
            "args": [a.arg for a in node.args.args],
            "calls": calls,
            "assignments": assignments,
            "source": [
                {
                    "line": i,
                    "text": lines[i - 1][:3500],
                }
                for i in range(start, end + 1)
            ],
        })

    out.sort(
        key=lambda r: (
            r["line"],
            r["function"],
        )
    )
    return out


def public_object_inventory(module: Any) -> list[dict[str, Any]]:
    records = []

    for name in sorted(dir(module)):
        if name.startswith("_"):
            continue

        try:
            obj = getattr(module, name)
        except Exception:
            continue

        rec = {
            "name": name,
            "type": type(obj).__name__,
            "module": getattr(obj, "__module__", None),
            "qualname": getattr(obj, "__qualname__", None),
            "has_from_jsonl": hasattr(obj, "from_jsonl"),
            "has_forecast": hasattr(obj, "forecast"),
            "signature": None,
            "source_file": None,
        }

        try:
            if callable(obj):
                rec["signature"] = str(
                    inspect.signature(obj)
                )
        except Exception:
            pass

        try:
            rec["source_file"] = inspect.getsourcefile(obj)
        except Exception:
            pass

        if (
            rec["has_from_jsonl"]
            or rec["has_forecast"]
            or "history" in name.lower()
            or "forecast" in name.lower()
        ):
            records.append(rec)

    return records


def imported_symbol_owner(
    replay_module: Any,
    replay_path: Path,
) -> list[dict[str, Any]]:
    imports = source_imports(replay_path)
    records = []

    for imp in imports:
        for alias in imp.get("names", []):
            visible_name = alias.get("asname") or alias.get("name")
            if not visible_name:
                continue

            if not any(
                token in visible_name.lower()
                for token in (
                    "history",
                    "forecast",
                    "calibrat",
                )
            ):
                continue

            if not hasattr(replay_module, visible_name):
                continue

            obj = getattr(replay_module, visible_name)

            rec = {
                "visible_name": visible_name,
                "import_text": imp.get("text"),
                "import_line": imp.get("line"),
                "object_type": type(obj).__name__,
                "object_module": getattr(obj, "__module__", None),
                "object_qualname": getattr(obj, "__qualname__", None),
                "has_from_jsonl": hasattr(obj, "from_jsonl"),
                "has_forecast": hasattr(obj, "forecast"),
                "source_file": None,
                "signature": None,
            }

            try:
                rec["source_file"] = inspect.getsourcefile(obj)
            except Exception:
                pass

            try:
                if callable(obj):
                    rec["signature"] = str(
                        inspect.signature(obj)
                    )
            except Exception:
                pass

            records.append(rec)

    return records


def dynamic_history_owner_candidates(
    replay_module: Any,
) -> list[dict[str, Any]]:
    out = []

    for name in sorted(dir(replay_module)):
        if name.startswith("_"):
            continue

        try:
            obj = getattr(replay_module, name)
        except Exception:
            continue

        if not hasattr(obj, "from_jsonl"):
            continue

        method = getattr(obj, "from_jsonl")

        rec = {
            "visible_name": name,
            "object_type": type(obj).__name__,
            "object_module": getattr(obj, "__module__", None),
            "object_qualname": getattr(obj, "__qualname__", None),
            "source_file": None,
            "from_jsonl_signature": None,
        }

        try:
            rec["source_file"] = inspect.getsourcefile(obj)
        except Exception:
            pass

        try:
            rec["from_jsonl_signature"] = str(
                inspect.signature(method)
            )
        except Exception:
            pass

        out.append(rec)

    return out


def locate_history_call(
    function_blocks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    calls = []

    for block in function_blocks:
        for call in block["calls"]:
            lower = call["text"].lower()
            if (
                "from_jsonl" in lower
                or (
                    "history" in lower
                    and any(
                        token in lower
                        for token in (
                            "load",
                            "read",
                            "build",
                        )
                    )
                )
            ):
                calls.append({
                    "function": block["function"],
                    "function_line": block["line"],
                    **call,
                })

    return calls


def resolve_owner(
    owner_candidates: list[dict[str, Any]],
    history_calls: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not owner_candidates:
        return None

    call_text = "\n".join(
        rec["text"]
        for rec in history_calls
    ).lower()

    scored = []

    for rec in owner_candidates:
        score = 0
        visible = rec["visible_name"]

        if visible.lower() in call_text:
            score += 1000

        if "history" in visible.lower():
            score += 300

        if rec.get("from_jsonl_signature"):
            score += 100

        scored.append({
            **rec,
            "score": score,
        })

    scored.sort(
        key=lambda r: (
            -r["score"],
            r["visible_name"],
        )
    )

    return scored[0] if scored else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1233_summary": repo / V1233_SUMMARY_REL,
        "v1233_evidence": repo / V1233_EVIDENCE_REL,
        "replay": repo / REPLAY_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(required["workflow"])
    if (
        wf.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free / (1024 ** 3)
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

    src = str(repo / "src")
    if src not in sys.path:
        sys.path.insert(0, src)

    repo_text = str(repo)
    if repo_text not in sys.path:
        sys.path.insert(0, repo_text)

    replay_module_name = module_name_from_path(
        repo,
        required["replay"],
    )
    core_module_name = module_name_from_path(
        repo,
        required["core"],
    )

    replay_module = importlib.import_module(
        replay_module_name
    )
    core_module = importlib.import_module(
        core_module_name
    )

    print("--- v1.4.8 history owner binding v1.0.235 ---")
    print(
        f"replay module:                "
        f"{replay_module_name}"
    )
    print(
        f"core module:                  "
        f"{core_module_name}"
    )
    print("Forecast replay:              NO")
    print("history file read:            NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print()

    replay_imports = source_imports(
        required["replay"]
    )
    function_blocks = function_blocks_with_needles(
        required["replay"]
    )
    history_calls = locate_history_call(
        function_blocks
    )
    imported_owners = imported_symbol_owner(
        replay_module,
        required["replay"],
    )
    dynamic_owners = dynamic_history_owner_candidates(
        replay_module
    )

    owner = resolve_owner(
        dynamic_owners,
        history_calls,
    )

    print("--- replay imports ---")
    for rec in replay_imports:
        print(
            f"{rec['line']:5d}: {rec['text']}"
        )
    print()

    print("--- exact history-load calls ---")
    for rec in history_calls:
        print(
            f"{rec['function']} "
            f"line={rec['line']}: "
            f"{rec['text']}"
        )
    print()

    print("--- imported forecasting/history symbols ---")
    for rec in imported_owners:
        print(
            f"{rec['visible_name']} "
            f"module={rec['object_module']} "
            f"from_jsonl={rec['has_from_jsonl']} "
            f"forecast={rec['has_forecast']} "
            f"source={rec['source_file']}"
        )
    print()

    print("--- dynamic from_jsonl owners visible to replay ---")
    for rec in dynamic_owners:
        print(
            f"{rec['visible_name']} "
            f"module={rec['object_module']} "
            f"source={rec['source_file']} "
            f"signature={rec['from_jsonl_signature']}"
        )
    print()

    blockers = []
    warnings = []

    if owner is None:
        blockers.append(
            "no_runtime_visible_from_jsonl_owner_bound"
        )

    if not history_calls:
        blockers.append(
            "no_exact_history_load_call_found_in_replay_source"
        )

    if owner is not None:
        visible = owner["visible_name"]
        call_text = "\n".join(
            x["text"]
            for x in history_calls
        )
        if visible not in call_text:
            warnings.append(
                "selected_from_jsonl_owner_not_textually_referenced_in_history_call;"
                "inspect binding before execution"
            )

    ready = not blockers

    if ready:
        decision = (
            "V148_EXACT_HISTORY_LOADER_OWNER_BOUND"
        )
        next_gate = (
            "BUILD_CORRECTED_THREE_DATE_SINGLE_LOAD_REPLAY"
        )
    else:
        decision = (
            "V148_HISTORY_LOADER_OWNER_BINDING_BLOCKED"
        )
        next_gate = (
            "INSPECT_ONLY_REPLAY_HISTORY_HELPER_FUNCTION"
        )

    architecture = {
        "history_loader_visible_name": (
            owner["visible_name"]
            if owner
            else None
        ),
        "history_loader_object_module": (
            owner["object_module"]
            if owner
            else None
        ),
        "history_loader_source_file": (
            owner["source_file"]
            if owner
            else None
        ),
        "history_loader_from_jsonl_signature": (
            owner["from_jsonl_signature"]
            if owner
            else None
        ),
        "history_load_call_sites": history_calls,
        "patch_strategy_for_three_date_proof": (
            "patch the exact runtime-visible history-loader owner used by "
            "calibrated_replay, not calibrated_multi_target by assumption"
        ),
        "single_process": True,
        "history_physical_load_target": 1,
        "date_multiprocessing": False,
        "preserve_exact_replay_persistence_path": True,
    }

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_history_loader_owner_binding_evidence"
        ),
        "runtime_version": VERSION,
        "replay_module": replay_module_name,
        "core_module": core_module_name,
        "replay_imports": replay_imports,
        "function_blocks": function_blocks,
        "history_calls": history_calls,
        "imported_owner_records": imported_owners,
        "dynamic_from_jsonl_owners": dynamic_owners,
        "selected_owner": owner,
        "architecture": architecture,
        "forecast_replay_used": False,
        "history_file_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_history_loader_owner_binding_evidence_v1235.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_history_loader_owner_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "selected_owner": owner,
        "history_call_count": len(
            history_calls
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
        / "v148_history_loader_owner_binding_summary_v1235.json"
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
        f"history_call_count:           "
        f"{len(history_calls)}"
    )
    print(
        f"history_loader_owner:         "
        f"{owner['visible_name'] if owner else None}"
    )
    print(
        f"history_loader_module:        "
        f"{owner['object_module'] if owner else None}"
    )
    print(
        f"history_loader_source:        "
        f"{owner['source_file'] if owner else None}"
    )
    print(
        f"from_jsonl_signature:         "
        f"{owner['from_jsonl_signature'] if owner else None}"
    )
    print("history_physical_load_target: 1")
    print("date_multiprocessing:         False")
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
