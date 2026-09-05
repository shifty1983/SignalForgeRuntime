
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.209"

WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_option_calendar_provenance_locator_v1209"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

SEARCH_ROOTS = [
    "artifacts",
    "tools",
    "workflow",
]

ALLOWED_SUFFIXES = {
    ".json",
    ".txt",
    ".md",
    ".log",
    ".csv",
    ".tsv",
    ".py",
    ".ps1",
    ".yaml",
    ".yml",
}

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_MATCH_FILES = 250

ANCHORS = {
    "quote_date_count_1282": [
        r"\b1282\b",
        r"quote[_ ]?dates?",
        r"historical option universe coverage",
    ],
    "unique_symbols_176": [
        r"\b176\b",
        r"unique option symbols",
    ],
    "min_symbols_57": [
        r"\b57\b",
        r"minimum symbols per date",
    ],
    "median_symbols_88": [
        r"\b88\b",
        r"median symbols per date",
    ],
    "max_symbols_139": [
        r"\b139\b",
        r"maximum symbols per date",
    ],
    "july10_123": [
        r"2026[-_/]?07[-_/]?10",
        r"\b123\b",
    ],
}

EXCLUDE_DIR_NAMES = {
    ".git",
    ".venv",
    "__pycache__",
    "node_modules",
}

# Avoid raw/canonical option authority and huge current-run chains.
EXCLUDE_PATH_FRAGMENTS = [
    "data/canonical",
    "source_normalized/options_data",
    "04_current_option_chain",
    "04_standalone_chain_loader_parity_pilot",
    "04_physical_surface_observation_materializer",
]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def should_skip(path: Path, repo: Path) -> bool:
    try:
        rel = path.relative_to(repo).as_posix().lower()
    except Exception:
        rel = path.as_posix().lower()

    if any(part.lower() in EXCLUDE_DIR_NAMES for part in path.parts):
        return True

    if any(fragment.lower() in rel for fragment in EXCLUDE_PATH_FRAGMENTS):
        return True

    return False


def file_allowed(path: Path, repo: Path) -> bool:
    if should_skip(path, repo):
        return False

    if path.suffix.lower() not in ALLOWED_SUFFIXES:
        return False

    try:
        size = path.stat().st_size
    except Exception:
        return False

    if size > MAX_FILE_BYTES:
        return False

    return True


def anchor_hits(text: str) -> dict[str, bool]:
    lower = text.lower()
    hits = {}

    for name, patterns in ANCHORS.items():
        # Each anchor definition is OR within the group except tuple anchors
        # that contain a semantic label + numeric value. We score each pattern
        # individually later, but mark group hit if all are present.
        hits[name] = all(
            re.search(pattern, lower, flags=re.IGNORECASE)
            for pattern in patterns
        )

    return hits


def individual_signal_hits(text: str) -> dict[str, bool]:
    lower = text.lower()

    signals = {
        "has_1282": bool(re.search(r"\b1282\b", lower)),
        "has_176": bool(re.search(r"\b176\b", lower)),
        "has_57": bool(re.search(r"\b57\b", lower)),
        "has_88": bool(re.search(r"\b88\b", lower)),
        "has_139": bool(re.search(r"\b139\b", lower)),
        "has_20260710": bool(
            re.search(r"2026[-_/]?07[-_/]?10", lower)
        ),
        "has_123": bool(re.search(r"\b123\b", lower)),
        "has_quote_dates_phrase": "quote dates" in lower
        or "quote_date" in lower,
        "has_unique_option_symbols_phrase": (
            "unique option symbols" in lower
        ),
        "has_minimum_symbols_phrase": (
            "minimum symbols per date" in lower
        ),
        "has_median_symbols_phrase": (
            "median symbols per date" in lower
        ),
        "has_maximum_symbols_phrase": (
            "maximum symbols per date" in lower
        ),
        "has_historical_option_universe_phrase": (
            "historical option universe coverage" in lower
        ),
    }
    return signals


def score_signals(signals: dict[str, bool]) -> int:
    score = 0

    weights = {
        "has_1282": 10,
        "has_quote_dates_phrase": 8,
        "has_historical_option_universe_phrase": 8,
        "has_176": 4,
        "has_unique_option_symbols_phrase": 4,
        "has_57": 2,
        "has_minimum_symbols_phrase": 3,
        "has_88": 2,
        "has_median_symbols_phrase": 3,
        "has_139": 2,
        "has_maximum_symbols_phrase": 3,
        "has_20260710": 5,
        "has_123": 2,
    }

    for key, weight in weights.items():
        if signals.get(key):
            score += weight

    return score


def matching_lines(text: str) -> list[dict[str, Any]]:
    rows = []

    patterns = [
        r"1282",
        r"quote dates",
        r"176",
        r"unique option symbols",
        r"minimum symbols per date",
        r"median symbols per date",
        r"maximum symbols per date",
        r"2026[-_/]?07[-_/]?10",
        r"\b123\b",
        r"historical option universe coverage",
    ]

    for i, line in enumerate(text.splitlines(), 1):
        lower = line.lower()
        if any(
            re.search(pattern, lower, flags=re.IGNORECASE)
            for pattern in patterns
        ):
            rows.append({
                "line": i,
                "text": line[:1000],
            })

    return rows[:200]


def extract_path_candidates(text: str, repo: Path) -> list[dict[str, Any]]:
    rows = []
    seen = set()

    # Windows paths under repo.
    win_patterns = [
        r"[A-Za-z]:\\[^\r\n\"']+",
        r"(?:artifacts|data|tools|workflow)\\[^\r\n\"']+",
    ]

    for pattern in win_patterns:
        for m in re.finditer(pattern, text):
            raw = m.group(0).strip().rstrip(".,;)")
            if raw in seen:
                continue
            seen.add(raw)

            p = Path(raw)
            if not p.is_absolute():
                p = repo / Path(raw.replace("\\", os.sep))

            rows.append({
                "raw": raw,
                "resolved": str(p),
                "exists": p.exists(),
                "is_file": p.is_file(),
                "is_dir": p.is_dir(),
            })

    # Posix-ish repo-relative paths.
    for m in re.finditer(
        r"(?:artifacts|data|tools|workflow)/[A-Za-z0-9_./\\-]+",
        text,
    ):
        raw = m.group(0).strip().rstrip(".,;)")
        if raw in seen:
            continue
        seen.add(raw)

        p = repo / raw
        rows.append({
            "raw": raw,
            "resolved": str(p),
            "exists": p.exists(),
            "is_file": p.is_file(),
            "is_dir": p.is_dir(),
        })

    return rows[:500]


def scan(repo: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    results = []
    counts = {
        "visited_files": 0,
        "allowed_files": 0,
        "skipped_large": 0,
        "skipped_suffix": 0,
        "skipped_path": 0,
        "read_errors": 0,
    }

    for root_name in SEARCH_ROOTS:
        root = repo / root_name
        if not root.exists():
            continue

        for dirpath, dirnames, filenames in os.walk(root):
            dirpath_p = Path(dirpath)

            dirnames[:] = [
                d for d in dirnames
                if d.lower() not in EXCLUDE_DIR_NAMES
                and not should_skip(dirpath_p / d, repo)
            ]

            for filename in filenames:
                path = dirpath_p / filename
                counts["visited_files"] += 1

                if should_skip(path, repo):
                    counts["skipped_path"] += 1
                    continue

                if path.suffix.lower() not in ALLOWED_SUFFIXES:
                    counts["skipped_suffix"] += 1
                    continue

                try:
                    size = path.stat().st_size
                except Exception:
                    counts["read_errors"] += 1
                    continue

                if size > MAX_FILE_BYTES:
                    counts["skipped_large"] += 1
                    continue

                counts["allowed_files"] += 1

                try:
                    text = path.read_text(
                        encoding="utf-8-sig",
                        errors="ignore",
                    )
                except Exception:
                    counts["read_errors"] += 1
                    continue

                signals = individual_signal_hits(text)
                score = score_signals(signals)

                # Require either the exact 1282 anchor or a strong semantic
                # cluster. This keeps noise bounded.
                if not (
                    signals["has_1282"]
                    or score >= 14
                ):
                    continue

                results.append({
                    "path": str(path),
                    "relative_path": str(path.relative_to(repo)),
                    "size_bytes": size,
                    "score": score,
                    "signals": signals,
                    "anchor_groups": anchor_hits(text),
                    "matching_lines": matching_lines(text),
                    "path_candidates": extract_path_candidates(text, repo),
                })

    results.sort(
        key=lambda x: (
            -x["score"],
            -int(x["signals"]["has_1282"]),
            x["relative_path"],
        )
    )

    return results[:MAX_MATCH_FILES], counts


def classify_candidate(rec: dict[str, Any]) -> str:
    sig = rec["signals"]

    if (
        sig["has_1282"]
        and sig["has_quote_dates_phrase"]
        and sig["has_176"]
        and sig["has_unique_option_symbols_phrase"]
    ):
        return "EXACT_HISTORICAL_COVERAGE_EVIDENCE"

    if (
        sig["has_1282"]
        and sig["has_quote_dates_phrase"]
    ):
        return "STRONG_1282_QUOTE_DATE_EVIDENCE"

    if sig["has_1282"]:
        return "NUMERIC_1282_REFERENCE"

    if rec["score"] >= 20:
        return "STRONG_SEMANTIC_CLUSTER"

    return "WEAK_CLUSTER"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    workflow = repo / WORKFLOW_STATUS_REL
    if not workflow.is_file():
        raise RuntimeError(f"missing workflow status: {workflow}")

    wf = read_json(workflow)
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    print("--- historical option calendar provenance locator v1.0.209 ---")
    print("purpose:                      locate prior 1,282-date evidence")
    print(f"search roots:                 {SEARCH_ROOTS}")
    print(f"allowed suffixes:             {sorted(ALLOWED_SUFFIXES)}")
    print(f"max file size:                {MAX_FILE_BYTES // (1024*1024)} MiB")
    print("canonical/raw option data:    EXCLUDED")
    print("current full chain files:     EXCLUDED")
    print("file contents parsed deeply:  NO")
    print()

    results, counts = scan(repo)

    for rec in results:
        rec["classification"] = classify_candidate(rec)

    exact = [
        x for x in results
        if x["classification"]
        == "EXACT_HISTORICAL_COVERAGE_EVIDENCE"
    ]
    strong = [
        x for x in results
        if x["classification"]
        in {
            "EXACT_HISTORICAL_COVERAGE_EVIDENCE",
            "STRONG_1282_QUOTE_DATE_EVIDENCE",
        }
    ]

    print("--- top matches ---")
    for i, rec in enumerate(results[:25], 1):
        print(
            f"{i}. score={rec['score']} "
            f"class={rec['classification']} "
            f"{rec['relative_path']}"
        )
        for line in rec["matching_lines"][:12]:
            print(
                f"   L{line['line']}: {line['text']}"
            )
    print()

    blockers = []
    warnings = []

    if not results:
        blockers.append(
            "no_historical_option_calendar_provenance_candidates_found"
        )

    if not strong:
        blockers.append(
            "no_candidate_contains_1282_quote_date_evidence"
        )

    if strong and not exact:
        warnings.append(
            "1282_quote_date_evidence_found_without_full_176_symbol_phrase_pair"
        )

    # Extract physically existing path references from the strongest candidates.
    referenced_existing = []
    seen_ref = set()

    for rec in strong[:25]:
        for candidate in rec["path_candidates"]:
            if candidate["exists"]:
                key = candidate["resolved"]
                if key not in seen_ref:
                    seen_ref.add(key)
                    referenced_existing.append({
                        "source_match": rec["relative_path"],
                        **candidate,
                    })

    ready = not blockers

    if ready:
        decision = "HISTORICAL_OPTION_CALENDAR_PROVENANCE_LOCATED"
        next_gate = "INSPECT_ONLY_LOCATED_1282_DATE_SOURCE_AND_EXTRACT_CALENDAR"
    else:
        decision = "HISTORICAL_OPTION_CALENDAR_PROVENANCE_LOCATOR_BLOCKED"
        next_gate = "LOCATE_PRIOR_HISTORICAL_COVERAGE_RUNNER_BY_COMMAND_TEXT"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_historical_option_calendar_provenance_locator_evidence"
        ),
        "runtime_version": VERSION,
        "scan_counts": counts,
        "result_count": len(results),
        "exact_evidence_count": len(exact),
        "strong_evidence_count": len(strong),
        "results": results,
        "referenced_existing_paths": referenced_existing,
        "excluded_path_fragments": EXCLUDE_PATH_FRAGMENTS,
        "max_file_bytes": MAX_FILE_BYTES,
        "raw_option_data_scanned": False,
    }
    evidence_path = (
        out_dir / "historical_option_calendar_provenance_locator_evidence_v1209.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_historical_option_calendar_provenance_locator_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "visited_files": counts["visited_files"],
        "allowed_small_text_files": counts["allowed_files"],
        "result_count": len(results),
        "exact_evidence_count": len(exact),
        "strong_evidence_count": len(strong),
        "top_matches": [
            {
                "relative_path": x["relative_path"],
                "score": x["score"],
                "classification": x["classification"],
            }
            for x in results[:20]
        ],
        "referenced_existing_path_count": len(referenced_existing),
        "referenced_existing_paths": referenced_existing[:100],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir / "historical_option_calendar_provenance_locator_summary_v1209.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"visited_files:                {counts['visited_files']}")
    print(f"allowed_small_text_files:     {counts['allowed_files']}")
    print(f"result_count:                 {len(results)}")
    print(f"exact_evidence_count:         {len(exact)}")
    print(f"strong_evidence_count:        {len(strong)}")
    print(
        f"referenced_existing_paths:    {len(referenced_existing)}"
    )
    for rec in results[:10]:
        print(
            f"  MATCH: {rec['classification']} "
            f"score={rec['score']} "
            f"{rec['relative_path']}"
        )
    for ref in referenced_existing[:20]:
        print(
            f"  REF: {ref['source_match']} -> "
            f"{ref['resolved']}"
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
