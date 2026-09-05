from __future__ import annotations

import argparse
import ast
import json
import math
import pickletools
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.148"
DAY = "2026-08-27"

V147_SUMMARY_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_recovery_v1147/"
    "surface_factor_inverse_transform_recovery_summary_v1147.json"
)
V147_CONTRACT_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_recovery_v1147/"
    "surface_factor_inverse_transform_contract_v1147.json"
)
V145_INTERPRETATION_REL = Path(
    "artifacts/current_run/04_surface_target_metadata_recovery_v1145/"
    "surface_target_metadata_interpretation_v1145.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148"
)

FIELDS = {
    "skew_forecast": {
        "aliases": (
            "skew_forecast",
            "forward_skew",
            "skew",
        ),
        "physical_reference": "25-delta put IV minus 25-delta call IV",
    },
    "term_structure_forecast": {
        "aliases": (
            "term_structure_forecast",
            "forward_term_structure",
            "term_structure",
            "term",
        ),
        "physical_reference": "annualized ATM term slope",
    },
}

SEARCH_ROOTS = (
    Path("src/signalforge/engines/forecasting"),
    Path("src/signalforge/decision_architecture"),
    Path("config"),
    Path("tools/workflow"),
    Path("artifacts/current_run/02_forecast"),
)

SERIALIZED_ROOTS = (
    Path("artifacts/current_run/02_forecast"),
    Path("artifacts"),
)

TEXT_SUFFIXES = {
    ".py", ".json", ".jsonl", ".md", ".txt", ".yaml", ".yml",
    ".toml", ".csv", ".ini", ".cfg", ".ps1",
}
SERIALIZED_SUFFIXES = {".pkl", ".pickle", ".joblib", ".bin", ".model"}

MAX_TEXT_BYTES = 30_000_000
MAX_SERIALIZED_BYTES = 300_000_000
MAX_CONTEXTS = 400
MAX_PICKLE_STRINGS = 8000

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TRANSFORM_TERMS = (
    "inverse_transform",
    "inverse transform",
    "standardscaler",
    "standard_scaler",
    "robustscaler",
    "robust_scaler",
    "minmaxscaler",
    "minmax_scaler",
    "quantiletransformer",
    "powertransformer",
    "target_scaler",
    "output_scaler",
    "response_scaler",
    "label_scaler",
    "y_scaler",
)

PREDICTION_TERMS = (
    "predict",
    "prediction",
    "predictions",
    "score",
    "scores",
    "calibrated",
    "forecast",
    "output",
)

TARGET_TERMS = (
    "target",
    "targets",
    "label",
    "labels",
    "response",
    "responses",
    "output_names",
    "target_names",
    "label_names",
)

AFFINE_HINTS = (
    "mean_",
    "scale_",
    "center_",
    "min_",
    "data_min_",
    "data_max_",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def safe_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def iter_text_files(repo: Path):
    seen = set()
    for relroot in SEARCH_ROOTS:
        root = repo / relroot
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in TEXT_SUFFIXES:
                continue
            try:
                rel = str(p.relative_to(repo)).replace("\\", "/")
            except ValueError:
                continue
            if rel in seen:
                continue
            seen.add(rel)
            yield p, rel


def iter_serialized_files(repo: Path):
    seen = set()
    for relroot in SERIALIZED_ROOTS:
        root = repo / relroot
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in SERIALIZED_SUFFIXES:
                continue
            try:
                rel = str(p.relative_to(repo)).replace("\\", "/")
            except ValueError:
                continue
            if rel in seen:
                continue
            seen.add(rel)
            yield p, rel


def context(lines: list[str], lineno: int, radius: int = 8) -> list[str]:
    i = max(0, lineno - 1)
    return lines[max(0, i-radius):min(len(lines), i+radius+1)]


def field_matches(text: str, field: str) -> bool:
    low = text.lower()
    return any(alias.lower() in low for alias in FIELDS[field]["aliases"])


def transform_hits(text: str) -> list[str]:
    low = text.lower()
    return sorted({x for x in TRANSFORM_TERMS if x in low})


def prediction_hits(text: str) -> list[str]:
    low = text.lower()
    return sorted({x for x in PREDICTION_TERMS if x in low})


def ast_output_path_events(repo: Path) -> list[dict[str, Any]]:
    """
    Recover output-path events where:
      - skew/term output aliases appear, and
      - prediction or transformation logic appears in the same function/context.

    This is the most important evidence: did v1.4.8 ever inverse-transform
    the predicted surface factors before assigning them to output fields?
    """
    events = []

    for p, rel in iter_text_files(repo):
        if p.suffix.lower() != ".py":
            continue
        text = safe_text(p)
        if text is None:
            continue

        low = text.lower()
        if not any(
            field_matches(low, field)
            for field in FIELDS
        ):
            continue

        try:
            tree = ast.parse(text, filename=str(p))
        except SyntaxError:
            continue

        lines = text.splitlines()
        parents: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent

        def enclosing_function(node: ast.AST) -> ast.AST | None:
            cur = node
            while cur in parents:
                cur = parents[cur]
                if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    return cur
            return None

        for node in ast.walk(tree):
            if not isinstance(
                node,
                (
                    ast.Assign, ast.AnnAssign, ast.Return, ast.Call,
                    ast.Dict, ast.keyword,
                ),
            ):
                continue
            try:
                src = ast.unparse(node)
            except Exception:
                continue

            matched_fields = [
                field for field in FIELDS if field_matches(src, field)
            ]
            if not matched_fields:
                continue

            func = enclosing_function(node)
            if func is not None:
                try:
                    func_src = ast.unparse(func)
                except Exception:
                    func_src = src
                func_name = getattr(func, "name", None)
            else:
                func_src = src
                func_name = None

            t_hits = transform_hits(func_src)
            p_hits = prediction_hits(func_src)
            affine = sorted({
                x for x in AFFINE_HINTS if x in func_src.lower()
            })

            lineno = getattr(node, "lineno", 0)
            events.append({
                "relative": rel,
                "line_number": lineno,
                "node_type": type(node).__name__,
                "function": func_name,
                "matched_fields": matched_fields,
                "node_source": src[:10000],
                "function_transform_hits": t_hits,
                "function_prediction_hits": p_hits,
                "function_affine_hints": affine,
                "context": context(lines, lineno, 10),
                "candidate_output_transform_path": bool(
                    t_hits and p_hits
                ),
            })

    events.sort(
        key=lambda x: (
            not x["candidate_output_transform_path"],
            x["relative"],
            x["line_number"],
        )
    )
    return events[:1000]


def transform_call_events(repo: Path) -> list[dict[str, Any]]:
    """
    Find every inverse_transform/scaler call in Forecast source and test
    whether skew/term aliases flow through that same call/function.
    """
    events = []

    for p, rel in iter_text_files(repo):
        if p.suffix.lower() != ".py":
            continue
        text = safe_text(p)
        if text is None or not any(x in text.lower() for x in TRANSFORM_TERMS):
            continue
        try:
            tree = ast.parse(text, filename=str(p))
        except SyntaxError:
            continue

        lines = text.splitlines()
        parents: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent

        def enclosing_function(node: ast.AST) -> ast.AST | None:
            cur = node
            while cur in parents:
                cur = parents[cur]
                if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    return cur
            return None

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            try:
                call_src = ast.unparse(node)
            except Exception:
                continue
            t_hits = transform_hits(call_src)
            if not t_hits:
                continue

            func = enclosing_function(node)
            if func is not None:
                try:
                    func_src = ast.unparse(func)
                except Exception:
                    func_src = call_src
                func_name = getattr(func, "name", None)
            else:
                func_src = call_src
                func_name = None

            matched_fields = [
                field for field in FIELDS if field_matches(func_src, field)
            ]
            lineno = getattr(node, "lineno", 0)

            events.append({
                "relative": rel,
                "line_number": lineno,
                "function": func_name,
                "call_source": call_src[:8000],
                "transform_hits": t_hits,
                "matched_surface_fields_in_function": matched_fields,
                "prediction_hits_in_function": prediction_hits(func_src),
                "context": context(lines, lineno, 10),
            })

    return events[:1000]


def metadata_output_transform_records(repo: Path) -> list[dict[str, Any]]:
    """
    Inspect JSON/config metadata for target-specific output transform/scaler
    references. This does not infer parameters; it answers whether such an
    output transform was part of the frozen model contract.
    """
    records = []

    for p, rel in iter_text_files(repo):
        if p.suffix.lower() not in {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".txt", ".md"}:
            continue
        text = safe_text(p)
        if text is None:
            continue
        low = text.lower()

        matched_fields = [
            field for field in FIELDS if field_matches(low, field)
        ]
        if not matched_fields:
            continue

        t_hits = transform_hits(low)
        if not t_hits:
            continue

        lines = text.splitlines()
        for i, line in enumerate(lines, 1):
            ctx = "\n".join(context(lines, i, 8))
            ctx_fields = [
                field for field in FIELDS if field_matches(ctx, field)
            ]
            ctx_transforms = transform_hits(ctx)
            if not ctx_fields or not ctx_transforms:
                continue

            records.append({
                "relative": rel,
                "line_number": i,
                "matched_fields": ctx_fields,
                "transform_hits": ctx_transforms,
                "context": context(lines, i, 8),
            })
            if len(records) >= MAX_CONTEXTS:
                return records

    return records


def pickle_strings(path: Path) -> list[str]:
    try:
        if path.stat().st_size > MAX_SERIALIZED_BYTES:
            return []
        data = path.read_bytes()
    except OSError:
        return []

    out = []
    seen = set()
    try:
        for op, arg, pos in pickletools.genops(data):
            if op.name in {
                "SHORT_BINUNICODE", "BINUNICODE", "BINUNICODE8",
                "UNICODE", "STRING", "BINSTRING", "SHORT_BINSTRING",
            }:
                s = str(arg)
                if s not in seen:
                    seen.add(s)
                    out.append(s)
                    if len(out) >= MAX_PICKLE_STRINGS:
                        break
    except Exception:
        return []
    return out


def serialized_pipeline_evidence(repo: Path) -> list[dict[str, Any]]:
    """
    Search serialized Forecast artifacts statically for:
      - surface output names
      - scaler classes/attributes
      - pipeline step names
    No deserialization.
    """
    records = []

    for p, rel in iter_serialized_files(repo):
        strings = pickle_strings(p) if p.suffix.lower() in {".pkl", ".pickle"} else []
        if not strings:
            # For joblib/bin/model, use bounded raw ASCII scan.
            try:
                if p.stat().st_size > MAX_SERIALIZED_BYTES:
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            raw = re.findall(rb"[\x20-\x7e]{4,}", data)
            strings = [x.decode("ascii", errors="ignore") for x in raw[:MAX_PICKLE_STRINGS]]

        blob = "\n".join(strings)
        low = blob.lower()

        matched_fields = [
            field for field in FIELDS if field_matches(low, field)
        ]
        scaler_terms = sorted({
            x for x in (
                "StandardScaler", "RobustScaler", "MinMaxScaler",
                "QuantileTransformer", "PowerTransformer",
                "inverse_transform", "mean_", "scale_", "center_", "min_",
            )
            if x.lower() in low
        })

        if matched_fields or scaler_terms:
            records.append({
                "relative": rel,
                "size_bytes": p.stat().st_size,
                "matched_surface_fields": matched_fields,
                "scaler_terms": scaler_terms,
                "same_artifact_has_surface_and_scaler": bool(
                    matched_fields and scaler_terms
                ),
                "deserialized": False,
            })

    return records


def classify_field(
    field: str,
    *,
    output_events: list[dict[str, Any]],
    transform_calls: list[dict[str, Any]],
    metadata_records: list[dict[str, Any]],
    serialized_records: list[dict[str, Any]],
) -> dict[str, Any]:
    direct_output_transform = [
        x for x in output_events
        if field in x["matched_fields"]
        and x["candidate_output_transform_path"]
    ]

    direct_transform_calls = [
        x for x in transform_calls
        if field in x["matched_surface_fields_in_function"]
        and x["prediction_hits_in_function"]
    ]

    metadata = [
        x for x in metadata_records
        if field in x["matched_fields"]
    ]

    serialized_same = [
        x for x in serialized_records
        if field in x["matched_surface_fields"]
        and x["same_artifact_has_surface_and_scaler"]
    ]

    if direct_output_transform or direct_transform_calls:
        status = "output_inverse_transform_path_present"
        conclusion = (
            "an output-side transform/scaler path is present in source; recover its exact "
            "target-specific parameter artifact before surface binding"
        )
        stop_search = False
    elif metadata or serialized_same:
        status = "output_scaler_metadata_or_serialized_pipeline_present"
        conclusion = (
            "no source transform call is proven, but target-specific scaler/pipeline evidence "
            "exists; recover the exact referenced artifact"
        )
        stop_search = False
    else:
        status = "no_output_inverse_transform_evidence_in_frozen_v148_path"
        conclusion = (
            "within the frozen v1.4.8 source/config/model evidence, no target-bound output "
            "inverse transform is present; do not manufacture one from current data"
        )
        stop_search = True

    return {
        "field": field,
        "status": status,
        "physical_reference": FIELDS[field]["physical_reference"],
        "direct_output_transform_event_count": len(direct_output_transform),
        "direct_transform_call_count": len(direct_transform_calls),
        "metadata_transform_record_count": len(metadata),
        "serialized_same_artifact_scaler_count": len(serialized_same),
        "stop_search_for_missing_scaler": stop_search,
        "conclusion": conclusion,
        "direct_output_transform_events": direct_output_transform[:40],
        "direct_transform_calls": direct_transform_calls[:40],
        "metadata_records": metadata[:40],
        "serialized_records": serialized_same[:40],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v147_summary": repo / V147_SUMMARY_REL,
        "v147_contract": repo / V147_CONTRACT_REL,
        "v145_interpretation": repo / V145_INTERPRETATION_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v147 = read_json(required["v147_summary"])
    if v147.get("decision") != "SURFACE_FACTOR_INVERSE_TRANSFORM_STILL_INCOMPLETE":
        raise RuntimeError("v1.0.147 did not establish missing inverse-transform parameters")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    print("--- frozen v1.4.8 surface inverse-transform provenance closure v1.0.148 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("question:                    DID v1.4.8 HAVE an output inverse transform?")
    print("broad scaler search:         STOPPED")
    print("prediction->output tracing:  YES")
    print("serialized static scan:      YES")
    print("model deserialization:       NO")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    output_events = ast_output_path_events(repo)
    transform_calls = transform_call_events(repo)
    metadata_records = metadata_output_transform_records(repo)
    serialized_records = serialized_pipeline_evidence(repo)

    print("--- provenance evidence inventory ---")
    print(f"surface output AST events:    {len(output_events)}")
    print(f"transform/scaler calls:       {len(transform_calls)}")
    print(f"target transform metadata:    {len(metadata_records)}")
    print(f"serialized pipeline records:  {len(serialized_records)}")
    print()

    field_results = {}
    for field in FIELDS:
        result = classify_field(
            field,
            output_events=output_events,
            transform_calls=transform_calls,
            metadata_records=metadata_records,
            serialized_records=serialized_records,
        )
        field_results[field] = result

        print(f"--- {field} output-transform provenance ---")
        print(f"status:                       {result['status']}")
        print(f"output transform events:      {result['direct_output_transform_event_count']}")
        print(f"transform calls:              {result['direct_transform_call_count']}")
        print(f"metadata records:             {result['metadata_transform_record_count']}")
        print(f"serialized scaler records:    {result['serialized_same_artifact_scaler_count']}")
        print(f"stop scaler search:           {result['stop_search_for_missing_scaler']}")
        print(f"conclusion:                   {result['conclusion']}")
        for ev in result["direct_transform_calls"][:5]:
            print(
                f"  CALL {ev['relative']}:{ev['line_number']} "
                f"function={ev['function']} call={ev['call_source']}"
            )
        for ev in result["direct_output_transform_events"][:5]:
            print(
                f"  OUTPUT {ev['relative']}:{ev['line_number']} "
                f"function={ev['function']} node={ev['node_source']}"
            )
        for rec in result["metadata_records"][:5]:
            print(
                f"  META {rec['relative']}:{rec['line_number']} "
                f"transforms={rec['transform_hits']}"
            )
        for rec in result["serialized_records"][:5]:
            print(
                f"  SERIALIZED {rec['relative']} scalers={rec['scaler_terms']}"
            )
        print()

    both_absent = all(
        field_results[f]["status"]
        == "no_output_inverse_transform_evidence_in_frozen_v148_path"
        for f in FIELDS
    )
    any_present = any(
        field_results[f]["status"]
        != "no_output_inverse_transform_evidence_in_frozen_v148_path"
        for f in FIELDS
    )

    if both_absent:
        decision = "FROZEN_V148_SURFACE_FACTORS_HAVE_NO_PROVEN_OUTPUT_INVERSE_TRANSFORM"
        next_gate = "REDEFINE_FORECAST_SURFACE_OUTPUTS_IN_PHYSICAL_UNITS_OR_EXCLUDE_FROM_PRICING"
        architecture_implication = (
            "stop inverse-transform archaeology; current skew/term factors may remain "
            "descriptors/calibration signals but are not authorized as physical IV-surface inputs"
        )
    else:
        decision = "FROZEN_V148_OUTPUT_TRANSFORM_PATH_RECOVERABLE"
        next_gate = "RECOVER_EXACT_REFERENCED_OUTPUT_SCALER_ARTIFACT"
        architecture_implication = (
            "continue only against the specific output-transform/scaler evidence listed here"
        )

    warnings = []
    blockers = []

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    output_path = out_dir / "surface_output_path_ast_events_v1148.jsonl"
    with output_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in output_events:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    calls_path = out_dir / "surface_output_transform_calls_v1148.jsonl"
    with calls_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in transform_calls:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    meta_path = out_dir / "surface_output_transform_metadata_v1148.jsonl"
    with meta_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in metadata_records:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    ser_path = out_dir / "surface_serialized_pipeline_evidence_v1148.json"
    ser_path.write_text(
        json.dumps(serialized_records, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_frozen_v148_surface_inverse_transform_provenance_closure",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": field_results,
        "decision": decision,
        "architecture_implication": architecture_implication,
        "surface_binding_authorized": False,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "surface_inverse_transform_provenance_closure_contract_v1148.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_frozen_v148_surface_inverse_transform_provenance_closure_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": True,
        "decision": decision,
        "skew_output_transform_status": field_results["skew_forecast"]["status"],
        "term_output_transform_status": field_results["term_structure_forecast"]["status"],
        "stop_broad_scaler_search": both_absent,
        "surface_binding_authorized": False,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "architecture_implication": architecture_implication,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "output_path_events": str(output_path),
        "transform_calls": str(calls_path),
        "transform_metadata": str(meta_path),
        "serialized_pipeline_evidence": str(ser_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "surface_inverse_transform_provenance_closure_summary_v1148.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- provenance closure compact ---")
    print(f"skew output transform:        {summary['skew_output_transform_status']}")
    print(f"term output transform:        {summary['term_output_transform_status']}")
    print(f"stop broad scaler search:     {summary['stop_broad_scaler_search']}")
    print("surface binding authorized:   False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print("is_ready:                     True")
    print(f"decision:                     {decision}")
    print(f"architecture implication:     {architecture_implication}")
    print(f"warning_count:                {len(warnings)}")
    print(f"blocker_count:                 {len(blockers)}")
    print(f"next_gate:                     {next_gate}")
    print(f"output path events:            {output_path}")
    print(f"transform calls:               {calls_path}")
    print(f"transform metadata:            {meta_path}")
    print(f"serialized evidence:           {ser_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
