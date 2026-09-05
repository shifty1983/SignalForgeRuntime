
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.222"

V1221_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_forecast_output_binding_v1221/"
    "historical_forecast_output_binding_evidence_v1221.json"
)
V1221_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_forecast_output_binding_v1221/"
    "historical_forecast_output_binding_summary_v1221.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_feature_history_replay_binding_v1222"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

FORECAST_FIELDS = [
    "skew_forecast",
    "term_structure_forecast",
    "implied_volatility_change",
]

FEATURE_TOKENS = [
    "feature_history",
    "feature panel",
    "feature_panel",
    "features",
    "history",
]

REPLAY_TOKENS = [
    "forecast_replay",
    "calibrated_forecast_replay",
    "v148",
    "v1.4.8",
    "forecasting",
]

FILE_EXT_RE = re.compile(
    r'["\']([^"\']+\.(?:jsonl|csv|tsv|json|parquet|pkl|joblib))["\']',
    re.IGNORECASE,
)

FUNC_DEF_RE = re.compile(
    r'^\s*def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(',
    re.MULTILINE,
)

ARGPARSE_RE = re.compile(
    r'add_argument\(\s*["\'](--[^"\']+)["\']',
    re.IGNORECASE,
)

IMPORT_RE = re.compile(
    r'^\s*(?:from\s+([A-Za-z0-9_\.]+)\s+import|import\s+([A-Za-z0-9_\.]+))',
    re.MULTILINE,
)

PATH_KEYWORDS = [
    "feature",
    "history",
    "forecast",
    "state",
    "model",
    "scaler",
    "artifact",
]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def resolve_repo_path(repo: Path, raw: str) -> dict[str, Any]:
    raw = raw.strip()
    p = Path(raw)

    if not p.is_absolute():
        p = repo / Path(
            raw.replace("\\", os.sep).replace("/", os.sep)
        )

    return {
        "raw": raw,
        "resolved": str(p),
        "exists": p.exists(),
        "is_file": p.is_file(),
        "is_dir": p.is_dir(),
        "size_bytes": p.stat().st_size if p.is_file() else None,
        "suffix": p.suffix.lower() if p.is_file() else None,
    }


def inspect_source_file(
    repo: Path,
    relative_path: str,
    recorded_hits: list[str],
) -> dict[str, Any]:
    path = repo / relative_path

    result = {
        "relative_path": relative_path,
        "path": str(path),
        "exists": path.is_file(),
        "recorded_hits": recorded_hits,
        "size_bytes": None,
        "forecast_field_hits": [],
        "feature_token_hits": [],
        "replay_token_hits": [],
        "literal_paths": [],
        "existing_literal_paths": [],
        "functions": [],
        "argparse_options": [],
        "imports": [],
        "main_guard_present": False,
        "relevant_lines": [],
    }

    if not path.is_file():
        return result

    result["size_bytes"] = path.stat().st_size

    try:
        text = path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )
    except Exception as exc:
        result["error"] = str(exc)
        return result

    lower = text.lower()

    result["forecast_field_hits"] = [
        field
        for field in FORECAST_FIELDS
        if field.lower() in lower
    ]
    result["feature_token_hits"] = [
        token
        for token in FEATURE_TOKENS
        if token.lower() in lower
    ]
    result["replay_token_hits"] = [
        token
        for token in REPLAY_TOKENS
        if token.lower() in lower
    ]

    literal_paths = sorted({
        m.group(1)
        for m in FILE_EXT_RE.finditer(text)
        if any(
            kw in m.group(1).lower()
            for kw in PATH_KEYWORDS
        )
    })
    result["literal_paths"] = literal_paths

    existing = []
    for raw in literal_paths:
        resolved = resolve_repo_path(repo, raw)
        if resolved["exists"]:
            existing.append(resolved)
    result["existing_literal_paths"] = existing

    result["functions"] = sorted(set(FUNC_DEF_RE.findall(text)))[:250]
    result["argparse_options"] = sorted(
        set(ARGPARSE_RE.findall(text))
    )[:250]

    imports = []
    for a, b in IMPORT_RE.findall(text):
        mod = a or b
        if mod:
            imports.append(mod)
    result["imports"] = sorted(set(imports))[:250]

    result["main_guard_present"] = (
        "__name__" in text
        and "__main__" in text
    )

    relevant_lines = []
    needles = (
        FORECAST_FIELDS
        + FEATURE_TOKENS
        + [
            "calibrated_forecast_replay_v148",
            "forecast_replay_v148",
            "--decision-date",
            "--feature",
            "--input",
            "--output",
        ]
    )

    for i, line in enumerate(text.splitlines(), 1):
        if any(
            needle.lower() in line.lower()
            for needle in needles
        ):
            relevant_lines.append({
                "line": i,
                "text": line[:1800],
            })

    result["relevant_lines"] = relevant_lines[:300]

    return result


def inspect_existing_path(path_info: dict[str, Any]) -> dict[str, Any]:
    path = Path(path_info["resolved"])

    out = dict(path_info)
    out["header_or_keys"] = []
    out["sample_error"] = None

    if not path.is_file():
        return out

    try:
        suffix = path.suffix.lower()

        if suffix == ".jsonl":
            with path.open("rb") as fh:
                for _ in range(8):
                    raw = fh.readline()
                    if not raw:
                        break
                    try:
                        obj = json.loads(
                            raw.decode("utf-8-sig")
                        )
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        out["header_or_keys"] = sorted(obj.keys())
                        break

        elif suffix in {".csv", ".tsv"}:
            delimiter = "," if suffix == ".csv" else "\t"
            with path.open(
                "r",
                encoding="utf-8-sig",
                errors="ignore",
            ) as fh:
                first = fh.readline()
            out["header_or_keys"] = [
                x.strip()
                for x in first.rstrip("\r\n").split(delimiter)
            ]

        elif suffix == ".json":
            if path.stat().st_size <= 20 * 1024 * 1024:
                obj = read_json(path)
                if isinstance(obj, dict):
                    out["header_or_keys"] = sorted(obj.keys())
                elif isinstance(obj, list) and obj and isinstance(obj[0], dict):
                    out["header_or_keys"] = sorted(obj[0].keys())

        elif suffix == ".parquet":
            try:
                import pyarrow.parquet as pq
                schema = pq.read_schema(path)
                out["header_or_keys"] = list(schema.names)
            except Exception as exc:
                out["sample_error"] = f"parquet_schema:{exc}"

    except Exception as exc:
        out["sample_error"] = str(exc)

    return out


def score_source(rec: dict[str, Any]) -> int:
    score = 0
    score += 100 * len(rec.get("forecast_field_hits") or [])
    score += 35 * len(rec.get("feature_token_hits") or [])
    score += 25 * len(rec.get("replay_token_hits") or [])
    score += 50 * len(rec.get("existing_literal_paths") or [])

    opts = set(rec.get("argparse_options") or [])
    if "--decision-date" in opts:
        score += 100
    if any("feature" in x for x in opts):
        score += 100
    if any("input" in x for x in opts):
        score += 30
    if any("output" in x for x in opts):
        score += 20

    if rec.get("main_guard_present"):
        score += 20

    return score


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "evidence": repo / V1221_EVIDENCE_REL,
        "summary": repo / V1221_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(required["workflow"])
    if (
        wf.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free / (1024**3)
    )
    if (
        free_gib - DISK_RESERVE_GIB
        < DISK_FLOOR_GIB
    ):
        raise RuntimeError("disk safety floor failed")

    s1221 = read_json(required["summary"])
    if (
        s1221.get("decision")
        != "HISTORICAL_V148_FORECAST_OUTPUT_BINDING_BLOCKED"
    ):
        raise RuntimeError(
            "v1.0.221 is not in expected blocked state"
        )

    ev1221 = read_json(required["evidence"])
    source_matches = ev1221.get("source_matches") or []

    if not source_matches:
        raise RuntimeError(
            "v1.0.221 has no source matches to inspect"
        )

    print("--- v1.4.8 feature-history replay binding v1.0.222 ---")
    print(f"source matches from v1221:    {len(source_matches)}")
    print("new repository search:        NO")
    print("artifact candidate search:    NO")
    print("Opportunity:                  EXCLUDED")
    print("Construction:                 EXCLUDED")
    print()

    inspected = []

    for match in source_matches:
        rel = match.get("relative_path")
        if not rel:
            continue

        rec = inspect_source_file(
            repo,
            rel,
            match.get("hits") or [],
        )
        rec["score"] = score_source(rec)
        inspected.append(rec)

    inspected.sort(
        key=lambda x: (
            -x["score"],
            x["relative_path"],
        )
    )

    print("--- inspected producer/source matches ---")
    for rec in inspected:
        print(
            f"score={rec['score']} "
            f"{rec['relative_path']}"
        )
        print(
            f"  forecast_fields={rec['forecast_field_hits']}"
        )
        print(
            f"  feature_tokens={rec['feature_token_hits']}"
        )
        print(
            f"  replay_tokens={rec['replay_token_hits']}"
        )
        print(
            f"  argparse={rec['argparse_options']}"
        )
        for p in rec["existing_literal_paths"][:10]:
            print(
                f"  EXISTING_PATH: {p['resolved']}"
            )
    print()

    # Inspect only physically existing path literals recovered from these
    # already-known source matches.
    path_map = {}

    for rec in inspected:
        for p in rec.get("existing_literal_paths") or []:
            key = p["resolved"]
            if key not in path_map:
                path_map[key] = p

    path_profiles = [
        inspect_existing_path(p)
        for p in path_map.values()
    ]

    print("--- existing producer path literals ---")
    for p in path_profiles:
        print(
            f"{p['resolved']} "
            f"bytes={p.get('size_bytes')} "
            f"suffix={p.get('suffix')}"
        )
        if p.get("header_or_keys"):
            print(
                f"  keys/header={p['header_or_keys'][:80]}"
            )
    print()

    # Best replay producer: prefer full field authority + feature/replay
    # semantics + a CLI/main entrypoint.
    producer_candidates = [
        rec for rec in inspected
        if len(rec.get("forecast_field_hits") or []) >= 3
        and (
            rec.get("main_guard_present")
            or rec.get("argparse_options")
        )
    ]

    if not producer_candidates:
        producer_candidates = [
            rec for rec in inspected
            if len(rec.get("forecast_field_hits") or []) >= 3
        ]

    producer_candidates.sort(
        key=lambda x: (
            -x["score"],
            x["relative_path"],
        )
    )
    best_producer = (
        producer_candidates[0]
        if producer_candidates
        else None
    )

    # Feature-history candidates from existing path literals.
    feature_path_candidates = []

    for p in path_profiles:
        path_lower = p["resolved"].lower()
        keys_lower = {
            str(x).lower()
            for x in p.get("header_or_keys") or []
        }

        score = 0

        if "feature" in path_lower:
            score += 100
        if "history" in path_lower:
            score += 80
        if "state" in path_lower:
            score += 20

        if "symbol" in keys_lower:
            score += 30

        if any(
            x in keys_lower
            for x in (
                "date",
                "decision_date",
                "as_of",
                "observation_date",
            )
        ):
            score += 30

        # Raw feature panels may not have forecast output fields yet, which is
        # expected. We only need the producer's actual historical input.
        feature_path_candidates.append({
            **p,
            "score": score,
        })

    feature_path_candidates.sort(
        key=lambda x: (
            -x["score"],
            -(x.get("size_bytes") or 0),
            x["resolved"],
        )
    )

    best_feature_path = (
        feature_path_candidates[0]
        if feature_path_candidates
        and feature_path_candidates[0]["score"] > 0
        else None
    )

    blockers = []
    warnings = []

    if best_producer is None:
        blockers.append(
            "no_v148_producer_source_with_all_three_forecast_fields"
        )

    if best_feature_path is None:
        blockers.append(
            "no_existing_feature_history_path_literal_bound_from_v1221_sources"
        )

    if best_producer is not None:
        opts = set(
            best_producer.get("argparse_options") or []
        )
        if (
            "--decision-date" not in opts
            and not any("date" in x for x in opts)
        ):
            warnings.append(
                "best_producer_cli_has_no_obvious_decision_date_argument;"
                "may_require direct function invocation or replay wrapper"
            )

    ready = not blockers

    if ready:
        decision = (
            "V148_HISTORICAL_FEATURE_HISTORY_AND_REPLAY_PRODUCER_BOUND"
        )
        next_gate = (
            "PROVE_BOUNDED_MULTI_DATE_V148_REPLAY_FROM_BOUND_FEATURE_HISTORY"
        )
    else:
        decision = (
            "V148_FEATURE_HISTORY_REPLAY_BINDING_BLOCKED"
        )

        if best_producer is None:
            next_gate = (
                "INSPECT_ONLY_HIGHEST_SCORING_SOURCE_MATCH_IMPORT_CHAIN"
            )
        else:
            next_gate = (
                "INSPECT_ONLY_BEST_PRODUCER_INPUT_ARGUMENT_OR_FEATURE_PATH_BINDING"
            )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_feature_history_replay_binding_evidence"
        ),
        "runtime_version": VERSION,
        "source_match_count": len(source_matches),
        "inspected_source_matches": inspected,
        "existing_path_profiles": path_profiles,
        "best_producer": best_producer,
        "feature_path_candidates": feature_path_candidates,
        "best_feature_path": best_feature_path,
        "new_repository_search_used": False,
        "artifact_candidate_search_used": False,
        "opportunity_used": False,
        "construction_used": False,
    }
    evidence_path = (
        out_dir
        / "v148_feature_history_replay_binding_evidence_v1222.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_feature_history_replay_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "source_match_count": len(source_matches),
        "best_producer": (
            {
                "relative_path": best_producer["relative_path"],
                "score": best_producer["score"],
                "forecast_field_hits": best_producer["forecast_field_hits"],
                "feature_token_hits": best_producer["feature_token_hits"],
                "replay_token_hits": best_producer["replay_token_hits"],
                "argparse_options": best_producer["argparse_options"],
                "functions": best_producer["functions"],
                "imports": best_producer["imports"],
                "existing_literal_paths": best_producer[
                    "existing_literal_paths"
                ],
            }
            if best_producer
            else None
        ),
        "best_feature_path": best_feature_path,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir
        / "v148_feature_history_replay_binding_summary_v1222.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"source_match_count:           {len(source_matches)}")
    print(
        f"best_producer:                "
        f"{best_producer['relative_path'] if best_producer else None}"
    )
    if best_producer:
        print(
            f"best_producer_score:          "
            f"{best_producer['score']}"
        )
        print(
            f"best_producer_args:           "
            f"{best_producer['argparse_options']}"
        )
        print(
            f"best_producer_functions:      "
            f"{best_producer['functions'][:30]}"
        )
    print(
        f"best_feature_path:            "
        f"{best_feature_path['resolved'] if best_feature_path else None}"
    )
    if best_feature_path:
        print(
            f"best_feature_path_bytes:      "
            f"{best_feature_path.get('size_bytes')}"
        )
        print(
            f"best_feature_path_keys:       "
            f"{best_feature_path.get('header_or_keys')}"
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
