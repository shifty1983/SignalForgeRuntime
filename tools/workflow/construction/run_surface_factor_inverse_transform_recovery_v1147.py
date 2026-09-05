from __future__ import annotations

import argparse
import ast
import csv
import json
import math
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.147"
DAY = "2026-08-27"

V145_INTERPRETATION_REL = Path(
    "artifacts/current_run/04_surface_target_metadata_recovery_v1145/"
    "surface_target_metadata_interpretation_v1145.json"
)
V145_SERIALIZED_REL = Path(
    "artifacts/current_run/04_surface_target_metadata_recovery_v1145/"
    "surface_target_serialized_static_metadata_v1145.json"
)
V146_SUMMARY_REL = Path(
    "artifacts/current_run/04_surface_binding_design_v1146/"
    "contract_level_surface_binding_design_summary_v1146.json"
)
V146_CONTRACT_REL = Path(
    "artifacts/current_run/04_surface_binding_design_v1146/"
    "contract_level_surface_binding_design_v1146.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_recovery_v1147"
)

FIELDS = ("skew_forecast", "term_structure_forecast")

SEARCH_ROOTS = (
    Path("src/signalforge/engines/forecasting"),
    Path("src/signalforge/decision_architecture"),
    Path("config"),
    Path("tools/workflow"),
    Path("artifacts/current_run/02_forecast"),
    Path("artifacts"),
)

TEXT_SUFFIXES = {
    ".py", ".json", ".jsonl", ".md", ".txt", ".yaml", ".yml",
    ".toml", ".csv", ".ini", ".cfg",
}

NPZ_SUFFIXES = {".npz"}

MAX_TEXT_BYTES = 20_000_000
MAX_NPZ_BYTES = 300_000_000
MAX_CONTEXTS = 250
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

PARAM_KEYS = {
    "mean", "mean_", "mu", "center", "center_", "offset", "offset_",
    "std", "std_", "sigma", "scale", "scale_", "stdev",
    "min", "min_", "max", "max_", "data_min", "data_min_",
    "data_max", "data_max_", "feature_range",
}

NAME_KEYS = {
    "target", "targets", "target_name", "target_names",
    "label", "labels", "label_name", "label_names",
    "output", "outputs", "output_name", "output_names",
    "field", "fields", "feature", "features",
}

TRANSFORM_WORDS = (
    "standardscaler", "standard_scaler", "zscore", "z_score",
    "standardize", "standardized", "standardization",
    "robustscaler", "robust_scaler",
    "minmaxscaler", "minmax_scaler",
    "normalizer", "normalization",
    "inverse_transform", "inverse transform",
    "mean_", "scale_", "center_", "min_",
)

FLOAT_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
            else:
                raise RuntimeError(f"{path}:{line_no}: expected object")
    return rows


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def safe_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def iter_files(repo: Path):
    seen = set()
    for relroot in SEARCH_ROOTS:
        root = repo / relroot
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            try:
                rel = str(p.relative_to(repo)).replace("\\", "/")
            except ValueError:
                continue
            if rel in seen:
                continue
            seen.add(rel)
            yield p, rel


def recovered_identifiers(v145: dict[str, Any]) -> dict[str, list[str]]:
    out = {}
    ids = v145.get("recovered_identifiers") or {}
    for field in FIELDS:
        vals = [field]
        seen = {field.lower()}
        for x in ids.get(field) or []:
            sx = str(x)
            if sx.lower() in seen:
                continue
            seen.add(sx.lower())
            vals.append(sx)
        out[field] = vals
    return out


def normalized_key(k: Any) -> str:
    return str(k).strip().lower().replace("-", "_").replace(" ", "_")


def recursive_json_parameter_hits(
    obj: Any,
    *,
    identifiers: dict[str, list[str]],
    relative: str,
) -> list[dict[str, Any]]:
    hits = []

    id_low = {
        field: [x.lower() for x in vals]
        for field, vals in identifiers.items()
    }

    def dict_blob(d: dict[str, Any]) -> str:
        parts = []
        for k, v in d.items():
            parts.append(str(k))
            if isinstance(v, (str, int, float, bool, type(None))):
                parts.append(str(v))
            elif isinstance(v, list) and len(v) <= 100:
                parts.append(str(v))
        return " ".join(parts).lower()

    def rec(x: Any, path: str):
        if isinstance(x, dict):
            blob = dict_blob(x)
            matched_fields = [
                field
                for field, terms in id_low.items()
                if any(term in blob for term in terms)
            ]

            pkeys = {
                normalized_key(k): v
                for k, v in x.items()
                if normalized_key(k) in PARAM_KEYS
            }

            transform_hits = [
                word for word in TRANSFORM_WORDS if word in blob
            ]

            if matched_fields and (pkeys or transform_hits):
                hits.append({
                    "relative": relative,
                    "path": path,
                    "matched_fields": matched_fields,
                    "parameter_values": pkeys,
                    "transform_words": transform_hits,
                    "record": {
                        str(k): v
                        for k, v in x.items()
                        if isinstance(v, (str, int, float, bool, type(None), list))
                    },
                })

            # Aligned target-name + parameter-array pattern.
            name_arrays = []
            param_arrays = []
            for k, v in x.items():
                nk = normalized_key(k)
                if nk in NAME_KEYS and isinstance(v, list):
                    name_arrays.append((nk, v))
                if nk in PARAM_KEYS and isinstance(v, list):
                    param_arrays.append((nk, v))

            for name_key, names in name_arrays:
                lowered_names = [str(n).lower() for n in names]
                for field, terms in id_low.items():
                    idxs = [
                        i for i, name in enumerate(lowered_names)
                        if any(term == name or term in name for term in terms)
                    ]
                    for idx in idxs:
                        params = {}
                        for pk, arr in param_arrays:
                            if idx < len(arr):
                                params[pk] = arr[idx]
                        if params:
                            hits.append({
                                "relative": relative,
                                "path": path,
                                "matched_fields": [field],
                                "aligned_name_key": name_key,
                                "aligned_name": names[idx],
                                "aligned_index": idx,
                                "parameter_values": params,
                                "transform_words": transform_hits,
                                "record": {
                                    str(k): v
                                    for k, v in x.items()
                                    if isinstance(v, (str, int, float, bool, type(None), list))
                                },
                            })

            for k, v in x.items():
                rec(v, f"{path}.{k}")

        elif isinstance(x, list):
            for i, v in enumerate(x[:10000]):
                rec(v, f"{path}[{i}]")

    rec(obj, "$")
    return hits


def json_metadata_hits(
    repo: Path,
    identifiers: dict[str, list[str]],
) -> list[dict[str, Any]]:
    hits = []
    all_terms = {
        x.lower()
        for vals in identifiers.values()
        for x in vals
    }

    for p, rel in iter_files(repo):
        if p.suffix.lower() != ".json":
            continue
        text = safe_text(p)
        if text is None:
            continue
        low = text.lower()
        if not any(term in low for term in all_terms):
            continue
        if not any(word in low for word in TRANSFORM_WORDS) and not any(
            key in low for key in ('"mean"', '"std"', '"scale"', '"center"', '"min"')
        ):
            continue
        try:
            obj = json.loads(text)
        except Exception:
            continue
        hits.extend(
            recursive_json_parameter_hits(
                obj,
                identifiers=identifiers,
                relative=rel,
            )
        )
        if len(hits) >= 1000:
            break

    return hits[:1000]


def text_transform_contexts(
    repo: Path,
    identifiers: dict[str, list[str]],
) -> list[dict[str, Any]]:
    rows = []
    all_terms = {
        x.lower()
        for vals in identifiers.values()
        for x in vals
    }

    for p, rel in iter_files(repo):
        if p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = safe_text(p)
        if text is None:
            continue
        low = text.lower()
        if not any(term in low for term in all_terms):
            continue
        if not any(word in low for word in TRANSFORM_WORDS):
            continue

        lines = text.splitlines()
        for i, line in enumerate(lines, 1):
            l = line.lower()
            matched_terms = [t for t in all_terms if t in l]
            transform_hits = [w for w in TRANSFORM_WORDS if w in l]
            if not matched_terms and not transform_hits:
                continue

            start = max(0, i - 8)
            end = min(len(lines), i + 7)
            ctx = lines[start:end]
            ctx_blob = "\n".join(ctx).lower()

            if not (
                any(t in ctx_blob for t in all_terms)
                and any(w in ctx_blob for w in TRANSFORM_WORDS)
            ):
                continue

            rows.append({
                "relative": rel,
                "line_number": i,
                "matched_identifiers": sorted(
                    t for t in all_terms if t in ctx_blob
                ),
                "transform_words": sorted(
                    w for w in TRANSFORM_WORDS if w in ctx_blob
                ),
                "context": ctx,
            })
            if len(rows) >= MAX_CONTEXTS:
                return rows

    return rows


def ast_transform_events(
    repo: Path,
    identifiers: dict[str, list[str]],
) -> list[dict[str, Any]]:
    events = []
    all_terms = {
        x.lower()
        for vals in identifiers.values()
        for x in vals
    }

    for p, rel in iter_files(repo):
        if p.suffix.lower() != ".py":
            continue
        text = safe_text(p)
        if text is None:
            continue
        low = text.lower()
        if not any(term in low for term in all_terms):
            continue
        if not any(word in low for word in TRANSFORM_WORDS):
            continue

        try:
            tree = ast.parse(text, filename=str(p))
        except SyntaxError:
            continue

        lines = text.splitlines()

        for node in ast.walk(tree):
            if not isinstance(
                node,
                (
                    ast.Assign, ast.AnnAssign, ast.Call, ast.FunctionDef,
                    ast.Return, ast.Dict, ast.keyword,
                ),
            ):
                continue
            try:
                src = ast.unparse(node)
            except Exception:
                continue
            lsrc = src.lower()
            matched_terms = sorted(t for t in all_terms if t in lsrc)
            transform_hits = sorted(w for w in TRANSFORM_WORDS if w in lsrc)
            if not matched_terms or not transform_hits:
                continue

            lineno = getattr(node, "lineno", 0)
            start = max(0, lineno - 8)
            end = min(len(lines), lineno + 7)

            events.append({
                "relative": rel,
                "line_number": lineno,
                "node_type": type(node).__name__,
                "matched_identifiers": matched_terms,
                "transform_words": transform_hits,
                "source": src[:16000],
                "context": lines[start:end],
            })
            if len(events) >= 500:
                return events

    return events


def csv_parameter_hits(
    repo: Path,
    identifiers: dict[str, list[str]],
) -> list[dict[str, Any]]:
    hits = []
    id_low = {
        field: [x.lower() for x in vals]
        for field, vals in identifiers.items()
    }

    for p, rel in iter_files(repo):
        if p.suffix.lower() != ".csv":
            continue
        try:
            if p.stat().st_size > MAX_TEXT_BYTES:
                continue
            with p.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
                reader = csv.DictReader(f)
                if not reader.fieldnames:
                    continue
                normalized_headers = {
                    normalized_key(h): h for h in reader.fieldnames
                }
                if not (
                    set(normalized_headers) & PARAM_KEYS
                    and (
                        set(normalized_headers) & NAME_KEYS
                        or any(
                            any(term in normalized_key(h) for term in sum(id_low.values(), []))
                            for h in reader.fieldnames
                        )
                    )
                ):
                    continue

                for row_no, row in enumerate(reader, 2):
                    blob = " ".join(str(v) for v in row.values()).lower()
                    matched_fields = [
                        field for field, terms in id_low.items()
                        if any(term in blob for term in terms)
                    ]
                    if not matched_fields:
                        continue
                    params = {
                        nk: row[orig]
                        for nk, orig in normalized_headers.items()
                        if nk in PARAM_KEYS
                    }
                    hits.append({
                        "relative": rel,
                        "row_number": row_no,
                        "matched_fields": matched_fields,
                        "parameter_values": params,
                        "record": row,
                    })
                    if len(hits) >= 500:
                        return hits
        except Exception:
            continue

    return hits


def npz_parameter_hits(
    repo: Path,
    identifiers: dict[str, list[str]],
) -> list[dict[str, Any]]:
    """
    Safely inspect NPZ arrays with allow_pickle=False.

    This does not execute arbitrary objects.
    """
    hits = []
    try:
        import numpy as np
    except Exception:
        return [{
            "status": "numpy_unavailable",
            "safe_load": False,
        }]

    all_terms = {
        x.lower()
        for vals in identifiers.values()
        for x in vals
    }

    for p, rel in iter_files(repo):
        if p.suffix.lower() not in NPZ_SUFFIXES:
            continue
        try:
            if p.stat().st_size > MAX_NPZ_BYTES:
                hits.append({
                    "relative": rel,
                    "status": "skipped_too_large",
                    "safe_load": False,
                })
                continue

            with np.load(p, allow_pickle=False) as data:
                keys = list(data.files)
                relevant_keys = [
                    k for k in keys
                    if any(term in k.lower() for term in all_terms)
                    or normalized_key(k) in PARAM_KEYS
                    or any(word in k.lower() for word in ("target", "label", "scaler", "scale", "mean", "std", "center", "min"))
                ]
                if not relevant_keys:
                    continue

                arrays = {}
                for k in relevant_keys[:100]:
                    arr = data[k]
                    if arr.size <= 200:
                        arrays[k] = arr.tolist()
                    else:
                        arrays[k] = {
                            "shape": list(arr.shape),
                            "dtype": str(arr.dtype),
                            "min": float(arr.min()) if arr.size and getattr(arr.dtype, "kind", "") in "fiu" else None,
                            "max": float(arr.max()) if arr.size and getattr(arr.dtype, "kind", "") in "fiu" else None,
                        }

                hits.append({
                    "relative": rel,
                    "status": "safe_npz_loaded",
                    "safe_load": True,
                    "keys": keys,
                    "relevant_arrays": arrays,
                })
        except ValueError as exc:
            hits.append({
                "relative": rel,
                "status": "npz_requires_object_pickle_or_invalid",
                "safe_load": False,
                "error": str(exc),
            })
        except Exception as exc:
            hits.append({
                "relative": rel,
                "status": "npz_scan_error",
                "safe_load": False,
                "error": f"{type(exc).__name__}: {exc}",
            })

    return hits


def serialized_class_hints(
    serialized_metadata: list[dict[str, Any]],
    identifiers: dict[str, list[str]],
) -> list[dict[str, Any]]:
    all_terms = {
        x.lower()
        for vals in identifiers.values()
        for x in vals
    }
    hints = []

    for rec in serialized_metadata:
        strings = []
        for key in ("raw_relevant_strings", "pickle_opcode_relevant_strings"):
            for x in rec.get(key) or []:
                s = str(x.get("string") or "")
                strings.append(s)

        blob = "\n".join(strings).lower()
        if not any(term in blob for term in all_terms):
            continue

        classes = [
            x for x in (
                "StandardScaler", "RobustScaler", "MinMaxScaler",
                "QuantileTransformer", "PowerTransformer",
            )
            if x.lower() in blob
        ]
        attrs = [
            x for x in ("mean_", "scale_", "center_", "min_", "data_min_", "data_max_")
            if x.lower() in blob
        ]

        if classes or attrs:
            hints.append({
                "relative": rec.get("relative"),
                "classes": classes,
                "attribute_hints": attrs,
                "deserialized": False,
            })

    return hints


def field_match(record: dict[str, Any], field: str, identifiers: dict[str, list[str]]) -> bool:
    blob = json.dumps(record, default=str).lower()
    return any(x.lower() in blob for x in identifiers[field])


def numeric_param_map(record: dict[str, Any]) -> dict[str, float]:
    params = record.get("parameter_values") or {}
    out = {}
    for k, v in params.items():
        x = finite(v)
        if x is not None:
            out[normalized_key(k)] = x
    return out


def derive_transform_candidate(record: dict[str, Any]) -> dict[str, Any] | None:
    """
    Return an explicit inverse formula only when the parameterization is
    recognizable and numerically complete.
    """
    params = numeric_param_map(record)
    blob = json.dumps(record, default=str).lower()

    # StandardScaler / z-score:
    # z = (x - mean) / scale
    # x = z * scale + mean
    mean = next((params[k] for k in ("mean", "mean_", "mu") if k in params), None)
    std = next((params[k] for k in ("std", "std_", "sigma", "scale", "scale_", "stdev") if k in params), None)

    if mean is not None and std is not None and std > 0:
        return {
            "family": "affine_zscore_or_standard_scaler",
            "inverse_formula": "physical = normalized * scale + center",
            "center": mean,
            "scale": std,
            "parameter_source": record,
        }

    center = next((params[k] for k in ("center", "center_", "offset", "offset_") if k in params), None)
    scale = next((params[k] for k in ("scale", "scale_", "std", "std_") if k in params), None)

    if center is not None and scale is not None and scale > 0:
        return {
            "family": "affine_center_scale",
            "inverse_formula": "physical = normalized * scale + center",
            "center": center,
            "scale": scale,
            "parameter_source": record,
        }

    # MinMaxScaler:
    # z = x * scale_ + min_
    # x = (z - min_) / scale_
    min_off = next((params[k] for k in ("min", "min_") if k in params), None)
    mm_scale = next((params[k] for k in ("scale", "scale_") if k in params), None)

    if min_off is not None and mm_scale is not None and mm_scale != 0 and (
        "minmax" in blob or "data_min" in blob or "data_max" in blob
    ):
        return {
            "family": "minmax_scaler",
            "inverse_formula": "physical = (normalized - min_offset) / scale",
            "min_offset": min_off,
            "scale": mm_scale,
            "parameter_source": record,
        }

    return None


def resolve_field_transform(
    field: str,
    *,
    identifiers: dict[str, list[str]],
    json_hits: list[dict[str, Any]],
    csv_hits: list[dict[str, Any]],
    npz_hits: list[dict[str, Any]],
    text_contexts: list[dict[str, Any]],
    ast_events: list[dict[str, Any]],
    class_hints: list[dict[str, Any]],
) -> dict[str, Any]:
    candidates = []

    for rec in json_hits:
        if field in (rec.get("matched_fields") or []) or field_match(rec, field, identifiers):
            cand = derive_transform_candidate(rec)
            if cand:
                cand["source_type"] = "json"
                candidates.append(cand)

    for rec in csv_hits:
        if field in (rec.get("matched_fields") or []) or field_match(rec, field, identifiers):
            cand = derive_transform_candidate(rec)
            if cand:
                cand["source_type"] = "csv"
                candidates.append(cand)

    # NPZ requires more interpretation because arrays may be aligned. We do
    # not infer indices unless an explicit target-name array and parameter
    # arrays are present in the same file.
    for rec in npz_hits:
        arrays = rec.get("relevant_arrays") or {}
        if not arrays:
            continue

        name_arrays = []
        for k, v in arrays.items():
            if normalized_key(k) in NAME_KEYS and isinstance(v, list):
                name_arrays.append((k, v))

        for nk, names in name_arrays:
            lower_names = [str(x).lower() for x in names]
            idxs = [
                i for i, name in enumerate(lower_names)
                if any(t.lower() == name or t.lower() in name for t in identifiers[field])
            ]
            for idx in idxs:
                params = {}
                for k, v in arrays.items():
                    if normalized_key(k) not in PARAM_KEYS:
                        continue
                    if isinstance(v, list) and idx < len(v):
                        params[normalized_key(k)] = v[idx]

                if params:
                    pseudo = {
                        "relative": rec.get("relative"),
                        "matched_fields": [field],
                        "parameter_values": params,
                        "aligned_name": names[idx],
                        "aligned_index": idx,
                        "transform_words": [],
                    }
                    cand = derive_transform_candidate(pseudo)
                    if cand:
                        cand["source_type"] = "npz"
                        candidates.append(cand)

    # Deduplicate candidates by actual numeric formula.
    dedup = {}
    for c in candidates:
        signature = (
            c.get("family"),
            finite(c.get("center")),
            finite(c.get("scale")),
            finite(c.get("min_offset")),
        )
        dedup.setdefault(signature, c)

    unique = list(dedup.values())

    if len(unique) == 1:
        status = "inverse_transform_proven"
        authorized = True
        selected = unique[0]
        reason = None
    elif len(unique) == 0:
        status = "inverse_transform_parameters_not_recovered"
        authorized = False
        selected = None
        reason = "no complete static center/scale or minmax parameterization tied to this target"
    else:
        status = "inverse_transform_parameters_conflicting"
        authorized = False
        selected = None
        reason = f"multiple distinct static parameterizations recovered: {len(unique)}"

    relevant_text = [
        x for x in text_contexts
        if any(t.lower() in json.dumps(x, default=str).lower() for t in identifiers[field])
    ]
    relevant_ast = [
        x for x in ast_events
        if any(t.lower() in json.dumps(x, default=str).lower() for t in identifiers[field])
    ]

    return {
        "field": field,
        "status": status,
        "authorized": authorized,
        "selected_transform": selected,
        "candidate_transforms": unique,
        "reason": reason,
        "text_context_count": len(relevant_text),
        "ast_transform_event_count": len(relevant_ast),
        "serialized_class_hints": class_hints,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v145_interpretation": repo / V145_INTERPRETATION_REL,
        "v145_serialized": repo / V145_SERIALIZED_REL,
        "v146_summary": repo / V146_SUMMARY_REL,
        "v146_contract": repo / V146_CONTRACT_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v146 = read_json(required["v146_summary"])
    if v146.get("decision") != "CONTRACT_LEVEL_SURFACE_BINDING_DESIGN_BLOCKED":
        raise RuntimeError("v1.0.146 did not block specifically on inverse transforms")
    if v146.get("skew_semantic_class") != "normalized_factor":
        raise RuntimeError("skew target is not normalized_factor as expected")
    if v146.get("term_semantic_class") != "normalized_factor":
        raise RuntimeError("term target is not normalized_factor as expected")

    if v146.get("skew_reference") != "put_minus_call_25delta_iv":
        raise RuntimeError("skew physical reference changed")
    if v146.get("term_reference") != "annualized_atm_term_slope":
        raise RuntimeError("term physical reference changed")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    interpretation = read_json(required["v145_interpretation"])
    serialized = read_json(required["v145_serialized"])
    identifiers = recovered_identifiers(interpretation)

    print("--- normalized surface-factor inverse-transform recovery v1.0.147 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("skew physical reference:     25d put IV - 25d call IV")
    print("term physical reference:     annualized ATM term slope")
    print("skew target type:            normalized_factor")
    print("term target type:            normalized_factor")
    print("model deserialization:       NO")
    print("safe NPZ loading:            allow_pickle=False only")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- recovered target identifiers ---")
    for field in FIELDS:
        print(f"{field}: {identifiers[field]}")
    print()

    json_hits = json_metadata_hits(repo, identifiers)
    csv_hits = csv_parameter_hits(repo, identifiers)
    text_contexts = text_transform_contexts(repo, identifiers)
    ast_events = ast_transform_events(repo, identifiers)
    npz_hits = npz_parameter_hits(repo, identifiers)
    class_hints = serialized_class_hints(serialized, identifiers)

    print("--- inverse-transform evidence inventory ---")
    print(f"JSON parameter records:       {len(json_hits)}")
    print(f"CSV parameter records:        {len(csv_hits)}")
    print(f"text transform contexts:      {len(text_contexts)}")
    print(f"AST transform events:         {len(ast_events)}")
    print(f"NPZ metadata records:         {len(npz_hits)}")
    print(f"serialized scaler hints:      {len(class_hints)}")
    print()

    field_results = {}
    for field in FIELDS:
        result = resolve_field_transform(
            field,
            identifiers=identifiers,
            json_hits=json_hits,
            csv_hits=csv_hits,
            npz_hits=npz_hits,
            text_contexts=text_contexts,
            ast_events=ast_events,
            class_hints=class_hints,
        )
        field_results[field] = result

        print(f"--- {field} inverse transform ---")
        print(f"status:                       {result['status']}")
        print(f"authorized:                   {result['authorized']}")
        print(f"candidate count:              {len(result['candidate_transforms'])}")
        if result["selected_transform"]:
            selected = result["selected_transform"]
            print(f"family:                       {selected['family']}")
            print(f"formula:                      {selected['inverse_formula']}")
            if "center" in selected:
                print(f"center:                       {selected['center']}")
            if "scale" in selected:
                print(f"scale:                        {selected['scale']}")
            if "min_offset" in selected:
                print(f"min offset:                   {selected['min_offset']}")
            src = selected.get("parameter_source") or {}
            print(f"source:                       {src.get('relative')} {src.get('path', src.get('row_number', ''))}")
        else:
            print(f"reason:                       {result['reason']}")
        print()

    both = all(field_results[f]["authorized"] for f in FIELDS)

    if both:
        decision = "SURFACE_FACTOR_INVERSE_TRANSFORMS_PROVEN"
        next_gate = "RUN_CONTRACT_LEVEL_SURFACE_BINDING_CANARY"
    else:
        decision = "SURFACE_FACTOR_INVERSE_TRANSFORM_STILL_INCOMPLETE"
        next_gate = "RECOVER_SPECIFIC_SCALER_PARAMETER_SOURCE"

    warnings = []
    npz_unsafe = [
        x for x in npz_hits
        if x.get("status") == "npz_requires_object_pickle_or_invalid"
    ]
    if npz_unsafe:
        warnings.append(
            f"npz_files_requiring_pickle_not_loaded:{len(npz_unsafe)}"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / "inverse_transform_json_parameter_records_v1147.jsonl"
    with json_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in json_hits:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    csv_path = out_dir / "inverse_transform_csv_parameter_records_v1147.jsonl"
    with csv_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in csv_hits:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    text_path = out_dir / "inverse_transform_text_contexts_v1147.jsonl"
    with text_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in text_contexts:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    ast_path = out_dir / "inverse_transform_ast_events_v1147.jsonl"
    with ast_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in ast_events:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    npz_path = out_dir / "inverse_transform_npz_metadata_v1147.json"
    npz_path.write_text(
        json.dumps(npz_hits, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    class_path = out_dir / "inverse_transform_serialized_scaler_hints_v1147.json"
    class_path.write_text(
        json.dumps(class_hints, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_surface_factor_inverse_transform_contract",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "physical_references": {
            "skew_forecast": "25-delta put IV minus 25-delta call IV",
            "term_structure_forecast": "annualized ATM term slope",
        },
        "normalized_factor_inverse_transforms": field_results,
        "surface_binding_authorized": both,
        "surface_formula_applied": False,
        "valuation_metrics_changed": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "surface_factor_inverse_transform_contract_v1147.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_surface_factor_inverse_transform_recovery_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": both,
        "decision": decision,
        "skew_inverse_transform_status": field_results["skew_forecast"]["status"],
        "term_inverse_transform_status": field_results["term_structure_forecast"]["status"],
        "surface_binding_authorized": both,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": 0 if both else sum(
            1 for f in FIELDS if not field_results[f]["authorized"]
        ),
        "blockers": [
            f"{f}_inverse_transform_not_proven"
            for f in FIELDS
            if not field_results[f]["authorized"]
        ],
        "next_gate": next_gate,
        "contract": str(contract_path),
        "json_parameter_records": str(json_path),
        "csv_parameter_records": str(csv_path),
        "text_contexts": str(text_path),
        "ast_events": str(ast_path),
        "npz_metadata": str(npz_path),
        "serialized_scaler_hints": str(class_path),
    }

    summary_path = out_dir / "surface_factor_inverse_transform_recovery_summary_v1147.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- inverse-transform compact ---")
    print(f"skew transform:               {summary['skew_inverse_transform_status']}")
    print(f"term transform:               {summary['term_inverse_transform_status']}")
    print(f"surface binding authorized:   {both}")
    print("surface formula applied:      False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {both}")
    print(f"decision:                     {decision}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                 {summary['blocker_count']}")
    for b in summary["blockers"]:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"contract:                      {contract_path}")
    print(f"JSON params:                   {json_path}")
    print(f"CSV params:                    {csv_path}")
    print(f"text contexts:                 {text_path}")
    print(f"AST events:                    {ast_path}")
    print(f"NPZ metadata:                  {npz_path}")
    print(f"serialized scaler hints:       {class_path}")
    print(f"summary:                       {summary_path}")

    # A blocked recovery is a valid diagnostic outcome, so do not raise.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
