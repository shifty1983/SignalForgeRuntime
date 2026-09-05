from __future__ import annotations

import argparse
import builtins
import collections
import copyreg
import json
import math
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.151"
DAY = "2026-08-27"

V149_CONTRACT_REL = Path(
    "artifacts/current_run/04_exact_output_scaler_artifact_recovery_v1149/"
    "exact_referenced_output_scaler_artifact_contract_v1149.json"
)
V150_SUMMARY_REL = Path(
    "artifacts/current_run/04_target_scaler_parameter_extraction_v1150/"
    "target_scaler_parameter_extraction_summary_v1150.json"
)
V150_CONTRACT_REL = Path(
    "artifacts/current_run/04_target_scaler_parameter_extraction_v1150/"
    "target_scaler_parameter_extraction_contract_v1150.json"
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
    "artifacts/current_run/04_restricted_scaler_state_extraction_v1151"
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

SCALER_CLASSES = {
    "StandardScaler",
    "RobustScaler",
    "MinMaxScaler",
}

SERIALIZED_SUFFIXES = {
    ".joblib", ".pkl", ".pickle", ".bin", ".model",
}

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
MAX_SERIALIZED_BYTES = 500_000_000
MAX_GRAPH_NODES = 100_000
MAX_STRING_SEQUENCES = 500
MAX_SEQUENCE_LEN = 100
MAX_OUTPUT_CONTEXT = 600

EXACT_NAME_ATTR_HINTS = (
    "target",
    "targets",
    "target_names",
    "target_names_",
    "label",
    "labels",
    "label_names",
    "label_names_",
    "output",
    "outputs",
    "output_names",
    "output_names_",
    "response_names",
    "response_names_",
    "feature_names_out",
    "feature_names_out_",
)

SURROGATE_CACHE: dict[tuple[str, str], type] = {}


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


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def normalize_name(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def exact_field_name(value: Any, field: str) -> bool:
    v = normalize_name(value)
    return any(v == normalize_name(alias) for alias in FIELDS[field]["aliases"])


def field_in_text(text: str, field: str) -> bool:
    low = str(text).lower()
    return any(alias.lower() in low for alias in FIELDS[field]["aliases"])


def selected_artifact(contract: dict[str, Any], field: str) -> Path | None:
    field_rec = (contract.get("fields") or {}).get(field) or {}
    selection = field_rec.get("selection") or {}
    selected = selection.get("selected") or {}
    absolute = selected.get("absolute")
    return Path(str(absolute)) if absolute else None


class SafeStateCarrier:
    """Inert state container used instead of application/scikit-learn classes."""

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls)

    def __init__(self, *args, **kwargs):
        # Constructors from the serialized application class are never run.
        pass


def surrogate_type(module: str, name: str) -> type:
    key = (module, name)
    if key not in SURROGATE_CACHE:
        safe_name = re.sub(r"[^A-Za-z0-9_]", "_", f"{module}_{name}")
        SURROGATE_CACHE[key] = type(
            f"Safe_{safe_name}",
            (SafeStateCarrier,),
            {
                "_original_module": module,
                "_original_name": name,
            },
        )
    return SURROGATE_CACHE[key]


def restricted_load_joblib(path: Path) -> dict[str, Any]:
    """
    Decode exact joblib/pickle state without executing serialized application
    classes.

    All unknown globals are replaced with inert SafeStateCarrier classes.
    Numeric NumPy arrays are supported through joblib's array wrapper.
    Object-dtype arrays are explicitly rejected because joblib would otherwise
    call pickle.load on their payload.
    """
    if path.stat().st_size > MAX_SERIALIZED_BYTES:
        return {
            "status": "artifact_too_large_for_restricted_state_extraction",
            "authorized": False,
            "error": None,
        }

    try:
        import numpy as np
        from joblib.numpy_pickle import (
            NumpyUnpickler,
            NumpyArrayWrapper,
            NDArrayWrapper,
            _validate_fileobject_and_memmap,
        )
    except Exception as exc:
        return {
            "status": "required_joblib_numpy_runtime_unavailable",
            "authorized": False,
            "error": f"{type(exc).__name__}: {exc}",
        }

    class SafeNumpyArrayWrapper(NumpyArrayWrapper):
        def read(self, unpickler, ensure_native_byte_order):
            if getattr(self.dtype, "hasobject", False):
                raise RuntimeError(
                    "object-dtype NumPy array blocked by restricted state extractor"
                )
            return super().read(unpickler, ensure_native_byte_order)

    class RestrictedNumpyUnpickler(NumpyUnpickler):
        def find_class(self, module, name):
            # Joblib numeric ndarray wrapper. Its object-dtype path is blocked
            # above.
            if module == "joblib.numpy_pickle" and name == "NumpyArrayWrapper":
                return SafeNumpyArrayWrapper

            # Legacy companion-array format is not needed for current v1.4.8
            # artifacts and can entail external-file loading. Reject it.
            if module == "joblib.numpy_pickle" and name == "NDArrayWrapper":
                raise RuntimeError(
                    "legacy joblib NDArrayWrapper blocked by restricted state extractor"
                )

            # Minimal NumPy primitives needed to reconstruct numeric state.
            if module == "numpy" and name in {"dtype", "ndarray"}:
                return {
                    "dtype": np.dtype,
                    "ndarray": np.ndarray,
                }[name]

            if module in {
                "numpy._core.multiarray",
                "numpy.core.multiarray",
            } and name in {"_reconstruct", "scalar"}:
                return {
                    "_reconstruct": np._core.multiarray._reconstruct,
                    "scalar": np._core.multiarray.scalar,
                }[name]

            # Safe standard-library containers / pickle reconstruction helpers.
            if module == "builtins" and name in {
                "set", "frozenset", "slice", "complex", "range",
            }:
                return getattr(builtins, name)

            if module == "collections" and name in {
                "OrderedDict", "defaultdict",
            }:
                return getattr(collections, name)

            if module == "copyreg" and name in {
                "_reconstructor", "__newobj__", "__newobj_ex__",
            }:
                return getattr(copyreg, name)

            # Critical safety property: no application or sklearn class is
            # imported or executed. It is replaced by an inert carrier.
            return surrogate_type(module, name)

    try:
        with path.open("rb") as raw:
            with _validate_fileobject_and_memmap(
                raw,
                str(path),
                mmap_mode=None,
            ) as validated:
                fobj, _mmap = validated
                if isinstance(fobj, str):
                    return {
                        "status": "legacy_joblib_compat_format_not_supported",
                        "authorized": False,
                        "error": None,
                    }

                unpickler = RestrictedNumpyUnpickler(
                    str(path),
                    fobj,
                    ensure_native_byte_order=True,
                    mmap_mode=None,
                )
                obj = unpickler.load()

        return {
            "status": "restricted_numeric_state_extracted",
            "authorized": True,
            "object": obj,
            "compat_mode": bool(
                getattr(unpickler, "compat_mode", False)
            ),
            "error": None,
        }
    except Exception as exc:
        return {
            "status": "restricted_state_extraction_blocked",
            "authorized": False,
            "error": f"{type(exc).__name__}: {exc}",
        }


def original_class_name(obj: Any) -> tuple[str | None, str | None]:
    cls = type(obj)
    return (
        getattr(cls, "_original_module", None),
        getattr(cls, "_original_name", None),
    )


def scalar_json(v: Any) -> Any:
    try:
        import numpy as np
    except Exception:
        np = None

    if v is None or isinstance(v, (str, bool, int, float)):
        return v

    if np is not None and isinstance(v, np.generic):
        return v.item()

    return None


def numeric_array(v: Any) -> list[float] | None:
    try:
        import numpy as np
    except Exception:
        np = None

    if np is not None and isinstance(v, np.ndarray):
        if v.dtype.hasobject:
            return None
        if v.ndim == 0:
            x = finite(v.item())
            return [x] if x is not None else None
        if v.ndim != 1 or v.size > 1000:
            return None
        vals = []
        for raw in v.tolist():
            x = finite(raw)
            if x is None:
                return None
            vals.append(x)
        return vals

    if isinstance(v, (list, tuple)) and len(v) <= 1000:
        vals = []
        for raw in v:
            x = finite(raw)
            if x is None:
                return None
            vals.append(x)
        return vals

    x = finite(v)
    return [x] if x is not None else None


def string_sequence(v: Any) -> list[str] | None:
    try:
        import numpy as np
    except Exception:
        np = None

    if isinstance(v, (list, tuple)):
        if not (1 <= len(v) <= MAX_SEQUENCE_LEN):
            return None
        if all(isinstance(x, str) for x in v):
            return [str(x) for x in v]

    if np is not None and isinstance(v, np.ndarray):
        if v.ndim != 1 or not (1 <= v.size <= MAX_SEQUENCE_LEN):
            return None
        if v.dtype.kind in {"U", "S"}:
            return [str(x) for x in v.tolist()]

    return None


def traverse_graph(root: Any) -> dict[str, Any]:
    """
    Traverse inert object state and ordinary containers. Collect:
      - scaler-like state carriers
      - explicit target/output name sequences
      - all named string sequences
    """
    queue = [("$", root, None)]
    seen = set()
    nodes = 0

    scalers = []
    named_sequences = []
    all_sequences = []

    while queue:
        path, obj, parent_key = queue.pop()
        oid = id(obj)

        if isinstance(obj, (str, bytes, int, float, bool, type(None))):
            continue

        if oid in seen:
            continue
        seen.add(oid)

        nodes += 1
        if nodes > MAX_GRAPH_NODES:
            break

        seq = string_sequence(obj)
        if seq is not None:
            rec = {
                "path": path,
                "parent_key": parent_key,
                "values": seq,
            }
            all_sequences.append(rec)
            if (
                parent_key
                and any(
                    hint in normalize_name(parent_key)
                    for hint in EXACT_NAME_ATTR_HINTS
                )
            ):
                named_sequences.append(rec)
            continue

        if isinstance(obj, dict):
            for k, v in obj.items():
                key = str(k)
                queue.append((f"{path}[{key!r}]", v, key))
            continue

        if isinstance(obj, (list, tuple)):
            for i, v in enumerate(obj):
                queue.append((f"{path}[{i}]", v, parent_key))
            continue

        try:
            import numpy as np
        except Exception:
            np = None

        if np is not None and isinstance(obj, np.ndarray):
            # Numeric arrays are captured through scaler attributes, not
            # traversed element-by-element.
            continue

        state = getattr(obj, "__dict__", None)
        if isinstance(state, dict):
            module, name = original_class_name(obj)
            params = {}

            for pname in (
                "mean_", "scale_", "center_", "min_",
                "data_min_", "data_max_", "var_",
            ):
                if pname in state:
                    arr = numeric_array(state[pname])
                    if arr is not None:
                        params[pname] = arr

            scaler_like = (
                name in SCALER_CLASSES
                or (
                    "scale_" in params
                    and any(
                        p in params for p in ("mean_", "center_", "min_")
                    )
                )
            )

            if scaler_like:
                scalers.append({
                    "path": path,
                    "original_module": module,
                    "original_class": name,
                    "params": params,
                    "state_keys": sorted(str(k) for k in state.keys()),
                })

            for k, v in state.items():
                key = str(k)
                seq2 = string_sequence(v)
                if seq2 is not None:
                    rec = {
                        "path": f"{path}.{key}",
                        "parent_key": key,
                        "values": seq2,
                    }
                    all_sequences.append(rec)
                    if any(
                        hint in normalize_name(key)
                        for hint in EXACT_NAME_ATTR_HINTS
                    ):
                        named_sequences.append(rec)

                queue.append((f"{path}.{key}", v, key))

    # deduplicate sequences
    def dedup(rows):
        out = []
        sigs = set()
        for r in rows:
            sig = tuple(r["values"])
            if sig in sigs:
                continue
            sigs.add(sig)
            out.append(r)
            if len(out) >= MAX_STRING_SEQUENCES:
                break
        return out

    return {
        "nodes_traversed": nodes,
        "scalers": scalers,
        "named_string_sequences": dedup(named_sequences),
        "all_string_sequences": dedup(all_sequences),
        "graph_limit_reached": nodes > MAX_GRAPH_NODES,
    }


def scaler_formula(
    scaler: dict[str, Any],
    index: int,
) -> dict[str, Any] | None:
    cls = scaler.get("original_class")
    params = scaler.get("params") or {}

    if cls == "StandardScaler" or (
        "mean_" in params and "scale_" in params
    ):
        mean = params.get("mean_")
        scale = params.get("scale_")
        if (
            mean is not None
            and scale is not None
            and index < len(mean)
            and index < len(scale)
            and scale[index] > 0
        ):
            return {
                "scaler_class": cls or "StandardScaler-like",
                "formula": "physical = normalized * scale + mean",
                "center": mean[index],
                "scale": scale[index],
            }

    if cls == "RobustScaler" or (
        "center_" in params and "scale_" in params
    ):
        center = params.get("center_")
        scale = params.get("scale_")
        if (
            center is not None
            and scale is not None
            and index < len(center)
            and index < len(scale)
            and scale[index] > 0
        ):
            return {
                "scaler_class": cls or "RobustScaler-like",
                "formula": "physical = normalized * scale + center",
                "center": center[index],
                "scale": scale[index],
            }

    if cls == "MinMaxScaler" or (
        "min_" in params and "scale_" in params
    ):
        min_off = params.get("min_")
        scale = params.get("scale_")
        if (
            min_off is not None
            and scale is not None
            and index < len(min_off)
            and index < len(scale)
            and scale[index] != 0
        ):
            return {
                "scaler_class": cls or "MinMaxScaler-like",
                "formula": "physical = (normalized - min_offset) / scale",
                "min_offset": min_off[index],
                "scale": scale[index],
            }

    return None


def scaler_dimension(scaler: dict[str, Any]) -> int | None:
    params = scaler.get("params") or {}
    lengths = {
        len(v)
        for k, v in params.items()
        if k in {
            "mean_", "scale_", "center_", "min_",
            "data_min_", "data_max_",
        }
        and isinstance(v, list)
    }
    if not lengths:
        return None
    if len(lengths) != 1:
        return None
    return next(iter(lengths))


def exact_output_indices(
    field: str,
    calls: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Only accept indices explicitly attached to the field assignment/mapping.
    We do not count unrelated brackets elsewhere in the function.
    """
    aliases = FIELDS[field]["aliases"]
    idxs = []
    examples = []

    for rec in calls + outputs:
        blob = "\n".join([
            str(rec.get("call_source") or ""),
            str(rec.get("node_source") or ""),
            "\n".join(rec.get("context") or []),
        ])

        if not field_in_text(blob, field):
            continue

        for alias in aliases:
            # Examples matched:
            #   skew_forecast = pred[6]
            #   "skew_forecast": pred[:, 6]
            #   row["skew_forecast"] = calibrated[:,6]
            pat = re.compile(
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
            )
            for m in pat.finditer(blob):
                idx = int(m.group("idx"))
                idxs.append(idx)
                examples.append({
                    "index": idx,
                    "relative": rec.get("relative"),
                    "line_number": rec.get("line_number"),
                    "excerpt": " ".join(
                        blob[max(0, m.start()-100):m.end()+100].split()
                    )[:800],
                })

    counts = Counter(idxs)
    if counts:
        top_idx, top_count = counts.most_common(1)[0]
        second = counts.most_common(2)[1][1] if len(counts) > 1 else 0
        if top_count >= 1 and top_count > second:
            return {
                "authorized": True,
                "status": "explicit_field_output_index_recovered",
                "index": top_idx,
                "counts": dict(counts),
                "examples": [
                    x for x in examples if x["index"] == top_idx
                ][:10],
            }

    return {
        "authorized": False,
        "status": "explicit_field_output_index_not_recovered",
        "index": None,
        "counts": dict(counts),
        "examples": examples[:20],
    }


def target_order_index(
    field: str,
    sequences: list[dict[str, Any]],
    dimension: int,
) -> dict[str, Any]:
    matches = []

    for rec in sequences:
        vals = rec["values"]
        if len(vals) != dimension:
            continue

        idxs = [
            i for i, name in enumerate(vals)
            if exact_field_name(name, field)
        ]
        if len(idxs) == 1:
            matches.append({
                "index": idxs[0],
                "path": rec["path"],
                "parent_key": rec.get("parent_key"),
                "values": vals,
                "matched_name": vals[idxs[0]],
            })

    unique = sorted({m["index"] for m in matches})
    if len(unique) == 1:
        idx = unique[0]
        return {
            "authorized": True,
            "status": "target_index_proven_from_exact_target_order",
            "index": idx,
            "evidence": [
                x for x in matches if x["index"] == idx
            ][:10],
        }

    return {
        "authorized": False,
        "status": "target_index_not_proven_from_target_order",
        "index": None,
        "evidence": matches[:20],
    }


def choose_scaler_for_field(
    field: str,
    scalers: list[dict[str, Any]],
    graph: dict[str, Any],
    output_index: dict[str, Any],
) -> dict[str, Any]:
    if not scalers:
        return {
            "authorized": False,
            "status": "no_scaler_state_recovered",
            "selected": None,
        }

    if len(scalers) == 1:
        return {
            "authorized": True,
            "status": "single_scaler_state_in_exact_artifact",
            "selected": scalers[0],
        }

    # Prefer a scaler whose object path explicitly names the field.
    path_matches = [
        s for s in scalers
        if field_in_text(s.get("path") or "", field)
    ]
    if len(path_matches) == 1:
        return {
            "authorized": True,
            "status": "field_named_scaler_state_selected",
            "selected": path_matches[0],
        }

    # If the output index is known, prefer the unique multi-output scaler whose
    # dimension contains it and matches a target-name sequence dimension.
    if output_index.get("authorized"):
        idx = int(output_index["index"])
        eligible = []
        for s in scalers:
            d = scaler_dimension(s)
            if d is None or idx >= d:
                continue
            has_order = any(
                len(seq["values"]) == d
                and any(
                    exact_field_name(name, field)
                    for name in seq["values"]
                )
                for seq in (
                    graph.get("named_string_sequences") or []
                )
            )
            if has_order:
                eligible.append(s)

        if len(eligible) == 1:
            return {
                "authorized": True,
                "status": "unique_dimension_and_target_order_scaler_selected",
                "selected": eligible[0],
            }

    return {
        "authorized": False,
        "status": "multiple_scaler_states_ambiguous",
        "selected": None,
        "candidate_paths": [s.get("path") for s in scalers],
    }


def resolve_field(
    field: str,
    *,
    artifact: Path,
    graph: dict[str, Any],
    calls: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
) -> dict[str, Any]:
    output_idx = exact_output_indices(field, calls, outputs)

    scaler_sel = choose_scaler_for_field(
        field,
        graph.get("scalers") or [],
        graph,
        output_idx,
    )
    if not scaler_sel["authorized"]:
        return {
            "field": field,
            "status": scaler_sel["status"],
            "authorized": False,
            "artifact": str(artifact),
            "output_index": output_idx,
            "scaler_selection": scaler_sel,
        }

    scaler = scaler_sel["selected"]
    dim = scaler_dimension(scaler)
    if dim is None:
        return {
            "field": field,
            "status": "scaler_dimension_not_proven",
            "authorized": False,
            "artifact": str(artifact),
            "output_index": output_idx,
            "scaler_selection": scaler_sel,
            "scaler": scaler,
        }

    if dim == 1:
        index = {
            "authorized": True,
            "status": "single_dimension_scaler",
            "index": 0,
            "evidence": None,
        }
    else:
        order_idx = target_order_index(
            field,
            graph.get("named_string_sequences") or [],
            dim,
        )
        if order_idx["authorized"]:
            index = order_idx
        elif output_idx["authorized"] and int(output_idx["index"]) < dim:
            index = {
                "authorized": True,
                "status": "target_index_proven_from_explicit_output_path",
                "index": int(output_idx["index"]),
                "evidence": output_idx,
            }
        else:
            # Broader unnamed string sequences can support the same exact order,
            # but are only accepted if the index is unique.
            order_idx2 = target_order_index(
                field,
                graph.get("all_string_sequences") or [],
                dim,
            )
            index = order_idx2

    if not index["authorized"]:
        return {
            "field": field,
            "status": "target_index_not_proven",
            "authorized": False,
            "artifact": str(artifact),
            "output_index": output_idx,
            "target_order_index": index,
            "scaler_selection": scaler_sel,
            "scaler": scaler,
            "dimension": dim,
        }

    idx = int(index["index"])
    formula = scaler_formula(scaler, idx)
    if formula is None:
        return {
            "field": field,
            "status": "inverse_transform_formula_not_constructible",
            "authorized": False,
            "artifact": str(artifact),
            "target_index": idx,
            "target_index_evidence": index,
            "scaler": scaler,
            "dimension": dim,
        }

    return {
        "field": field,
        "status": "restricted_scaler_state_and_target_index_proven",
        "authorized": True,
        "artifact": str(artifact),
        "scaler_path": scaler.get("path"),
        "scaler_class": scaler.get("original_class"),
        "dimension": dim,
        "target_index": idx,
        "target_index_evidence": index,
        "inverse_transform": formula,
        "physical_reference": FIELDS[field]["physical_reference"],
        "application_class_execution_used": False,
        "object_dtype_arrays_loaded": False,
    }


def sanitize_for_json(value: Any) -> Any:
    """
    Convert graph inspection results to JSON without serializing arbitrary
    carrier objects.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {
            str(k): sanitize_for_json(v)
            for k, v in value.items()
            if k != "object"
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_for_json(v) for v in value]
    scalar = scalar_json(value)
    if scalar is not None:
        return scalar
    return f"<{type(value).__name__}>"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v149_contract": repo / V149_CONTRACT_REL,
        "v150_summary": repo / V150_SUMMARY_REL,
        "v150_contract": repo / V150_CONTRACT_REL,
        "v148_calls": repo / V148_CALLS_REL,
        "v148_outputs": repo / V148_OUTPUT_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v150 = read_json(required["v150_summary"])
    if v150.get("decision") != "TARGET_SCALER_PARAMETER_EXTRACTION_INCOMPLETE":
        raise RuntimeError("v1.0.150 did not establish incomplete scaler parameter extraction")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v149_contract = read_json(required["v149_contract"])
    v150_contract = read_json(required["v150_contract"])
    calls = read_jsonl(required["v148_calls"])
    outputs = read_jsonl(required["v148_outputs"])

    artifacts = {}
    for field in FIELDS:
        p = selected_artifact(v149_contract, field)
        if p is None or not p.is_file():
            raise RuntimeError(f"{field}: exact v1.0.149 artifact missing: {p}")
        artifacts[field] = p

    print("--- restricted exact-scaler state extraction v1.0.151 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("scope:                       exact v1.0.149 artifacts only")
    print("v1.0.150 failure:            static byte extraction incomplete")
    print("joblib-aware numeric read:   YES")
    print("application class execution: NO")
    print("sklearn class execution:     NO")
    print("unknown pickle globals:      inert state carriers")
    print("object-dtype NumPy arrays:   BLOCKED")
    print("pickle.load / joblib.load:   NOT USED")
    print("multi-output index guessing: NO")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- v1.0.150 failure attribution ---")
    for field in FIELDS:
        prior = (v150_contract.get("fields") or {}).get(field) or {}
        print(f"{field}: {prior.get('status')}")
    print()

    # Inspect each distinct artifact once.
    artifact_inspections = {}
    for field, path in artifacts.items():
        key = str(path.resolve()).lower()
        if key in artifact_inspections:
            continue

        print(f"extracting exact artifact:    {path}")

        if path.suffix.lower() not in SERIALIZED_SUFFIXES:
            artifact_inspections[key] = {
                "path": str(path),
                "load": {
                    "status": "selected_artifact_not_serialized",
                    "authorized": False,
                    "error": None,
                },
                "graph": None,
            }
            continue

        loaded = restricted_load_joblib(path)
        if loaded["authorized"]:
            graph = traverse_graph(loaded["object"])
        else:
            graph = None

        artifact_inspections[key] = {
            "path": str(path),
            "load": {
                k: v for k, v in loaded.items()
                if k != "object"
            },
            "graph": graph,
        }

        print(f"  load status:                {loaded['status']}")
        if loaded.get("error"):
            print(f"  load error:                 {loaded['error']}")
        if graph:
            print(f"  graph nodes:                {graph['nodes_traversed']}")
            print(f"  scaler states:              {len(graph['scalers'])}")
            print(f"  named target sequences:     {len(graph['named_string_sequences'])}")
            for s in graph["scalers"][:12]:
                print(
                    f"    scaler path={s['path']} "
                    f"class={s['original_class']} "
                    f"params={list(s['params'])}"
                )
                for pn, vals in s["params"].items():
                    print(f"      {pn}={vals[:30]}")
            for seq in graph["named_string_sequences"][:10]:
                print(
                    f"    target order {seq['path']}: "
                    f"{seq['values']}"
                )
        print()

    field_results = {}

    for field, artifact in artifacts.items():
        key = str(artifact.resolve()).lower()
        inspection = artifact_inspections[key]

        print(f"--- {field} restricted parameter resolution ---")

        if inspection["graph"] is None:
            result = {
                "field": field,
                "status": inspection["load"]["status"],
                "authorized": False,
                "artifact": str(artifact),
                "load_error": inspection["load"].get("error"),
            }
        else:
            result = resolve_field(
                field,
                artifact=artifact,
                graph=inspection["graph"],
                calls=calls,
                outputs=outputs,
            )

        field_results[field] = result

        print(f"status:                       {result['status']}")
        print(f"authorized:                   {result['authorized']}")
        if result.get("scaler_path"):
            print(f"scaler path:                  {result['scaler_path']}")
        if result.get("scaler_class"):
            print(f"scaler class:                 {result['scaler_class']}")
        if result.get("dimension") is not None:
            print(f"scaler dimension:             {result['dimension']}")
        if result.get("target_index") is not None:
            print(f"target index:                 {result['target_index']}")
        if result.get("target_index_evidence"):
            print(
                "target index evidence:        "
                + json.dumps(
                    sanitize_for_json(result["target_index_evidence"]),
                    sort_keys=True,
                )
            )
        if result.get("inverse_transform"):
            print(
                "inverse transform:            "
                + json.dumps(result["inverse_transform"], sort_keys=True)
            )
        print()

    both = all(field_results[f]["authorized"] for f in FIELDS)

    if both:
        decision = "RESTRICTED_TARGET_SCALER_STATE_AND_INVERSE_TRANSFORMS_PROVEN"
        next_gate = "LOCK_SURFACE_FACTOR_INVERSE_TRANSFORMS_AND_RUN_BINDING_CANARY"
    else:
        # Attribute the narrow remaining issue.
        statuses = {field_results[f]["status"] for f in FIELDS}
        if statuses == {"target_index_not_proven"}:
            next_gate = "RECOVER_EXACT_V148_OUTPUT_TARGET_ORDER"
        elif any("scaler" in s and "ambiguous" in s for s in statuses):
            next_gate = "RESOLVE_EXACT_SCALER_OBJECT_PATH_WITHIN_RECOVERED_ARTIFACT"
        else:
            next_gate = "RESOLVE_RESTRICTED_SCALER_STATE_EXTRACTION_BLOCKER"
        decision = "RESTRICTED_TARGET_SCALER_STATE_EXTRACTION_INCOMPLETE"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    inspection_path = out_dir / "restricted_exact_scaler_state_inventory_v1151.json"
    inspection_path.write_text(
        json.dumps(
            sanitize_for_json(artifact_inspections),
            indent=2,
            sort_keys=True,
        ) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_restricted_exact_scaler_state_extraction_contract",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": field_results,
        "security_contract": {
            "exact_v1149_artifacts_only": True,
            "pickle_load_used": False,
            "joblib_load_used": False,
            "application_class_execution_used": False,
            "sklearn_class_execution_used": False,
            "unknown_globals_mapped_to_inert_carriers": True,
            "object_dtype_numpy_arrays_allowed": False,
            "numeric_joblib_numpy_arrays_allowed": True,
        },
        "inverse_transforms_proven": both,
        "surface_formula_applied": False,
        "valuation_metrics_changed": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "restricted_target_scaler_state_contract_v1151.json"
    contract_path.write_text(
        json.dumps(
            sanitize_for_json(contract),
            indent=2,
            sort_keys=True,
        ) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_restricted_exact_scaler_state_extraction_summary",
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
        "blocker_count": 0 if both else sum(
            1 for f in FIELDS if not field_results[f]["authorized"]
        ),
        "blockers": [
            f"{f}:{field_results[f]['status']}"
            for f in FIELDS
            if not field_results[f]["authorized"]
        ],
        "next_gate": next_gate,
        "inventory": str(inspection_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "restricted_target_scaler_state_summary_v1151.json"
    summary_path.write_text(
        json.dumps(
            sanitize_for_json(summary),
            indent=2,
            sort_keys=True,
        ) + "\n",
        encoding="utf-8",
    )

    print("--- restricted scaler state compact ---")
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
    print(f"inventory:                     {inspection_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    # Incomplete restricted extraction is a valid diagnostic outcome.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
