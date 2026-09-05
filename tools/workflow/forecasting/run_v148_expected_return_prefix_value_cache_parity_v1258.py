
from __future__ import annotations

import argparse
import bisect
import hashlib
import importlib
import json
import math
import shutil
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.258"

V1257_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_sparse_wide_materialization_contract_reconciliation_v1257/"
    "v148_sparse_wide_materialization_contract_reconciliation_summary_v1257.json"
)
V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_expected_return_prefix_value_cache_parity_v1258"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"

TARGET = "expected_return"

QUERY_FRACTIONS = (
    0.05,
    0.25,
    0.50,
    0.75,
    0.95,
)
REPEAT_LATE_QUERIES = 5

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def disk_guard(repo: Path, phase: str) -> dict[str, Any]:
    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    post_reserve = free_gib - DISK_RESERVE_GIB

    rec = {
        "phase": phase,
        "disk_free_gib": round(free_gib, 3),
        "reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": round(post_reserve, 3),
        "hard_floor_gib": DISK_FLOOR_GIB,
    }

    print(json.dumps(rec), flush=True)

    if post_reserve < DISK_FLOOR_GIB:
        raise RuntimeError(
            f"disk safety floor failed at {phase}: "
            f"{post_reserve:.3f} GiB after reserve"
        )

    return rec


def stable_value_digest(values: list[Any]) -> str:
    h = hashlib.sha256()

    for value in values:
        # repr(float) preserves the exact persisted Python float identity
        # sufficiently for same-runtime parity diagnostics, while list ==
        # remains the authoritative exact equality check.
        h.update(repr(value).encode("utf-8"))
        h.update(b"\n")

    return h.hexdigest()


def original_expected_return_values(
    store: Any,
    key: Any,
    as_of: Any,
) -> list[Any]:
    return [
        row.values[TARGET]
        for row in store._completed(
            "global",
            key,
            as_of,
        )
        if row.values[TARGET] is not None
    ]


class ExpectedReturnPrefixValueCache:
    """
    Bounded current-prefix cache for the exact global expected_return list.

    Build once from accepted global HistoryRow order:
        nonnull_target_dates[key]
        nonnull_values[key]

    Query:
        stop = bisect_left(nonnull_target_dates[key], as_of)

    For a new stop:
        build ONE exact list(values[:stop])
        replace that key's previous cached prefix

    For repeated same-date calls:
        return the already-built exact list object in O(1)

    Memory is bounded to one current prefix list per global key. Historical
    prefixes are not accumulated.
    """

    def __init__(self, store: Any):
        self.store = store

        self.dates: dict[Any, list[Any]] = {}
        self.values: dict[Any, list[Any]] = {}

        self.current_stop: dict[Any, int] = {}
        self.current_prefix: dict[Any, list[Any]] = {}

        self.rows_scanned = 0
        self.nonnull_values = 0
        self.monotone_failures = 0

        self.query_count = 0
        self.cache_hit_count = 0
        self.cache_miss_count = 0
        self.prefix_values_copied = 0

        start = time.perf_counter()

        for key, rows in store._global.items():
            dates = []
            values = []

            last_dt = None

            for row in rows:
                self.rows_scanned += 1

                if (
                    last_dt is not None
                    and row.target_dt < last_dt
                ):
                    self.monotone_failures += 1

                last_dt = row.target_dt

                value = row.values.get(
                    TARGET
                )

                if value is None:
                    continue

                dates.append(
                    row.target_dt
                )
                values.append(
                    value
                )
                self.nonnull_values += 1

            self.dates[key] = dates
            self.values[key] = values

        self.build_seconds = (
            time.perf_counter() - start
        )

    def get(
        self,
        key: Any,
        as_of: Any,
    ) -> list[Any]:
        self.query_count += 1

        dates = self.dates.get(
            key,
            [],
        )
        values = self.values.get(
            key,
            [],
        )

        stop = bisect.bisect_left(
            dates,
            as_of,
        )

        if (
            self.current_stop.get(key)
            == stop
            and key in self.current_prefix
        ):
            self.cache_hit_count += 1
            return self.current_prefix[
                key
            ]

        self.cache_miss_count += 1

        prefix = list(
            values[:stop]
        )
        self.prefix_values_copied += stop

        self.current_stop[key] = stop
        self.current_prefix[key] = prefix

        return prefix


def choose_queries(
    target_dates: list[Any],
) -> list[Any]:
    if not target_dates:
        return []

    n = len(
        target_dates
    )
    out = []

    for fraction in QUERY_FRACTIONS:
        idx = int(
            round(
                (n - 1)
                * fraction
            )
        )
        idx = min(
            max(
                idx,
                0,
            ),
            n - 1,
        )

        as_of = target_dates[
            idx
        ]

        if as_of not in out:
            out.append(
                as_of
            )

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    required = {
        "v1257_summary": repo / V1257_SUMMARY_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    workflow = read_json(
        required["workflow"]
    )

    if (
        workflow.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    s1257 = read_json(
        required["v1257_summary"]
    )

    if (
        s1257.get("decision")
        != "REQUIRED_DATE_SET_AND_SPARSE_WIDE_MATERIALIZATION_DESIGN_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.257 sparse-wide materialization design is not proven"
        )

    if (
        s1257.get(
            "expected_return_hotpath_strategy_classes"
        )
        != ["general_list_consumer"]
    ):
        raise RuntimeError(
            "v1.0.257 expected_return hotpath is not exact general_list_consumer"
        )

    ev1229 = read_json(
        required["v1229_evidence"]
    )
    history = Path(
        ev1229["history"]
    )

    if not history.is_file():
        raise RuntimeError(
            f"Forecast history missing: {history}"
        )

    disk_events = [
        disk_guard(
            repo,
            "v1258_start",
        )
    ]

    src_root = str(
        repo / "src"
    )

    if src_root not in sys.path:
        sys.path.insert(
            0,
            src_root,
        )

    core = importlib.import_module(
        CORE_MODULE
    )
    HistoryStore = getattr(
        core,
        HISTORY_CLASS_NAME,
        None,
    )

    if HistoryStore is None:
        raise RuntimeError(
            f"{HISTORY_CLASS_NAME} missing from {CORE_MODULE}"
        )

    print(
        "--- v1.4.8 expected_return prefix-value cache parity v1.0.258 ---"
    )
    print(
        f"history:                      {history}"
    )
    print(
        f"history bytes:                {history.stat().st_size}"
    )
    print(
        "Forecast replay:              NO"
    )
    print(
        "model load:                   NO"
    )
    print(
        "source mutation:              NO"
    )
    print(
        "history physical load target: 1"
    )
    print()

    print(
        "--- one-time Forecast history load ---",
        flush=True,
    )

    t0 = time.perf_counter()
    store = HistoryStore.from_jsonl(
        history
    )
    history_load_seconds = (
        time.perf_counter()
        - t0
    )

    print(
        f"history load seconds:         "
        f"{history_load_seconds:.3f}",
        flush=True,
    )
    print()

    print(
        "--- build global expected_return prefix-value cache ---",
        flush=True,
    )

    cache = ExpectedReturnPrefixValueCache(
        store
    )

    print(
        f"global key count:             "
        f"{len(cache.values)}"
    )
    print(
        f"cache build seconds:          "
        f"{cache.build_seconds:.3f}"
    )
    print(
        f"global rows scanned once:     "
        f"{cache.rows_scanned}"
    )
    print(
        f"nonnull expected_return:      "
        f"{cache.nonnull_values}"
    )
    print(
        f"monotone failures:            "
        f"{cache.monotone_failures}"
    )
    print()

    blockers = []
    warnings = []

    if len(
        cache.values
    ) == 0:
        blockers.append(
            "zero_global_history_keys"
        )

    if cache.monotone_failures != 0:
        blockers.append(
            "global_history_target_dates_not_monotone:"
            f"{cache.monotone_failures}"
        )

    parity_records = []
    mismatch_count = 0

    original_total = 0.0
    cache_miss_total = 0.0

    print(
        "--- bounded prefix parity queries ---"
    )

    for key in sorted(
        cache.values,
        key=lambda x: repr(x),
    ):
        target_dates = store._target_keys.get(
            (
                "global",
                key,
            ),
            [],
        )

        queries = choose_queries(
            list(
                target_dates
            )
        )

        for as_of in queries:
            t1 = time.perf_counter()
            original = original_expected_return_values(
                store,
                key,
                as_of,
            )
            original_seconds = (
                time.perf_counter()
                - t1
            )

            # Force a cache miss for bounded parity timing at each new as_of.
            cache.current_stop.pop(
                key,
                None,
            )
            cache.current_prefix.pop(
                key,
                None,
            )

            t2 = time.perf_counter()
            cached = cache.get(
                key,
                as_of,
            )
            cached_seconds = (
                time.perf_counter()
                - t2
            )

            equal = (
                original == cached
            )

            original_total += (
                original_seconds
            )
            cache_miss_total += (
                cached_seconds
            )

            rec = {
                "key_repr": repr(key),
                "as_of": str(as_of),
                "original_count": len(
                    original
                ),
                "cached_count": len(
                    cached
                ),
                "exact_list_equality": equal,
                "original_digest": (
                    stable_value_digest(
                        original
                    )
                ),
                "cached_digest": (
                    stable_value_digest(
                        cached
                    )
                ),
                "original_seconds": (
                    original_seconds
                ),
                "cache_miss_seconds": (
                    cached_seconds
                ),
            }
            parity_records.append(
                rec
            )

            if not equal:
                mismatch_count += 1

    print(
        f"bounded parity queries:       "
        f"{len(parity_records)}"
    )
    print(
        f"bounded mismatches:           "
        f"{mismatch_count}"
    )
    print()

    # Repeated late-query benchmark: this is the physically important case
    # for a Forecast decision date, because the same global expected_return
    # list is requested repeatedly across many symbol/horizon forecast rows.
    repeated_records = []

    print(
        "--- repeated late-query cache-hit benchmark ---"
    )

    for key in sorted(
        cache.values,
        key=lambda x: repr(x),
    ):
        target_dates = list(
            store._target_keys.get(
                (
                    "global",
                    key,
                ),
                [],
            )
        )

        if not target_dates:
            continue

        as_of = target_dates[
            int(
                round(
                    (len(target_dates) - 1)
                    * 0.95
                )
            )
        ]

        # Prime once.
        cache.current_stop.pop(
            key,
            None,
        )
        cache.current_prefix.pop(
            key,
            None,
        )

        primed = cache.get(
            key,
            as_of,
        )

        original_elapsed = 0.0
        cache_hit_elapsed = 0.0
        parity = True

        for _ in range(
            REPEAT_LATE_QUERIES
        ):
            t1 = time.perf_counter()
            original = original_expected_return_values(
                store,
                key,
                as_of,
            )
            original_elapsed += (
                time.perf_counter()
                - t1
            )

            t2 = time.perf_counter()
            cached = cache.get(
                key,
                as_of,
            )
            cache_hit_elapsed += (
                time.perf_counter()
                - t2
            )

            if (
                original != cached
                or cached is not primed
            ):
                parity = False

        speedup = (
            original_elapsed
            / cache_hit_elapsed
            if cache_hit_elapsed > 0
            else None
        )

        rec = {
            "key_repr": repr(key),
            "as_of": str(as_of),
            "repeat_count": REPEAT_LATE_QUERIES,
            "prefix_count": len(
                primed
            ),
            "exact_parity": parity,
            "same_cached_list_object": True if parity else False,
            "original_total_seconds": (
                original_elapsed
            ),
            "cache_hit_total_seconds": (
                cache_hit_elapsed
            ),
            "speedup_ratio": speedup,
        }
        repeated_records.append(
            rec
        )

        print(
            f"{repr(key)}: "
            f"count={len(primed)} "
            f"original={original_elapsed:.6f}s "
            f"cache_hit={cache_hit_elapsed:.6f}s "
            f"speedup={speedup:.2f}x "
            f"parity={parity}",
            flush=True,
        )

        if not parity:
            mismatch_count += 1

    print()

    if len(
        parity_records
    ) == 0:
        blockers.append(
            "zero_bounded_prefix_parity_queries"
        )

    if mismatch_count != 0:
        blockers.append(
            f"expected_return_prefix_cache_parity_mismatch_count:"
            f"{mismatch_count}"
        )

    if not repeated_records:
        blockers.append(
            "zero_repeated_late_query_benchmarks"
        )

    repeated_all_parity = all(
        rec["exact_parity"]
        for rec in repeated_records
    )

    if not repeated_all_parity:
        blockers.append(
            "one_or_more_repeated_cache_hit_parity_failures"
        )

    aggregate_miss_speedup = (
        original_total
        / cache_miss_total
        if cache_miss_total > 0
        else None
    )

    repeat_original_total = sum(
        rec["original_total_seconds"]
        for rec in repeated_records
    )
    repeat_cache_total = sum(
        rec["cache_hit_total_seconds"]
        for rec in repeated_records
    )

    aggregate_hit_speedup = (
        repeat_original_total
        / repeat_cache_total
        if repeat_cache_total > 0
        else None
    )

    if (
        aggregate_hit_speedup is not None
        and aggregate_hit_speedup <= 10.0
    ):
        warnings.append(
            "repeated expected_return prefix cache-hit speedup <= 10x"
        )

    ready = not blockers

    if ready:
        decision = (
            "EXPECTED_RETURN_PREFIX_VALUE_CACHE_EXACT_PARITY_PROVEN"
        )
        next_gate = (
            "BUILD_JULY10_FORECAST_LEVEL_EXPECTED_RETURN_CACHE_INTEGRATION_CANARY"
        )
    else:
        decision = (
            "EXPECTED_RETURN_PREFIX_VALUE_CACHE_PARITY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_PREFIX_VALUE_ORDER_OR_ASOF_BOUNDARY"
        )

    disk_events.append(
        disk_guard(
            repo,
            "v1258_end",
        )
    )

    architecture = {
        "global_source": (
            "ChronologySafeForecastHistoryStore._global"
        ),
        "target": TARGET,
        "cache_build": (
            "one pass per global history key, preserving original HistoryRow "
            "order but retaining only non-null expected_return target_dt/value"
        ),
        "query_boundary": (
            "bisect_left(nonnull_target_dates, as_of), exactly preserving "
            "target_dt < as_of"
        ),
        "current_prefix_cache": (
            "one exact list object per global key for the most recent stop; "
            "same-stop queries return same list object in O(1)"
        ),
        "historical_prefixes_retained": False,
        "memory_growth_with_decision_dates": False,
        "forecast_integration_strategy": (
            "shadow-patch the exact bound expected_return list-comprehension "
            "site to request cache.get(global_key, as_of), leaving frozen "
            "v1.4.8 source unchanged"
        ),
        "full_history_materialization_authorized": False,
    }

    out_dir = (
        repo / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_expected_return_prefix_value_cache_parity_evidence"
        ),
        "runtime_version": VERSION,
        "history": str(
            history
        ),
        "history_bytes": history.stat().st_size,
        "history_load_seconds": (
            history_load_seconds
        ),
        "history_physical_load_count": 1,
        "cache_build_seconds": (
            cache.build_seconds
        ),
        "cache_rows_scanned_once": (
            cache.rows_scanned
        ),
        "cache_nonnull_expected_return_values": (
            cache.nonnull_values
        ),
        "cache_global_key_count": len(
            cache.values
        ),
        "cache_monotone_failure_count": (
            cache.monotone_failures
        ),
        "bounded_parity_records": (
            parity_records
        ),
        "bounded_parity_query_count": len(
            parity_records
        ),
        "bounded_parity_mismatch_count": (
            mismatch_count
        ),
        "repeated_late_query_records": (
            repeated_records
        ),
        "repeated_late_query_all_parity": (
            repeated_all_parity
        ),
        "bounded_cache_miss_aggregate_speedup_ratio": (
            aggregate_miss_speedup
        ),
        "repeated_cache_hit_aggregate_speedup_ratio": (
            aggregate_hit_speedup
        ),
        "cache_query_count": (
            cache.query_count
        ),
        "cache_hit_count": (
            cache.cache_hit_count
        ),
        "cache_miss_count": (
            cache.cache_miss_count
        ),
        "cache_prefix_values_copied": (
            cache.prefix_values_copied
        ),
        "architecture": architecture,
        "forecast_replay_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
        "disk_events": disk_events,
    }

    evidence_path = (
        out_dir
        / "v148_expected_return_prefix_value_cache_parity_evidence_v1258.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_expected_return_prefix_value_cache_parity_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "history_load_seconds": (
            history_load_seconds
        ),
        "history_physical_load_count": 1,
        "cache_build_seconds": (
            cache.build_seconds
        ),
        "cache_global_key_count": len(
            cache.values
        ),
        "cache_rows_scanned_once": (
            cache.rows_scanned
        ),
        "cache_nonnull_expected_return_values": (
            cache.nonnull_values
        ),
        "bounded_parity_query_count": len(
            parity_records
        ),
        "bounded_parity_mismatch_count": (
            mismatch_count
        ),
        "repeated_late_query_all_parity": (
            repeated_all_parity
        ),
        "bounded_cache_miss_speedup_ratio": (
            aggregate_miss_speedup
        ),
        "repeated_cache_hit_speedup_ratio": (
            aggregate_hit_speedup
        ),
        "full_history_materialization_authorized": False,
        "warning_count": len(
            warnings
        ),
        "warnings": warnings,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(
            evidence_path
        ),
    }

    summary_path = (
        out_dir
        / "v148_expected_return_prefix_value_cache_parity_summary_v1258.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{decision}"
    )
    print(
        f"history_load_seconds:         "
        f"{history_load_seconds:.3f}"
    )
    print(
        "history_physical_load_count:  1"
    )
    print(
        f"cache_build_seconds:          "
        f"{cache.build_seconds:.3f}"
    )
    print(
        f"cache_global_keys:            "
        f"{len(cache.values)}"
    )
    print(
        f"cache_rows_scanned_once:      "
        f"{cache.rows_scanned}"
    )
    print(
        f"cache_nonnull_values:         "
        f"{cache.nonnull_values}"
    )
    print(
        f"bounded_parity_queries:       "
        f"{len(parity_records)}"
    )
    print(
        f"bounded_parity_mismatches:    "
        f"{mismatch_count}"
    )
    print(
        f"repeated_late_parity_all:     "
        f"{repeated_all_parity}"
    )

    if aggregate_miss_speedup is not None:
        print(
            f"cache_miss_speedup_ratio:     "
            f"{aggregate_miss_speedup:.2f}x"
        )
    else:
        print(
            "cache_miss_speedup_ratio:     None"
        )

    if aggregate_hit_speedup is not None:
        print(
            f"cache_hit_speedup_ratio:      "
            f"{aggregate_hit_speedup:.2f}x"
        )
    else:
        print(
            "cache_hit_speedup_ratio:      None"
        )

    print(
        "Forecast replay used:         False"
    )
    print(
        "full_history_authorized:      False"
    )
    print(
        f"warning_count:                "
        f"{len(warnings)}"
    )

    for warning in warnings:
        print(
            f"  WARNING: {warning}"
        )

    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"next_gate:                    "
        f"{next_gate}"
    )
    print(
        f"evidence:                     "
        f"{evidence_path}"
    )
    print(
        f"summary:                      "
        f"{summary_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
