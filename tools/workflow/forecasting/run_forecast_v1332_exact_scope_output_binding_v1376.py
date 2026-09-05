
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.376"

PRODUCER_REL = Path(
    "tools/workflow/forecasting/"
    "run_physical_forecast_calibration_panel_binding_v1332.py"
)

V1375_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_producer_join_binding_v1375/"
    "forecast_v1332_exact_producer_join_binding_v1375.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_scope_output_binding_v1376"
)

EXPECTED_SHA = "db07cfb3518ec5ab766c66c50eba9dd0ad92833f213a6fecc909fc7625a7dd3d"

SCOPE_TERMS = (
    "decision_date",
    "required_dates",
    "dates",
    "2026-07-10",
    "1282",
    "v1256",
    "target",
    "forecast",
)

OUTPUT_TERMS = (
    "physical_forecast_calibration_panel_v1332.jsonl",
    "output",
    "out_path",
    "write",
    "open(",
    "json.dumps",
)

INPUT_TERMS = (
    "historical",
    "forecast",
    "target",
    "jsonl",
    "read",
    "required",
    "v1268",
    "v1314",
    "v220",
    "v1332",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def line_hits(source: str, terms: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    for no, line in enumerate(source.splitlines(), 1):
        low = line.lower()
        matched = [term for term in terms if term.lower() in low]
        if matched:
            out.append(
                {
                    "line": no,
                    "text": line.rstrip(),
                    "matched_terms": matched,
                }
            )
    return out


def context(source: str, hits: list[dict[str, Any]], radius: int = 5) -> list[dict[str, Any]]:
    lines = source.splitlines()
    wanted = set()
    for hit in hits:
        n = hit["line"]
        for i in range(max(1, n - radius), min(len(lines), n + radius) + 1):
            wanted.add(i)
    return [{"line": i, "text": lines[i - 1]} for i in sorted(wanted)]


def function_ranges(tree: ast.AST) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(
                {
                    "name": node.name,
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", None),
                }
            )
    return sorted(out, key=lambda x: x["line"])


def top_level_assignments(tree: ast.AST, source: str) -> list[dict[str, Any]]:
    out = []
    for node in getattr(tree, "body", []):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            names = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            else:
                targets = [node.target]

            for target in targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)

            if not names:
                continue

            seg = ast.get_source_segment(source, node)
            if seg and any(
                term.lower() in seg.lower()
                for term in (
                    "path",
                    "output",
                    "forecast",
                    "target",
                    "date",
                    "v1332",
                    "v220",
                    "v1268",
                    "v1314",
                )
            ):
                out.append(
                    {
                        "line": node.lineno,
                        "end_line": getattr(node, "end_lineno", None),
                        "names": names,
                        "source": seg,
                    }
                )
    return out


def call_inventory(tree: ast.AST, source: str) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        seg = ast.get_source_segment(source, node)
        if not seg:
            continue
        low = seg.lower()
        if any(
            term in low
            for term in (
                "read",
                "open",
                "write",
                "json",
                "path",
                "date",
                "target",
                "forecast",
            )
        ):
            out.append(
                {
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", None),
                    "source": seg,
                }
            )
    return sorted(out, key=lambda x: x["line"])[:300]


def literal_inventory(tree: ast.AST) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            low = v.lower()
            if any(
                term in low
                for term in (
                    "jsonl",
                    "v1332",
                    "v220",
                    "v1268",
                    "v1314",
                    "2026-07-10",
                    "decision_date",
                    "target_realization_date",
                )
            ):
                out.append({"line": node.lineno, "value": v})
    return sorted(out, key=lambda x: x["line"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    producer = repo / PRODUCER_REL
    v1375_path = repo / V1375_REL

    if not producer.is_file():
        raise RuntimeError(f"producer missing: {producer}")
    if not v1375_path.is_file():
        raise RuntimeError(f"v1375 evidence missing: {v1375_path}")

    v1375 = read_json(v1375_path)

    if v1375.get("is_ready") is not True:
        raise RuntimeError("v1375 is not ready")
    if v1375.get("decision") != "V1332_EXACT_PRODUCER_JOIN_AND_CHRONOLOGY_BOUND":
        raise RuntimeError("v1375 decision mismatch")
    if v1375.get("next_gate") != "BUILD_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_FROM_EXACT_V1332_PRODUCER":
        raise RuntimeError("v1375 next gate mismatch")

    actual_sha = sha256_file(producer)
    if actual_sha != EXPECTED_SHA:
        raise RuntimeError(
            f"v1332 producer SHA changed: {actual_sha} != {EXPECTED_SHA}"
        )

    source = producer.read_text(encoding="utf-8-sig", errors="replace")
    tree = ast.parse(source)

    scope_hits = line_hits(source, SCOPE_TERMS)
    output_hits = line_hits(source, OUTPUT_TERMS)
    input_hits = line_hits(source, INPUT_TERMS)

    scope_context = context(source, scope_hits, radius=4)
    output_context = context(source, output_hits, radius=4)
    input_context = context(source, input_hits, radius=3)

    assignments = top_level_assignments(tree, source)
    calls = call_inventory(tree, source)
    literals = literal_inventory(tree)
    functions = function_ranges(tree)

    # High signal checks we need before making an ephemeral derivative.
    has_output_literal = any(
        "physical_forecast_calibration_panel_v1332.jsonl" in x["value"]
        for x in literals
    )
    has_decision_date = any(
        "decision_date" in x["text"]
        for x in scope_hits
    )
    has_target_realization_date = (
        "target_realization_date" in source
    )

    # Determine whether producer itself has a stale terminal literal. This is
    # informational; we do not assume it must exist.
    stale_terminal_hits = [
        h for h in scope_hits if "2026-07-10" in h["text"]
    ]
    stale_count_hits = [
        h for h in scope_hits if "1282" in h["text"]
    ]

    # Detect output write call(s) around the known panel filename.
    output_write_calls = [
        c for c in calls
        if (
            "physical_forecast_calibration_panel_v1332.jsonl" in c["source"]
            or (
                ("write" in c["source"].lower() or "open" in c["source"].lower())
                and "jsonl" in c["source"].lower()
            )
        )
    ]

    blockers = []
    if not has_output_literal:
        blockers.append("v1332_output_literal_not_found")
    if not has_decision_date:
        blockers.append("decision_date_logic_not_found")
    if not has_target_realization_date:
        blockers.append("target_realization_date_logic_not_found")
    if not output_hits:
        blockers.append("output_write_logic_not_found")
    if not input_hits:
        blockers.append("input_binding_logic_not_found")

    ready = not blockers

    result = {
        "artifact_type": "signalforge_forecast_v1332_exact_scope_output_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_EXACT_DATE_SCOPE_INPUT_AND_OUTPUT_WRITE_PATH_BOUND"
            if ready
            else "V1332_EXACT_SCOPE_OUTPUT_BINDING_BLOCKED"
        ),
        "producer": str(producer),
        "producer_sha256": actual_sha,
        "expected_producer_sha256": EXPECTED_SHA,
        "function_ranges": functions,
        "top_level_assignments": assignments,
        "string_literals": literals,
        "scope_hits": scope_hits,
        "scope_context": scope_context,
        "input_hits": input_hits,
        "input_context": input_context,
        "output_hits": output_hits,
        "output_context": output_context,
        "call_inventory": calls,
        "output_write_calls": output_write_calls,
        "stale_terminal_literal_hits": stale_terminal_hits,
        "stale_1282_literal_hits": stale_count_hits,
        "has_output_literal": has_output_literal,
        "has_decision_date_logic": has_decision_date,
        "has_target_realization_date_logic": has_target_realization_date,
        "sidecar_scope_delta_count": 31,
        "producer_source_mutation": False,
        "old_panel_mutation": False,
        "full_v1332_rebuild_authorized": False,
        "historical_forecast_replay_required": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "CREATE_EPHEMERAL_V1332_31_DATE_SIDECAR_DERIVATIVE_FROM_BOUND_SCOPE_AND_OUTPUT"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1376_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "forecast_v1332_exact_scope_output_binding_v1376.json"
    write_json(out_path, result)

    print("--- Forecast v1332 exact scope/output binding v1.0.376 ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"producer_sha_match:               {actual_sha == EXPECTED_SHA}")
    print(f"function_count:                   {len(functions)}")
    print(f"scope_hit_count:                  {len(scope_hits)}")
    print(f"input_hit_count:                  {len(input_hits)}")
    print(f"output_hit_count:                 {len(output_hits)}")
    print(f"output_write_call_count:          {len(output_write_calls)}")
    print(f"stale_2026_07_10_hits:            {len(stale_terminal_hits)}")
    print(f"stale_1282_hits:                  {len(stale_count_hits)}")
    print(f"has_decision_date_logic:          {has_decision_date}")
    print(f"has_target_realization_date:      {has_target_realization_date}")
    print(f"sidecar_scope_delta_count:        31")
    print(f"producer_source_mutation:         False")
    print(f"old_panel_mutation:               False")
    print(f"full_v1332_rebuild:               NOT_AUTHORIZED")
    print(f"historical_forecast_replay:       False")
    print(f"workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for b in blockers:
        print(f"  BLOCKER: {b}")

    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
