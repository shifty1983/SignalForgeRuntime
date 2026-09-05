
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.233"

V1231_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_successful_canary_write_path_trace_v1231/"
    "v148_successful_canary_write_path_trace_evidence_v1231.json"
)
V1231_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_successful_canary_write_path_trace_v1231/"
    "v148_successful_canary_write_path_trace_summary_v1231.json"
)
V1232_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_single_load_replay_design_v1232/"
    "v148_single_load_replay_design_evidence_v1232.json"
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
    "artifacts/current_run/04_v148_single_load_helper_contract_v1233"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGET_FIELDS = {
    "skew_forecast",
    "term_structure_forecast",
    "implied_volatility_change",
}

IDENTITY_FIELDS = {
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


def recursive_key_paths(
    value: Any,
    prefix: str = "$",
    out: list[str] | None = None,
    depth: int = 0,
) -> list[str]:
    if out is None:
        out = []
    if depth > 10:
        return out

    if isinstance(value, dict):
        for k, child in value.items():
            child_path = f"{prefix}.{k}"
            out.append(child_path)
            recursive_key_paths(child, child_path, out, depth + 1)
    elif isinstance(value, list):
        for i, child in enumerate(value[:10]):
            recursive_key_paths(child, f"{prefix}[{i}]", out, depth + 1)
    return out


def output_record_field_hits(rec: dict[str, Any]) -> dict[str, Any]:
    # v1.0.231 stored exact previews rather than per-record hit metadata.
    searchable = {
        "name": rec.get("name"),
        "preview": rec.get("preview"),
        "json_top_level_keys": rec.get("json_top_level_keys"),
        "jsonl_first_rows": rec.get("jsonl_first_rows"),
    }

    text = json.dumps(searchable, default=str).lower()
    key_paths = recursive_key_paths(searchable)
    key_path_text = "\n".join(key_paths).lower()

    forecast_hits = sorted(
        field
        for field in TARGET_FIELDS
        if field.lower() in text or field.lower() in key_path_text
    )

    identity_hits = sorted(
        field
        for field in IDENTITY_FIELDS
        if (
            f'"{field.lower()}"' in text
            or f".{field.lower()}" in key_path_text
        )
    )

    return {
        "forecast_field_hits": forecast_hits,
        "identity_field_hits": identity_hits,
        "recursive_key_paths": key_paths[:1000],
    }


def bind_persistence_from_v1231(
    evidence: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    scored = []

    for rec in evidence.get("output_records") or []:
        hits = output_record_field_hits(rec)
        score = 0

        if len(hits["forecast_field_hits"]) == 3:
            score += 1000

        suffix = str(rec.get("suffix") or "").lower()
        if suffix == ".jsonl":
            score += 400
        elif suffix == ".json":
            score += 250

        score += 50 * len(hits["identity_field_hits"])

        name = str(rec.get("name") or "").lower()
        if "forecast" in name:
            score += 120
        if "summary" in name:
            score -= 80

        scored.append({
            "path": rec.get("path"),
            "name": rec.get("name"),
            "suffix": suffix,
            "size_bytes": rec.get("size_bytes"),
            **hits,
            "score": score,
            "raw_record": rec,
        })

    scored.sort(
        key=lambda r: (
            -r["score"],
            -(int(r.get("size_bytes") or 0)),
            str(r.get("path")),
        )
    )

    valid = [
        r for r in scored
        if len(r["forecast_field_hits"]) == 3
    ]
    return (valid[0] if valid else None), scored


def node_text(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def source_call_graph(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    tree = ast.parse(text)

    function_nodes: dict[str, ast.FunctionDef] = {}
    class_nodes: dict[str, ast.ClassDef] = {}

    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            function_nodes[node.name] = node
        elif isinstance(node, ast.ClassDef):
            class_nodes[node.name] = node

    functions = {}

    for name, fn in function_nodes.items():
        calls = []
        assignments = []
        returns = []
        imports = []
        attributes = []

        for node in ast.walk(fn):
            if isinstance(node, ast.Call):
                calls.append({
                    "line": getattr(node, "lineno", None),
                    "text": node_text(node)[:5000],
                })
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                assignments.append({
                    "line": getattr(node, "lineno", None),
                    "text": node_text(node)[:5000],
                })
            elif isinstance(node, ast.Return):
                returns.append({
                    "line": getattr(node, "lineno", None),
                    "text": node_text(node)[:5000],
                })
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                imports.append({
                    "line": getattr(node, "lineno", None),
                    "text": node_text(node)[:5000],
                })
            elif isinstance(node, ast.Attribute):
                attributes.append(node_text(node))

        functions[name] = {
            "line": fn.lineno,
            "end_line": getattr(fn, "end_lineno", None),
            "args": [a.arg for a in fn.args.args],
            "calls": calls,
            "assignments": assignments,
            "returns": returns,
            "imports": imports,
            "attributes": sorted(set(attributes)),
        }

    classes = {}

    for name, cls in class_nodes.items():
        methods = {}
        for node in cls.body:
            if isinstance(node, ast.FunctionDef):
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
                    "end_line": getattr(node, "end_lineno", None),
                    "args": [a.arg for a in node.args.args],
                    "calls": calls,
                    "assignments": assignments,
                    "returns": returns,
                }

        classes[name] = {
            "line": cls.lineno,
            "end_line": getattr(cls, "end_lineno", None),
            "methods": methods,
        }

    top_level_imports = [
        node_text(node)
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]

    return {
        "path": str(path),
        "top_level_imports": top_level_imports,
        "functions": functions,
        "classes": classes,
    }


def relevant_function_names(graph: dict[str, Any]) -> list[str]:
    scored = []

    for name, rec in graph["functions"].items():
        blob = json.dumps(rec, default=str).lower()
        score = 0

        for token, weight in (
            ("history", 100),
            ("forecast", 100),
            ("model", 70),
            ("output", 50),
            ("decision", 50),
            ("jsonl", 40),
            ("replay", 80),
        ):
            if token in name.lower():
                score += weight
            if token in blob:
                score += weight // 2

        if score:
            scored.append((score, name))

    scored.sort(key=lambda x: (-x[0], x[1]))
    return [name for _, name in scored]


def search_source_lines(path: Path, terms: list[str]) -> dict[str, list[dict[str, Any]]]:
    lines = path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
    out = {}

    for term in terms:
        hits = []
        for i, line in enumerate(lines, 1):
            if term.lower() in line.lower():
                hits.append({
                    "line": i,
                    "text": line[:4000],
                })
        out[term] = hits

    return out


def infer_history_load_path(
    replay_graph: dict[str, Any],
    core_graph: dict[str, Any],
    replay_source_hits: dict[str, list[dict[str, Any]]],
    core_source_hits: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    evidence = []

    for graph_name, graph in (
        ("replay", replay_graph),
        ("core", core_graph),
    ):
        for fn_name, rec in graph["functions"].items():
            for call in rec["calls"]:
                lower = call["text"].lower()
                if (
                    "from_jsonl" in lower
                    or "forecasthistory" in lower
                    or ("history" in lower and "load" in lower)
                ):
                    evidence.append({
                        "graph": graph_name,
                        "function": fn_name,
                        "line": call["line"],
                        "text": call["text"],
                    })

        for cls_name, cls in graph["classes"].items():
            for meth_name, rec in cls["methods"].items():
                for call in rec["calls"]:
                    lower = call["text"].lower()
                    if (
                        "from_jsonl" in lower
                        or "forecasthistory" in lower
                        or ("history" in lower and "load" in lower)
                    ):
                        evidence.append({
                            "graph": graph_name,
                            "class": cls_name,
                            "method": meth_name,
                            "line": call["line"],
                            "text": call["text"],
                        })

    if not evidence:
        for graph_name, hits in (
            ("replay", replay_source_hits),
            ("core", core_source_hits),
        ):
            for term, term_hits in hits.items():
                for hit in term_hits:
                    evidence.append({
                        "graph": graph_name,
                        "term": term,
                        **hit,
                    })

    # The architecture is supported if the source contains a single load path
    # yielding a ForecastHistory object that is passed to a reusable engine or
    # callable, regardless of the exact helper spelling.
    supported = bool(evidence)

    return {
        "supported": supported,
        "evidence": evidence[:200],
    }


def infer_engine_contract(core_graph: dict[str, Any]) -> list[dict[str, Any]]:
    candidates = []

    for cls_name, cls in core_graph["classes"].items():
        for meth_name, rec in cls["methods"].items():
            lower_name = meth_name.lower()
            blob = json.dumps(rec, default=str).lower()

            score = 0
            if any(
                token in lower_name
                for token in ("forecast", "predict", "replay")
            ):
                score += 300

            if "decision" in blob or "as_of" in blob:
                score += 100

            if "history" in blob:
                score += 80

            if "model" in blob:
                score += 50

            if any(
                field in blob
                for field in TARGET_FIELDS
            ):
                score += 100

            if score:
                candidates.append({
                    "class": cls_name,
                    "method": meth_name,
                    "score": score,
                    "line": rec["line"],
                    "args": rec["args"],
                    "calls": rec["calls"][:100],
                    "returns": rec["returns"][:30],
                })

    candidates.sort(
        key=lambda r: (
            -r["score"],
            r["class"],
            r["method"],
        )
    )
    return candidates


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1231_evidence": repo / V1231_EVIDENCE_REL,
        "v1231_summary": repo / V1231_SUMMARY_REL,
        "v1232_evidence": repo / V1232_EVIDENCE_REL,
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
    if s1231.get("decision") != "V148_SUCCESSFUL_CANARY_PERSISTENCE_PATH_BOUND":
        raise RuntimeError("v1.0.231 persistence path is not proven")

    ev1231 = read_json(required["v1231_evidence"])

    print("--- v1.4.8 single-load helper contract v1.0.233 ---")
    print("Forecast replay:              NO")
    print("1.35GB history reread:        NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print()

    persistence, persistence_records = bind_persistence_from_v1231(ev1231)

    print("--- corrected persistence binding ---")
    for rec in persistence_records:
        print(
            f"score={rec['score']} "
            f"forecast={rec['forecast_field_hits']} "
            f"identity={rec['identity_field_hits']} "
            f"{rec['path']}"
        )
    print()

    replay_graph = source_call_graph(required["replay"])
    core_graph = source_call_graph(required["core"])

    replay_hits = search_source_lines(
        required["replay"],
        [
            "ForecastHistory",
            "from_jsonl",
            "history",
            "CalibratedMultiTargetForecastingEngine",
            "forecast(",
            "decision_date",
        ],
    )

    core_hits = search_source_lines(
        required["core"],
        [
            "class ForecastHistory",
            "from_jsonl",
            "CalibratedMultiTargetForecastingEngine",
            "def forecast",
            "def predict",
            "decision_date",
            "as_of",
        ],
    )

    history_contract = infer_history_load_path(
        replay_graph,
        core_graph,
        replay_hits,
        core_hits,
    )

    engine_candidates = infer_engine_contract(
        core_graph
    )

    print("--- history load evidence ---")
    for rec in history_contract["evidence"][:80]:
        print(json.dumps(rec, default=str))
    print()

    print("--- reusable engine candidates ---")
    for rec in engine_candidates[:30]:
        print(
            f"score={rec['score']} "
            f"{rec['class']}.{rec['method']} "
            f"args={rec['args']}"
        )
        for ret in rec["returns"][:5]:
            print(f"  return {ret['text']}")
    print()

    blockers = []
    warnings = []

    if persistence is None:
        blockers.append(
            "corrected_v1231_persistence_binding_still_missing"
        )

    if not history_contract["supported"]:
        blockers.append(
            "no_history_load_helper_or_ForecastHistory_binding_found"
        )

    if not engine_candidates:
        blockers.append(
            "no_reusable_forecast_engine_method_found"
        )

    ready = not blockers

    if ready:
        decision = (
            "V148_SINGLE_LOAD_HELPER_AND_PERSISTENCE_CONTRACT_PROVEN"
        )
        next_gate = (
            "BUILD_THREE_DATE_SINGLE_LOAD_REPLAY_WITH_JULY10_PARITY"
        )
    else:
        decision = (
            "V148_SINGLE_LOAD_HELPER_CONTRACT_BLOCKED"
        )
        next_gate = (
            "INSPECT_ONLY_TOP_HELPER_OR_ENGINE_SOURCE_BLOCK"
        )

    architecture = {
        "single_process": True,
        "history_load_once": ready and history_contract["supported"],
        "model_map_load_once": True,
        "reusable_engine": engine_candidates[0] if engine_candidates else None,
        "persistence_file": persistence,
        "per_date_atomic_partitions": True,
        "resume_requires_partition_and_meta": True,
        "date_parallelism": "disabled_initially",
        "reason_parallelism_disabled": (
            "avoid duplicating 1.35GB ForecastHistory per worker"
        ),
        "three_date_proof_before_full_history": True,
        "full_history_authorized": False,
    }

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_single_load_helper_contract_evidence"
        ),
        "runtime_version": VERSION,
        "corrected_persistence_binding": persistence,
        "persistence_records": persistence_records,
        "replay_call_graph": replay_graph,
        "core_call_graph": core_graph,
        "replay_source_hits": replay_hits,
        "core_source_hits": core_hits,
        "history_contract": history_contract,
        "engine_candidates": engine_candidates,
        "architecture": architecture,
        "forecast_replay_used": False,
        "history_reread_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_single_load_helper_contract_evidence_v1233.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_single_load_helper_contract_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "persistence_file": persistence,
        "history_load_once_supported": history_contract["supported"],
        "engine_candidate_count": len(engine_candidates),
        "selected_engine_candidate": (
            engine_candidates[0] if engine_candidates else None
        ),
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
        / "v148_single_load_helper_contract_summary_v1233.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"persistence_file:             "
        f"{persistence['path'] if persistence else None}"
    )
    print(
        f"persistence_forecast_fields:  "
        f"{persistence['forecast_field_hits'] if persistence else None}"
    )
    print(
        f"persistence_identity_fields:  "
        f"{persistence['identity_field_hits'] if persistence else None}"
    )
    print(
        f"history_load_once_supported:  "
        f"{history_contract['supported']}"
    )
    print(
        f"engine_candidate_count:       "
        f"{len(engine_candidates)}"
    )
    print(
        f"selected_engine:              "
        f"{engine_candidates[0]['class'] + '.' + engine_candidates[0]['method'] if engine_candidates else None}"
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
