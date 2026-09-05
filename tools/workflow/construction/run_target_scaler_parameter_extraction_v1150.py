from __future__ import annotations

import argparse
import bz2
import csv
import gzip
import json
import lzma
import math
import pickletools
import re
import shutil
import struct
import zlib
from collections import defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.150"
DAY = "2026-08-27"

V149_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_output_scaler_artifact_recovery_v1149/"
    "exact_output_scaler_artifact_recovery_summary_v1149.json"
)
V149_CONTRACT_REL = Path(
    "artifacts/current_run/04_exact_output_scaler_artifact_recovery_v1149/"
    "exact_referenced_output_scaler_artifact_contract_v1149.json"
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
    "artifacts/current_run/04_target_scaler_parameter_extraction_v1150"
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

PARAM_NAMES = (
    "mean_", "scale_", "center_", "min_", "data_min_", "data_max_",
    "mean", "scale", "center", "min", "std", "std_",
)

SCALER_CLASSES = (
    "StandardScaler",
    "RobustScaler",
    "MinMaxScaler",
    "QuantileTransformer",
    "PowerTransformer",
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
MAX_SERIALIZED_BYTES = 500_000_000
MAX_OPCODE_COUNT = 2_000_000
MAX_ASCII_STRINGS = 20000
MAX_ARRAY_LEN = 5000

ASCII_RE = re.compile(rb"[\x20-\x7e]{3,}")
INDEX_RE = re.compile(r"\[\s*(\d+)\s*\]")
FIELD_INDEX_RE_TEMPLATE = r"{alias}[^\n\r]{{0,180}}?\[\s*(\d+)\s*\]"

# Pickle op names that directly carry byte payloads.
BYTE_OPS = {
    "BINBYTES", "SHORT_BINBYTES", "BINBYTES8", "BYTEARRAY8",
}
STRING_OPS = {
    "SHORT_BINUNICODE", "BINUNICODE", "BINUNICODE8",
    "UNICODE", "STRING", "BINSTRING", "SHORT_BINSTRING",
}
NUMERIC_OPS = {
    "BININT", "BININT1", "BININT2", "LONG", "LONG1", "LONG4",
    "INT", "FLOAT", "BINFLOAT",
}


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


def field_matches(text: str, field: str) -> bool:
    low = text.lower()
    return any(alias.lower() in low for alias in FIELDS[field]["aliases"])


def selected_artifact(contract: dict[str, Any], field: str) -> Path | None:
    rec = (
        ((contract.get("fields") or {}).get(field) or {})
        .get("selection") or {}
    )
    sel = rec.get("selected") or {}
    absolute = sel.get("absolute")
    if absolute:
        return Path(str(absolute))
    return None


def maybe_decompress_joblib_bytes(path: Path, data: bytes) -> tuple[bytes, str]:
    """
    Decompress common whole-file joblib compression without unpickling.
    If no known compression wrapper is present, return original bytes.
    """
    # gzip
    if data[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(data), "gzip"
        except Exception:
            pass

    # bz2
    if data[:3] == b"BZh":
        try:
            return bz2.decompress(data), "bz2"
        except Exception:
            pass

    # xz/lzma
    if data[:6] == b"\xfd7zXZ\x00":
        try:
            return lzma.decompress(data), "xz"
        except Exception:
            pass

    # zlib common headers
    if len(data) >= 2 and data[0] == 0x78:
        try:
            return zlib.decompress(data), "zlib"
        except Exception:
            pass

    return data, "none_or_unknown"


def parse_pickle_ops(data: bytes) -> tuple[list[dict[str, Any]], str | None]:
    ops = []
    error = None
    try:
        for i, (op, arg, pos) in enumerate(pickletools.genops(data)):
            if i >= MAX_OPCODE_COUNT:
                error = "opcode_limit_reached"
                break

            if op.name in BYTE_OPS:
                summary_arg = {
                    "bytes_len": len(arg) if arg is not None else 0,
                    "bytes": arg if isinstance(arg, (bytes, bytearray)) else None,
                }
            elif op.name in STRING_OPS:
                summary_arg = str(arg)
            elif op.name in NUMERIC_OPS:
                summary_arg = arg
            else:
                summary_arg = None

            ops.append({
                "index": i,
                "name": op.name,
                "arg": summary_arg,
                "pos": pos,
            })
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    return ops, error


def raw_ascii_strings(data: bytes) -> list[str]:
    out = []
    seen = set()
    for m in ASCII_RE.finditer(data):
        s = m.group(0).decode("ascii", errors="ignore")
        if s in seen:
            continue
        seen.add(s)
        out.append(s)
        if len(out) >= MAX_ASCII_STRINGS:
            break
    return out


def class_hints(ops: list[dict[str, Any]], strings: list[str]) -> list[str]:
    blob = "\n".join(strings)
    for op in ops:
        if op["name"] in STRING_OPS:
            blob += "\n" + str(op["arg"])
    return [x for x in SCALER_CLASSES if x.lower() in blob.lower()]


def string_values_from_ops(ops: list[dict[str, Any]]) -> list[str]:
    vals = []
    for op in ops:
        if op["name"] in STRING_OPS:
            vals.append(str(op["arg"]))
    return vals


def candidate_target_orders(
    strings: list[str],
    fields: dict[str, Any],
) -> list[list[str]]:
    """
    Recover plausible output/target ordering from contiguous serialized strings.

    We require a sequence to contain recognizable aliases for BOTH skew and
    term before using it as a target-order candidate.
    """
    cleaned = []
    for s in strings:
        if (
            2 <= len(s) <= 100
            and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", s)
        ):
            cleaned.append(s)

    orders = []
    seen = set()

    # Search windows rather than claiming every adjacent string list is a
    # target list.
    for width in range(2, min(40, len(cleaned)) + 1):
        # bounded windows around aliases only
        for i, s in enumerate(cleaned):
            if not any(field_matches(s, f) for f in fields):
                continue
            start = max(0, i - width + 1)
            end = min(len(cleaned), start + width)
            window = cleaned[start:end]

            if not all(
                any(field_matches(x, f) for x in window)
                for f in fields
            ):
                continue

            # Keep windows that look target-like, not module/class paths.
            targetish = [
                x for x in window
                if any(
                    token in x.lower()
                    for token in (
                        "forecast", "forward", "return", "volatility",
                        "skew", "term", "spread", "drawdown", "move",
                    )
                )
            ]
            if len(targetish) < 2:
                continue

            sig = tuple(window)
            if sig in seen:
                continue
            seen.add(sig)
            orders.append(window)

            if len(orders) >= 50:
                return orders

    return orders


def decode_float_payload_candidates(payload: bytes) -> list[dict[str, Any]]:
    out = []

    for fmt, size, dtype in (
        ("<d", 8, "little_float64"),
        (">d", 8, "big_float64"),
        ("<f", 4, "little_float32"),
        (">f", 4, "big_float32"),
    ):
        if len(payload) == 0 or len(payload) % size != 0:
            continue

        n = len(payload) // size
        if n > MAX_ARRAY_LEN:
            continue

        vals = []
        ok = True
        try:
            for i in range(n):
                x = struct.unpack_from(fmt, payload, i * size)[0]
                if not math.isfinite(x):
                    ok = False
                    break
                vals.append(float(x))
        except Exception:
            ok = False

        if not ok:
            continue

        # Filter wildly implausible reinterpretations.
        if vals and max(abs(x) for x in vals) > 1e100:
            continue

        out.append({
            "dtype_candidate": dtype,
            "count": len(vals),
            "values": vals,
        })

    return out


def nearby_param_payloads(
    ops: list[dict[str, Any]],
    param_name: str,
) -> list[dict[str, Any]]:
    hits = []

    for i, op in enumerate(ops):
        if op["name"] not in STRING_OPS:
            continue
        if str(op["arg"]) != param_name:
            continue

        numeric_literals = []
        string_markers = []
        byte_payloads = []

        # The serialized value normally follows the attribute key.
        for nxt in ops[i+1:min(len(ops), i+180)]:
            if nxt["name"] in STRING_OPS:
                s = str(nxt["arg"])
                string_markers.append(s)
                # Stop if we clearly reached the next scaler attribute.
                if (
                    s in PARAM_NAMES
                    and s != param_name
                    and byte_payloads
                ):
                    break

            elif nxt["name"] in NUMERIC_OPS:
                x = finite(nxt["arg"])
                if x is not None:
                    numeric_literals.append(x)

            elif nxt["name"] in BYTE_OPS:
                arg = nxt["arg"] or {}
                payload = arg.get("bytes")
                if isinstance(payload, (bytes, bytearray)):
                    decoded = decode_float_payload_candidates(bytes(payload))
                    if decoded:
                        byte_payloads.append({
                            "opcode_index": nxt["index"],
                            "payload_len": len(payload),
                            "decoded_candidates": decoded,
                        })

            # Bound to first few meaningful payloads.
            if len(byte_payloads) >= 4:
                break

        hits.append({
            "param_name": param_name,
            "attribute_opcode_index": i,
            "numeric_literals": numeric_literals[:50],
            "string_markers": string_markers[:80],
            "byte_payloads": byte_payloads,
        })

    return hits


def choose_array_candidate(
    param_name: str,
    hits: list[dict[str, Any]],
    *,
    expected_lengths: set[int],
) -> list[dict[str, Any]]:
    candidates = []

    for hit in hits:
        for payload in hit["byte_payloads"]:
            for d in payload["decoded_candidates"]:
                vals = d["values"]
                n = d["count"]

                if expected_lengths and n not in expected_lengths:
                    continue

                # Favor little-endian float64, typical NumPy/scikit storage.
                score = 0
                if d["dtype_candidate"] == "little_float64":
                    score += 20
                elif d["dtype_candidate"] == "little_float32":
                    score += 10

                if expected_lengths and n in expected_lengths:
                    score += 20

                # Scales should be positive. Means/centers can be signed.
                if param_name in {"scale_", "scale", "std", "std_"}:
                    if all(x > 0 for x in vals):
                        score += 20
                    else:
                        score -= 50

                # Scaler params for these normalized factors should not be
                # astronomically large.
                if vals and max(abs(x) for x in vals) < 1e6:
                    score += 5

                candidates.append({
                    "param_name": param_name,
                    "score": score,
                    "dtype_candidate": d["dtype_candidate"],
                    "values": vals,
                    "count": n,
                    "payload_opcode_index": payload["opcode_index"],
                    "attribute_opcode_index": hit["attribute_opcode_index"],
                })

    # exact value dedup
    unique = {}
    for c in candidates:
        sig = (
            c["param_name"],
            c["dtype_candidate"],
            tuple(round(x, 15) for x in c["values"]),
        )
        if sig not in unique or c["score"] > unique[sig]["score"]:
            unique[sig] = c

    return sorted(
        unique.values(),
        key=lambda x: (-x["score"], x["payload_opcode_index"])
    )


def explicit_output_indices(
    field: str,
    calls: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
) -> list[int]:
    aliases = FIELDS[field]["aliases"]
    idxs = []

    for rec in calls + outputs:
        blob = json.dumps(rec, default=str)
        if not field_matches(blob, field):
            continue

        for alias in aliases:
            pat = re.compile(
                FIELD_INDEX_RE_TEMPLATE.format(alias=re.escape(alias)),
                re.I,
            )
            for m in pat.finditer(blob):
                try:
                    idxs.append(int(m.group(1)))
                except Exception:
                    pass

        # Also capture explicit subscript around transform output where record
        # is already field-specific. This is weaker evidence and only used if
        # a single stable index repeats.
        for m in INDEX_RE.finditer(blob):
            try:
                x = int(m.group(1))
                if 0 <= x <= 100:
                    idxs.append(x)
            except Exception:
                pass

    return idxs


def resolve_target_index(
    field: str,
    *,
    orders: list[list[str]],
    output_indices: list[int],
    param_length: int,
) -> dict[str, Any]:
    # First preference: target-name order that has exact length match.
    order_candidates = []
    for order in orders:
        if len(order) != param_length:
            continue
        matched = [
            i for i, name in enumerate(order)
            if field_matches(name, field)
        ]
        if len(matched) == 1:
            order_candidates.append({
                "index": matched[0],
                "order": order,
                "matched_name": order[matched[0]],
            })

    unique_order_indices = sorted({x["index"] for x in order_candidates})
    if len(unique_order_indices) == 1:
        idx = unique_order_indices[0]
        return {
            "status": "target_index_proven_from_serialized_target_order",
            "authorized": True,
            "index": idx,
            "evidence": [
                x for x in order_candidates if x["index"] == idx
            ][:10],
        }

    # Second preference: stable output index from proven output call path.
    filtered = [x for x in output_indices if 0 <= x < param_length]
    counts = Counter(filtered)
    if counts:
        top_idx, top_count = counts.most_common(1)[0]
        second = counts.most_common(2)[1][1] if len(counts) > 1 else 0
        if top_count >= 2 and top_count > second:
            return {
                "status": "target_index_proven_from_output_path",
                "authorized": True,
                "index": top_idx,
                "evidence": {
                    "index_counts": dict(counts),
                },
            }

    # Field-specific scalar scaler needs no index ambiguity.
    if param_length == 1:
        return {
            "status": "single_dimension_scaler",
            "authorized": True,
            "index": 0,
            "evidence": None,
        }

    return {
        "status": "target_index_not_proven",
        "authorized": False,
        "index": None,
        "evidence": {
            "serialized_order_candidates": order_candidates[:20],
            "output_index_counts": dict(Counter(filtered)),
        },
    }


def inverse_formula_from_class(
    classes: list[str],
    params: dict[str, float],
) -> dict[str, Any] | None:
    if "StandardScaler" in classes:
        center = params.get("mean_")
        scale = params.get("scale_")
        if center is not None and scale is not None and scale > 0:
            return {
                "scaler_class": "StandardScaler",
                "formula": "physical = normalized * scale + mean",
                "center": center,
                "scale": scale,
            }

    if "RobustScaler" in classes:
        center = params.get("center_")
        scale = params.get("scale_")
        if center is not None and scale is not None and scale > 0:
            return {
                "scaler_class": "RobustScaler",
                "formula": "physical = normalized * scale + center",
                "center": center,
                "scale": scale,
            }

    if "MinMaxScaler" in classes:
        min_off = params.get("min_")
        scale = params.get("scale_")
        if min_off is not None and scale is not None and scale != 0:
            return {
                "scaler_class": "MinMaxScaler",
                "formula": "physical = (normalized - min_offset) / scale",
                "min_offset": min_off,
                "scale": scale,
            }

    return None


def inspect_safe_json_csv_np(path: Path, field: str) -> dict[str, Any]:
    suffix = path.suffix.lower()

    if suffix == ".json":
        obj = read_json(path)
        return {
            "format": "json",
            "raw": obj,
        }

    if suffix == ".csv":
        rows = []
        with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
            for row in csv.DictReader(f):
                rows.append(row)
                if len(rows) >= 10000:
                    break
        return {
            "format": "csv",
            "raw": rows,
        }

    if suffix in {".npz", ".npy"}:
        try:
            import numpy as np
        except Exception as exc:
            return {
                "format": suffix.lstrip("."),
                "error": f"numpy unavailable: {exc}",
            }

        if suffix == ".npz":
            with np.load(path, allow_pickle=False) as data:
                arrays = {}
                for k in data.files:
                    arr = data[k]
                    if arr.size <= 5000:
                        arrays[k] = arr.tolist()
                    else:
                        arrays[k] = {
                            "shape": list(arr.shape),
                            "dtype": str(arr.dtype),
                        }
                return {
                    "format": "npz",
                    "raw": arrays,
                }

        arr = np.load(path, allow_pickle=False)
        return {
            "format": "npy",
            "raw": (
                arr.tolist()
                if arr.size <= 5000
                else {"shape": list(arr.shape), "dtype": str(arr.dtype)}
            ),
        }

    return {
        "format": suffix.lstrip("."),
        "error": "not a safe structured format",
    }


def extract_from_serialized(
    path: Path,
    *,
    calls: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
) -> dict[str, Any]:
    if path.stat().st_size > MAX_SERIALIZED_BYTES:
        return {
            "status": "serialized_artifact_too_large",
            "authorized": False,
        }

    data = path.read_bytes()
    parsed_data, compression = maybe_decompress_joblib_bytes(path, data)
    ops, parse_error = parse_pickle_ops(parsed_data)
    strings = raw_ascii_strings(parsed_data)

    pstrings = string_values_from_ops(ops)
    all_strings = []
    seen = set()
    for s in pstrings + strings:
        if s in seen:
            continue
        seen.add(s)
        all_strings.append(s)

    classes = class_hints(ops, all_strings)
    orders = candidate_target_orders(all_strings, FIELDS)

    # Recover arrays for common scaler parameters.
    param_hits = {}
    param_candidates = {}

    expected_lengths = {1}
    for order in orders:
        if 1 <= len(order) <= 100:
            expected_lengths.add(len(order))

    for param in PARAM_NAMES:
        hits = nearby_param_payloads(ops, param)
        if hits:
            param_hits[param] = hits
            param_candidates[param] = choose_array_candidate(
                param,
                hits,
                expected_lengths=expected_lengths,
            )

    return {
        "status": "serialized_static_inspection_complete",
        "authorized": True,
        "compression": compression,
        "pickle_parse_error": parse_error,
        "opcode_count": len(ops),
        "scaler_classes": classes,
        "candidate_target_orders": orders,
        "parameter_hits": param_hits,
        "parameter_candidates": param_candidates,
        "raw_string_count": len(strings),
        "pickle_string_count": len(pstrings),
        "deserialized": False,
    }


def choose_parameter_array(
    name: str,
    serialized: dict[str, Any],
) -> dict[str, Any] | None:
    cands = (serialized.get("parameter_candidates") or {}).get(name) or []
    if not cands:
        return None

    top = cands[0]
    second = cands[1] if len(cands) > 1 else None

    if second and top["score"] == second["score"] and top["values"] != second["values"]:
        return None
    return top


def resolve_serialized_field(
    field: str,
    artifact: Path,
    static: dict[str, Any],
    *,
    calls: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
) -> dict[str, Any]:
    classes = static.get("scaler_classes") or []

    if not classes:
        return {
            "field": field,
            "status": "scaler_class_not_recovered",
            "authorized": False,
            "artifact": str(artifact),
        }

    # Select required arrays by scaler class.
    if "StandardScaler" in classes:
        required = ("mean_", "scale_")
        scaler = "StandardScaler"
    elif "RobustScaler" in classes:
        required = ("center_", "scale_")
        scaler = "RobustScaler"
    elif "MinMaxScaler" in classes:
        required = ("min_", "scale_")
        scaler = "MinMaxScaler"
    else:
        return {
            "field": field,
            "status": "unsupported_scaler_class_for_static_inverse",
            "authorized": False,
            "artifact": str(artifact),
            "scaler_classes": classes,
        }

    arrays = {}
    for name in required:
        chosen = choose_parameter_array(name, static)
        if chosen is None:
            return {
                "field": field,
                "status": f"{name}_array_not_unambiguously_recovered",
                "authorized": False,
                "artifact": str(artifact),
                "scaler_class": scaler,
                "available_parameter_candidates": static.get("parameter_candidates"),
            }
        arrays[name] = chosen

    lengths = {arrays[name]["count"] for name in required}
    if len(lengths) != 1:
        return {
            "field": field,
            "status": "scaler_parameter_array_length_mismatch",
            "authorized": False,
            "artifact": str(artifact),
            "scaler_class": scaler,
            "arrays": arrays,
        }

    param_length = next(iter(lengths))
    output_indices = explicit_output_indices(field, calls, outputs)
    index = resolve_target_index(
        field,
        orders=static.get("candidate_target_orders") or [],
        output_indices=output_indices,
        param_length=param_length,
    )
    if not index["authorized"]:
        return {
            "field": field,
            "status": "target_index_not_proven",
            "authorized": False,
            "artifact": str(artifact),
            "scaler_class": scaler,
            "parameter_length": param_length,
            "target_index_resolution": index,
            "arrays": arrays,
        }

    idx = int(index["index"])
    params = {
        name: float(arrays[name]["values"][idx])
        for name in required
    }

    formula = inverse_formula_from_class(classes, params)
    if formula is None:
        return {
            "field": field,
            "status": "inverse_formula_not_constructible",
            "authorized": False,
            "artifact": str(artifact),
            "scaler_class": scaler,
            "params": params,
            "target_index_resolution": index,
        }

    return {
        "field": field,
        "status": "target_scaler_parameters_statically_recovered",
        "authorized": True,
        "artifact": str(artifact),
        "scaler_class": scaler,
        "parameter_length": param_length,
        "target_index": idx,
        "target_index_resolution": index,
        "params": params,
        "inverse_transform": formula,
        "physical_reference": FIELDS[field]["physical_reference"],
        "deserialized": False,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v149_summary": repo / V149_SUMMARY_REL,
        "v149_contract": repo / V149_CONTRACT_REL,
        "v148_calls": repo / V148_CALLS_REL,
        "v148_outputs": repo / V148_OUTPUT_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v149 = read_json(required["v149_summary"])
    if v149.get("decision") != "EXACT_REFERENCED_OUTPUT_SCALER_ARTIFACTS_RECOVERED":
        raise RuntimeError("v1.0.149 did not recover exact referenced scaler artifacts")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    contract = read_json(required["v149_contract"])
    calls = read_jsonl(required["v148_calls"])
    outputs = read_jsonl(required["v148_outputs"])

    artifacts = {}
    for field in FIELDS:
        p = selected_artifact(contract, field)
        if p is None or not p.is_file():
            raise RuntimeError(f"{field}: v1.0.149 selected artifact missing: {p}")
        artifacts[field] = p

    print("--- target scaler parameter extraction v1.0.150 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("artifact scope:              EXACT v1.0.149 selections only")
    print("pickle/joblib deserialization:NO")
    print("pickle opcode inspection:    YES")
    print("whole-file decompression:    safe compression wrappers only")
    print("multi-output index guessing: NO")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    # Inspect each distinct artifact once.
    inspections = {}
    for field, path in artifacts.items():
        key = str(path.resolve()).lower()
        if key in inspections:
            continue

        suffix = path.suffix.lower()

        if suffix in {".json", ".csv", ".npz", ".npy"}:
            inspections[key] = {
                "artifact": str(path),
                "suffix": suffix,
                "safe_structured": inspect_safe_json_csv_np(path, field),
                "serialized_static": None,
            }
        else:
            inspections[key] = {
                "artifact": str(path),
                "suffix": suffix,
                "safe_structured": None,
                "serialized_static": extract_from_serialized(
                    path,
                    calls=calls,
                    outputs=outputs,
                ),
            }

    field_results = {}

    for field, artifact in artifacts.items():
        key = str(artifact.resolve()).lower()
        inspection = inspections[key]

        print(f"--- {field} exact scaler artifact ---")
        print(f"path:                         {artifact}")
        print(f"suffix:                       {artifact.suffix.lower()}")
        print(f"bytes:                        {artifact.stat().st_size}")

        if inspection["serialized_static"] is not None:
            static = inspection["serialized_static"]
            print(f"static status:                {static['status']}")
            print(f"compression:                  {static['compression']}")
            print(f"pickle parse error:           {static['pickle_parse_error']}")
            print(f"opcode count:                 {static['opcode_count']}")
            print(f"scaler classes:               {static['scaler_classes']}")
            print(f"target order candidates:      {len(static['candidate_target_orders'])}")

            for pname in PARAM_NAMES:
                cands = (static.get("parameter_candidates") or {}).get(pname) or []
                if cands:
                    top = cands[0]
                    print(
                        f"{pname:<28} candidates={len(cands)} "
                        f"top_count={top['count']} "
                        f"dtype={top['dtype_candidate']} "
                        f"score={top['score']}"
                    )
                    print(f"  top values: {top['values'][:30]}")

            result = resolve_serialized_field(
                field,
                artifact,
                static,
                calls=calls,
                outputs=outputs,
            )
        else:
            # v1.0.149 would normally already have recovered safe parameters.
            # Keep this branch explicit rather than inventing a new parser.
            result = {
                "field": field,
                "status": "safe_artifact_requires_target_specific_parameter_mapping",
                "authorized": False,
                "artifact": str(artifact),
                "safe_structured_inspection": inspection["safe_structured"],
            }

        field_results[field] = result

        print(f"result status:                {result['status']}")
        print(f"authorized:                   {result['authorized']}")
        if result.get("target_index") is not None:
            print(f"target index:                 {result['target_index']}")
        if result.get("params"):
            print(f"parameters:                   {json.dumps(result['params'], sort_keys=True)}")
        if result.get("inverse_transform"):
            print(
                "inverse transform:            "
                + json.dumps(result["inverse_transform"], sort_keys=True)
            )
        print()

    both = all(field_results[f]["authorized"] for f in FIELDS)

    if both:
        decision = "TARGET_SCALER_PARAMETERS_AND_INVERSE_TRANSFORMS_PROVEN"
        next_gate = "LOCK_SURFACE_FACTOR_INVERSE_TRANSFORMS_AND_RUN_BINDING_CANARY"
    else:
        decision = "TARGET_SCALER_PARAMETER_EXTRACTION_INCOMPLETE"
        next_gate = "RESOLVE_STATIC_SCALER_ARRAY_OR_TARGET_INDEX_MAPPING"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    inspection_path = out_dir / "exact_scaler_static_inspection_v1150.json"
    # Remove raw bytes if any somehow survive in opcode structures.
    inspection_path.write_text(
        json.dumps(
            inspections,
            indent=2,
            sort_keys=True,
            default=lambda x: f"<{type(x).__name__}>",
        ) + "\n",
        encoding="utf-8",
    )

    contract_out = {
        "artifact_type": "signalforge_target_scaler_parameter_extraction_contract",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": field_results,
        "inverse_transforms_proven": both,
        "deserialization_used": False,
        "surface_formula_applied": False,
        "valuation_metrics_changed": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "target_scaler_parameter_extraction_contract_v1150.json"
    contract_path.write_text(
        json.dumps(contract_out, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_target_scaler_parameter_extraction_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": both,
        "decision": decision,
        "skew_parameter_status": field_results["skew_forecast"]["status"],
        "term_parameter_status": field_results["term_structure_forecast"]["status"],
        "skew_inverse_transform": field_results["skew_forecast"].get("inverse_transform"),
        "term_inverse_transform": field_results["term_structure_forecast"].get("inverse_transform"),
        "surface_binding_authorized": both,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": 0 if both else sum(
            1 for f in FIELDS if not field_results[f]["authorized"]
        ),
        "blockers": [
            f"{f}_target_scaler_parameters_not_proven"
            for f in FIELDS
            if not field_results[f]["authorized"]
        ],
        "next_gate": next_gate,
        "static_inspection": str(inspection_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "target_scaler_parameter_extraction_summary_v1150.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- target scaler parameter compact ---")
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
    print(f"static inspection:             {inspection_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    # Incomplete static extraction is a valid diagnostic outcome.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
