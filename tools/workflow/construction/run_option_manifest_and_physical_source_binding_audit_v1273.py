
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

VERSION = "1.0.273"

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_normalized/options_data/"
    "thetadata_option_normalized_authority_v1576"
)

CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)

PRODUCER_REL = Path(
    "tools/workflow/construction/"
    "run_exact_current_option_chain_materialization_v1120.py"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_option_manifest_and_physical_source_binding_audit_v1273"
)

TARGET_DAY = "2026-08-27"

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

PATHISH_SUFFIXES = (
    ".jsonl",
    ".ndjson",
    ".json",
    ".csv",
    ".parquet",
    ".sqlite",
    ".db",
    ".feather",
    ".arrow",
    ".pkl",
    ".pickle",
    ".gz",
    ".zip",
)

DATE_RE = re.compile(
    r"^(20\d{2})-([01]\d)-([0-3]\d)"
)


def disk_guard(repo: Path) -> dict[str, Any]:
    free = shutil.disk_usage(repo).free / (1024 ** 3)
    post = free - DISK_RESERVE_GIB

    rec = {
        "disk_free_gib": round(free, 3),
        "reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": round(post, 3),
        "hard_floor_gib": DISK_FLOOR_GIB,
    }

    if post < DISK_FLOOR_GIB:
        raise RuntimeError(
            f"disk safety floor failed: {post:.3f} GiB after reserve"
        )

    return rec


def read_symbols(path: Path) -> list[str]:
    symbols = set()

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue
            symbol = str(obj.get("symbol", "")).strip().upper()
            if symbol:
                symbols.add(symbol)

    return sorted(symbols)


def load_producer(path: Path) -> Any:
    name = "_signalforge_v1120_binding_audit_v1273"

    spec = importlib.util.spec_from_file_location(
        name,
        path,
    )

    if spec is None or spec.loader is None:
        raise RuntimeError(
            f"unable to import accepted producer: {path}"
        )

    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)

    if not callable(
        getattr(module, "merge_symbol", None)
    ):
        raise RuntimeError(
            "accepted producer has no merge_symbol"
        )

    if not hasattr(module, "DAY"):
        raise RuntimeError(
            "accepted producer has no DAY global binding"
        )

    return module


def parse_iso_day(value: Any) -> str | None:
    if value in (None, ""):
        return None

    if isinstance(value, datetime):
        return value.date().isoformat()

    if isinstance(value, date):
        return value.isoformat()

    if isinstance(value, (int, float)):
        return None

    s = str(value).strip()

    match = DATE_RE.match(s)

    if match:
        try:
            return date(
                int(match.group(1)),
                int(match.group(2)),
                int(match.group(3)),
            ).isoformat()
        except Exception:
            return None

    if re.match(r"^20\d{6}$", s):
        try:
            return date(
                int(s[0:4]),
                int(s[4:6]),
                int(s[6:8]),
            ).isoformat()
        except Exception:
            return None

    return None


def recursive_scalars(
    obj: Any,
    prefix: str = "$",
):
    if isinstance(obj, dict):
        for key, value in obj.items():
            child = f"{prefix}.{key}"
            yield from recursive_scalars(
                value,
                child,
            )
    elif isinstance(obj, list):
        for value in obj:
            yield from recursive_scalars(
                value,
                prefix + "[]",
            )
    else:
        yield prefix, obj


def looks_pathish(value: Any) -> bool:
    if not isinstance(value, str):
        return False

    s = value.strip()

    if not s:
        return False

    low = s.lower()

    if low.endswith(PATHISH_SUFFIXES):
        return True

    return (
        "\\" in s
        or "/" in s
    )


def resolve_path_candidate(
    repo: Path,
    authority: Path,
    raw: str,
) -> dict[str, Any]:
    text = raw.strip()

    candidates = []

    p = Path(text)

    if p.is_absolute():
        candidates.append(p)
    else:
        candidates.append(repo / p)
        candidates.append(authority / p)

    unique = []
    seen = set()

    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except Exception:
            resolved = candidate

        key = str(resolved).lower()

        if key in seen:
            continue

        seen.add(key)
        unique.append(resolved)

    existing = [
        path
        for path in unique
        if path.exists()
    ]

    return {
        "raw": text,
        "candidates": [
            str(path)
            for path in unique
        ],
        "existing": [
            str(path)
            for path in existing
        ],
    }


def manifest_inventory(
    repo: Path,
    authority: Path,
    expected_symbols: set[str],
) -> dict[str, Any]:
    files = sorted(
        path
        for path in authority.rglob("*.json")
        if path.is_file()
    )

    per_symbol_files: dict[str, int] = Counter()
    per_symbol_coverage: dict[str, list[str]] = defaultdict(list)
    coverage_counts = Counter()

    scalar_path_counts = Counter()
    date_scalar_path_counts = Counter()
    pathish_scalar_path_counts = Counter()
    existing_ref_path_counts = Counter()
    existing_ref_examples: dict[str, list[str]] = defaultdict(list)

    symbol_file_records = []
    non_symbol_files = []

    for path in files:
        try:
            obj = json.loads(
                path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            )
        except Exception as exc:
            non_symbol_files.append(
                {
                    "path": str(path),
                    "error": (
                        f"{type(exc).__name__}:{exc}"
                    ),
                }
            )
            continue

        symbol = None

        if isinstance(obj, dict):
            raw_symbol = obj.get("symbol")

            if raw_symbol not in (None, ""):
                candidate = str(
                    raw_symbol
                ).strip().upper()

                if candidate in expected_symbols:
                    symbol = candidate

        dates_found = []
        coverage_through = None
        path_refs = []

        if isinstance(obj, (dict, list)):
            for scalar_path, value in recursive_scalars(obj):
                scalar_path_counts[
                    scalar_path
                ] += 1

                day = parse_iso_day(
                    value
                )

                if day is not None:
                    dates_found.append(
                        {
                            "path": (
                                scalar_path
                            ),
                            "day": day,
                        }
                    )
                    date_scalar_path_counts[
                        scalar_path
                    ] += 1

                    if (
                        scalar_path
                        == "$.incremental_build.coverage_through"
                    ):
                        coverage_through = day

                if looks_pathish(
                    value
                ):
                    pathish_scalar_path_counts[
                        scalar_path
                    ] += 1

                    resolved = (
                        resolve_path_candidate(
                            repo,
                            authority,
                            str(value),
                        )
                    )

                    path_refs.append(
                        {
                            "path": (
                                scalar_path
                            ),
                            **resolved,
                        }
                    )

                    for existing in (
                        resolved[
                            "existing"
                        ]
                    ):
                        existing_ref_path_counts[
                            scalar_path
                        ] += 1

                        if (
                            len(
                                existing_ref_examples[
                                    scalar_path
                                ]
                            )
                            < 10
                        ):
                            existing_ref_examples[
                                scalar_path
                            ].append(
                                existing
                            )

        if symbol is None:
            non_symbol_files.append(
                {
                    "path": str(path),
                    "top_level_type": (
                        type(obj).__name__
                    ),
                    "top_level_keys": (
                        sorted(
                            str(key)
                            for key in obj.keys()
                        )[:50]
                        if isinstance(
                            obj,
                            dict,
                        )
                        else None
                    ),
                    "dates_found": (
                        dates_found[:20]
                    ),
                }
            )
            continue

        per_symbol_files[
            symbol
        ] += 1

        if coverage_through is not None:
            per_symbol_coverage[
                symbol
            ].append(
                coverage_through
            )
            coverage_counts[
                coverage_through
            ] += 1

        if len(symbol_file_records) < 100:
            symbol_file_records.append(
                {
                    "path": str(path),
                    "symbol": symbol,
                    "coverage_through": (
                        coverage_through
                    ),
                    "dates_found": (
                        dates_found[:30]
                    ),
                    "path_refs": (
                        path_refs[:30]
                    ),
                    "top_level_keys": (
                        sorted(
                            str(key)
                            for key in obj.keys()
                        )[:50]
                        if isinstance(
                            obj,
                            dict,
                        )
                        else None
                    ),
                }
            )

    latest_by_symbol = {}

    for symbol in sorted(
        expected_symbols
    ):
        values = sorted(
            set(
                per_symbol_coverage.get(
                    symbol,
                    []
                )
            )
        )

        latest_by_symbol[
            symbol
        ] = (
            values[-1]
            if values
            else None
        )

    symbols_reaching_target = [
        symbol
        for symbol, day
        in latest_by_symbol.items()
        if (
            day is not None
            and day >= TARGET_DAY
        )
    ]

    symbols_not_reaching_target = [
        symbol
        for symbol in sorted(
            expected_symbols
        )
        if symbol
        not in set(
            symbols_reaching_target
        )
    ]

    file_counts = [
        per_symbol_files.get(
            symbol,
            0,
        )
        for symbol in sorted(
            expected_symbols
        )
    ]

    unique_coverage_counts = [
        len(
            set(
                per_symbol_coverage.get(
                    symbol,
                    []
                )
            )
        )
        for symbol in sorted(
            expected_symbols
        )
    ]

    return {
        "authority_json_file_count": (
            len(files)
        ),
        "symbol_manifest_file_count": (
            sum(
                per_symbol_files.values()
            )
        ),
        "non_symbol_or_error_file_count": (
            len(
                non_symbol_files
            )
        ),
        "per_symbol_manifest_count": {
            "minimum": min(
                file_counts
            ),
            "median": statistics.median(
                file_counts
            ),
            "maximum": max(
                file_counts
            ),
            "distribution": dict(
                Counter(
                    file_counts
                )
            ),
        },
        "per_symbol_unique_coverage_date_count": {
            "minimum": min(
                unique_coverage_counts
            ),
            "median": statistics.median(
                unique_coverage_counts
            ),
            "maximum": max(
                unique_coverage_counts
            ),
            "distribution": dict(
                Counter(
                    unique_coverage_counts
                )
            ),
        },
        "latest_coverage_through_by_symbol": (
            latest_by_symbol
        ),
        "symbols_reaching_2026_08_27_count": (
            len(
                symbols_reaching_target
            )
        ),
        "symbols_reaching_2026_08_27": (
            symbols_reaching_target
        ),
        "symbols_not_reaching_2026_08_27_count": (
            len(
                symbols_not_reaching_target
            )
        ),
        "symbols_not_reaching_2026_08_27": (
            symbols_not_reaching_target
        ),
        "coverage_through_value_counts": (
            dict(
                sorted(
                    coverage_counts.items()
                )
            )
        ),
        "top_scalar_paths": (
            scalar_path_counts.most_common(
                100
            )
        ),
        "top_date_scalar_paths": (
            date_scalar_path_counts.most_common(
                100
            )
        ),
        "top_pathish_scalar_paths": (
            pathish_scalar_path_counts.most_common(
                100
            )
        ),
        "existing_referenced_path_counts": (
            existing_ref_path_counts.most_common(
                100
            )
        ),
        "existing_referenced_path_examples": (
            dict(
                existing_ref_examples
            )
        ),
        "sample_symbol_manifest_records": (
            symbol_file_records
        ),
        "sample_non_symbol_files": (
            non_symbol_files[:20]
        ),
    }


class FileAccessTracer:
    def __init__(
        self,
        repo: Path,
    ) -> None:
        self.repo = repo
        self.active = False
        self.current_label = None
        self.records: dict[
            str,
            set[str],
        ] = defaultdict(set)
        self.events = Counter()

        sys.addaudithook(
            self._hook
        )

    def _record_path(
        self,
        value: Any,
    ) -> None:
        if not self.active:
            return

        if value is None:
            return

        try:
            path = Path(
                os.fspath(
                    value
                )
            )
        except Exception:
            return

        if not path.is_absolute():
            path = (
                Path.cwd()
                / path
            )

        try:
            resolved = path.resolve()
        except Exception:
            resolved = path

        self.records[
            self.current_label
        ].add(
            str(
                resolved
            )
        )

    def _hook(
        self,
        event: str,
        args: tuple[Any, ...],
    ) -> None:
        if not self.active:
            return

        self.events[
            event
        ] += 1

        if event == "open":
            if args:
                self._record_path(
                    args[0]
                )

        elif event in {
            "os.listdir",
            "os.scandir",
            "os.stat",
        }:
            if args:
                self._record_path(
                    args[0]
                )

        elif event == "sqlite3.connect":
            if args:
                self._record_path(
                    args[0]
                )

    def begin(
        self,
        label: str,
    ) -> None:
        self.current_label = (
            label
        )
        self.active = True

    def end(self) -> None:
        self.active = False
        self.current_label = None


def choose_trace_symbols(
    symbols: list[str],
) -> list[str]:
    preferred = [
        "SPY",
        "QQQ",
        "AAPL",
    ]

    chosen = [
        symbol
        for symbol in preferred
        if symbol in set(
            symbols
        )
    ]

    for symbol in (
        symbols[0],
        symbols[
            len(symbols) // 2
        ],
        symbols[-1],
    ):
        if (
            symbol not in chosen
            and len(chosen) < 3
        ):
            chosen.append(
                symbol
            )

    return chosen[:3]


def classify_trace_paths(
    repo: Path,
    paths: list[str],
) -> dict[str, Any]:
    records = []
    parent_counts = Counter()
    suffix_counts = Counter()

    repo_resolved = repo.resolve()

    for raw in sorted(
        set(paths)
    ):
        path = Path(raw)

        exists = path.exists()
        is_file = path.is_file()
        is_dir = path.is_dir()

        try:
            relative = str(
                path.resolve().relative_to(
                    repo_resolved
                )
            )
            inside_repo = True
        except Exception:
            relative = None
            inside_repo = False

        if (
            inside_repo
            and relative is not None
        ):
            parts = Path(
                relative
            ).parts

            parent_key = (
                str(
                    Path(
                        *parts[:min(
                            len(parts),
                            5,
                        )]
                    )
                )
                if parts
                else "."
            )

            parent_counts[
                parent_key
            ] += 1

        suffix_counts[
            path.suffix.lower()
            or "<none>"
        ] += 1

        records.append(
            {
                "path": raw,
                "exists": exists,
                "is_file": is_file,
                "is_dir": is_dir,
                "inside_repo": inside_repo,
                "relative_to_repo": (
                    relative
                ),
                "size_bytes": (
                    path.stat().st_size
                    if (
                        exists
                        and is_file
                    )
                    else None
                ),
            }
        )

    data_records = [
        rec
        for rec in records
        if (
            rec[
                "inside_repo"
            ]
            and rec[
                "relative_to_repo"
            ]
            is not None
            and (
                str(
                    rec[
                        "relative_to_repo"
                    ]
                ).lower().startswith(
                    "data\\"
                )
                or str(
                    rec[
                        "relative_to_repo"
                    ]
                ).lower().startswith(
                    "data/"
                )
                or str(
                    rec[
                        "relative_to_repo"
                    ]
                ).lower().startswith(
                    "artifacts\\"
                )
                or str(
                    rec[
                        "relative_to_repo"
                    ]
                ).lower().startswith(
                    "artifacts/"
                )
            )
        )
    ]

    # Exclude the known output temp/final roots when focusing on input evidence.
    likely_inputs = []

    for rec in data_records:
        rel = str(
            rec[
                "relative_to_repo"
            ]
        ).lower()

        if (
            "04_current_option_chain"
            in rel
        ):
            continue

        likely_inputs.append(
            rec
        )

    return {
        "all_records": (
            records
        ),
        "likely_data_or_artifact_inputs": (
            likely_inputs
        ),
        "top_repo_parent_prefixes": (
            parent_counts.most_common(
                50
            )
        ),
        "suffix_counts": dict(
            suffix_counts
        ),
    }


def producer_trace(
    repo: Path,
    producer_path: Path,
    symbols: list[str],
) -> dict[str, Any]:
    producer = load_producer(
        producer_path
    )

    producer.DAY = TARGET_DAY

    tracer = FileAccessTracer(
        repo
    )

    trace_symbols = choose_trace_symbols(
        symbols
    )

    run_records = []

    for symbol in trace_symbols:
        label = (
            f"{TARGET_DAY}|{symbol}"
        )

        t0 = time.perf_counter()

        tracer.begin(
            label
        )

        try:
            rows = producer.merge_symbol(
                str(repo),
                symbol,
            )
            error = None
        except Exception as exc:
            rows = []
            error = (
                f"{type(exc).__name__}:{exc}"
            )
        finally:
            tracer.end()

        elapsed = (
            time.perf_counter()
            - t0
        )

        trace_paths = sorted(
            tracer.records.get(
                label,
                set(),
            )
        )

        classified = classify_trace_paths(
            repo,
            trace_paths,
        )

        run_records.append(
            {
                "decision_date": TARGET_DAY,
                "symbol": symbol,
                "row_count": (
                    len(rows)
                    if rows is not None
                    else 0
                ),
                "elapsed_seconds": (
                    elapsed
                ),
                "error": (
                    error
                ),
                "trace_path_count": (
                    len(
                        trace_paths
                    )
                ),
                "trace": (
                    classified
                ),
            }
        )

    union_paths = sorted(
        set(
            path
            for paths
            in tracer.records.values()
            for path in paths
        )
    )

    union_classified = (
        classify_trace_paths(
            repo,
            union_paths,
        )
    )

    return {
        "trace_symbols": (
            trace_symbols
        ),
        "run_records": (
            run_records
        ),
        "audit_event_counts": dict(
            tracer.events
        ),
        "union_trace": (
            union_classified
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--repo",
        required=True,
    )

    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    authority = (
        repo
        / AUTHORITY_REL
    )
    current_chain = (
        repo
        / CURRENT_CHAIN_REL
    )
    producer_path = (
        repo
        / PRODUCER_REL
    )

    for label, path, kind in (
        (
            "normalized authority",
            authority,
            "dir",
        ),
        (
            "accepted Aug27 chain",
            current_chain,
            "file",
        ),
        (
            "accepted v1.0.120 producer",
            producer_path,
            "file",
        ),
    ):
        okay = (
            path.is_dir()
            if kind == "dir"
            else path.is_file()
        )

        if not okay:
            raise RuntimeError(
                f"missing {label}: {path}"
            )

    disk_start = disk_guard(
        repo
    )

    symbols = read_symbols(
        current_chain
    )

    if len(symbols) != 193:
        raise RuntimeError(
            f"accepted Aug27 universe is not 193 symbols: {len(symbols)}"
        )

    expected_symbols = set(
        symbols
    )

    out_dir = (
        repo
        / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print(
        "--- option manifest + physical source binding audit v1.0.273 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"manifest authority:           {authority}"
    )
    print(
        f"accepted producer:            {producer_path}"
    )
    print(
        f"accepted Aug27 chain:         {current_chain}"
    )
    print(
        f"accepted symbol universe:     {len(symbols)}"
    )
    print(
        f"trace decision date:          {TARGET_DAY}"
    )
    print(
        "full chain calendar scan:     NO"
    )
    print(
        "source mutation:              NO"
    )
    print()

    print(
        "--- manifest inventory ---",
        flush=True,
    )

    t0 = time.perf_counter()

    manifest = manifest_inventory(
        repo,
        authority,
        expected_symbols,
    )

    manifest_seconds = (
        time.perf_counter()
        - t0
    )

    print(
        f"authority JSON files:         "
        f"{manifest['authority_json_file_count']}"
    )
    print(
        f"symbol manifests:             "
        f"{manifest['symbol_manifest_file_count']}"
    )
    print(
        f"manifests/symbol min-med-max: "
        f"{manifest['per_symbol_manifest_count']['minimum']} / "
        f"{manifest['per_symbol_manifest_count']['median']} / "
        f"{manifest['per_symbol_manifest_count']['maximum']}"
    )
    print(
        f"coverage dates/symbol min-med-max: "
        f"{manifest['per_symbol_unique_coverage_date_count']['minimum']} / "
        f"{manifest['per_symbol_unique_coverage_date_count']['median']} / "
        f"{manifest['per_symbol_unique_coverage_date_count']['maximum']}"
    )
    print(
        f"symbols latest >= Aug27:      "
        f"{manifest['symbols_reaching_2026_08_27_count']}/193"
    )
    print(
        f"symbols latest < Aug27:       "
        f"{manifest['symbols_not_reaching_2026_08_27_count']}"
    )
    print(
        f"manifest inventory seconds:   "
        f"{manifest_seconds:.3f}"
    )
    print()

    print(
        "--- accepted producer physical-file trace ---",
        flush=True,
    )

    t1 = time.perf_counter()

    trace = producer_trace(
        repo,
        producer_path,
        symbols,
    )

    trace_seconds = (
        time.perf_counter()
        - t1
    )

    for rec in trace[
        "run_records"
    ]:
        likely = rec[
            "trace"
        ][
            "likely_data_or_artifact_inputs"
        ]

        print(
            f"{rec['symbol']}: "
            f"rows={rec['row_count']} "
            f"trace_paths={rec['trace_path_count']} "
            f"likely_inputs={len(likely)} "
            f"elapsed={rec['elapsed_seconds']:.3f}s "
            f"error={rec['error']}",
            flush=True,
        )

    union_inputs = trace[
        "union_trace"
    ][
        "likely_data_or_artifact_inputs"
    ]

    print(
        f"trace union likely input paths: "
        f"{len(union_inputs)}"
    )
    print(
        f"producer trace seconds:       "
        f"{trace_seconds:.3f}"
    )

    disk_end = disk_guard(
        repo
    )

    blockers = []

    if (
        manifest[
            "symbol_manifest_file_count"
        ]
        != 12738
    ):
        blockers.append(
            "symbol_manifest_count_not_expected_12738:"
            f"{manifest['symbol_manifest_file_count']}"
        )

    if (
        manifest[
            "symbols_reaching_2026_08_27_count"
        ]
        != 193
    ):
        blockers.append(
            "not_all_193_symbols_manifest_coverage_reaches_aug27:"
            f"{manifest['symbols_reaching_2026_08_27_count']}"
        )

    trace_errors = [
        rec
        for rec in trace[
            "run_records"
        ]
        if rec[
            "error"
        ]
        is not None
    ]

    if trace_errors:
        blockers.append(
            f"producer_trace_errors:{len(trace_errors)}"
        )

    zero_trace_rows = [
        rec[
            "symbol"
        ]
        for rec in trace[
            "run_records"
        ]
        if rec[
            "row_count"
        ]
        <= 0
    ]

    if zero_trace_rows:
        blockers.append(
            "accepted_aug27_trace_symbols_returned_zero_rows:"
            f"{zero_trace_rows}"
        )

    if not union_inputs:
        blockers.append(
            "producer_trace_did_not_bind_any_repo_data_or_artifact_input_paths"
        )

    # This audit intentionally does not claim day-by-day continuity merely
    # from coverage_through. It authorizes the next direct physical-source
    # continuity check when the source binding is captured.
    source_binding_ready = (
        not trace_errors
        and not zero_trace_rows
        and bool(
            union_inputs
        )
    )

    manifest_aug27_ready = (
        manifest[
            "symbols_reaching_2026_08_27_count"
        ]
        == 193
    )

    if (
        source_binding_ready
        and manifest_aug27_ready
    ):
        ready = True
        decision = (
            "AUG27_MANIFEST_COVERAGE_AND_ACCEPTED_PRODUCER_PHYSICAL_SOURCE_BINDING_PROVEN"
        )
        conclusion = (
            "All 193 accepted symbols have manifest coverage through at least "
            "2026-08-27, and the accepted v1.0.120 producer successfully "
            "materializes representative Aug27 chains while exposing its actual "
            "repo input paths. The 12,742-file authority is a manifest layer. "
            "Use the traced physical inputs for the final day-by-day July16-Aug27 "
            "continuity check; do not scan the manifest layer again."
        )
        next_gate = (
            "RUN_DIRECT_CONTINUITY_CHECK_ON_TRACED_PHYSICAL_OPTION_INPUTS"
        )
    else:
        ready = False
        decision = (
            "OPTION_MANIFEST_OR_ACCEPTED_PRODUCER_PHYSICAL_SOURCE_BINDING_BLOCKED"
        )
        conclusion = (
            "The audit has separated manifest coverage from physical loader "
            "inputs. Reconcile only the reported manifest coverage or producer "
            "trace blocker before attempting another continuity scan."
        )
        next_gate = (
            "RECONCILE_ONLY_MANIFEST_OR_PRODUCER_SOURCE_BINDING_BLOCKERS"
        )

    summary = {
        "artifact_type": (
            "signalforge_option_manifest_and_physical_source_binding_audit_summary"
        ),
        "runtime_version": (
            VERSION
        ),
        "is_ready": (
            ready
        ),
        "decision": (
            decision
        ),
        "manifest_aug27_ready": (
            manifest_aug27_ready
        ),
        "physical_source_binding_ready": (
            source_binding_ready
        ),
        "authority_root": str(
            authority
        ),
        "accepted_producer": str(
            producer_path
        ),
        "accepted_aug27_chain": str(
            current_chain
        ),
        "expected_symbol_count": len(
            symbols
        ),
        "manifest": {
            "authority_json_file_count": (
                manifest[
                    "authority_json_file_count"
                ]
            ),
            "symbol_manifest_file_count": (
                manifest[
                    "symbol_manifest_file_count"
                ]
            ),
            "per_symbol_manifest_count": (
                manifest[
                    "per_symbol_manifest_count"
                ]
            ),
            "per_symbol_unique_coverage_date_count": (
                manifest[
                    "per_symbol_unique_coverage_date_count"
                ]
            ),
            "symbols_reaching_2026_08_27_count": (
                manifest[
                    "symbols_reaching_2026_08_27_count"
                ]
            ),
            "symbols_not_reaching_2026_08_27_count": (
                manifest[
                    "symbols_not_reaching_2026_08_27_count"
                ]
            ),
            "symbols_not_reaching_2026_08_27": (
                manifest[
                    "symbols_not_reaching_2026_08_27"
                ]
            ),
            "coverage_through_value_counts": (
                manifest[
                    "coverage_through_value_counts"
                ]
            ),
            "existing_referenced_path_counts": (
                manifest[
                    "existing_referenced_path_counts"
                ]
            ),
        },
        "producer_trace": {
            "trace_symbols": (
                trace[
                    "trace_symbols"
                ]
            ),
            "run_compact": [
                {
                    "symbol": (
                        rec[
                            "symbol"
                        ]
                    ),
                    "row_count": (
                        rec[
                            "row_count"
                        ]
                    ),
                    "elapsed_seconds": (
                        rec[
                            "elapsed_seconds"
                        ]
                    ),
                    "error": (
                        rec[
                            "error"
                        ]
                    ),
                    "trace_path_count": (
                        rec[
                            "trace_path_count"
                        ]
                    ),
                    "likely_input_count": len(
                        rec[
                            "trace"
                        ][
                            "likely_data_or_artifact_inputs"
                        ]
                    ),
                }
                for rec in trace[
                    "run_records"
                ]
            ],
            "union_likely_input_count": (
                len(
                    union_inputs
                )
            ),
            "union_top_repo_parent_prefixes": (
                trace[
                    "union_trace"
                ][
                    "top_repo_parent_prefixes"
                ]
            ),
            "union_suffix_counts": (
                trace[
                    "union_trace"
                ][
                    "suffix_counts"
                ]
            ),
        },
        "manifest_inventory_seconds": (
            manifest_seconds
        ),
        "producer_trace_seconds": (
            trace_seconds
        ),
        "blocker_count": len(
            blockers
        ),
        "blockers": (
            blockers
        ),
        "source_mutation": False,
        "conclusion": (
            conclusion
        ),
        "next_gate": (
            next_gate
        ),
        "disk_start": (
            disk_start
        ),
        "disk_end": (
            disk_end
        ),
    }

    evidence = {
        **summary,
        "manifest_full": (
            manifest
        ),
        "producer_trace_full": (
            trace
        ),
    }

    summary_path = (
        out_dir
        / "option_manifest_and_physical_source_binding_audit_summary_v1273.json"
    )
    evidence_path = (
        out_dir
        / "option_manifest_and_physical_source_binding_audit_evidence_v1273.json"
    )

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    evidence_path.write_text(
        json.dumps(
            evidence,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    print()
    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     {ready}"
    )
    print(
        f"decision:                     {decision}"
    )
    print(
        f"authority_json_file_count:    "
        f"{manifest['authority_json_file_count']}"
    )
    print(
        f"symbol_manifest_file_count:   "
        f"{manifest['symbol_manifest_file_count']}"
    )
    print(
        "manifest_count_per_symbol:    "
        f"{manifest['per_symbol_manifest_count']}"
    )
    print(
        "coverage_dates_per_symbol:    "
        f"{manifest['per_symbol_unique_coverage_date_count']}"
    )
    print(
        f"symbols_manifest_to_aug27:    "
        f"{manifest['symbols_reaching_2026_08_27_count']}/193"
    )
    print(
        f"symbols_manifest_short_aug27: "
        f"{manifest['symbols_not_reaching_2026_08_27']}"
    )
    print(
        f"trace_symbols:                "
        f"{trace['trace_symbols']}"
    )

    for rec in trace[
        "run_records"
    ]:
        print(
            f"trace {rec['symbol']}: "
            f"rows={rec['row_count']} "
            f"likely_inputs="
            f"{len(rec['trace']['likely_data_or_artifact_inputs'])} "
            f"error={rec['error']}"
        )

    print(
        f"union_likely_input_count:     "
        f"{len(union_inputs)}"
    )
    print(
        "union_top_repo_parents:       "
        f"{trace['union_trace']['top_repo_parent_prefixes'][:15]}"
    )
    print(
        "union_suffix_counts:          "
        f"{trace['union_trace']['suffix_counts']}"
    )

    print(
        "--- traced likely physical inputs (sample) ---"
    )

    for rec in union_inputs[:40]:
        print(
            f"  {rec['relative_to_repo']} "
            f"size={rec['size_bytes']}"
        )

    print(
        f"blocker_count:                {len(blockers)}"
    )

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"conclusion:                   {conclusion}"
    )
    print(
        f"next_gate:                    {next_gate}"
    )
    print(
        f"evidence:                     {evidence_path}"
    )
    print(
        f"summary:                      {summary_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
