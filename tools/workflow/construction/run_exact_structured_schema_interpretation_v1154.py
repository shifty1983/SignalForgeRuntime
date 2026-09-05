
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.154"
DAY = "2026-08-27"

V153_SCHEMA_REL = Path(
    "artifacts/current_run/04_exact_structured_scaler_schema_inspection_v1153/"
    "exact_structured_artifact_schema_v1153.json"
)
V153_FIELD_REL = Path(
    "artifacts/current_run/04_exact_structured_scaler_schema_inspection_v1153/"
    "exact_field_output_order_evidence_v1153.json"
)
V153_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_structured_scaler_schema_inspection_v1153/"
    "exact_structured_scaler_schema_summary_v1153.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_exact_structured_schema_interpretation_v1154"
)

FIELDS = ("skew_forecast", "term_structure_forecast")

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

POINTER_SUFFIXES = (
    ".json", ".csv", ".npz", ".npy", ".pkl", ".pickle",
    ".joblib", ".bin", ".model", ".yaml", ".yml", ".toml",
)

AFFINE_NAME_GROUPS = {
    "center": (
        "mean", "mean_", "mu", "center", "center_", "offset", "offset_",
        "location", "loc",
    ),
    "scale": (
        "scale", "scale_", "std", "std_", "sigma", "stdev", "stddev",
        "multiplier", "denominator",
    ),
    "min_offset": (
        "min", "min_", "min_offset", "bias",
    ),
}

TRANSFORM_TOKENS = (
    "standardscaler", "standard_scaler",
    "robustscaler", "robust_scaler",
    "minmaxscaler", "minmax_scaler",
    "inverse_transform", "inverse transform",
    "zscore", "z_score", "standardized", "normalized",
)

POINTER_KEY_TOKENS = (
    "path", "file", "artifact", "scaler", "transform", "model",
    "calibrator", "metadata", "source",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def norm(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def flatten_strings(obj: Any) -> list[str]:
    out = []

    def rec(x: Any):
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            for k, v in x.items():
                out.append(str(k))
                rec(v)
        elif isinstance(x, list):
            for v in x:
                rec(v)

    rec(obj)
    return out


def extract_pointer_candidates(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates = []
    seen = set()

    def add(path: str, value: str, source_path: str, key_hint: str | None):
        raw = str(value).strip().strip('"').strip("'")
        low = raw.lower()
        if not any(low.endswith(sfx) for sfx in POINTER_SUFFIXES):
            return
        sig = (raw, source_path, key_hint)
        if sig in seen:
            return
        seen.add(sig)

        score = 0
        if key_hint:
            nk = norm(key_hint)
            if any(tok in nk for tok in POINTER_KEY_TOKENS):
                score += 10
            if "scaler" in nk or "transform" in nk:
                score += 10
        if any(tok in low for tok in ("scaler", "transform", "target", "output", "calibr")):
            score += 8

        candidates.append({
            "value": raw,
            "source_node": source_path,
            "key_hint": key_hint,
            "score": score,
        })

    for node in nodes:
        source_path = node.get("path") or "$"

        selected = node.get("selected_values") or {}
        for k, v in selected.items():
            if isinstance(v, str):
                add(source_path, v, source_path, k)
            elif isinstance(v, list):
                for item in v:
                    if isinstance(item, str):
                        add(source_path, item, source_path, k)

        if node.get("value") and isinstance(node["value"], str):
            add(source_path, node["value"], source_path, node.get("parent_key"))

        vals = node.get("values")
        if isinstance(vals, list):
            for item in vals:
                if isinstance(item, str):
                    add(source_path, item, source_path, node.get("parent_key"))

    candidates.sort(key=lambda x: (-x["score"], x["value"]))
    return candidates


def numeric_name_matches(node: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out = {"center": [], "scale": [], "min_offset": []}
    numeric = node.get("numeric_siblings") or {}

    for key, raw in numeric.items():
        nk = norm(key)
        vals = raw if isinstance(raw, list) else [raw]

        for group, aliases in AFFINE_NAME_GROUPS.items():
            if nk in {norm(x) for x in aliases} or any(norm(x) in nk for x in aliases):
                clean = []
                for v in vals:
                    x = finite(v)
                    if x is not None:
                        clean.append(x)
                if clean:
                    out[group].append({
                        "key": key,
                        "values": clean,
                        "node_path": node.get("path"),
                    })

    return out


def merge_numeric_matches(nodes: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    merged = {"center": [], "scale": [], "min_offset": []}
    for node in nodes:
        m = numeric_name_matches(node)
        for k in merged:
            merged[k].extend(m[k])
    return merged


def infer_transform_contract(
    field: str,
    nodes: list[dict[str, Any]],
) -> dict[str, Any]:
    merged = merge_numeric_matches(nodes)
    blob = json.dumps(nodes, default=str).lower()
    transform_hits = sorted({t for t in TRANSFORM_TOKENS if t in blob})

    centers = merged["center"]
    scales = merged["scale"]
    mins = merged["min_offset"]

    # Only accept scalar field-specific affine parameters at this stage.
    scalar_centers = [
        x for x in centers if len(x["values"]) == 1
    ]
    scalar_scales = [
        x for x in scales if len(x["values"]) == 1 and x["values"][0] > 0
    ]
    scalar_mins = [
        x for x in mins if len(x["values"]) == 1
    ]

    affine_candidates = []

    for c in scalar_centers:
        for s in scalar_scales:
            affine_candidates.append({
                "family": "center_scale",
                "formula": "physical = normalized * scale + center",
                "center": c["values"][0],
                "scale": s["values"][0],
                "center_source": c,
                "scale_source": s,
            })

    minmax_candidates = []
    if any("minmax" in t for t in transform_hits):
        for m in scalar_mins:
            for s in scalar_scales:
                minmax_candidates.append({
                    "family": "minmax",
                    "formula": "physical = (normalized - min_offset) / scale",
                    "min_offset": m["values"][0],
                    "scale": s["values"][0],
                    "min_source": m,
                    "scale_source": s,
                })

    def dedup(rows):
        out = {}
        for r in rows:
            sig = (
                r.get("family"),
                finite(r.get("center")),
                finite(r.get("scale")),
                finite(r.get("min_offset")),
            )
            out.setdefault(sig, r)
        return list(out.values())

    affine_candidates = dedup(affine_candidates)
    minmax_candidates = dedup(minmax_candidates)

    all_candidates = affine_candidates + minmax_candidates

    if len(all_candidates) == 1:
        return {
            "status": "physical_inverse_transform_present_in_exact_schema",
            "authorized": True,
            "transform": all_candidates[0],
            "transform_tokens": transform_hits,
            "numeric_matches": merged,
        }

    if len(all_candidates) > 1:
        return {
            "status": "multiple_physical_transform_candidates_in_exact_schema",
            "authorized": False,
            "transform": None,
            "candidates": all_candidates,
            "transform_tokens": transform_hits,
            "numeric_matches": merged,
        }

    return {
        "status": "no_complete_physical_transform_in_exact_schema",
        "authorized": False,
        "transform": None,
        "transform_tokens": transform_hits,
        "numeric_matches": merged,
    }


def interpret_field(
    field: str,
    field_report: dict[str, Any],
    artifact_report: dict[str, Any],
) -> dict[str, Any]:
    nodes = field_report.get("field_specific_nodes") or []
    if not nodes:
        nodes = artifact_report.get("relevant_nodes") or []

    transform = infer_transform_contract(field, nodes)
    pointers = extract_pointer_candidates(nodes)

    if transform["authorized"]:
        classification = "physical_transform_parameters_present"
        next_action = "LOCK_EXACT_INVERSE_TRANSFORM"
        pointer = None

    elif pointers:
        top = pointers[0]
        second = pointers[1]["score"] if len(pointers) > 1 else None
        if second is None or top["score"] > second:
            classification = "exact_nested_parameter_artifact_pointer_present"
            next_action = "FOLLOW_ONLY_EXACT_NESTED_SCALER_ARTIFACT_REFERENCE"
            pointer = top
        else:
            classification = "multiple_nested_artifact_pointers_require_disambiguation"
            next_action = "DISAMBIGUATE_EXACT_NESTED_SCALER_ARTIFACT_REFERENCE"
            pointer = None

    else:
        classification = "output_or_calibration_metadata_only"
        next_action = "STOP_TREATING_THIS_FILE_AS_SCALER_PARAMETER_SOURCE"
        pointer = None

    return {
        "field": field,
        "classification": classification,
        "next_action": next_action,
        "physical_transform": transform,
        "pointer_candidates": pointers,
        "selected_pointer": pointer,
        "field_specific_node_count": len(field_report.get("field_specific_nodes") or []),
        "v148_output_evidence_count": len(field_report.get("v148_output_order_evidence") or []),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "schema": repo / V153_SCHEMA_REL,
        "field": repo / V153_FIELD_REL,
        "summary": repo / V153_SUMMARY_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    summary153 = read_json(required["summary"])
    if summary153.get("decision") != "EXACT_STRUCTURED_SCALER_SCHEMA_CHARACTERIZED":
        raise RuntimeError("v1.0.153 did not characterize the exact structured scaler schema")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    schema = read_json(required["schema"])
    field_reports = read_json(required["field"])

    print("--- exact structured schema interpretation v1.0.154 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("artifact search:             NONE")
    print("new extraction:              NONE")
    print("scope:                       v1.0.153 characterized schema only")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    field_results = {}

    for field in FIELDS:
        fr = field_reports.get(field) or {}
        selected = fr.get("selected_artifact")
        if not selected:
            raise RuntimeError(f"{field}: selected artifact absent from v1.0.153 field report")

        # Match artifact report by exact path.
        ar = None
        selected_norm = str(Path(selected)).lower()
        for rec in schema.values():
            if str(Path(rec.get("path") or "")).lower() == selected_norm:
                ar = rec
                break
        if ar is None:
            raise RuntimeError(f"{field}: exact artifact report not found in v1.0.153 schema")

        result = interpret_field(field, fr, ar)
        result["selected_artifact"] = selected
        result["artifact_role_v1153"] = fr.get("artifact_role")
        field_results[field] = result

        print(f"--- {field} schema interpretation ---")
        print(f"selected artifact:            {selected}")
        print(f"classification:               {result['classification']}")
        print(f"next action:                  {result['next_action']}")
        print(f"transform status:             {result['physical_transform']['status']}")
        print(f"pointer candidates:           {len(result['pointer_candidates'])}")

        if result["physical_transform"].get("transform"):
            print(
                "physical transform:           "
                + json.dumps(
                    result["physical_transform"]["transform"],
                    sort_keys=True,
                    default=str,
                )
            )

        for ptr in result["pointer_candidates"][:12]:
            print(
                f"  POINTER score={ptr['score']} value={ptr['value']} "
                f"node={ptr['source_node']} key={ptr.get('key_hint')}"
            )

        if result["selected_pointer"]:
            print(
                "selected pointer:              "
                + json.dumps(result["selected_pointer"], sort_keys=True)
            )
        print()

    classes = {field_results[f]["classification"] for f in FIELDS}

    if classes == {"physical_transform_parameters_present"}:
        decision = "EXACT_SCHEMA_PHYSICAL_INVERSE_TRANSFORMS_PRESENT"
        next_gate = "LOCK_SURFACE_FACTOR_INVERSE_TRANSFORMS_AND_RUN_BINDING_CANARY"
        ready = True
    elif all(
        field_results[f]["classification"]
        == "exact_nested_parameter_artifact_pointer_present"
        for f in FIELDS
    ):
        decision = "EXACT_SCHEMA_POINTS_TO_NESTED_SCALER_PARAMETER_ARTIFACTS"
        next_gate = "FOLLOW_ONLY_EXACT_NESTED_SCALER_ARTIFACT_REFERENCE"
        ready = True
    elif any(
        field_results[f]["classification"]
        == "multiple_nested_artifact_pointers_require_disambiguation"
        for f in FIELDS
    ):
        decision = "EXACT_SCHEMA_POINTER_INTERPRETATION_AMBIGUOUS"
        next_gate = "DISAMBIGUATE_EXACT_NESTED_SCALER_ARTIFACT_REFERENCE"
        ready = False
    else:
        decision = "EXACT_SCHEMA_IS_NOT_A_PHYSICAL_SCALER_PARAMETER_SOURCE"
        next_gate = "RECONCILE_V1148_TRANSFORM_PATH_WITH_METADATA_ONLY_ARTIFACT"
        ready = True

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence_path = out_dir / "exact_structured_schema_interpretation_evidence_v1154.json"
    evidence_path.write_text(
        json.dumps(field_results, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_exact_structured_schema_interpretation_contract",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": field_results,
        "new_artifact_search_used": False,
        "new_extraction_used": False,
        "surface_formula_applied": False,
        "valuation_metrics_changed": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "exact_structured_schema_interpretation_contract_v1154.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_exact_structured_schema_interpretation_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": ready,
        "decision": decision,
        "skew_classification": field_results["skew_forecast"]["classification"],
        "term_classification": field_results["term_structure_forecast"]["classification"],
        "skew_selected_pointer": field_results["skew_forecast"].get("selected_pointer"),
        "term_selected_pointer": field_results["term_structure_forecast"].get("selected_pointer"),
        "surface_binding_authorized": (
            decision == "EXACT_SCHEMA_PHYSICAL_INVERSE_TRANSFORMS_PRESENT"
        ),
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": 0 if ready else 1,
        "blockers": [] if ready else ["exact_schema_interpretation_ambiguous"],
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "exact_structured_schema_interpretation_summary_v1154.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- exact schema interpretation compact ---")
    print(f"skew classification:          {summary['skew_classification']}")
    print(f"term classification:          {summary['term_classification']}")
    print(f"surface binding authorized:   {summary['surface_binding_authorized']}")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print("warning_count:                0")
    print(f"blocker_count:                 {summary['blocker_count']}")
    for b in summary["blockers"]:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
