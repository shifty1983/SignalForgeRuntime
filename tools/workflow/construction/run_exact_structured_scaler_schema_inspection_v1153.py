
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.153"
DAY = "2026-08-27"

V149_CONTRACT_REL = Path(
    "artifacts/current_run/04_exact_output_scaler_artifact_recovery_v1149/"
    "exact_referenced_output_scaler_artifact_contract_v1149.json"
)
V152_SUMMARY_REL = Path(
    "artifacts/current_run/04_nonserialized_scaler_parameter_mapping_v1152/"
    "nonserialized_target_scaler_mapping_summary_v1152.json"
)
V148_CALLS_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_output_transform_calls_v1148.jsonl"
)
V148_OUTPUT_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_output_path_ast_events_v1148.jsonl"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_exact_structured_scaler_schema_inspection_v1153"
)

FIELDS = {
    "skew_forecast": ("skew_forecast", "forward_skew", "skew"),
    "term_structure_forecast": (
        "term_structure_forecast",
        "forward_term_structure",
        "term_structure",
        "term",
    ),
}

SAFE_SUFFIXES = {".json", ".csv", ".npz", ".npy", ".toml", ".yaml", ".yml"}
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
MAX_SAFE_BYTES = 500_000_000
MAX_ARRAY_LEN = 20000
MAX_ROWS = 100000
MAX_NODE_OUTPUT = 500
MAX_DEPTH = 12

RELEVANT_WORDS = (
    "scaler", "scale", "standard", "normalize", "normaliz", "transform",
    "inverse", "calibr", "target", "label", "output", "response",
    "mean", "center", "std", "sigma", "min", "max", "offset",
    "coefficient", "coef", "multiplier", "slope", "intercept",
    "skew", "term", "volatility",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected object")
            rows.append(obj)
    return rows


def norm(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def selected_artifact(contract: dict[str, Any], field: str) -> Path:
    field_rec = (contract.get("fields") or {}).get(field) or {}
    selection = field_rec.get("selection") or {}
    selected = selection.get("selected") or {}
    absolute = selected.get("absolute")
    if not absolute:
        raise RuntimeError(f"{field}: v1.0.149 selected artifact path missing")
    return Path(str(absolute))


def load_structured(path: Path) -> Any:
    if path.stat().st_size > MAX_SAFE_BYTES:
        raise RuntimeError(f"artifact too large for safe schema inspection: {path}")

    suffix = path.suffix.lower()

    if suffix == ".json":
        return read_json(path)

    if suffix == ".toml":
        import tomllib
        with path.open("rb") as f:
            return tomllib.load(f)

    if suffix in {".yaml", ".yml"}:
        import yaml
        return yaml.safe_load(path.read_text(encoding="utf-8-sig", errors="ignore"))

    if suffix == ".csv":
        out = []
        with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader):
                out.append(dict(row))
                if i + 1 >= MAX_ROWS:
                    break
        return out

    if suffix in {".npz", ".npy"}:
        import numpy as np

        if suffix == ".npz":
            out = {}
            with np.load(path, allow_pickle=False) as z:
                for key in z.files:
                    arr = z[key]
                    if arr.size <= MAX_ARRAY_LEN:
                        out[key] = arr.tolist()
                    else:
                        out[key] = {
                            "__summary__": True,
                            "shape": list(arr.shape),
                            "dtype": str(arr.dtype),
                            "min": (
                                float(arr.min())
                                if arr.dtype.kind in "fiu" and arr.size
                                else None
                            ),
                            "max": (
                                float(arr.max())
                                if arr.dtype.kind in "fiu" and arr.size
                                else None
                            ),
                        }
            return out

        arr = np.load(path, allow_pickle=False)
        if arr.size <= MAX_ARRAY_LEN:
            return arr.tolist()
        return {
            "__summary__": True,
            "shape": list(arr.shape),
            "dtype": str(arr.dtype),
            "min": float(arr.min()) if arr.dtype.kind in "fiu" and arr.size else None,
            "max": float(arr.max()) if arr.dtype.kind in "fiu" and arr.size else None,
        }

    raise RuntimeError(f"unsupported safe structured suffix: {path}")


def scalar_or_small_vector(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int, float)):
        return value

    if isinstance(value, (list, tuple)):
        if len(value) <= 60 and all(
            isinstance(x, (str, bool, int, float, type(None))) for x in value
        ):
            return list(value)
        return {"type": "list", "length": len(value)}

    if isinstance(value, dict):
        return {
            "type": "dict",
            "keys": list(value.keys())[:80],
            "key_count": len(value),
        }

    return f"<{type(value).__name__}>"


def field_hits(text: str) -> list[str]:
    low = str(text).lower()
    hits = []
    for field, aliases in FIELDS.items():
        if any(alias.lower() in low for alias in aliases):
            hits.append(field)
    return hits


def relevant_word_hits(text: str) -> list[str]:
    low = str(text).lower()
    return sorted({w for w in RELEVANT_WORDS if w in low})


def inspect_nodes(data: Any) -> list[dict[str, Any]]:
    rows = []

    def rec(obj: Any, path: str, depth: int, parent_key: str | None):
        if depth > MAX_DEPTH or len(rows) >= MAX_NODE_OUTPUT:
            return

        if isinstance(obj, dict):
            keys = [str(k) for k in obj.keys()]
            blob_parts = keys[:]
            for k, v in obj.items():
                if isinstance(v, (str, int, float, bool, type(None))):
                    blob_parts.append(str(v))
                elif isinstance(v, list) and len(v) <= 60:
                    blob_parts.append(str(v))
            blob = " ".join(blob_parts)

            f_hits = field_hits(blob)
            w_hits = relevant_word_hits(blob)

            if f_hits or w_hits:
                values = {}
                for k, v in obj.items():
                    nk = norm(k)
                    if (
                        field_hits(k)
                        or relevant_word_hits(k)
                        or (
                            isinstance(v, str)
                            and (field_hits(v) or relevant_word_hits(v))
                        )
                    ):
                        values[str(k)] = scalar_or_small_vector(v)

                # Also carry all scalar/numeric-vector siblings around a
                # relevant node so unusual scaler schemas remain visible.
                numeric_siblings = {}
                for k, v in obj.items():
                    x = finite(v)
                    if x is not None:
                        numeric_siblings[str(k)] = x
                    elif isinstance(v, list) and 1 <= len(v) <= 60:
                        vals = [finite(x) for x in v]
                        if all(x is not None for x in vals):
                            numeric_siblings[str(k)] = vals

                rows.append({
                    "path": path,
                    "depth": depth,
                    "parent_key": parent_key,
                    "node_type": "dict",
                    "field_hits": f_hits,
                    "relevant_word_hits": w_hits,
                    "keys": keys[:120],
                    "selected_values": values,
                    "numeric_siblings": numeric_siblings,
                })

            for k, v in obj.items():
                rec(v, f"{path}.{k}", depth + 1, str(k))
            return

        if isinstance(obj, list):
            if len(obj) <= 100 and all(
                isinstance(x, (str, int, float, bool, type(None))) for x in obj
            ):
                blob = " ".join(str(x) for x in obj)
                f_hits = field_hits(blob)
                w_hits = relevant_word_hits(blob)
                if f_hits or w_hits:
                    rows.append({
                        "path": path,
                        "depth": depth,
                        "parent_key": parent_key,
                        "node_type": "list",
                        "field_hits": f_hits,
                        "relevant_word_hits": w_hits,
                        "length": len(obj),
                        "values": obj,
                    })
                return

            for i, v in enumerate(obj[:MAX_ROWS]):
                rec(v, f"{path}[{i}]", depth + 1, parent_key)
            return

        if isinstance(obj, str):
            f_hits = field_hits(obj)
            w_hits = relevant_word_hits(obj)
            if f_hits or w_hits:
                rows.append({
                    "path": path,
                    "depth": depth,
                    "parent_key": parent_key,
                    "node_type": "string",
                    "field_hits": f_hits,
                    "relevant_word_hits": w_hits,
                    "value": obj[:4000],
                })

    rec(data, "$", 0, None)
    return rows


def top_level_summary(data: Any) -> dict[str, Any]:
    if isinstance(data, dict):
        return {
            "type": "dict",
            "key_count": len(data),
            "keys": list(data.keys())[:300],
        }
    if isinstance(data, list):
        return {
            "type": "list",
            "length": len(data),
            "sample_types": [
                type(x).__name__ for x in data[:20]
            ],
        }
    return {
        "type": type(data).__name__,
        "value": scalar_or_small_vector(data),
    }


def output_order_evidence(
    field: str,
    calls: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    aliases = FIELDS[field]
    rows = []

    for rec in calls + outputs:
        blob = "\n".join([
            str(rec.get("call_source") or ""),
            str(rec.get("node_source") or ""),
            "\n".join(rec.get("context") or []),
        ])
        low = blob.lower()
        if not any(alias.lower() in low for alias in aliases):
            continue

        rows.append({
            "relative": rec.get("relative"),
            "line_number": rec.get("line_number"),
            "function": rec.get("function"),
            "call_source": rec.get("call_source"),
            "node_source": rec.get("node_source"),
            "context": rec.get("context"),
        })

    return rows[:80]


def classify_artifact_role(
    nodes: list[dict[str, Any]],
    top: dict[str, Any],
) -> dict[str, Any]:
    blob = json.dumps(nodes, default=str).lower()

    has_params = any(
        token in blob
        for token in (
            "mean_", "scale_", "center_", "min_",
            '"mean"', '"scale"', '"center"', '"std"',
        )
    )
    has_transform = any(
        token in blob
        for token in ("inverse_transform", "standardscaler", "robustscaler", "minmaxscaler")
    )
    has_pointer = any(
        token in blob
        for token in (
            ".joblib", ".pkl", ".pickle", ".npz", ".json",
            "artifact_path", "model_path", "scaler_path",
        )
    )
    has_output_names = any(
        token in blob
        for token in (
            "target_names", "output_names", "label_names",
            "skew_forecast", "term_structure_forecast",
        )
    )

    if has_params and has_output_names:
        role = "structured_parameter_or_transform_contract"
    elif has_transform and has_pointer:
        role = "transform_metadata_or_artifact_pointer"
    elif has_pointer:
        role = "artifact_pointer_or_provenance_metadata"
    elif has_output_names:
        role = "output_schema_or_calibration_metadata"
    else:
        role = "role_not_determined"

    return {
        "role": role,
        "has_parameter_like_fields": has_params,
        "has_transform_vocabulary": has_transform,
        "has_artifact_pointer_vocabulary": has_pointer,
        "has_output_name_vocabulary": has_output_names,
        "top_level": top,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v149_contract": repo / V149_CONTRACT_REL,
        "v152_summary": repo / V152_SUMMARY_REL,
        "v148_calls": repo / V148_CALLS_REL,
        "v148_outputs": repo / V148_OUTPUT_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v152 = read_json(required["v152_summary"])
    if v152.get("decision") != "NONSERIALIZED_TARGET_SCALER_PARAMETER_MAPPING_INCOMPLETE":
        raise RuntimeError("v1.0.152 did not establish structured-schema mapping gap")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    contract = read_json(required["v149_contract"])
    calls = read_jsonl(required["v148_calls"])
    outputs = read_jsonl(required["v148_outputs"])

    artifacts = {}
    for field in FIELDS:
        p = selected_artifact(contract, field)
        if not p.is_file():
            raise RuntimeError(f"{field}: selected artifact missing: {p}")
        if p.suffix.lower() not in SAFE_SUFFIXES:
            raise RuntimeError(f"{field}: artifact is not a supported structured format: {p}")
        artifacts[field] = p

    print("--- exact structured scaler schema / output-order inspection v1.0.153 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("artifact search:             NONE")
    print("scope:                       exact v1.0.149 selections only")
    print("parameter interpretation:    NONE")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    unique = {}
    for field, p in artifacts.items():
        unique.setdefault(str(p.resolve()).lower(), p)

    artifact_reports = {}

    for key, path in unique.items():
        data = load_structured(path)
        top = top_level_summary(data)
        nodes = inspect_nodes(data)
        role = classify_artifact_role(nodes, top)

        report = {
            "path": str(path),
            "relative": (
                str(path.relative_to(repo)).replace("\\", "/")
                if str(path).lower().startswith(str(repo).lower())
                else str(path)
            ),
            "suffix": path.suffix.lower(),
            "size_bytes": path.stat().st_size,
            "top_level": top,
            "role_classification": role,
            "relevant_nodes": nodes,
        }
        artifact_reports[key] = report

        print(f"--- exact artifact: {path} ---")
        print(f"suffix:                       {path.suffix.lower()}")
        print(f"bytes:                        {path.stat().st_size}")
        print(f"top level:                    {json.dumps(top, sort_keys=True, default=str)}")
        print(f"role:                         {role['role']}")
        print(f"relevant nodes:               {len(nodes)}")
        print()

        for row in nodes[:80]:
            print(
                f"NODE {row['path']} type={row['node_type']} "
                f"fields={row.get('field_hits')} words={row.get('relevant_word_hits')}"
            )
            if row.get("keys"):
                print(f"  keys: {row['keys']}")
            if row.get("selected_values"):
                print(
                    "  selected: "
                    + json.dumps(row["selected_values"], sort_keys=True, default=str)
                )
            if row.get("numeric_siblings"):
                print(
                    "  numeric siblings: "
                    + json.dumps(row["numeric_siblings"], sort_keys=True, default=str)
                )
            if row.get("values") is not None:
                print(
                    "  values: "
                    + json.dumps(row["values"], sort_keys=True, default=str)
                )
            if row.get("value") is not None:
                print(f"  value: {row['value']}")
        print()

    field_reports = {}

    for field, path in artifacts.items():
        evidence = output_order_evidence(field, calls, outputs)
        artifact_report = artifact_reports[str(path.resolve()).lower()]

        field_nodes = [
            row for row in artifact_report["relevant_nodes"]
            if field in (row.get("field_hits") or [])
        ]

        field_reports[field] = {
            "selected_artifact": str(path),
            "artifact_role": artifact_report["role_classification"],
            "field_specific_node_count": len(field_nodes),
            "field_specific_nodes": field_nodes,
            "v148_output_order_evidence": evidence,
        }

        print(f"--- {field} exact schema evidence ---")
        print(f"selected artifact:            {path}")
        print(f"artifact role:                {artifact_report['role_classification']['role']}")
        print(f"field-specific nodes:         {len(field_nodes)}")
        print(f"v1.0.148 output evidence:     {len(evidence)}")
        for ev in evidence[:15]:
            print(
                f"  OUTPUT {ev.get('relative')}:{ev.get('line_number')} "
                f"function={ev.get('function')}"
            )
            if ev.get("call_source"):
                print(f"    call: {ev['call_source']}")
            if ev.get("node_source"):
                print(f"    node: {ev['node_source']}")
            for line in (ev.get("context") or [])[:20]:
                print(f"      {line}")
        print()

    roles = {
        field: field_reports[field]["artifact_role"]["role"]
        for field in FIELDS
    }

    if all(
        role == "structured_parameter_or_transform_contract"
        for role in roles.values()
    ):
        decision = "EXACT_STRUCTURED_ARTIFACTS_CONTAIN_PARAMETER_CONTRACT_EVIDENCE"
        next_gate = "BUILD_SCHEMA_SPECIFIC_TARGET_SCALER_EXTRACTOR"
    elif any(
        role == "transform_metadata_or_artifact_pointer"
        for role in roles.values()
    ) or any(
        role == "artifact_pointer_or_provenance_metadata"
        for role in roles.values()
    ):
        decision = "EXACT_STRUCTURED_ARTIFACTS_ARE_POINTER_OR_TRANSFORM_METADATA"
        next_gate = "FOLLOW_ONLY_EXACT_NESTED_SCALER_ARTIFACT_REFERENCE"
    else:
        decision = "EXACT_STRUCTURED_SCALER_SCHEMA_CHARACTERIZED"
        next_gate = "INTERPRET_EXACT_SCHEMA_BEFORE_ANY_FURTHER_EXTRACTION"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    artifact_path = out_dir / "exact_structured_artifact_schema_v1153.json"
    artifact_path.write_text(
        json.dumps(artifact_reports, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    field_path = out_dir / "exact_field_output_order_evidence_v1153.json"
    field_path.write_text(
        json.dumps(field_reports, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract_out = {
        "artifact_type": "signalforge_exact_structured_scaler_schema_inspection",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": field_reports,
        "artifact_reports": {
            k: {
                "path": v["path"],
                "relative": v["relative"],
                "suffix": v["suffix"],
                "size_bytes": v["size_bytes"],
                "top_level": v["top_level"],
                "role_classification": v["role_classification"],
            }
            for k, v in artifact_reports.items()
        },
        "new_artifact_search_used": False,
        "parameter_interpretation_applied": False,
        "surface_formula_applied": False,
        "valuation_metrics_changed": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "exact_structured_scaler_schema_contract_v1153.json"
    contract_path.write_text(
        json.dumps(contract_out, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_exact_structured_scaler_schema_inspection_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": True,
        "decision": decision,
        "skew_selected_artifact": str(artifacts["skew_forecast"]),
        "skew_artifact_role": roles["skew_forecast"],
        "term_selected_artifact": str(artifacts["term_structure_forecast"]),
        "term_artifact_role": roles["term_structure_forecast"],
        "surface_binding_authorized": False,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": 0,
        "blockers": [],
        "next_gate": next_gate,
        "artifact_schema": str(artifact_path),
        "field_output_order_evidence": str(field_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "exact_structured_scaler_schema_summary_v1153.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- structured schema compact ---")
    print(f"skew artifact:                {summary['skew_selected_artifact']}")
    print(f"skew role:                    {summary['skew_artifact_role']}")
    print(f"term artifact:                {summary['term_selected_artifact']}")
    print(f"term role:                    {summary['term_artifact_role']}")
    print("surface binding authorized:   False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print("is_ready:                     True")
    print(f"decision:                     {decision}")
    print("warning_count:                0")
    print("blocker_count:                 0")
    print(f"next_gate:                     {next_gate}")
    print(f"artifact schema:               {artifact_path}")
    print(f"field/output evidence:         {field_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
