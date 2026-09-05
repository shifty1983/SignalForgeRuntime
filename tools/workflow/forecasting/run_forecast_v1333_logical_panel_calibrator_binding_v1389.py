
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.389"

V1388_REL = Path(
    "artifacts/current_run/"
    "04_forecast_logical_combined_panel_sparse_target_reconciliation_v1388/"
    "forecast_logical_combined_panel_sparse_target_reconciliation_v1388.json"
)
V1388_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "04_forecast_logical_combined_panel_sparse_target_reconciliation_v1388/"
    "logical_combined_calibration_panel_manifest_v1388.json"
)

V1333_PRODUCER_REL = Path(
    "tools/workflow/forecasting/"
    "run_expanding_walk_forward_physical_forecast_calibration_v1333.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_logical_panel_calibrator_binding_v1389"
)

TARGET_COORDINATES = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)
HORIZONS = (5, 10, 20, 40, 60)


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


def node_source(source: str, node: ast.AST) -> str:
    return ast.get_source_segment(source, node) or ""


def assigned_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    else:
        return []

    out = []
    for target in targets:
        if isinstance(target, ast.Name):
            out.append(target.id)
    return out


def loaded_names(node: ast.AST) -> list[str]:
    return sorted({
        n.id
        for n in ast.walk(node)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    })


def call_name(call: ast.Call) -> str:
    fn = call.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        parts = [fn.attr]
        cur = fn.value
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))
    return ""


def context_lines(
    source: str,
    start: int,
    end: int,
    radius: int = 3,
) -> list[dict[str, Any]]:
    lines = source.splitlines()
    lo = max(1, start - radius)
    hi = min(len(lines), end + radius)
    return [
        {"line": i, "text": lines[i - 1]}
        for i in range(lo, hi + 1)
    ]


def find_main(tree: ast.Module) -> ast.FunctionDef:
    matches = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    ]
    if len(matches) != 1:
        raise RuntimeError(f"expected one main(), found {len(matches)}")
    return matches[0]


def collect_assignments(source: str, fn: ast.FunctionDef) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(fn):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        names = assigned_names(node)
        if not names:
            continue
        seg = node_source(source, node)
        out.append({
            "line": node.lineno,
            "end_line": getattr(node, "end_lineno", node.lineno),
            "names": names,
            "source": seg,
            "loaded_names": loaded_names(node),
        })
    out.sort(key=lambda r: (r["line"], r["names"]))
    return out


def collect_calls(source: str, fn: ast.FunctionDef) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        out.append({
            "line": node.lineno,
            "end_line": getattr(node, "end_lineno", node.lineno),
            "name": call_name(node),
            "source": node_source(source, node),
            "loaded_names": loaded_names(node),
        })
    out.sort(key=lambda r: r["line"])
    return out


def collect_conditions(source: str, fn: ast.FunctionDef) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(fn):
        if isinstance(node, ast.If):
            seg = node_source(source, node)
            out.append({
                "line": node.lineno,
                "end_line": getattr(node, "end_lineno", node.lineno),
                "source": seg,
                "test_source": node_source(source, node.test),
                "loaded_names": loaded_names(node.test),
            })
    out.sort(key=lambda r: r["line"])
    return out


def find_string_constants(tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append({
                "line": getattr(node, "lineno", None),
                "value": node.value,
            })
    return out


def matching_records(records, terms):
    hits = []
    for rec in records:
        hay = (
            str(rec.get("source", ""))
            + "\n"
            + str(rec.get("test_source", ""))
            + "\n"
            + " ".join(rec.get("names", []))
            + "\n"
            + " ".join(rec.get("loaded_names", []))
        ).lower()
        if any(term.lower() in hay for term in terms):
            hits.append(rec)
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1388_path = repo / V1388_REL
    manifest_path = repo / V1388_MANIFEST_REL
    producer = repo / V1333_PRODUCER_REL

    for label, path in (
        ("v1388 evidence", v1388_path),
        ("v1388 logical manifest", manifest_path),
        ("v1333 calibration producer", producer),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1388 = read_json(v1388_path)
    manifest = read_json(manifest_path)

    if v1388.get("is_ready") is not True:
        raise RuntimeError("v1388 is not ready")
    if v1388.get("decision") != (
        "V1332_PLUS_V1383_LOGICAL_COMBINED_CALIBRATION_PANEL_READY"
    ):
        raise RuntimeError("v1388 decision mismatch")

    if manifest.get("status") != "READY":
        raise RuntimeError("v1388 logical manifest is not READY")
    if manifest.get("storage_mode") != "TWO_FILE_LOGICAL_UNION_NO_COPY":
        raise RuntimeError("unexpected logical panel storage mode")
    if manifest.get("cross_file_decision_date_overlap_count") != 0:
        raise RuntimeError("logical panel has cross-file date overlap")

    components = manifest.get("components_in_order") or []
    if len(components) != 2:
        raise RuntimeError(
            f"logical panel component count is {len(components)}, expected 2"
        )

    source = producer.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    tree = ast.parse(source)
    main_fn = find_main(tree)

    assignments = collect_assignments(source, main_fn)
    calls = collect_calls(source, main_fn)
    conditions = collect_conditions(source, main_fn)
    strings = find_string_constants(tree)

    producer_sha = sha256_file(producer)

    # Panel input binding.
    panel_terms = (
        "panel",
        "calibration_panel",
        "jsonl",
    )
    panel_assignment_hits = matching_records(assignments, panel_terms)
    panel_call_hits = matching_records(calls, panel_terms)

    # Read/open behavior.
    read_calls = [
        rec for rec in calls
        if any(
            token in rec["name"].lower()
            or token in rec["source"].lower()
            for token in ("open", "read_text", "json.loads")
        )
    ]

    # Chronology / leakage binding.
    chronology_terms = (
        "target_realization_date",
        "prediction_decision_date",
        "decision_date",
        "realization",
        "leak",
        "available",
    )
    chronology_assignments = matching_records(
        assignments,
        chronology_terms,
    )
    chronology_conditions = matching_records(
        conditions,
        chronology_terms,
    )

    # Cell / target / horizon binding.
    cell_terms = (
        "atm_iv_change",
        "skew_25delta_iv_change",
        "atm_term_slope_change",
        "horizon",
        "target",
        "cell",
    )
    cell_assignments = matching_records(assignments, cell_terms)
    cell_conditions = matching_records(conditions, cell_terms)

    # Calibration / baseline / selection binding.
    calibration_terms = (
        "zero",
        "baseline",
        "mae",
        "mse",
        "rmse",
        "loss",
        "calibr",
        "fallback",
        "selected",
        "oos",
        "walk",
        "expanding",
    )
    calibration_assignments = matching_records(
        assignments,
        calibration_terms,
    )
    calibration_conditions = matching_records(
        conditions,
        calibration_terms,
    )
    calibration_calls = matching_records(
        calls,
        calibration_terms,
    )

    # Output bindings.
    output_terms = (
        "out_dir",
        "result_path",
        "output",
        "write_json",
        "write_text",
        "json.dump",
    )
    output_assignments = matching_records(assignments, output_terms)
    output_calls = matching_records(calls, output_terms)

    # CLI binding.
    cli_calls = [
        rec for rec in calls
        if "add_argument" in rec["name"]
        or "add_argument" in rec["source"]
    ]

    # Source-level exact semantic presence checks.
    source_lower = source.lower()

    exact_target_presence = {
        target: target in source
        for target in TARGET_COORDINATES
    }
    exact_horizon_presence = {
        str(h): bool(re.search(rf"(?<!\d){h}(?!\d)", source))
        for h in HORIZONS
    }

    strict_training_rule_text_present = (
        "target_realization_date" in source
        and "prediction_decision_date" in source
        and "<" in source
    )

    zero_baseline_text_present = (
        "zero" in source_lower
        and "baseline" in source_lower
    )

    # Does v1333 currently accept one panel path or multiple?
    obvious_multi_input_support = any(
        token in source_lower
        for token in (
            "panel_paths",
            "input_paths",
            "component_paths",
            "logical_combined",
            "components_in_order",
        )
    )

    # Identify likely variables bound to panel paths.
    likely_panel_variables = sorted({
        name
        for rec in panel_assignment_hits
        for name in rec.get("names", [])
        if "panel" in name.lower()
        or "input" in name.lower()
    })

    # Detect likely eager materialization.
    list_materialization_hits = []
    for rec in assignments:
        src = rec["source"].lower()
        if any(
            token in src
            for token in (
                "list(",
                ".readlines(",
                "json.loads",
            )
        ):
            list_materialization_hits.append(rec)

    blockers = []

    if not panel_assignment_hits and not panel_call_hits:
        blockers.append("v1333_panel_input_binding_not_found")

    if not chronology_conditions:
        blockers.append("v1333_chronology_condition_binding_not_found")

    for target, present in exact_target_presence.items():
        if not present:
            blockers.append(f"v1333_target_coordinate_missing_{target}")

    if not all(exact_horizon_presence.values()):
        missing = [
            h for h, present in exact_horizon_presence.items()
            if not present
        ]
        blockers.append(
            "v1333_horizon_binding_incomplete:" + ",".join(missing)
        )

    if not calibration_assignments and not calibration_calls:
        blockers.append("v1333_calibration_logic_binding_not_found")

    # This is a binding stage, so single-file input is not itself a blocker.
    # It determines the adapter we build next.
    ready = not blockers

    if ready:
        if obvious_multi_input_support:
            next_gate = (
                "CREATE_V1333_LOGICAL_TWO_FILE_INPUT_ADAPTER_WITHOUT_STATISTICAL_CHANGE"
            )
            input_mode = "MULTI_INPUT_SUPPORT_PRESENT_OR_NEAR_NATIVE"
        else:
            next_gate = (
                "CREATE_EPHEMERAL_V1333_LOGICAL_TWO_FILE_STREAM_ADAPTER"
            )
            input_mode = "SINGLE_PANEL_INPUT_REQUIRES_EPHEMERAL_TWO_FILE_ADAPTER"
    else:
        next_gate = "RECONCILE_ONLY_REPORTED_V1389_BINDING_BLOCKERS"
        input_mode = "UNRESOLVED"

    result = {
        "artifact_type":
            "signalforge_forecast_v1333_logical_panel_calibrator_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1333_CALIBRATOR_INPUT_CHRONOLOGY_CELL_AND_BASELINE_SEMANTICS_BOUND"
            if ready
            else "V1333_CALIBRATOR_BINDING_BLOCKED"
        ),
        "v1388_evidence": str(v1388_path),
        "logical_panel_manifest": str(manifest_path),
        "logical_panel_component_count": len(components),
        "logical_panel_components": components,
        "v1333_producer": str(producer),
        "v1333_producer_sha256": producer_sha,
        "producer_function_count": len([
            node for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]),
        "cli_calls": cli_calls,
        "panel_input_binding": {
            "assignment_hits": panel_assignment_hits,
            "call_hits": panel_call_hits,
            "likely_panel_variables": likely_panel_variables,
            "read_calls": read_calls,
            "obvious_multi_input_support": obvious_multi_input_support,
            "input_mode": input_mode,
            "list_materialization_hits": list_materialization_hits,
        },
        "chronology_binding": {
            "assignment_hits": chronology_assignments,
            "condition_hits": chronology_conditions,
            "strict_training_rule_text_present":
                strict_training_rule_text_present,
            "required_rule":
                "target_realization_date < prediction_decision_date",
        },
        "cell_binding": {
            "target_coordinates": list(TARGET_COORDINATES),
            "target_coordinate_source_presence": exact_target_presence,
            "horizons": list(HORIZONS),
            "horizon_source_presence": exact_horizon_presence,
            "assignment_hits": cell_assignments,
            "condition_hits": cell_conditions,
        },
        "calibration_binding": {
            "assignment_hits": calibration_assignments,
            "condition_hits": calibration_conditions,
            "call_hits": calibration_calls,
            "zero_baseline_text_present": zero_baseline_text_present,
        },
        "output_binding": {
            "assignment_hits": output_assignments,
            "call_hits": output_calls,
        },
        "string_constants_of_interest": [
            rec for rec in strings
            if any(
                token in rec["value"].lower()
                for token in (
                    "panel",
                    "calibr",
                    "baseline",
                    "zero",
                    "target_realization",
                    "oos",
                    "walk",
                )
            )
        ],
        "logical_panel_mutation": False,
        "v1333_source_mutation": False,
        "calibration_execution": False,
        "model_fitting": False,
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "forecast_v1333_logical_panel_calibrator_binding_v1389.json"
    )
    write_json(out_path, result)

    print(
        "--- Forecast v1333 logical-panel calibrator binding "
        "v1.0.389 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"v1333_producer_sha256:            {producer_sha}")
    print(f"logical_panel_component_count:    {len(components)}")
    print(
        f"panel_assignment_hit_count:       "
        f"{len(panel_assignment_hits)}"
    )
    print(
        f"panel_call_hit_count:             "
        f"{len(panel_call_hits)}"
    )
    print(
        f"likely_panel_variables:           "
        f"{likely_panel_variables}"
    )
    print(
        f"obvious_multi_input_support:      "
        f"{obvious_multi_input_support}"
    )
    print(f"input_mode:                        {input_mode}")
    print(
        f"chronology_condition_hit_count:   "
        f"{len(chronology_conditions)}"
    )
    print(
        f"strict_training_rule_text_present:"
        f"{strict_training_rule_text_present}"
    )
    print(
        f"target_coordinate_source_presence:"
        f"{exact_target_presence}"
    )
    print(
        f"horizon_source_presence:          "
        f"{exact_horizon_presence}"
    )
    print(
        f"calibration_assignment_hit_count: "
        f"{len(calibration_assignments)}"
    )
    print(
        f"calibration_call_hit_count:       "
        f"{len(calibration_calls)}"
    )
    print(
        f"zero_baseline_text_present:       "
        f"{zero_baseline_text_present}"
    )
    print(
        f"eager_materialization_hit_count:  "
        f"{len(list_materialization_hits)}"
    )
    print("calibration_execution:            False")
    print("model_fitting:                    False")
    print("v1333_source_mutation:            False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print()
    print("--- panel input binding hits ---")
    for rec in panel_assignment_hits[:20]:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['names']}: {rec['source'][:1000]}"
        )
    for rec in panel_call_hits[:20]:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['name']}: {rec['source'][:1000]}"
        )

    print()
    print("--- chronology condition hits ---")
    for rec in chronology_conditions[:30]:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"test={rec['test_source']} "
            f"source={rec['source'][:1200]}"
        )

    print()
    print("--- calibration/baseline hits ---")
    for rec in calibration_assignments[:30]:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['names']}: {rec['source'][:1000]}"
        )
    for rec in calibration_conditions[:30]:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"test={rec['test_source']}"
        )
    for rec in calibration_calls[:30]:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['name']}: {rec['source'][:1000]}"
        )

    print()
    print(f"next_gate:                         {next_gate}")
    print(f"evidence:                          {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
