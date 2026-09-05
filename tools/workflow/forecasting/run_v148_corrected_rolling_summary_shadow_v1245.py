
from __future__ import annotations

import argparse
import bisect
import collections
import dataclasses
import importlib
import json
import math
import shutil
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.245"

V1244_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_original_summarize_target_creation_trace_v1244/"
    "v148_original_summarize_target_creation_trace_summary_v1244.json"
)
V1240_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_cumulative_history_summary_shadow_v1240/"
    "v148_cumulative_history_summary_shadow_evidence_v1240.json"
)
V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_corrected_rolling_summary_shadow_v1245"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"

LATE_QUERY_REPEATS = 3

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
    free_gib = shutil.disk_usage(repo).free / (1024**3)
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


def mapping_for_kind(store: Any, kind: str) -> Any:
    return {
        "global": store._global,
        "symbol": store._symbol,
        "regime": store._regime,
        "symbol_regime": store._symbol_regime,
    }[kind]


def find_key_by_repr(mapping: Any, key_repr: str) -> Any:
    matches = [
        key
        for key in mapping.keys()
        if repr(key) == key_repr
    ]
    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one key for {key_repr!r}; found {len(matches)}"
        )
    return matches[0]


def find_as_of(targets: Any, text: str) -> Any:
    matches = [
        dt
        for dt in targets
        if str(dt) == text
    ]
    if not matches:
        raise RuntimeError(
            f"as_of {text!r} not present in target keys"
        )
    return matches[0]


def normalize_summary_value(value: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(value):
        raw = dataclasses.asdict(value)
    elif hasattr(value, "_asdict"):
        raw = dict(value._asdict())
    elif hasattr(value, "__dict__"):
        raw = {
            k: v
            for k, v in vars(value).items()
            if not k.startswith("_")
        }
    else:
        raw = {}

    return {
        str(k): v
        for k, v in raw.items()
    }


def normalize_summary(mapping: Any) -> dict[str, dict[str, Any]]:
    return {
        str(target): normalize_summary_value(value)
        for target, value in mapping.items()
    }


def summaries_equal(
    original: dict[str, dict[str, Any]],
    shadow: dict[str, dict[str, Any]],
    atol: float = 1e-15,
) -> tuple[bool, list[str]]:
    problems = []

    if set(original) != set(shadow):
        problems.append(
            "target_key_set_mismatch:"
            f"original={sorted(original)} shadow={sorted(shadow)}"
        )
        return False, problems

    for target in sorted(original):
        o = original[target]
        s = shadow[target]

        if set(o) != set(s):
            problems.append(
                f"{target}:summary_field_set_mismatch:"
                f"original={sorted(o)} shadow={sorted(s)}"
            )
            continue

        for field in sorted(o):
            ov = o[field]
            sv = s[field]

            if isinstance(ov, (int, float)) and isinstance(sv, (int, float)):
                if isinstance(ov, int) and isinstance(sv, int):
                    if ov != sv:
                        problems.append(
                            f"{target}.{field}:{ov}!={sv}"
                        )
                else:
                    if not math.isclose(
                        float(ov),
                        float(sv),
                        rel_tol=0.0,
                        abs_tol=atol,
                    ):
                        problems.append(
                            f"{target}.{field}:{ov}!={sv}"
                        )
            elif ov != sv:
                problems.append(
                    f"{target}.{field}:{ov!r}!={sv!r}"
                )

    return not problems, problems


def clone_summary(
    default_obj: Any,
    *,
    mean: float,
    n: int,
) -> Any:
    if dataclasses.is_dataclass(default_obj):
        return dataclasses.replace(
            default_obj,
            mean=mean,
            n=n,
        )

    if hasattr(default_obj, "_replace"):
        return default_obj._replace(
            mean=mean,
            n=n,
        )

    cls = type(default_obj)

    try:
        return cls(mean=mean, n=n)
    except Exception:
        return cls(mean, n)


class CorrectedRollingSummaryShadow:
    """
    Exact-target-universe rolling summary shadow.

    Critical correction from v1.0.240:
      * target membership is NOT inferred from observed non-null row.values;
      * the accepted seeded target universe and default TargetSummary objects
        come directly from store._summarize(()).

    Chronology rule remains exactly:
        target_dt < as_of
    via bisect_left.
    """

    def __init__(self, store: Any):
        self.store = store

        self.default_summary = store._summarize(())
        self.target_universe = tuple(
            self.default_summary.keys()
        )
        self.target_set = set(
            self.target_universe
        )

        self.state: dict[
            tuple[str, Any],
            dict[str, Any],
        ] = {}

        self.update_row_count = 0
        self.query_count = 0
        self.ignored_noncontract_value_count = 0

    def _ensure(
        self,
        kind: str,
        key: Any,
    ) -> dict[str, Any]:
        state_key = (kind, key)

        if state_key not in self.state:
            self.state[state_key] = {
                "cursor": 0,
                "last_as_of": None,
                "sums": collections.Counter(),
                "counts": collections.Counter(),
            }

        return self.state[state_key]

    def query(
        self,
        kind: str,
        key: Any,
        as_of: Any,
    ) -> Any:
        self.query_count += 1

        mapping = mapping_for_kind(
            self.store,
            kind,
        )
        rows = mapping.get(key, ())
        targets = self.store._target_keys[
            (kind, key)
        ]

        state = self._ensure(
            kind,
            key,
        )

        if (
            state["last_as_of"] is not None
            and as_of < state["last_as_of"]
        ):
            raise RuntimeError(
                "CorrectedRollingSummaryShadow requires nondecreasing as_of "
                f"for {(kind, key)!r}: "
                f"{as_of!r} < {state['last_as_of']!r}"
            )

        stop = bisect.bisect_left(
            targets,
            as_of,
        )

        while state["cursor"] < stop:
            row = rows[state["cursor"]]

            for target, value in row.values.items():
                if target not in self.target_set:
                    if value is not None:
                        self.ignored_noncontract_value_count += 1
                    continue

                if value is not None:
                    state["sums"][target] += value
                    state["counts"][target] += 1

            state["cursor"] += 1
            self.update_row_count += 1

        state["last_as_of"] = as_of

        # Preserve the exact accepted seeded target universe on EVERY query.
        out = {}

        for target in self.target_universe:
            n = int(
                state["counts"].get(target, 0)
            )

            if n > 0:
                mean = (
                    state["sums"][target]
                    / n
                )
                out[target] = clone_summary(
                    self.default_summary[target],
                    mean=mean,
                    n=n,
                )
            else:
                out[target] = self.default_summary[
                    target
                ]

        return out


def grouped_query_records(
    query_records: list[dict[str, Any]],
) -> list[tuple[tuple[str, str], list[dict[str, Any]]]]:
    ordered: list[
        tuple[tuple[str, str], list[dict[str, Any]]]
    ] = []
    positions: dict[
        tuple[str, str],
        int,
    ] = {}

    for rec in query_records:
        key = (
            str(rec["kind"]),
            str(rec["key_repr"]),
        )

        if key not in positions:
            positions[key] = len(ordered)
            ordered.append(
                (
                    key,
                    [],
                )
            )

        ordered[
            positions[key]
        ][1].append(rec)

    return ordered


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1244_summary": repo / V1244_SUMMARY_REL,
        "v1240_evidence": repo / V1240_EVIDENCE_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(
        required["workflow"]
    )
    if (
        wf.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    disk_events = [
        disk_guard(
            repo,
            "v1245_start",
        )
    ]

    s1244 = read_json(
        required["v1244_summary"]
    )

    if (
        s1244.get("decision")
        != "V148_ORIGINAL_SUMMARIZE_TARGET_CREATION_RULE_BOUND"
    ):
        raise RuntimeError(
            "v1.0.244 target-creation contract is not proven"
        )

    if not s1244.get(
        "seeded_target_universe"
    ):
        raise RuntimeError(
            "v1.0.244 did not prove seeded target universe"
        )

    if not s1244.get(
        "default_summary_creation"
    ):
        raise RuntimeError(
            "v1.0.244 did not prove default summary creation"
        )

    ev1240 = read_json(
        required["v1240_evidence"]
    )
    query_records = (
        ev1240.get("query_records")
        or []
    )

    if len(query_records) != 70:
        raise RuntimeError(
            f"expected exact v1.0.240 70-query canary; "
            f"found {len(query_records)}"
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

    print("--- v1.4.8 corrected rolling summary shadow v1.0.245 ---")
    print(
        "correction:                   preserve accepted seeded target universe"
    )
    print(
        "default contract source:      ChronologySafeForecastHistoryStore._summarize(())"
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
        time.perf_counter() - t0
    )
    print(
        f"history load seconds:         "
        f"{history_load_seconds:.3f}",
        flush=True,
    )
    print()

    shadow = CorrectedRollingSummaryShadow(
        store
    )

    default_norm = normalize_summary(
        shadow.default_summary
    )

    print(
        "--- accepted seeded default TargetSummary contract ---"
    )
    print(
        f"target_count:                 "
        f"{len(shadow.target_universe)}"
    )
    print(
        f"targets:                      "
        f"{[str(x) for x in shadow.target_universe]}"
    )
    print(
        json.dumps(
            default_norm,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )
    print()

    blockers = []
    warnings = []

    if (
        len(shadow.target_universe)
        == 0
    ):
        blockers.append(
            "accepted_empty_summary_seeded_zero_targets"
        )

    for target, value in default_norm.items():
        if set(value) != {"mean", "n"}:
            blockers.append(
                f"default_summary_contract_not_mean_n:{target}:{sorted(value)}"
            )

    mismatch_records = []
    query_results = []

    original_total_seconds = 0.0
    shadow_total_seconds = 0.0

    grouped = grouped_query_records(
        query_records
    )

    print(
        "--- exact v1.0.240 70-query parity rerun ---"
    )

    for (
        (
            kind,
            key_repr,
        ),
        records,
    ) in grouped:

        mapping = mapping_for_kind(
            store,
            kind,
        )
        key = find_key_by_repr(
            mapping,
            key_repr,
        )
        targets = store._target_keys[
            (kind, key)
        ]

        for rec in records:
            as_of = find_as_of(
                targets,
                str(rec["as_of"]),
            )

            t1 = time.perf_counter()
            original = normalize_summary(
                store._summarize(
                    store._completed(
                        kind,
                        key,
                        as_of,
                    )
                )
            )
            original_seconds = (
                time.perf_counter()
                - t1
            )

            t2 = time.perf_counter()
            shadow_summary = (
                normalize_summary(
                    shadow.query(
                        kind,
                        key,
                        as_of,
                    )
                )
            )
            shadow_seconds = (
                time.perf_counter()
                - t2
            )

            equal, problems = (
                summaries_equal(
                    original,
                    shadow_summary,
                )
            )

            original_total_seconds += (
                original_seconds
            )
            shadow_total_seconds += (
                shadow_seconds
            )

            out = {
                "kind": kind,
                "key_repr": key_repr,
                "as_of": str(as_of),
                "original_seconds": original_seconds,
                "shadow_seconds": shadow_seconds,
                "parity": equal,
                "problems": problems[:25],
                "original_target_count": len(
                    original
                ),
                "shadow_target_count": len(
                    shadow_summary
                ),
            }
            query_results.append(out)

            if not equal:
                mismatch_records.append(out)

    print()

    # Repeat the same late-query concept used in v1.0.240, but use a fresh
    # shadow for the benchmark to avoid any dependence on previous group order.
    repeat_shadow = (
        CorrectedRollingSummaryShadow(
            store
        )
    )
    repeat_records = []

    print(
        "--- repeated late-query benchmark ---"
    )

    # Select one deterministic key from each kind using the already-used
    # grouped canary keys to avoid introducing new scope selection logic.
    first_group_by_kind = {}

    for (
        (
            kind,
            key_repr,
        ),
        records,
    ) in grouped:
        first_group_by_kind.setdefault(
            kind,
            (
                key_repr,
                records,
            ),
        )

    for kind in (
        "global",
        "symbol",
        "regime",
        "symbol_regime",
    ):
        if kind not in first_group_by_kind:
            continue

        key_repr, records = (
            first_group_by_kind[kind]
        )
        mapping = mapping_for_kind(
            store,
            kind,
        )
        key = find_key_by_repr(
            mapping,
            key_repr,
        )
        targets = store._target_keys[
            (kind, key)
        ]

        # Advance through the exact bounded query sequence for this scope,
        # then benchmark the latest already-proven as_of.
        for rec in records:
            as_of = find_as_of(
                targets,
                str(rec["as_of"]),
            )
            repeat_shadow.query(
                kind,
                key,
                as_of,
            )

        as_of = find_as_of(
            targets,
            str(records[-1]["as_of"]),
        )

        original_elapsed = 0.0
        shadow_elapsed = 0.0
        parity = True
        problems = []

        for _ in range(
            LATE_QUERY_REPEATS
        ):
            t1 = time.perf_counter()
            original = normalize_summary(
                store._summarize(
                    store._completed(
                        kind,
                        key,
                        as_of,
                    )
                )
            )
            original_elapsed += (
                time.perf_counter()
                - t1
            )

            t2 = time.perf_counter()
            shadow_norm = normalize_summary(
                repeat_shadow.query(
                    kind,
                    key,
                    as_of,
                )
            )
            shadow_elapsed += (
                time.perf_counter()
                - t2
            )

            equal, current_problems = (
                summaries_equal(
                    original,
                    shadow_norm,
                )
            )

            if not equal:
                parity = False
                problems.extend(
                    current_problems[:25]
                )

        speedup = (
            original_elapsed
            / shadow_elapsed
            if shadow_elapsed > 0
            else None
        )

        record = {
            "kind": kind,
            "key_repr": key_repr,
            "as_of": str(as_of),
            "repeat_count": LATE_QUERY_REPEATS,
            "original_total_seconds": original_elapsed,
            "shadow_total_seconds": shadow_elapsed,
            "speedup_ratio": speedup,
            "parity": parity,
            "problems": problems[:25],
        }
        repeat_records.append(
            record
        )

        if not parity:
            mismatch_records.append(
                {
                    "phase": "late_repeat",
                    **record,
                }
            )

        if speedup is not None:
            print(
                f"{kind}: "
                f"original={original_elapsed:.6f}s "
                f"shadow={shadow_elapsed:.6f}s "
                f"speedup={speedup:.2f}x "
                f"parity={parity}",
                flush=True,
            )

    print()

    query_count = len(
        query_results
    )
    query_passes = sum(
        1
        for rec in query_results
        if rec["parity"]
    )

    aggregate_speedup = (
        original_total_seconds
        / shadow_total_seconds
        if shadow_total_seconds > 0
        else None
    )

    repeat_parity_all = all(
        rec["parity"]
        for rec in repeat_records
    )

    if query_count != 70:
        blockers.append(
            f"parity_query_count_not_70:{query_count}"
        )

    if query_passes != 70:
        blockers.append(
            f"bounded_summary_parity_not_70_of_70:{query_passes}"
        )

    if mismatch_records:
        blockers.append(
            f"summary_parity_mismatch_count:{len(mismatch_records)}"
        )

    if not repeat_parity_all:
        blockers.append(
            "one_or_more_repeated_late_query_parity_failures"
        )

    if shadow.update_row_count == 0:
        blockers.append(
            "shadow_never_advanced_history_rows"
        )

    if (
        aggregate_speedup is not None
        and aggregate_speedup <= 1.0
    ):
        warnings.append(
            "bounded corrected shadow did not outperform original"
        )

    if (
        shadow.ignored_noncontract_value_count
        > 0
    ):
        warnings.append(
            "history rows contained non-null values outside accepted seeded "
            f"target universe: {shadow.ignored_noncontract_value_count}"
        )

    ready = not blockers

    if ready:
        decision = (
            "CORRECTED_ROLLING_HISTORY_SUMMARY_SHADOW_PARITY_PROVEN"
        )
        next_gate = (
            "BUILD_JULY10_FORECAST_LEVEL_FAST_HISTORY_SHADOW_PARITY_CANARY"
        )
    else:
        decision = (
            "CORRECTED_ROLLING_HISTORY_SUMMARY_SHADOW_PARITY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_DEFAULT_TARGET_OR_VALUE_PARITY"
        )

    architecture = {
        "seeded_target_contract_source": (
            "ChronologySafeForecastHistoryStore._summarize(())"
        ),
        "target_universe": [
            str(x)
            for x in shadow.target_universe
        ],
        "default_summary_contract": default_norm,
        "rolling_state": (
            "cursor + cumulative sum + cumulative n, per existing (kind,key)"
        ),
        "chronology_rule": (
            "target_dt < as_of exactly via bisect_left"
        ),
        "target_membership_rule": (
            "always emit full accepted seeded target universe; "
            "use accepted default summary when n=0"
        ),
        "requires_monotone_decision_dates": True,
        "frozen_v148_source_modified": False,
        "full_history_materialization_authorized": False,
        "next_forecast_canary_date": "2026-07-10",
        "next_forecast_canary_reference": (
            "accepted v1.0.229 persisted July10 replay"
        ),
    }

    out_dir = (
        repo
        / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_corrected_rolling_history_summary_shadow_evidence"
        ),
        "runtime_version": VERSION,
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "history_load_seconds": history_load_seconds,
        "history_physical_load_count": 1,
        "accepted_seeded_default_summary": default_norm,
        "target_universe": architecture[
            "target_universe"
        ],
        "query_results": query_results,
        "repeat_benchmark_records": repeat_records,
        "summary_parity_query_count": query_count,
        "summary_parity_pass_count": query_passes,
        "summary_parity_mismatch_count": len(
            mismatch_records
        ),
        "mismatch_records": mismatch_records[:100],
        "original_bounded_query_seconds": original_total_seconds,
        "shadow_bounded_query_seconds": shadow_total_seconds,
        "aggregate_bounded_speedup_ratio": aggregate_speedup,
        "shadow_state_key_count": len(
            shadow.state
        ),
        "shadow_update_row_count": shadow.update_row_count,
        "ignored_noncontract_value_count": (
            shadow.ignored_noncontract_value_count
        ),
        "architecture": architecture,
        "forecast_replay_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
        "disk_events": disk_events,
    }

    evidence_path = (
        out_dir
        / "v148_corrected_rolling_history_summary_shadow_evidence_v1245.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_corrected_rolling_history_summary_shadow_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_universe_count": len(
            shadow.target_universe
        ),
        "target_universe": architecture[
            "target_universe"
        ],
        "history_load_seconds": history_load_seconds,
        "history_physical_load_count": 1,
        "summary_parity_query_count": query_count,
        "summary_parity_pass_count": query_passes,
        "summary_parity_mismatch_count": len(
            mismatch_records
        ),
        "repeat_query_parity_all": repeat_parity_all,
        "aggregate_bounded_speedup_ratio": aggregate_speedup,
        "shadow_state_key_count": len(
            shadow.state
        ),
        "shadow_update_row_count": shadow.update_row_count,
        "full_history_materialization_authorized": False,
        "forecast_level_parity_authorized": ready,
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
        / "v148_corrected_rolling_history_summary_shadow_summary_v1245.json"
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
        f"target_universe_count:        "
        f"{len(shadow.target_universe)}"
    )
    print(
        f"target_universe:              "
        f"{architecture['target_universe']}"
    )
    print(
        f"history_load_seconds:         "
        f"{history_load_seconds:.3f}"
    )
    print(
        "history_physical_load_count:  1"
    )
    print(
        f"summary_parity_queries:       "
        f"{query_count}"
    )
    print(
        f"summary_parity_passes:        "
        f"{query_passes}"
    )
    print(
        f"summary_parity_mismatches:    "
        f"{len(mismatch_records)}"
    )
    print(
        f"repeat_query_parity_all:      "
        f"{repeat_parity_all}"
    )
    if aggregate_speedup is not None:
        print(
            f"aggregate_speedup_ratio:      "
            f"{aggregate_speedup:.2f}x"
        )
    else:
        print(
            "aggregate_speedup_ratio:      None"
        )
    print(
        f"shadow_state_keys:            "
        f"{len(shadow.state)}"
    )
    print(
        f"shadow_rows_advanced:         "
        f"{shadow.update_row_count}"
    )
    print(
        "Forecast replay used:         False"
    )
    print(
        f"forecast_level_authorized:    "
        f"{ready}"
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
