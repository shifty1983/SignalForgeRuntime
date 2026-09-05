
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.152"
DAY = "2026-08-27"

V149_CONTRACT_REL = Path(
    "artifacts/current_run/04_exact_output_scaler_artifact_recovery_v1149/"
    "exact_referenced_output_scaler_artifact_contract_v1149.json"
)
V151_SUMMARY_REL = Path(
    "artifacts/current_run/04_restricted_scaler_state_extraction_v1151/"
    "restricted_target_scaler_state_summary_v1151.json"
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
    "artifacts/current_run/04_nonserialized_scaler_parameter_mapping_v1152"
)

FIELDS = {
    "skew_forecast": {
        "aliases": ("skew_forecast", "forward_skew", "skew"),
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

SAFE_SUFFIXES = {".json", ".csv", ".npz", ".npy", ".toml", ".yaml", ".yml"}

PARAM_KEYS = {
    "mean", "mean_", "mu",
    "center", "center_",
    "scale", "scale_", "std", "std_", "sigma",
    "min", "min_", "min_offset",
    "data_min", "data_min_", "data_max", "data_max_",
}
NAME_KEYS = {
    "target", "targets", "target_name", "target_names",
    "label", "labels", "label_name", "label_names",
    "output", "outputs", "output_name", "output_names",
    "field", "fields", "feature", "features",
    "response", "responses", "response_names",
}
SCALER_CLASS_TOKENS = ("StandardScaler", "RobustScaler", "MinMaxScaler")

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
MAX_SAFE_BYTES = 500_000_000
MAX_ROWS = 100000
MAX_ARRAY_LEN = 10000
MAX_OUTPUT_CONTEXT = 600


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected object")
            out.append(obj)
    return out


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


def exact_alias(v: Any, field: str) -> bool:
    nv = norm(v)
    return any(nv == norm(x) for x in FIELDS[field]["aliases"])


def field_in_text(text: str, field: str) -> bool:
    low = str(text).lower()
    return any(alias.lower() in low for alias in FIELDS[field]["aliases"])


def selected_artifact(contract: dict[str, Any], field: str) -> Path | None:
    rec = ((contract.get("fields") or {}).get(field) or {})
    selection = rec.get("selection") or {}
    selected = selection.get("selected") or {}
    p = selected.get("absolute")
    return Path(str(p)) if p else None


def load_structured(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if path.stat().st_size > MAX_SAFE_BYTES:
        return {"status": "artifact_too_large", "authorized": False, "suffix": suffix}

    if suffix == ".json":
        return {"status": "loaded", "authorized": True, "suffix": suffix, "data": read_json(path)}

    if suffix == ".toml":
        try:
            import tomllib
            with path.open("rb") as f:
                data = tomllib.load(f)
            return {"status": "loaded", "authorized": True, "suffix": suffix, "data": data}
        except Exception as exc:
            return {"status": "toml_load_failed", "authorized": False, "suffix": suffix, "error": f"{type(exc).__name__}: {exc}"}

    if suffix in {".yaml", ".yml"}:
        try:
            import yaml
            data = yaml.safe_load(path.read_text(encoding="utf-8-sig", errors="ignore"))
            return {"status": "loaded", "authorized": True, "suffix": suffix, "data": data}
        except Exception as exc:
            return {"status": "yaml_safe_load_failed", "authorized": False, "suffix": suffix, "error": f"{type(exc).__name__}: {exc}"}

    if suffix == ".csv":
        try:
            rows = []
            with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
                reader = csv.DictReader(f)
                for i, row in enumerate(reader):
                    rows.append(dict(row))
                    if i + 1 >= MAX_ROWS:
                        break
            return {"status": "loaded", "authorized": True, "suffix": suffix, "data": rows}
        except Exception as exc:
            return {"status": "csv_load_failed", "authorized": False, "suffix": suffix, "error": f"{type(exc).__name__}: {exc}"}

    if suffix in {".npz", ".npy"}:
        try:
            import numpy as np
        except Exception as exc:
            return {"status": "numpy_unavailable", "authorized": False, "suffix": suffix, "error": str(exc)}
        try:
            if suffix == ".npz":
                arrays = {}
                with np.load(path, allow_pickle=False) as z:
                    for k in z.files:
                        arr = z[k]
                        arrays[k] = (
                            arr.tolist()
                            if arr.size <= MAX_ARRAY_LEN
                            else {"__summary__": True, "shape": list(arr.shape), "dtype": str(arr.dtype)}
                        )
                return {"status": "loaded", "authorized": True, "suffix": suffix, "data": arrays}

            arr = np.load(path, allow_pickle=False)
            data = (
                arr.tolist()
                if arr.size <= MAX_ARRAY_LEN
                else {"__summary__": True, "shape": list(arr.shape), "dtype": str(arr.dtype)}
            )
            return {"status": "loaded", "authorized": True, "suffix": suffix, "data": data}
        except Exception as exc:
            return {"status": "numpy_safe_load_failed", "authorized": False, "suffix": suffix, "error": f"{type(exc).__name__}: {exc}"}

    return {"status": "unsupported_nonserialized_suffix", "authorized": False, "suffix": suffix}


def numeric_scalar_or_vector(v: Any) -> list[float] | None:
    x = finite(v)
    if x is not None:
        return [x]
    if isinstance(v, (list, tuple)) and 1 <= len(v) <= MAX_ARRAY_LEN:
        vals = []
        for raw in v:
            y = finite(raw)
            if y is None:
                return None
            vals.append(y)
        return vals
    return None


def string_vector(v: Any) -> list[str] | None:
    if isinstance(v, (list, tuple)) and 1 <= len(v) <= MAX_ARRAY_LEN and all(isinstance(x, str) for x in v):
        return [str(x) for x in v]
    return None


def direct_field_records(data: Any, field: str) -> list[dict[str, Any]]:
    hits = []

    def rec(obj: Any, path: str):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if exact_alias(k, field):
                    hits.append({
                        "path": f"{path}.{k}",
                        "match_type": "exact_field_key",
                        "value": v,
                        "parent": obj,
                    })

            name_values = []
            for k, v in obj.items():
                if norm(k) in NAME_KEYS and isinstance(v, str):
                    name_values.append(v)

            if any(exact_alias(v, field) for v in name_values):
                hits.append({
                    "path": path,
                    "match_type": "record_name_attribute",
                    "value": obj,
                    "parent": obj,
                })

            for k, v in obj.items():
                rec(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj[:MAX_ROWS]):
                rec(v, f"{path}[{i}]")

    rec(data, "$")
    return hits


def extract_param_dict(obj: Any) -> dict[str, Any]:
    if not isinstance(obj, dict):
        return {}
    out = {}
    for k, v in obj.items():
        nk = norm(k)
        if nk in PARAM_KEYS:
            vec = numeric_scalar_or_vector(v)
            if vec is not None:
                out[nk] = vec
    return out


def scaler_class_from_obj(obj: Any) -> str | None:
    blob = json.dumps(obj, default=str).lower()
    for cls in SCALER_CLASS_TOKENS:
        if cls.lower() in blob:
            return cls
    return None


def aligned_parameter_records(data: Any, field: str) -> list[dict[str, Any]]:
    hits = []

    def rec(obj: Any, path: str):
        if isinstance(obj, dict):
            name_arrays = []
            param_arrays = {}

            for k, v in obj.items():
                nk = norm(k)
                if nk in NAME_KEYS:
                    sv = string_vector(v)
                    if sv is not None:
                        name_arrays.append((nk, sv))
                if nk in PARAM_KEYS:
                    nv = numeric_scalar_or_vector(v)
                    if nv is not None:
                        param_arrays[nk] = nv

            for name_key, names in name_arrays:
                matches = [i for i, name in enumerate(names) if exact_alias(name, field)]
                if len(matches) != 1:
                    continue
                idx = matches[0]
                aligned = {}
                for pk, arr in param_arrays.items():
                    if len(arr) == len(names):
                        aligned[pk] = arr[idx]
                if aligned:
                    hits.append({
                        "path": path,
                        "match_type": "aligned_name_and_parameter_arrays",
                        "name_key": name_key,
                        "names": names,
                        "index": idx,
                        "matched_name": names[idx],
                        "params": aligned,
                        "scaler_class": scaler_class_from_obj(obj),
                    })

            for k, v in obj.items():
                rec(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj[:MAX_ROWS]):
                rec(v, f"{path}[{i}]")

    rec(data, "$")
    return hits


def parameter_array_groups(data: Any) -> list[dict[str, Any]]:
    groups = []

    def rec(obj: Any, path: str):
        if isinstance(obj, dict):
            params = {}
            for k, v in obj.items():
                nk = norm(k)
                if nk in PARAM_KEYS:
                    vec = numeric_scalar_or_vector(v)
                    if vec is not None:
                        params[nk] = vec

            if params:
                lengths = {len(v) for v in params.values() if isinstance(v, list)}
                if len(lengths) == 1:
                    groups.append({
                        "path": path,
                        "params": params,
                        "dimension": next(iter(lengths)),
                        "scaler_class": scaler_class_from_obj(obj),
                    })

            for k, v in obj.items():
                rec(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj[:MAX_ROWS]):
                rec(v, f"{path}[{i}]")

    rec(data, "$")
    return groups


def explicit_output_index(field: str, calls: list[dict[str, Any]], outputs: list[dict[str, Any]]) -> dict[str, Any]:
    aliases = FIELDS[field]["aliases"]
    indexes = []
    evidence = []

    for rec in calls + outputs:
        blob = "\n".join([
            str(rec.get("call_source") or ""),
            str(rec.get("node_source") or ""),
            "\n".join(rec.get("context") or []),
        ])
        if not field_in_text(blob, field):
            continue

        for alias in aliases:
            patterns = [
                re.compile(
                    rf"""(?:
                        ["']?{re.escape(alias)}["']?
                        |
                        \[\s*["']{re.escape(alias)}["']\s*\]
                    )
                    \s*(?:=|:)\s*
                    [^\n\r]{{0,{MAX_OUTPUT_CONTEXT}}}?
                    \[
                        [^\]]*?
                        (?P<idx>\d+)
                        \s*
                    \]
                    """,
                    re.I | re.X,
                ),
                re.compile(
                    rf"""(?P<idx>\d+)
                    [^\n\r]{{0,120}}?
                    ["']?{re.escape(alias)}["']?
                    """,
                    re.I | re.X,
                ),
            ]

            for pat in patterns:
                for m in pat.finditer(blob):
                    idx = int(m.group("idx"))
                    if 0 <= idx <= 100:
                        indexes.append(idx)
                        evidence.append({
                            "index": idx,
                            "relative": rec.get("relative"),
                            "line_number": rec.get("line_number"),
                            "excerpt": " ".join(blob[max(0, m.start()-120):m.end()+120].split())[:900],
                        })

    counts = Counter(indexes)
    if counts:
        top_idx, top_count = counts.most_common(1)[0]
        second = counts.most_common(2)[1][1] if len(counts) > 1 else 0
        if top_count > second:
            return {
                "authorized": True,
                "status": "explicit_v148_output_index_recovered",
                "index": top_idx,
                "counts": dict(counts),
                "evidence": [x for x in evidence if x["index"] == top_idx][:10],
            }

    return {
        "authorized": False,
        "status": "explicit_v148_output_index_not_recovered",
        "index": None,
        "counts": dict(counts),
        "evidence": evidence[:20],
    }


def normalize_param_names(params: dict[str, Any]) -> dict[str, float]:
    out = {}
    for k, raw in params.items():
        x = finite(raw)
        if x is not None:
            out[norm(k)] = x
        elif isinstance(raw, list) and len(raw) == 1:
            x = finite(raw[0])
            if x is not None:
                out[norm(k)] = x
    return out


def construct_inverse(params: dict[str, Any], scaler_class: str | None) -> dict[str, Any] | None:
    p = normalize_param_names(params)

    mean = next((p[k] for k in ("mean_", "mean", "mu") if k in p), None)
    center = next((p[k] for k in ("center_", "center") if k in p), None)
    scale = next((p[k] for k in ("scale_", "scale", "std_", "std", "sigma") if k in p), None)
    min_off = next((p[k] for k in ("min_", "min_offset", "min") if k in p), None)
    cls = scaler_class or ""

    if mean is not None and scale is not None and scale > 0:
        return {
            "scaler_class": cls or "StandardScaler-like",
            "formula": "physical = normalized * scale + mean",
            "center": mean,
            "scale": scale,
        }

    if center is not None and scale is not None and scale > 0:
        return {
            "scaler_class": cls or "RobustScaler-like",
            "formula": "physical = normalized * scale + center",
            "center": center,
            "scale": scale,
        }

    if min_off is not None and scale is not None and scale != 0 and (
        "minmax" in cls.lower() or "data_min_" in p or "data_max_" in p
    ):
        return {
            "scaler_class": cls or "MinMaxScaler-like",
            "formula": "physical = (normalized - min_offset) / scale",
            "min_offset": min_off,
            "scale": scale,
        }

    return None


def candidate_from_direct_record(hit: dict[str, Any]) -> list[dict[str, Any]]:
    candidates = []
    value = hit["value"]
    parent = hit["parent"]

    if isinstance(value, dict):
        params = extract_param_dict(value)
        inv = construct_inverse(params, scaler_class_from_obj(value))
        if inv:
            candidates.append({
                "source": hit,
                "mapping": "direct_field_nested_parameter_record",
                "inverse_transform": inv,
            })

    if isinstance(parent, dict):
        params = extract_param_dict(parent)
        inv = construct_inverse(params, scaler_class_from_obj(parent))
        if inv:
            candidates.append({
                "source": hit,
                "mapping": "direct_field_parent_parameter_record",
                "inverse_transform": inv,
            })

    return candidates


def resolve_field(field: str, *, data: Any, calls: list[dict[str, Any]], outputs: list[dict[str, Any]]) -> dict[str, Any]:
    candidates = []

    direct_hits = direct_field_records(data, field)
    aligned_hits = aligned_parameter_records(data, field)
    array_groups = parameter_array_groups(data)

    for hit in direct_hits:
        candidates.extend(candidate_from_direct_record(hit))

    for hit in aligned_hits:
        inv = construct_inverse(hit["params"], hit.get("scaler_class"))
        if inv:
            candidates.append({
                "source": hit,
                "mapping": "aligned_target_names_parameter_arrays",
                "inverse_transform": inv,
            })

    output_idx = explicit_output_index(field, calls, outputs)
    if output_idx["authorized"]:
        idx = int(output_idx["index"])
        for group in array_groups:
            if idx >= int(group["dimension"]):
                continue
            params = {pk: arr[idx] for pk, arr in group["params"].items() if idx < len(arr)}
            inv = construct_inverse(params, group.get("scaler_class"))
            if inv:
                candidates.append({
                    "source": {**group, "v148_output_index": output_idx},
                    "mapping": "anonymous_parameter_arrays_plus_explicit_v148_output_index",
                    "inverse_transform": inv,
                })

    unique = {}
    for c in candidates:
        inv = c["inverse_transform"]
        sig = (
            inv.get("formula"),
            finite(inv.get("center")),
            finite(inv.get("scale")),
            finite(inv.get("min_offset")),
        )
        unique.setdefault(sig, c)

    vals = list(unique.values())

    if len(vals) == 1:
        selected = vals[0]
        return {
            "field": field,
            "status": "nonserialized_target_scaler_mapping_proven",
            "authorized": True,
            "mapping": selected["mapping"],
            "inverse_transform": selected["inverse_transform"],
            "source": selected["source"],
            "physical_reference": FIELDS[field]["physical_reference"],
            "v148_output_index": output_idx,
            "candidate_count": len(candidates),
        }

    if len(vals) == 0:
        return {
            "field": field,
            "status": "nonserialized_target_scaler_mapping_not_recovered",
            "authorized": False,
            "v148_output_index": output_idx,
            "candidate_count": 0,
            "diagnostic": {
                "direct_field_record_count": len(direct_hits),
                "aligned_parameter_record_count": len(aligned_hits),
                "parameter_array_group_count": len(array_groups),
            },
        }

    return {
        "field": field,
        "status": "nonserialized_target_scaler_mapping_conflicting",
        "authorized": False,
        "v148_output_index": output_idx,
        "candidate_count": len(candidates),
        "unique_candidate_count": len(vals),
        "candidates": vals[:20],
    }


def summarize_data(data: Any) -> dict[str, Any]:
    if isinstance(data, dict):
        return {
            "type": "dict",
            "top_level_keys": list(data.keys())[:200],
            "top_level_key_count": len(data),
        }
    if isinstance(data, list):
        return {"type": "list", "length": len(data), "sample": data[:5]}
    return {
        "type": type(data).__name__,
        "value": data if isinstance(data, (str, int, float, bool, type(None))) else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v149_contract": repo / V149_CONTRACT_REL,
        "v151_summary": repo / V151_SUMMARY_REL,
        "v148_calls": repo / V148_CALLS_REL,
        "v148_outputs": repo / V148_OUTPUT_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v151 = read_json(required["v151_summary"])
    if v151.get("decision") != "RESTRICTED_TARGET_SCALER_STATE_EXTRACTION_INCOMPLETE":
        raise RuntimeError("v1.0.151 did not establish incomplete exact scaler extraction")

    blockers = set(v151.get("blockers") or [])
    expected = {
        "skew_forecast:selected_artifact_not_serialized",
        "term_structure_forecast:selected_artifact_not_serialized",
    }
    if not expected.issubset(blockers):
        raise RuntimeError(
            "v1.0.151 blocker is not the expected nonserialized-artifact branch: "
            + ",".join(sorted(blockers))
        )

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v149_contract = read_json(required["v149_contract"])
    calls = read_jsonl(required["v148_calls"])
    outputs = read_jsonl(required["v148_outputs"])

    artifacts = {}
    for field in FIELDS:
        p = selected_artifact(v149_contract, field)
        if p is None or not p.is_file():
            raise RuntimeError(f"{field}: v1.0.149 selected artifact missing: {p}")
        if p.suffix.lower() not in SAFE_SUFFIXES:
            raise RuntimeError(
                f"{field}: selected artifact is neither serialized nor a supported safe structured format: {p}"
            )
        artifacts[field] = p

    print("--- exact nonserialized target-scaler mapping repair v1.0.152 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("v1.0.151 failure:            WRONG SERIALIZED-ARTIFACT BRANCH")
    print("artifact search:             NONE")
    print("scope:                       exact v1.0.149 selected artifacts only")
    print("safe structured parsing:     JSON/CSV/NPZ/NPY/TOML/YAML")
    print("allow_pickle:                False")
    print("multi-output index guessing: NO")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    inspections = {}
    for field, path in artifacts.items():
        key = str(path.resolve()).lower()
        if key in inspections:
            continue

        loaded = load_structured(path)
        inspections[key] = {"path": str(path), "suffix": path.suffix.lower(), "load": loaded}

        print(f"--- exact artifact {path.name} ---")
        print(f"path:                         {path}")
        print(f"suffix:                       {path.suffix.lower()}")
        print(f"bytes:                        {path.stat().st_size}")
        print(f"load status:                  {loaded['status']}")
        print(f"load authorized:              {loaded['authorized']}")
        if loaded.get("error"):
            print(f"error:                        {loaded['error']}")
        if loaded["authorized"]:
            print("structure:                    " + json.dumps(summarize_data(loaded["data"]), sort_keys=True, default=str))
        print()

    field_results = {}

    for field, artifact in artifacts.items():
        key = str(artifact.resolve()).lower()
        loaded = inspections[key]["load"]

        print(f"--- {field} target-scaler mapping ---")
        print(f"artifact:                     {artifact}")

        if not loaded["authorized"]:
            result = {
                "field": field,
                "status": loaded["status"],
                "authorized": False,
                "artifact": str(artifact),
                "error": loaded.get("error"),
            }
        else:
            result = resolve_field(field, data=loaded["data"], calls=calls, outputs=outputs)
            result["artifact"] = str(artifact)

        field_results[field] = result

        print(f"status:                       {result['status']}")
        print(f"authorized:                   {result['authorized']}")
        if result.get("mapping"):
            print(f"mapping:                      {result['mapping']}")
        if result.get("v148_output_index"):
            print("v1.0.148 output index:        " + json.dumps(result["v148_output_index"], sort_keys=True, default=str))
        if result.get("inverse_transform"):
            print("inverse transform:            " + json.dumps(result["inverse_transform"], sort_keys=True))
        if result.get("diagnostic"):
            print("diagnostic:                   " + json.dumps(result["diagnostic"], sort_keys=True))
        print()

    both = all(field_results[f]["authorized"] for f in FIELDS)

    if both:
        decision = "NONSERIALIZED_TARGET_SCALER_PARAMETERS_AND_INVERSE_TRANSFORMS_PROVEN"
        next_gate = "LOCK_SURFACE_FACTOR_INVERSE_TRANSFORMS_AND_RUN_BINDING_CANARY"
    else:
        statuses = {field_results[f]["status"] for f in FIELDS}
        if statuses == {"nonserialized_target_scaler_mapping_not_recovered"}:
            next_gate = "INSPECT_EXACT_STRUCTURED_SCALER_SCHEMA_AND_OUTPUT_ORDER"
        elif any("conflicting" in s for s in statuses):
            next_gate = "RESOLVE_CONFLICTING_STRUCTURED_SCALER_PARAMETER_RECORDS"
        else:
            next_gate = "RESOLVE_NONSERIALIZED_SCALER_MAPPING_BLOCKER"
        decision = "NONSERIALIZED_TARGET_SCALER_PARAMETER_MAPPING_INCOMPLETE"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    inventory_path = out_dir / "exact_nonserialized_scaler_inventory_v1152.json"
    inventory_path.write_text(
        json.dumps(
            {
                key: {
                    "path": val["path"],
                    "suffix": val["suffix"],
                    "load_status": val["load"]["status"],
                    "load_authorized": val["load"]["authorized"],
                    "structure": summarize_data(val["load"]["data"]) if val["load"]["authorized"] else None,
                }
                for key, val in inspections.items()
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_nonserialized_target_scaler_parameter_mapping_contract",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": field_results,
        "inverse_transforms_proven": both,
        "v1151_wrong_branch_repaired": True,
        "new_artifact_search_used": False,
        "surface_formula_applied": False,
        "valuation_metrics_changed": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "nonserialized_target_scaler_mapping_contract_v1152.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_nonserialized_target_scaler_parameter_mapping_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": both,
        "decision": decision,
        "skew_parameter_status": field_results["skew_forecast"]["status"],
        "term_parameter_status": field_results["term_structure_forecast"]["status"],
        "skew_inverse_transform": field_results["skew_forecast"].get("inverse_transform"),
        "term_inverse_transform": field_results["term_structure_forecast"].get("inverse_transform"),
        "inverse_transforms_proven": both,
        "surface_binding_authorized": both,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": 0 if both else sum(1 for f in FIELDS if not field_results[f]["authorized"]),
        "blockers": [
            f"{f}:{field_results[f]['status']}"
            for f in FIELDS
            if not field_results[f]["authorized"]
        ],
        "next_gate": next_gate,
        "inventory": str(inventory_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "nonserialized_target_scaler_mapping_summary_v1152.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- nonserialized scaler mapping compact ---")
    print(f"skew parameters:              {summary['skew_parameter_status']}")
    print(f"term parameters:              {summary['term_parameter_status']}")
    print(f"inverse transforms proven:    {both}")
    print("surface formula applied:      False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {both}")
    print(f"decision:                     {decision}")
    print("warning_count:                0")
    print(f"blocker_count:                 {summary['blocker_count']}")
    for b in summary["blockers"]:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"inventory:                     {inventory_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
