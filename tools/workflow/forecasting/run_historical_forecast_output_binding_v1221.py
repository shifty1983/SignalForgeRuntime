
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.221"

V1220_SUMMARY_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "full_physical_surface_targets_summary_v1220.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_forecast_output_binding_v1221"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

FORECAST_FIELDS = {
    "skew_forecast",
    "term_structure_forecast",
    "implied_volatility_change",
}

JOIN_FIELDS = {
    "symbol",
    "horizon",
}

DATE_ALIASES = {
    "decision_date",
    "date",
    "as_of",
    "forecast_date",
    "observation_date",
}

SOURCE_ROOTS = [
    Path("tools/workflow/forecasting"),
    Path("src/signalforge"),
    Path("workflow"),
]

ARTIFACT_NAME_TOKENS = [
    "forecast",
    "v148",
    "v1_4_8",
    "feature_history",
    "calibrated",
    "walk_forward",
]

DATA_SUFFIXES = {
    ".jsonl",
    ".csv",
    ".tsv",
    ".json",
    ".parquet",
}

SOURCE_SUFFIXES = {
    ".py",
    ".ps1",
    ".json",
    ".md",
    ".txt",
    ".yaml",
    ".yml",
}

SOURCE_MAX_BYTES = 5 * 1024 * 1024
MAX_DATA_CANDIDATES = 250
MAX_SOURCE_MATCHES = 200


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(v: Any) -> str:
    return re.sub(
        r"[^a-z0-9]+",
        "_",
        str(v).strip().lower(),
    ).strip("_")


def flatten_keys(value: Any, out: set[str] | None = None) -> set[str]:
    if out is None:
        out = set()

    if isinstance(value, dict):
        for k, v in value.items():
            out.add(nk(k))
            flatten_keys(v, out)
    elif isinstance(value, list):
        for item in value[:5]:
            flatten_keys(item, out)

    return out


def source_search(repo: Path) -> list[dict[str, Any]]:
    matches = []

    patterns = [
        "skew_forecast",
        "term_structure_forecast",
        "implied_volatility_change",
        "calibrated_forecast_replay_v148",
        "forecast_replay_v148",
    ]

    path_re = re.compile(
        r"[\"']([^\"']+\.(?:jsonl|csv|tsv|json|parquet))[\"']",
        re.IGNORECASE,
    )

    for root_rel in SOURCE_ROOTS:
        root = repo / root_rel
        if not root.exists():
            continue

        for dirpath, _, filenames in os.walk(root):
            for filename in filenames:
                path = Path(dirpath) / filename

                if path.suffix.lower() not in SOURCE_SUFFIXES:
                    continue

                try:
                    if path.stat().st_size > SOURCE_MAX_BYTES:
                        continue
                    text = path.read_text(
                        encoding="utf-8-sig",
                        errors="ignore",
                    )
                except Exception:
                    continue

                lower = text.lower()
                hits = [
                    p for p in patterns
                    if p.lower() in lower
                ]

                if not hits:
                    continue

                literal_paths = []
                for m in path_re.finditer(text):
                    raw = m.group(1)
                    if any(
                        token in raw.lower()
                        for token in (
                            "forecast",
                            "feature",
                            "history",
                            "v148",
                            "calibrated",
                        )
                    ):
                        literal_paths.append(raw)

                line_hits = []
                for i, line in enumerate(text.splitlines(), 1):
                    if any(p.lower() in line.lower() for p in patterns):
                        line_hits.append({
                            "line": i,
                            "text": line[:1500],
                        })

                matches.append({
                    "relative_path": str(path.relative_to(repo)),
                    "hits": hits,
                    "literal_paths": sorted(set(literal_paths)),
                    "line_hits": line_hits[:80],
                })

                if len(matches) >= MAX_SOURCE_MATCHES:
                    return matches

    matches.sort(
        key=lambda x: (
            -len(x["hits"]),
            x["relative_path"],
        )
    )
    return matches


def artifact_candidate_files(repo: Path) -> list[Path]:
    artifacts = repo / "artifacts"
    data_root = repo / "data"

    candidates = []
    seen = set()

    if artifacts.is_dir():
        for top in artifacts.iterdir():
            name = top.name.lower()
            if not any(token in name for token in ARTIFACT_NAME_TOKENS):
                continue

            if top.is_file():
                paths = [top]
            else:
                paths = (
                    p for p in top.rglob("*")
                    if p.is_file()
                )

            for p in paths:
                if p.suffix.lower() not in DATA_SUFFIXES:
                    continue
                key = str(p.resolve())
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(p)
                if len(candidates) >= MAX_DATA_CANDIDATES:
                    return candidates

    if data_root.is_dir() and len(candidates) < MAX_DATA_CANDIDATES:
        for dirpath, dirnames, filenames in os.walk(data_root):
            rel_lower = str(Path(dirpath).relative_to(repo)).lower()

            if "options_data" in rel_lower or "quote" in rel_lower:
                dirnames[:] = []
                continue

            path_has_token = any(
                token in rel_lower
                for token in ARTIFACT_NAME_TOKENS
            )

            for filename in filenames:
                p = Path(dirpath) / filename
                if p.suffix.lower() not in DATA_SUFFIXES:
                    continue

                filename_lower = filename.lower()
                if not (
                    path_has_token
                    or any(
                        token in filename_lower
                        for token in ARTIFACT_NAME_TOKENS
                    )
                ):
                    continue

                key = str(p.resolve())
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(p)
                if len(candidates) >= MAX_DATA_CANDIDATES:
                    return candidates

    return candidates


def sample_jsonl(path: Path) -> tuple[set[str], dict[str, Any] | None, str | None]:
    try:
        with path.open("rb") as fh:
            for _ in range(8):
                raw = fh.readline()
                if not raw:
                    break
                try:
                    obj = json.loads(raw.decode("utf-8-sig"))
                except Exception:
                    continue
                if isinstance(obj, dict):
                    return flatten_keys(obj), obj, None
        return set(), None, "no_json_object_in_first_8_lines"
    except Exception as exc:
        return set(), None, str(exc)


def sample_delimited(
    path: Path,
    delimiter: str,
) -> tuple[set[str], dict[str, Any] | None, str | None]:
    try:
        with path.open(
            "r",
            encoding="utf-8-sig",
            errors="ignore",
        ) as fh:
            line = fh.readline()
        header = [nk(x) for x in line.rstrip("\r\n").split(delimiter)]
        return set(header), {"_header": header}, None
    except Exception as exc:
        return set(), None, str(exc)


def sample_json(path: Path) -> tuple[set[str], dict[str, Any] | None, str | None]:
    try:
        if path.stat().st_size > 10 * 1024 * 1024:
            return set(), None, "json_too_large_for_locator"
        obj = read_json(path)
        return flatten_keys(obj), obj if isinstance(obj, dict) else None, None
    except Exception as exc:
        return set(), None, str(exc)


def sample_parquet(path: Path) -> tuple[set[str], dict[str, Any] | None, str | None]:
    try:
        import pyarrow.parquet as pq
    except Exception as exc:
        return set(), None, f"pyarrow_unavailable:{exc}"

    try:
        schema = pq.read_schema(path)
        names = [nk(x) for x in schema.names]
        return set(names), {"_columns": names}, None
    except Exception as exc:
        return set(), None, str(exc)


def inspect_candidate(repo: Path, path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()

    if suffix == ".jsonl":
        keys, sample, error = sample_jsonl(path)
    elif suffix == ".csv":
        keys, sample, error = sample_delimited(path, ",")
    elif suffix == ".tsv":
        keys, sample, error = sample_delimited(path, "\t")
    elif suffix == ".json":
        keys, sample, error = sample_json(path)
    elif suffix == ".parquet":
        keys, sample, error = sample_parquet(path)
    else:
        keys, sample, error = set(), None, "unsupported"

    normalized_forecast_fields = {nk(x) for x in FORECAST_FIELDS}
    normalized_join = {nk(x) for x in JOIN_FIELDS}
    normalized_dates = {nk(x) for x in DATE_ALIASES}

    forecast_hits = sorted(normalized_forecast_fields & keys)
    join_hits = sorted(normalized_join & keys)
    date_hits = sorted(normalized_dates & keys)

    score = (
        100 * len(forecast_hits)
        + 20 * len(join_hits)
        + 20 * min(1, len(date_hits))
    )

    if "horizon" in keys:
        score += 40
    if "symbol" in keys:
        score += 40

    return {
        "relative_path": str(path.relative_to(repo)),
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "suffix": suffix,
        "keys_sample": sorted(keys)[:250],
        "forecast_field_hits": forecast_hits,
        "join_field_hits": join_hits,
        "date_field_hits": date_hits,
        "score": score,
        "sample_error": error,
        "sample_preview": sample if isinstance(sample, dict) else None,
    }


def best_candidate(
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    valid = [
        c for c in candidates
        if len(c["forecast_field_hits"]) == 3
        and "symbol" in c["keys_sample"]
        and "horizon" in c["keys_sample"]
        and c["date_field_hits"]
    ]
    if not valid:
        return None

    valid.sort(
        key=lambda c: (
            -c["score"],
            -c["size_bytes"],
            c["relative_path"],
        )
    )
    return valid[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1220_summary": repo / V1220_SUMMARY_REL,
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

    s1220 = read_json(required["v1220_summary"])
    if s1220.get("decision") != "FULL_PHYSICAL_SURFACE_PANELS_AND_FORWARD_TARGETS_PROVEN":
        raise RuntimeError("v1.0.220 physical targets are not proven")

    print("--- historical Forecast output binding v1.0.221 ---")
    print("target Forecast fields:")
    for field in sorted(FORECAST_FIELDS):
        print(f"  {field}")
    print("required join identity:       symbol + decision date + horizon")
    print("Opportunity data:             EXCLUDED")
    print("Construction data:            EXCLUDED")
    print("option data:                  EXCLUDED")
    print()

    print("--- source producer search ---")
    source_matches = source_search(repo)
    print(f"source matches:               {len(source_matches)}")
    for rec in source_matches[:25]:
        print(
            f"  {rec['relative_path']} "
            f"hits={rec['hits']}"
        )
        for raw in rec["literal_paths"][:10]:
            print(f"    PATH_LITERAL: {raw}")
    print()

    print("--- targeted Forecast/history artifact candidates ---")
    candidate_paths = artifact_candidate_files(repo)
    print(f"candidate files:              {len(candidate_paths)}")

    inspected = []
    for path in candidate_paths:
        rec = inspect_candidate(repo, path)
        if rec["score"] > 0:
            inspected.append(rec)

    inspected.sort(
        key=lambda x: (
            -x["score"],
            -x["size_bytes"],
            x["relative_path"],
        )
    )

    for rec in inspected[:40]:
        print(
            f"  score={rec['score']} "
            f"bytes={rec['size_bytes']} "
            f"{rec['relative_path']}"
        )
        print(
            f"    forecast={rec['forecast_field_hits']} "
            f"join={rec['join_field_hits']} "
            f"dates={rec['date_field_hits']}"
        )
    print()

    best = best_candidate(inspected)

    blockers = []
    warnings = []

    if best is None:
        blockers.append(
            "no_historical_forecast_data_file_with_all_three_descriptor_fields_"
            "plus_symbol_date_horizon"
        )

    if not source_matches:
        warnings.append(
            "no_source_producer_match_for_v148_forecast_fields"
        )

    ready = not blockers

    if ready:
        decision = "HISTORICAL_V148_FORECAST_OUTPUT_SOURCE_BOUND"
        next_gate = (
            "PROFILE_BOUND_FORECAST_HISTORY_AND_JOIN_TO_PHYSICAL_TARGETS"
        )
    else:
        decision = "HISTORICAL_V148_FORECAST_OUTPUT_BINDING_BLOCKED"
        next_gate = (
            "INSPECT_ONLY_TOP_SOURCE_PRODUCER_PATH_LITERALS_OR_FEATURE_HISTORY_ROOT"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_historical_forecast_output_binding_evidence"
        ),
        "runtime_version": VERSION,
        "forecast_fields": sorted(FORECAST_FIELDS),
        "join_fields": sorted(JOIN_FIELDS),
        "date_aliases": sorted(DATE_ALIASES),
        "source_matches": source_matches,
        "artifact_candidate_count": len(candidate_paths),
        "inspected_positive_candidates": inspected,
        "best_candidate": best,
        "opportunity_data_used": False,
        "construction_data_used": False,
        "option_data_used": False,
    }
    evidence_path = (
        out_dir / "historical_forecast_output_binding_evidence_v1221.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_historical_forecast_output_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "source_match_count": len(source_matches),
        "artifact_candidate_count": len(candidate_paths),
        "positive_candidate_count": len(inspected),
        "best_candidate": best,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir / "historical_forecast_output_binding_summary_v1221.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"source_match_count:           {len(source_matches)}")
    print(f"artifact_candidate_count:     {len(candidate_paths)}")
    print(f"positive_candidate_count:     {len(inspected)}")
    print(
        f"best_candidate:               "
        f"{best['relative_path'] if best else None}"
    )
    if best:
        print(f"best_candidate_bytes:         {best['size_bytes']}")
        print(
            f"best_candidate_forecast:      "
            f"{best['forecast_field_hits']}"
        )
        print(
            f"best_candidate_join_fields:   "
            f"{best['join_field_hits']}"
        )
        print(
            f"best_candidate_date_fields:   "
            f"{best['date_field_hits']}"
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
