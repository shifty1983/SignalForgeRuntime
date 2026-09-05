from __future__ import annotations

import argparse
import ast
import csv
import json
import math
import os
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.149"
DAY = "2026-08-27"

V148_SUMMARY_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_inverse_transform_provenance_closure_summary_v1148.json"
)
V148_CONTRACT_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_inverse_transform_provenance_closure_contract_v1148.json"
)
V148_OUTPUT_EVENTS_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_output_path_ast_events_v1148.jsonl"
)
V148_CALLS_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_output_transform_calls_v1148.jsonl"
)
V148_META_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_output_transform_metadata_v1148.jsonl"
)
V148_SERIALIZED_REL = Path(
    "artifacts/current_run/04_surface_inverse_transform_provenance_closure_v1148/"
    "surface_serialized_pipeline_evidence_v1148.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_exact_output_scaler_artifact_recovery_v1149"
)

FIELDS = {
    "skew_forecast": {
        "aliases": (
            "skew_forecast",
            "forward_skew",
            "skew",
        ),
    },
    "term_structure_forecast": {
        "aliases": (
            "term_structure_forecast",
            "forward_term_structure",
            "term_structure",
            "term",
        ),
    },
}

SEARCH_ROOTS = (
    Path("src/signalforge/engines/forecasting"),
    Path("src/signalforge/decision_architecture"),
    Path("config"),
    Path("tools/workflow"),
    Path("artifacts/current_run/02_forecast"),
    Path("artifacts"),
)

ARTIFACT_SUFFIXES = {
    ".json", ".npz", ".npy", ".csv", ".pkl", ".pickle",
    ".joblib", ".bin", ".model", ".yaml", ".yml", ".toml",
}

SAFE_PARAMETER_SUFFIXES = {
    ".json", ".csv", ".npz", ".npy", ".yaml", ".yml", ".toml",
}

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
MAX_TEXT_BYTES = 20_000_000
MAX_SAFE_ARRAY_BYTES = 300_000_000

QUOTED_PATH_RE = re.compile(
    r"""(?P<q>["'])(?P<value>[^"' \t\r\n]+?\.(?:json|npz|npy|csv|pkl|pickle|joblib|bin|model|yaml|yml|toml))(?P=q)""",
    re.I,
)
BARE_PATH_RE = re.compile(
    r"""(?P<value>[A-Za-z0-9_./\\:-]+?\.(?:json|npz|npy|csv|pkl|pickle|joblib|bin|model|yaml|yml|toml))""",
    re.I,
)

IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
ASSIGN_REF_RE = re.compile(
    r"\b(?:scaler|target_scaler|output_scaler|y_scaler|calibrator|transformer|pipeline|model)"
    r"\s*=\s*([A-Za-z_][A-Za-z0-9_\.]*)",
    re.I,
)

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


def normalize_key(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def field_matches(text: str, field: str) -> bool:
    low = text.lower()
    return any(alias.lower() in low for alias in FIELDS[field]["aliases"])


def evidence_text_for_field(
    field: str,
    contract: dict[str, Any],
    output_events: list[dict[str, Any]],
    calls: list[dict[str, Any]],
    metadata: list[dict[str, Any]],
    serialized: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []

    field_contract = (contract.get("fields") or {}).get(field) or {}

    for x in field_contract.get("direct_output_transform_events") or []:
        rows.append({
            "source_type": "contract_direct_output_transform_event",
            "relative": x.get("relative"),
            "text": json.dumps(x, default=str),
            "record": x,
            "weight": 12,
        })

    for x in field_contract.get("direct_transform_calls") or []:
        rows.append({
            "source_type": "contract_direct_transform_call",
            "relative": x.get("relative"),
            "text": json.dumps(x, default=str),
            "record": x,
            "weight": 15,
        })

    for x in field_contract.get("metadata_records") or []:
        rows.append({
            "source_type": "contract_metadata_record",
            "relative": x.get("relative"),
            "text": json.dumps(x, default=str),
            "record": x,
            "weight": 10,
        })

    for x in field_contract.get("serialized_records") or []:
        rows.append({
            "source_type": "contract_serialized_record",
            "relative": x.get("relative"),
            "text": json.dumps(x, default=str),
            "record": x,
            "weight": 8,
        })

    for x in output_events:
        if field in (x.get("matched_fields") or []):
            rows.append({
                "source_type": "output_event",
                "relative": x.get("relative"),
                "text": json.dumps(x, default=str),
                "record": x,
                "weight": 8 if x.get("candidate_output_transform_path") else 3,
            })

    for x in calls:
        if field in (x.get("matched_surface_fields_in_function") or []):
            rows.append({
                "source_type": "transform_call",
                "relative": x.get("relative"),
                "text": json.dumps(x, default=str),
                "record": x,
                "weight": 12,
            })

    for x in metadata:
        if field in (x.get("matched_fields") or []):
            rows.append({
                "source_type": "metadata",
                "relative": x.get("relative"),
                "text": json.dumps(x, default=str),
                "record": x,
                "weight": 8,
            })

    for x in serialized:
        if field in (x.get("matched_surface_fields") or []):
            rows.append({
                "source_type": "serialized",
                "relative": x.get("relative"),
                "text": json.dumps(x, default=str),
                "record": x,
                "weight": 6,
            })

    # exact dedup by source type + relative + text
    out = []
    seen = set()
    for row in rows:
        sig = (
            row["source_type"],
            row.get("relative"),
            row["text"],
        )
        if sig in seen:
            continue
        seen.add(sig)
        out.append(row)
    return out


def extract_path_strings(text: str) -> list[str]:
    vals = []
    seen = set()

    for regex in (QUOTED_PATH_RE, BARE_PATH_RE):
        for m in regex.finditer(text):
            raw = m.group("value")
            raw = raw.strip().strip("()[]{}<>,;:")
            if not raw:
                continue
            if raw.lower() in seen:
                continue
            seen.add(raw.lower())
            vals.append(raw)

    return vals


def extract_symbol_references(text: str) -> list[str]:
    vals = []
    seen = set()
    for m in ASSIGN_REF_RE.finditer(text):
        x = m.group(1)
        if x.lower() not in seen:
            seen.add(x.lower())
            vals.append(x)
    return vals


def candidate_from_evidence(
    repo: Path,
    field: str,
    evidence_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    scores = defaultdict(float)
    reasons = defaultdict(list)
    source_rows = defaultdict(list)

    # 1. Direct explicit paths in proven evidence.
    for row in evidence_rows:
        text = row["text"]
        for raw_path in extract_path_strings(text):
            key = raw_path.replace("\\", "/")
            scores[key] += row["weight"] * 4
            reasons[key].append(
                f"explicit_path:{row['source_type']}:{row.get('relative')}"
            )
            source_rows[key].append(row)

        # A serialized evidence record's own relative path is itself a candidate.
        if row["source_type"] in {
            "serialized", "contract_serialized_record"
        }:
            rel = row.get("relative")
            if rel and Path(rel).suffix.lower() in ARTIFACT_SUFFIXES:
                key = str(rel).replace("\\", "/")
                scores[key] += row["weight"] * 5
                reasons[key].append(
                    f"serialized_pipeline_artifact:{row['source_type']}"
                )
                source_rows[key].append(row)

    # 2. Search source/config files named in evidence for nearby artifact refs.
    for row in evidence_rows:
        rel = row.get("relative")
        if not rel:
            continue
        p = repo / rel
        if not p.is_file():
            continue
        if p.suffix.lower() not in {
            ".py", ".json", ".yaml", ".yml", ".toml", ".txt", ".md", ".ps1"
        }:
            continue
        try:
            if p.stat().st_size > MAX_TEXT_BYTES:
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        # Only retain references from files actually tied to the field.
        if not field_matches(text, field):
            continue

        for raw_path in extract_path_strings(text):
            key = raw_path.replace("\\", "/")
            scores[key] += row["weight"]
            reasons[key].append(f"referenced_in_proven_source:{rel}")
            source_rows[key].append(row)

    # 3. Resolve candidates physically.
    resolved = []
    for raw, score in scores.items():
        raw_norm = raw.replace("\\", "/")
        possibilities = []

        rp = Path(raw_norm)

        # absolute Windows or POSIX path
        if rp.is_absolute():
            possibilities.append(rp)
        else:
            possibilities.append(repo / rp)

            # relative to each evidence source file parent
            for row in source_rows[raw]:
                rel = row.get("relative")
                if rel:
                    possibilities.append((repo / rel).parent / rp)

            # basename search fallback, but only after direct resolution attempts
            basename = rp.name
            if basename:
                # bounded exact-basename search
                for root_rel in SEARCH_ROOTS:
                    root = repo / root_rel
                    if not root.exists():
                        continue
                    try:
                        matches = list(root.rglob(basename))
                    except OSError:
                        matches = []
                    possibilities.extend(matches[:20])

        # normalize and unique
        uniq = []
        seenp = set()
        for p in possibilities:
            try:
                q = p.resolve()
            except Exception:
                q = p
            s = str(q).lower()
            if s in seenp:
                continue
            seenp.add(s)
            uniq.append(q)

        existing = [
            p for p in uniq
            if p.is_file()
            and p.suffix.lower() in ARTIFACT_SUFFIXES
        ]

        for p in existing:
            try:
                rel = str(p.relative_to(repo)).replace("\\", "/")
            except ValueError:
                rel = str(p)

            final_score = score
            if p.name.lower() == rp.name.lower():
                final_score += 10
            if field_matches(p.name, field):
                final_score += 5
            if any(
                token in p.name.lower()
                for token in ("scaler", "scale", "transform", "calibr", "target", "output")
            ):
                final_score += 5

            resolved.append({
                "field": field,
                "raw_reference": raw,
                "relative": rel,
                "absolute": str(p),
                "suffix": p.suffix.lower(),
                "size_bytes": p.stat().st_size,
                "score": final_score,
                "reasons": reasons[raw],
            })

    # exact physical dedup, keep best
    best = {}
    for rec in resolved:
        key = rec["absolute"].lower()
        if key not in best or rec["score"] > best[key]["score"]:
            best[key] = rec

    rows = sorted(
        best.values(),
        key=lambda x: (-x["score"], x["relative"])
    )
    return rows


def safe_json_params(path: Path, field: str) -> list[dict[str, Any]]:
    try:
        obj = read_json(path)
    except Exception:
        return []

    hits = []

    def rec(x: Any, pth: str):
        if isinstance(x, dict):
            blob = json.dumps(x, default=str).lower()
            if field_matches(blob, field):
                params = {}
                names = {}
                for k, v in x.items():
                    nk = normalize_key(k)
                    if nk in PARAM_KEYS:
                        params[nk] = v
                    if nk in NAME_KEYS:
                        names[nk] = v
                if params:
                    hits.append({
                        "path": pth,
                        "params": params,
                        "names": names,
                    })
            for k, v in x.items():
                rec(v, f"{pth}.{k}")
        elif isinstance(x, list):
            for i, v in enumerate(x[:10000]):
                rec(v, f"{pth}[{i}]")

    rec(obj, "$")
    return hits


def safe_csv_params(path: Path, field: str) -> list[dict[str, Any]]:
    hits = []
    try:
        with path.open(
            "r", encoding="utf-8-sig", errors="ignore", newline=""
        ) as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                return []
            headers = {
                normalize_key(h): h for h in reader.fieldnames
            }
            if not (set(headers) & PARAM_KEYS):
                return []

            for row_no, row in enumerate(reader, 2):
                blob = json.dumps(row, default=str).lower()
                if not field_matches(blob, field):
                    continue
                params = {
                    nk: row[orig]
                    for nk, orig in headers.items()
                    if nk in PARAM_KEYS
                }
                hits.append({
                    "row_number": row_no,
                    "params": params,
                    "record": row,
                })
    except Exception:
        return []
    return hits


def safe_np_params(path: Path, field: str) -> list[dict[str, Any]]:
    try:
        import numpy as np
    except Exception:
        return []

    if path.stat().st_size > MAX_SAFE_ARRAY_BYTES:
        return []

    hits = []
    try:
        if path.suffix.lower() == ".npz":
            with np.load(path, allow_pickle=False) as data:
                keys = list(data.files)
                name_arrays = []
                param_arrays = {}

                for k in keys:
                    nk = normalize_key(k)
                    arr = data[k]
                    if nk in NAME_KEYS and arr.size <= 5000:
                        name_arrays.append((k, arr.tolist()))
                    if nk in PARAM_KEYS and arr.size <= 5000:
                        param_arrays[nk] = arr.tolist()

                for name_key, names in name_arrays:
                    lower_names = [str(x).lower() for x in names]
                    idxs = [
                        i for i, name in enumerate(lower_names)
                        if field_matches(name, field)
                    ]
                    for idx in idxs:
                        params = {}
                        for pk, arr in param_arrays.items():
                            if isinstance(arr, list) and idx < len(arr):
                                params[pk] = arr[idx]
                        if params:
                            hits.append({
                                "name_key": name_key,
                                "name": names[idx],
                                "index": idx,
                                "params": params,
                            })

        elif path.suffix.lower() == ".npy":
            # Numeric-only NPY can be loaded safely, but without target-name
            # metadata it cannot be bound to a field. We therefore only report
            # shape/dtype and do not infer indices.
            arr = np.load(path, allow_pickle=False)
            hits.append({
                "npy_numeric_only": True,
                "shape": list(arr.shape),
                "dtype": str(arr.dtype),
                "field_binding_proven": False,
            })
    except Exception:
        return []

    return hits


def safe_parameter_probe(rec: dict[str, Any], field: str) -> dict[str, Any]:
    path = Path(rec["absolute"])
    suffix = path.suffix.lower()

    if suffix == ".json":
        hits = safe_json_params(path, field)
        return {
            "safe_probe_supported": True,
            "probe_type": "json",
            "field_parameter_hits": hits,
        }

    if suffix == ".csv":
        hits = safe_csv_params(path, field)
        return {
            "safe_probe_supported": True,
            "probe_type": "csv",
            "field_parameter_hits": hits,
        }

    if suffix in {".npz", ".npy"}:
        hits = safe_np_params(path, field)
        return {
            "safe_probe_supported": True,
            "probe_type": suffix.lstrip("."),
            "field_parameter_hits": hits,
        }

    if suffix in {".yaml", ".yml", ".toml"}:
        # Avoid optional parser dependencies. Surface exact physical artifact,
        # and defer parameter extraction to a dedicated parser if selected.
        return {
            "safe_probe_supported": False,
            "probe_type": suffix.lstrip("."),
            "field_parameter_hits": [],
            "reason": "artifact recovered; dedicated parser required",
        }

    if suffix in {".pkl", ".pickle", ".joblib", ".bin", ".model"}:
        return {
            "safe_probe_supported": False,
            "probe_type": "serialized_model_or_scaler",
            "field_parameter_hits": [],
            "reason": "artifact recovered; no deserialization performed",
        }

    return {
        "safe_probe_supported": False,
        "probe_type": "unknown",
        "field_parameter_hits": [],
    }


def select_exact_candidate(
    field: str,
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    if not candidates:
        return {
            "status": "no_referenced_scaler_artifact_resolved",
            "authorized": False,
            "selected": None,
            "reason": "no physical artifact path could be resolved from the proven v1.0.148 output-transform evidence",
        }

    top = candidates[0]
    second_score = candidates[1]["score"] if len(candidates) > 1 else None

    # Require a meaningful score margin, unless the top candidate itself is a
    # serialized artifact explicitly identified by v148 serialized evidence.
    margin_ok = (
        second_score is None
        or top["score"] >= second_score + 8
    )
    explicit_serialized = any(
        "serialized_pipeline_artifact" in reason
        for reason in top["reasons"]
    )

    if not margin_ok and not explicit_serialized:
        return {
            "status": "multiple_referenced_scaler_artifacts_ambiguous",
            "authorized": False,
            "selected": None,
            "reason": (
                f"top artifact score {top['score']} does not clearly separate from "
                f"second score {second_score}"
            ),
        }

    return {
        "status": "exact_referenced_output_scaler_artifact_recovered",
        "authorized": True,
        "selected": top,
        "reason": None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v148_summary": repo / V148_SUMMARY_REL,
        "v148_contract": repo / V148_CONTRACT_REL,
        "output_events": repo / V148_OUTPUT_EVENTS_REL,
        "calls": repo / V148_CALLS_REL,
        "metadata": repo / V148_META_REL,
        "serialized": repo / V148_SERIALIZED_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v148_summary = read_json(required["v148_summary"])
    if v148_summary.get("decision") != "FROZEN_V148_OUTPUT_TRANSFORM_PATH_RECOVERABLE":
        raise RuntimeError("v1.0.148 did not prove a recoverable output transform path")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    contract = read_json(required["v148_contract"])
    output_events = read_jsonl(required["output_events"])
    calls = read_jsonl(required["calls"])
    metadata = read_jsonl(required["metadata"])
    serialized = read_json(required["serialized"])

    print("--- exact referenced v1.4.8 output scaler artifact recovery v1.0.149 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("v1.0.148 transform path:     RECOVERABLE")
    print("generic scaler search:       NOT USED")
    print("artifact source:             v1.0.148 proven output-path evidence only")
    print("model deserialization:       NO")
    print("safe JSON/CSV/NPZ probe:     YES")
    print("surface formula applied:     NO")
    print("valuation rerun:             NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    field_results = {}

    for field in FIELDS:
        evidence_rows = evidence_text_for_field(
            field,
            contract,
            output_events,
            calls,
            metadata,
            serialized,
        )

        candidates = candidate_from_evidence(
            repo,
            field,
            evidence_rows,
        )

        selection = select_exact_candidate(
            field,
            candidates,
        )

        probe = None
        if selection["authorized"]:
            probe = safe_parameter_probe(
                selection["selected"],
                field,
            )

        field_results[field] = {
            "field": field,
            "evidence_row_count": len(evidence_rows),
            "candidate_count": len(candidates),
            "candidates": candidates[:50],
            "selection": selection,
            "safe_parameter_probe": probe,
        }

        print(f"--- {field} referenced artifact ---")
        print(f"evidence rows:                {len(evidence_rows)}")
        print(f"physical candidates:          {len(candidates)}")
        print(f"status:                       {selection['status']}")
        print(f"authorized:                   {selection['authorized']}")

        for c in candidates[:8]:
            print(
                f"  candidate score={c['score']:.1f} "
                f"path={c['relative']} "
                f"suffix={c['suffix']}"
            )
            for reason in c["reasons"][:5]:
                print(f"    reason: {reason}")

        if selection["selected"]:
            sel = selection["selected"]
            print(f"selected artifact:            {sel['relative']}")
            print(f"selected suffix:              {sel['suffix']}")
            print(f"selected bytes:               {sel['size_bytes']}")
            print(f"selected score:               {sel['score']}")
            print(f"safe probe supported:         {probe['safe_probe_supported']}")
            print(f"safe parameter hits:          {len(probe['field_parameter_hits'])}")
            for hit in probe["field_parameter_hits"][:10]:
                print(f"  parameter hit: {json.dumps(hit, sort_keys=True, default=str)}")
        else:
            print(f"reason:                       {selection['reason']}")
        print()

    both_artifacts = all(
        field_results[f]["selection"]["authorized"]
        for f in FIELDS
    )

    both_params_safe = all(
        field_results[f]["safe_parameter_probe"] is not None
        and len(
            field_results[f]["safe_parameter_probe"]["field_parameter_hits"]
        ) > 0
        for f in FIELDS
    )

    if both_artifacts and both_params_safe:
        decision = "EXACT_OUTPUT_SCALER_ARTIFACTS_AND_SAFE_PARAMETERS_RECOVERED"
        next_gate = "LOCK_SURFACE_FACTOR_INVERSE_TRANSFORMS_AND_RUN_BINDING_CANARY"
    elif both_artifacts:
        decision = "EXACT_REFERENCED_OUTPUT_SCALER_ARTIFACTS_RECOVERED"
        next_gate = "EXTRACT_TARGET_SCALER_PARAMETERS_FROM_RECOVERED_ARTIFACTS"
    else:
        decision = "EXACT_REFERENCED_OUTPUT_SCALER_ARTIFACT_RECOVERY_INCOMPLETE"
        next_gate = "RESOLVE_AMBIGUOUS_OUTPUT_SCALER_REFERENCE"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    candidates_path = out_dir / "referenced_output_scaler_candidates_v1149.json"
    candidates_path.write_text(
        json.dumps(field_results, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract_out = {
        "artifact_type": "signalforge_exact_referenced_output_scaler_artifact_contract",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": {
            f: {
                "selection": field_results[f]["selection"],
                "safe_parameter_probe": field_results[f]["safe_parameter_probe"],
            }
            for f in FIELDS
        },
        "artifact_recovery_authorized": both_artifacts,
        "safe_parameters_recovered": both_params_safe,
        "surface_formula_applied": False,
        "valuation_metrics_changed": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "exact_referenced_output_scaler_artifact_contract_v1149.json"
    contract_path.write_text(
        json.dumps(contract_out, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_exact_referenced_output_scaler_artifact_recovery_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": both_artifacts,
        "decision": decision,
        "skew_artifact_status": field_results["skew_forecast"]["selection"]["status"],
        "term_artifact_status": field_results["term_structure_forecast"]["selection"]["status"],
        "skew_selected_artifact": (
            field_results["skew_forecast"]["selection"]["selected"] or {}
        ).get("relative"),
        "term_selected_artifact": (
            field_results["term_structure_forecast"]["selection"]["selected"] or {}
        ).get("relative"),
        "safe_parameters_recovered": both_params_safe,
        "surface_binding_authorized": False,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": 0 if both_artifacts else sum(
            1 for f in FIELDS
            if not field_results[f]["selection"]["authorized"]
        ),
        "blockers": [
            f"{f}_exact_output_scaler_artifact_not_recovered"
            for f in FIELDS
            if not field_results[f]["selection"]["authorized"]
        ],
        "next_gate": next_gate,
        "candidate_evidence": str(candidates_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "exact_output_scaler_artifact_recovery_summary_v1149.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- scaler artifact recovery compact ---")
    print(f"skew artifact:                {summary['skew_artifact_status']}")
    print(f"skew selected:                {summary['skew_selected_artifact']}")
    print(f"term artifact:                {summary['term_artifact_status']}")
    print(f"term selected:                {summary['term_selected_artifact']}")
    print(f"safe parameters recovered:    {summary['safe_parameters_recovered']}")
    print("surface binding authorized:   False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {summary['is_ready']}")
    print(f"decision:                     {decision}")
    print(f"warning_count:                0")
    print(f"blocker_count:                 {summary['blocker_count']}")
    for b in summary["blockers"]:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"candidate evidence:            {candidates_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
