
from __future__ import annotations

import argparse
import ast
import csv
import json
import math
import os
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.228"

CALIBRATED_MULTI_TARGET_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
CALIBRATED_REPLAY_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_replay.py"
)
V1222_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_feature_history_replay_binding_v1222/"
    "v148_feature_history_replay_binding_evidence_v1222.json"
)
V1227_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_module_canary_failure_trace_v1227/"
    "v148_module_canary_failure_trace_evidence_v1227.json"
)
V1227_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_module_canary_failure_trace_v1227/"
    "v148_module_canary_failure_trace_summary_v1227.json"
)
FROZEN_SUMMARY_REL = Path(
    "artifacts/current_run/02_forecast/02C_frozen_v148/"
    "calibrated_multi_target_forecast_replay_summary.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_usable_forecast_history_binding_v1228"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

DATA_SUFFIXES = {
    ".jsonl", ".json", ".csv", ".tsv", ".parquet"
}

MAX_SAMPLE_ROWS = 200
MAX_JSON_BYTES = 30 * 1024 * 1024

ERROR_TEXT = "No usable forecast history rows"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(v: Any) -> str:
    return re.sub(
        r"[^a-z0-9]+", "_", str(v).strip().lower()
    ).strip("_")


def resolve_repo_path(repo: Path, raw: str) -> Path:
    p = Path(str(raw))
    if p.is_absolute():
        return p
    return repo / Path(
        str(raw).replace("\\", os.sep).replace("/", os.sep)
    )


def find_enclosing_function(
    tree: ast.AST,
    text: str,
) -> tuple[ast.FunctionDef | None, int | None]:
    target_line = None
    for i, line in enumerate(text.splitlines(), 1):
        if ERROR_TEXT in line:
            target_line = i
            break

    if target_line is None:
        return None, None

    candidates = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            end = getattr(node, "end_lineno", node.lineno)
            if node.lineno <= target_line <= end:
                candidates.append(node)

    if not candidates:
        return None, target_line

    candidates.sort(
        key=lambda n: (
            getattr(n, "end_lineno", n.lineno) - n.lineno,
            n.lineno,
        )
    )
    return candidates[0], target_line


def literal_row_keys_in_function(
    fn: ast.FunctionDef,
) -> list[str]:
    keys = set()

    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            # row.get("field")
            if isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                if node.args and isinstance(node.args[0], ast.Constant):
                    if isinstance(node.args[0].value, str):
                        keys.add(node.args[0].value)

        if isinstance(node, ast.Subscript):
            sl = node.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                keys.add(sl.value)

    return sorted(keys)


def source_context(
    path: Path,
    line_no: int,
    before: int = 25,
    after: int = 30,
) -> list[dict[str, Any]]:
    lines = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    ).splitlines()
    start = max(1, line_no - before)
    end = min(len(lines), line_no + after)

    return [
        {
            "line": i,
            "text": lines[i - 1][:3000],
            "is_anchor": i == line_no,
        }
        for i in range(start, end + 1)
    ]


def loader_contract(path: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(text)
    fn, error_line = find_enclosing_function(tree, text)

    if fn is None:
        return {
            "error_found": error_line is not None,
            "error_line": error_line,
            "function": None,
            "literal_row_keys": [],
            "context": source_context(path, error_line) if error_line else [],
        }

    return {
        "error_found": True,
        "error_line": error_line,
        "function": fn.name,
        "function_start": fn.lineno,
        "function_end": getattr(fn, "end_lineno", None),
        "function_args": [a.arg for a in fn.args.args],
        "literal_row_keys": literal_row_keys_in_function(fn),
        "context": source_context(path, error_line),
    }


def path_like_strings(value: Any, path: str = "$") -> list[dict[str, Any]]:
    out = []

    def walk(v: Any, jp: str, depth: int) -> None:
        if depth > 10:
            return

        if isinstance(v, dict):
            for k, child in v.items():
                walk(child, f"{jp}.{k}", depth + 1)
        elif isinstance(v, list):
            for i, child in enumerate(v[:1000]):
                walk(child, f"{jp}[{i}]", depth + 1)
        elif isinstance(v, str):
            lower = v.lower()
            if any(
                lower.endswith(suffix)
                for suffix in DATA_SUFFIXES
            ) or (
                ("\\" in v or "/" in v)
                and any(
                    token in lower
                    for token in (
                        "forecast", "history", "feature",
                        "replay", "state",
                    )
                )
            ):
                out.append({
                    "json_path": jp,
                    "raw": v,
                })

    walk(value, path, 0)
    return out


def candidate_paths_from_v1222(
    repo: Path,
    evidence: dict[str, Any],
) -> list[dict[str, Any]]:
    out = []
    seen = set()

    for rec in evidence.get("existing_path_profiles") or []:
        raw = rec.get("resolved") or rec.get("path")
        if not raw:
            continue
        path = Path(raw)
        if not path.is_file():
            continue
        if path.suffix.lower() not in DATA_SUFFIXES:
            continue

        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)

        out.append({
            "path": str(path),
            "source": "v1222_existing_path_profile",
            "source_detail": rec,
        })

    for src in evidence.get("inspected_source_matches") or []:
        for rec in src.get("existing_literal_paths") or []:
            raw = rec.get("resolved")
            if not raw:
                continue
            path = Path(raw)
            if not path.is_file():
                continue
            if path.suffix.lower() not in DATA_SUFFIXES:
                continue

            key = str(path.resolve())
            if key in seen:
                continue
            seen.add(key)

            out.append({
                "path": str(path),
                "source": "v1222_source_literal",
                "source_detail": {
                    "producer_source": src.get("relative_path"),
                    "literal": rec,
                },
            })

    return out


def add_frozen_summary_paths(
    repo: Path,
    frozen: dict[str, Any],
    existing: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out = list(existing)
    seen = {
        str(Path(rec["path"]).resolve())
        for rec in existing
    }

    for rec in path_like_strings(frozen):
        path = resolve_repo_path(repo, rec["raw"])
        if not path.is_file():
            continue
        if path.suffix.lower() not in DATA_SUFFIXES:
            continue

        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)

        out.append({
            "path": str(path),
            "source": "frozen_v148_summary_reference",
            "source_detail": rec,
        })

    return out


def sample_jsonl(path: Path) -> dict[str, Any]:
    rows = []
    parse_errors = 0

    with path.open("rb") as fh:
        for _ in range(MAX_SAMPLE_ROWS):
            raw = fh.readline()
            if not raw:
                break
            try:
                obj = json.loads(raw.decode("utf-8-sig"))
            except Exception:
                parse_errors += 1
                continue
            if isinstance(obj, dict):
                rows.append(obj)

    keys = sorted({
        str(k)
        for row in rows
        for k in row.keys()
    })

    return {
        "sample_row_count": len(rows),
        "parse_errors": parse_errors,
        "keys": keys,
        "rows": rows[:5],
    }


def sample_delimited(path: Path, delimiter: str) -> dict[str, Any]:
    rows = []
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
        newline="",
    ) as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        for i, row in enumerate(reader):
            if i >= MAX_SAMPLE_ROWS:
                break
            rows.append(dict(row))

    keys = sorted({
        str(k)
        for row in rows
        for k in row.keys()
    })

    return {
        "sample_row_count": len(rows),
        "parse_errors": 0,
        "keys": keys,
        "rows": rows[:5],
    }


def sample_json(path: Path) -> dict[str, Any]:
    if path.stat().st_size > MAX_JSON_BYTES:
        return {
            "sample_row_count": 0,
            "parse_errors": 0,
            "keys": [],
            "rows": [],
            "sample_error": "json_too_large_for_bounded_inspector",
        }

    obj = read_json(path)
    rows = []

    if isinstance(obj, list):
        rows = [
            x for x in obj[:MAX_SAMPLE_ROWS]
            if isinstance(x, dict)
        ]
    elif isinstance(obj, dict):
        # Prefer first list-of-dicts if present.
        for value in obj.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                rows = [
                    x for x in value[:MAX_SAMPLE_ROWS]
                    if isinstance(x, dict)
                ]
                break
        if not rows:
            rows = [obj]

    keys = sorted({
        str(k)
        for row in rows
        for k in row.keys()
    })

    return {
        "sample_row_count": len(rows),
        "parse_errors": 0,
        "keys": keys,
        "rows": rows[:5],
    }


def sample_parquet(path: Path) -> dict[str, Any]:
    try:
        import pyarrow.parquet as pq
    except Exception as exc:
        return {
            "sample_row_count": 0,
            "parse_errors": 0,
            "keys": [],
            "rows": [],
            "sample_error": f"pyarrow_unavailable:{exc}",
        }

    try:
        table = pq.read_table(path)
        data = table.slice(0, MAX_SAMPLE_ROWS).to_pylist()
        rows = [x for x in data if isinstance(x, dict)]
        return {
            "sample_row_count": len(rows),
            "parse_errors": 0,
            "keys": list(table.schema.names),
            "rows": rows[:5],
        }
    except Exception as exc:
        return {
            "sample_row_count": 0,
            "parse_errors": 0,
            "keys": [],
            "rows": [],
            "sample_error": str(exc),
        }


def sample_candidate(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()

    try:
        if suffix == ".jsonl":
            return sample_jsonl(path)
        if suffix == ".csv":
            return sample_delimited(path, ",")
        if suffix == ".tsv":
            return sample_delimited(path, "\t")
        if suffix == ".json":
            return sample_json(path)
        if suffix == ".parquet":
            return sample_parquet(path)
    except Exception as exc:
        return {
            "sample_row_count": 0,
            "parse_errors": 0,
            "keys": [],
            "rows": [],
            "sample_error": str(exc),
        }

    return {
        "sample_row_count": 0,
        "parse_errors": 0,
        "keys": [],
        "rows": [],
        "sample_error": "unsupported",
    }


def key_presence(
    sample: dict[str, Any],
    required_keys: list[str],
) -> dict[str, Any]:
    actual_norm = {
        nk(k): k
        for k in sample.get("keys") or []
    }

    present = []
    missing = []

    for key in required_keys:
        if nk(key) in actual_norm:
            present.append(key)
        else:
            missing.append(key)

    return {
        "present_required_keys": present,
        "missing_required_keys": missing,
        "required_key_fraction": (
            len(present) / len(required_keys)
            if required_keys
            else 0.0
        ),
    }


def score_candidate(
    path: Path,
    sample: dict[str, Any],
    presence: dict[str, Any],
) -> int:
    score = 0
    lower = str(path).lower()
    keys_norm = {nk(k) for k in sample.get("keys") or []}

    score += int(
        1000 * presence["required_key_fraction"]
    )

    if "forecast" in lower:
        score += 120
    if "history" in lower:
        score += 80
    if "feature" in lower:
        score += 30

    for identity_key in (
        "symbol",
        "date",
        "decision_date",
        "as_of_date",
        "horizon",
        "horizon_days",
    ):
        if nk(identity_key) in keys_norm:
            score += 25

    if sample.get("sample_row_count", 0) > 0:
        score += 20

    return score


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "calibrated_multi_target": repo / CALIBRATED_MULTI_TARGET_REL,
        "calibrated_replay": repo / CALIBRATED_REPLAY_REL,
        "v1222_evidence": repo / V1222_EVIDENCE_REL,
        "v1227_evidence": repo / V1227_EVIDENCE_REL,
        "v1227_summary": repo / V1227_SUMMARY_REL,
        "frozen_summary": repo / FROZEN_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1227 = read_json(required["v1227_summary"])
    if s1227.get("decision") != "MODULE_CANARY_RUNTIME_FAILURE_EXACTLY_TRACED":
        raise RuntimeError("v1.0.227 is not in expected exact-runtime-failure state")

    exc = s1227.get("exception") or {}
    if ERROR_TEXT.lower() not in str(exc.get("message", "")).lower():
        raise RuntimeError("v1.0.227 exception is not the forecast-history usability error")

    contract = loader_contract(required["calibrated_multi_target"])

    print("--- v1.4.8 usable Forecast-history binding v1.0.228 ---")
    print(f"loader source:                {required['calibrated_multi_target']}")
    print(f"replay source:                {required['calibrated_replay']}")
    print(f"error function:               {contract.get('function')}")
    print(f"error line:                   {contract.get('error_line')}")
    print(f"loader literal row keys:      {contract.get('literal_row_keys')}")
    print("repository search:            NO")
    print("candidate universe:           v1222 known paths + frozen v148 summary refs")
    print()

    print("--- loader source context ---")
    for rec in contract["context"]:
        marker = ">>" if rec["is_anchor"] else "  "
        print(f"{marker} {rec['line']:5d}: {rec['text']}")
    print()

    required_keys = contract.get("literal_row_keys") or []

    ev1222 = read_json(required["v1222_evidence"])
    frozen = read_json(required["frozen_summary"])

    candidates = candidate_paths_from_v1222(repo, ev1222)
    candidates = add_frozen_summary_paths(repo, frozen, candidates)

    # Keep only unique physically existing data files.
    dedup = {}
    for rec in candidates:
        path = Path(rec["path"])
        if not path.is_file():
            continue
        if path.suffix.lower() not in DATA_SUFFIXES:
            continue
        dedup[str(path.resolve())] = rec

    candidates = list(dedup.values())

    print(f"bounded candidate count:      {len(candidates)}")
    print()

    profiles = []

    for rec in candidates:
        path = Path(rec["path"])
        sample = sample_candidate(path)
        presence = key_presence(sample, required_keys)
        score = score_candidate(path, sample, presence)

        profiles.append({
            "path": str(path),
            "source": rec["source"],
            "source_detail": rec["source_detail"],
            "size_bytes": path.stat().st_size,
            "suffix": path.suffix.lower(),
            "score": score,
            "sample": sample,
            **presence,
        })

    profiles.sort(
        key=lambda r: (
            -r["score"],
            len(r["missing_required_keys"]),
            -r["size_bytes"],
            r["path"],
        )
    )

    print("--- bounded Forecast-history candidates ---")
    for rec in profiles[:50]:
        print(
            f"score={rec['score']} "
            f"required={rec['required_key_fraction']:.3f} "
            f"rows={rec['sample']['sample_row_count']} "
            f"bytes={rec['size_bytes']} "
            f"{rec['path']}"
        )
        print(
            f"  present={rec['present_required_keys']}"
        )
        print(
            f"  missing={rec['missing_required_keys']}"
        )
    print()

    best = profiles[0] if profiles else None

    # Exclude the already-proven bad State-history file from being accepted,
    # even if a weak static key match accidentally scores it highly.
    bad_history = (
        Path(
            read_json(required["v1227_evidence"])["history"]
        ).resolve()
    )

    acceptable = [
        rec for rec in profiles
        if Path(rec["path"]).resolve() != bad_history
        and rec["sample"]["sample_row_count"] > 0
        and rec["required_key_fraction"] >= 0.80
    ]

    acceptable.sort(
        key=lambda r: (
            -r["required_key_fraction"],
            -r["score"],
            -r["size_bytes"],
            r["path"],
        )
    )

    bound = acceptable[0] if acceptable else None

    blockers = []
    warnings = []

    if not required_keys:
        blockers.append(
            "loader_required_row_keys_not_recoverable_from_error_function"
        )

    if bound is None:
        blockers.append(
            "no_known_forecast_history_candidate_matches_loader_contract"
        )

    ready = not blockers

    if ready:
        decision = "V148_USABLE_FORECAST_HISTORY_SOURCE_BOUND"
        next_gate = (
            "PROVE_ONE_DATE_V148_REPLAY_WITH_CORRECT_FORECAST_HISTORY_SOURCE"
        )
    else:
        decision = "V148_FORECAST_HISTORY_SOURCE_BINDING_BLOCKED"
        next_gate = (
            "INSPECT_ONLY_LOADER_CALLER_INPUT_PROVENANCE_OR_TOP_KNOWN_CANDIDATE"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_usable_forecast_history_binding_evidence"
        ),
        "runtime_version": VERSION,
        "reported_exception": exc,
        "loader_contract": contract,
        "known_candidate_count": len(profiles),
        "candidate_profiles": profiles,
        "rejected_bad_history": str(bad_history),
        "bound_forecast_history": bound,
        "repository_search_used": False,
        "candidate_sources": [
            "v1222_existing_path_profiles",
            "v1222_source_literals",
            "frozen_v148_summary_references",
        ],
    }
    evidence_path = (
        out_dir / "v148_usable_forecast_history_binding_evidence_v1228.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_usable_forecast_history_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "loader_function": contract.get("function"),
        "loader_error_line": contract.get("error_line"),
        "loader_required_keys": required_keys,
        "known_candidate_count": len(profiles),
        "top_candidate": best,
        "bound_forecast_history": bound,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir / "v148_usable_forecast_history_binding_summary_v1228.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"loader_function:              {contract.get('function')}")
    print(f"loader_error_line:            {contract.get('error_line')}")
    print(f"loader_required_keys:         {required_keys}")
    print(f"known_candidate_count:        {len(profiles)}")
    print(
        f"top_candidate:                "
        f"{best['path'] if best else None}"
    )
    if best:
        print(
            f"top_candidate_required_frac:  "
            f"{best['required_key_fraction']:.6f}"
        )
    print(
        f"bound_forecast_history:       "
        f"{bound['path'] if bound else None}"
    )
    if bound:
        print(
            f"bound_required_fraction:      "
            f"{bound['required_key_fraction']:.6f}"
        )
        print(
            f"bound_keys:                   "
            f"{bound['sample']['keys']}"
        )
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
