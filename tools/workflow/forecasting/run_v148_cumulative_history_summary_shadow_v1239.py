
from __future__ import annotations

import argparse
import bisect
import collections
import dataclasses
import json
import math
import shutil
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.239"

V1238_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_rowpath_and_chronology_hotpath_audit_v1238/"
    "v148_rowpath_and_chronology_hotpath_audit_summary_v1238.json"
)
V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_cumulative_history_summary_shadow_v1239"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"

KINDS = (
    "global",
    "symbol",
    "regime",
    "symbol_regime",
)

MAX_KEYS_PER_KIND = {
    "global": 2,
    "symbol": 4,
    "regime": 4,
    "symbol_regime": 4,
}

QUERY_QUANTILES = (
    0.10,
    0.35,
    0.60,
    0.82,
    0.98,
)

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


def deterministic_sample_keys(mapping: Any, limit: int) -> list[Any]:
    keys = list(mapping.keys())
    keys.sort(key=lambda x: repr(x))

    if len(keys) <= limit:
        return keys

    if limit <= 1:
        return [keys[len(keys) // 2]]

    idxs = {
        round(i * (len(keys) - 1) / (limit - 1))
        for i in range(limit)
    }
    return [keys[i] for i in sorted(idxs)]


def quantile_asofs(targets: list[Any] | tuple[Any, ...]) -> list[Any]:
    if not targets:
        return []

    n = len(targets)
    out = []

    for q in QUERY_QUANTILES:
        idx = min(n - 1, max(0, int(round(q * (n - 1)))))
        out.append(targets[idx])

    # Preserve monotone order and remove exact duplicates.
    dedup = []
    seen = set()
    for dt in sorted(out):
        marker = repr(dt)
        if marker not in seen:
            seen.add(marker)
            dedup.append(dt)
    return dedup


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
    out = {}
    for target, value in mapping.items():
        out[str(target)] = normalize_summary_value(value)
    return out


def summaries_equal(
    original: dict[str, dict[str, Any]],
    shadow: dict[str, dict[str, Any]],
    *,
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
                    try:
                        if not math.isclose(
                            float(ov),
                            float(sv),
                            rel_tol=0.0,
                            abs_tol=atol,
                        ):
                            problems.append(
                                f"{target}.{field}:{ov}!={sv}"
                            )
                    except Exception:
                        if ov != sv:
                            problems.append(
                                f"{target}.{field}:{ov}!={sv}"
                            )
            elif ov != sv:
                problems.append(
                    f"{target}.{field}:{ov!r}!={sv!r}"
                )

    return not problems, problems


class RollingPrefixSummaryShadow:
    """
    Monotone chronology-safe cumulative summary state.

    It intentionally uses the exact existing store rows and _target_keys.
    No Forecast semantics are changed.

    For each (kind, key):
      - cursor only advances
      - rows become eligible iff target_dt < as_of
      - sums/counts are updated once when a row first becomes completed
      - summary query returns mean/count for currently completed rows
    """

    def __init__(self, store: Any):
        self.store = store
        self.state: dict[tuple[str, Any], dict[str, Any]] = {}
        self.update_row_count = 0
        self.query_count = 0

    def _mapping(self, kind: str) -> Any:
        return {
            "global": self.store._global,
            "symbol": self.store._symbol,
            "regime": self.store._regime,
            "symbol_regime": self.store._symbol_regime,
        }[kind]

    def _ensure(self, kind: str, key: Any) -> dict[str, Any]:
        state_key = (kind, key)
        if state_key not in self.state:
            self.state[state_key] = {
                "cursor": 0,
                "last_as_of": None,
                "sums": collections.Counter(),
                "counts": collections.Counter(),
            }
        return self.state[state_key]

    def query(self, kind: str, key: Any, as_of: Any) -> dict[str, dict[str, Any]]:
        self.query_count += 1

        rows = self._mapping(kind).get(key, ())
        targets = self.store._target_keys[(kind, key)]

        state = self._ensure(kind, key)

        if (
            state["last_as_of"] is not None
            and as_of < state["last_as_of"]
        ):
            raise RuntimeError(
                "RollingPrefixSummaryShadow requires nondecreasing as_of "
                f"for {(kind, key)!r}: {as_of!r} < {state['last_as_of']!r}"
            )

        stop = bisect.bisect_left(targets, as_of)

        while state["cursor"] < stop:
            row = rows[state["cursor"]]
            for target, value in row.values.items():
                if value is not None:
                    state["sums"][target] += value
                    state["counts"][target] += 1
            state["cursor"] += 1
            self.update_row_count += 1

        state["last_as_of"] = as_of

        return {
            str(target): {
                "mean": state["sums"][target] / state["counts"][target],
                "count": state["counts"][target],
            }
            for target in sorted(state["counts"])
        }


def inspect_original_summary_shape(store: Any) -> dict[str, Any]:
    for kind in KINDS:
        mapping = {
            "global": store._global,
            "symbol": store._symbol,
            "regime": store._regime,
            "symbol_regime": store._symbol_regime,
        }[kind]

        for key in deterministic_sample_keys(mapping, 1):
            targets = store._target_keys[(kind, key)]
            if not targets:
                continue

            as_of = targets[-1]
            completed = store._completed(kind, key, as_of)
            original = store._summarize(completed)
            normalized = normalize_summary(original)

            if normalized:
                first_target = sorted(normalized)[0]
                return {
                    "kind": kind,
                    "key_repr": repr(key),
                    "target": first_target,
                    "fields": sorted(normalized[first_target]),
                    "example": normalized[first_target],
                }

    return {
        "kind": None,
        "key_repr": None,
        "target": None,
        "fields": [],
        "example": None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1238_summary": repo / V1238_SUMMARY_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    disk_events = [disk_guard(repo, "v1239_start")]

    s1238 = read_json(required["v1238_summary"])
    if (
        s1238.get("decision")
        != "V148_PERSISTED_FIELD_PATHS_AND_PREFIX_SUMMARY_HOTPATH_PROVEN"
    ):
        raise RuntimeError("v1.0.238 hot-path proof is not accepted")

    if not s1238.get("prefix_cumulative_statistics_candidate"):
        raise RuntimeError("v1.0.238 did not authorize prefix summary canary")

    ev1229 = read_json(required["v1229_evidence"])
    history = Path(ev1229["history"])

    if not history.is_file():
        raise RuntimeError(f"Forecast history missing: {history}")

    src_root = str(repo / "src")
    if src_root not in sys.path:
        sys.path.insert(0, src_root)

    import importlib

    core = importlib.import_module(CORE_MODULE)
    HistoryStore = getattr(core, HISTORY_CLASS_NAME, None)
    if HistoryStore is None:
        raise RuntimeError(
            f"{HISTORY_CLASS_NAME} missing from {CORE_MODULE}"
        )

    print("--- v1.4.8 cumulative history-summary shadow parity v1.0.239 ---")
    print(f"history:                      {history}")
    print(f"history bytes:                {history.stat().st_size}")
    print(f"history class:                {HISTORY_CLASS_NAME}")
    print("Forecast replay:              NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print("history physical load target: 1")
    print("shadow mode:                  monotone rolling cumulative sum/count")
    print()

    print("--- one-time Forecast history load ---", flush=True)
    t0 = time.perf_counter()
    store = HistoryStore.from_jsonl(history)
    history_load_seconds = time.perf_counter() - t0
    print(
        f"history load seconds:         {history_load_seconds:.3f}",
        flush=True,
    )
    print()

    shape = inspect_original_summary_shape(store)

    print("--- original TargetSummary shape ---")
    print(json.dumps(shape, indent=2, default=str))
    print()

    blockers = []
    warnings = []

    if shape["fields"] != ["count", "mean"]:
        blockers.append(
            "original_TargetSummary_shape_not_exact_mean_count:"
            f"{shape['fields']}"
        )

    mapping_by_kind = {
        "global": store._global,
        "symbol": store._symbol,
        "regime": store._regime,
        "symbol_regime": store._symbol_regime,
    }

    shadow = RollingPrefixSummaryShadow(store)

    query_records = []
    mismatch_records = []

    original_total_seconds = 0.0
    shadow_total_seconds = 0.0

    print("--- bounded chronology summary parity ---")

    for kind in KINDS:
        mapping = mapping_by_kind[kind]
        keys = deterministic_sample_keys(
            mapping,
            MAX_KEYS_PER_KIND[kind],
        )

        print(
            f"{kind}: mapping_keys={len(mapping)} sampled_keys={len(keys)}",
            flush=True,
        )

        for key in keys:
            targets = store._target_keys.get((kind, key), ())
            asofs = quantile_asofs(targets)

            for as_of in asofs:
                t1 = time.perf_counter()
                completed = store._completed(kind, key, as_of)
                original_raw = store._summarize(completed)
                original_seconds = time.perf_counter() - t1

                t2 = time.perf_counter()
                shadow_norm = shadow.query(kind, key, as_of)
                shadow_seconds = time.perf_counter() - t2

                original_norm = normalize_summary(original_raw)
                equal, problems = summaries_equal(
                    original_norm,
                    shadow_norm,
                )

                original_total_seconds += original_seconds
                shadow_total_seconds += shadow_seconds

                rec = {
                    "kind": kind,
                    "key_repr": repr(key),
                    "as_of": str(as_of),
                    "completed_row_count": len(completed),
                    "original_summary_target_count": len(original_norm),
                    "shadow_summary_target_count": len(shadow_norm),
                    "original_seconds": original_seconds,
                    "shadow_seconds": shadow_seconds,
                    "parity": equal,
                    "problems": problems[:25],
                }
                query_records.append(rec)

                if not equal:
                    mismatch_records.append(rec)

    print()

    # Late-query repeat benchmark: repeated engine requests at the same
    # chronology date are exactly where the original prefix scan is wasteful.
    repeat_records = []
    print("--- repeated late-query benchmark ---")

    for kind in KINDS:
        mapping = mapping_by_kind[kind]
        keys = deterministic_sample_keys(mapping, 1)

        for key in keys:
            targets = store._target_keys.get((kind, key), ())
            if not targets:
                continue

            as_of = targets[-1]

            # Bring rolling shadow state forward once before timed repeats.
            shadow.query(kind, key, as_of)

            original_elapsed = 0.0
            shadow_elapsed = 0.0

            for _ in range(LATE_QUERY_REPEATS):
                t1 = time.perf_counter()
                completed = store._completed(kind, key, as_of)
                original_raw = store._summarize(completed)
                original_elapsed += time.perf_counter() - t1

                t2 = time.perf_counter()
                shadow_norm = shadow.query(kind, key, as_of)
                shadow_elapsed += time.perf_counter() - t2

                original_norm = normalize_summary(original_raw)
                equal, problems = summaries_equal(
                    original_norm,
                    shadow_norm,
                )

                if not equal:
                    mismatch_records.append({
                        "kind": kind,
                        "key_repr": repr(key),
                        "as_of": str(as_of),
                        "phase": "late_repeat",
                        "problems": problems[:25],
                    })

            speedup = (
                original_elapsed / shadow_elapsed
                if shadow_elapsed > 0
                else None
            )

            rec = {
                "kind": kind,
                "key_repr": repr(key),
                "as_of": str(as_of),
                "repeat_count": LATE_QUERY_REPEATS,
                "original_total_seconds": original_elapsed,
                "shadow_total_seconds": shadow_elapsed,
                "speedup_ratio": speedup,
            }
            repeat_records.append(rec)

            print(
                f"{kind}: original={original_elapsed:.6f}s "
                f"shadow={shadow_elapsed:.6f}s "
                f"speedup={speedup:.2f}x"
                if speedup is not None
                else
                f"{kind}: original={original_elapsed:.6f}s "
                f"shadow={shadow_elapsed:.6f}s",
                flush=True,
            )

    print()

    parity_query_count = len(query_records)
    parity_pass_count = sum(
        1
        for rec in query_records
        if rec["parity"]
    )

    if mismatch_records:
        blockers.append(
            f"summary_parity_mismatch_count:{len(mismatch_records)}"
        )

    if parity_query_count == 0:
        blockers.append("zero_summary_parity_queries")

    if shadow.update_row_count == 0:
        blockers.append("shadow_never_advanced_any_history_rows")

    # The optimization is considered meaningful if aggregate bounded query
    # latency improves, not based on an arbitrary very high ratio.
    aggregate_speedup = (
        original_total_seconds / shadow_total_seconds
        if shadow_total_seconds > 0
        else None
    )

    if (
        aggregate_speedup is not None
        and aggregate_speedup <= 1.0
    ):
        warnings.append(
            "bounded aggregate shadow queries did not outperform original; "
            "semantic parity may still justify Forecast-level instrumentation"
        )

    ready = not blockers

    if ready:
        decision = (
            "CUMULATIVE_HISTORY_SUMMARY_SHADOW_PARITY_PROVEN"
        )
        next_gate = (
            "BUILD_FORECAST_LEVEL_FAST_HISTORY_SHADOW_PARITY_CANARY"
        )
    else:
        decision = (
            "CUMULATIVE_HISTORY_SUMMARY_SHADOW_PARITY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_TARGETSUMMARY_SHAPE_OR_SUMMARY_PARITY"
        )

    architecture = {
        "optimization_type": (
            "monotone rolling cumulative sufficient statistics"
        ),
        "chronology_rule": (
            "row becomes completed iff target_dt < as_of, matching bisect_left"
        ),
        "state_per_kind_key": (
            "cursor + per-target cumulative sum + per-target cumulative count"
        ),
        "extra_prefix_array_memory_required": False,
        "requires_monotone_decision_dates": True,
        "fits_full_history_replay": True,
        "frozen_v148_source_modified": False,
        "next_forecast_canary_should_patch": (
            "the exact summary-facing history methods, not the persisted Forecast schema"
        ),
        "full_history_materialization_authorized": False,
    }

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_cumulative_history_summary_shadow_evidence"
        ),
        "runtime_version": VERSION,
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "history_load_seconds": history_load_seconds,
        "history_class": HISTORY_CLASS_NAME,
        "original_summary_shape": shape,
        "sampled_mapping_key_counts": {
            kind: len(mapping_by_kind[kind])
            for kind in KINDS
        },
        "query_records": query_records,
        "repeat_benchmark_records": repeat_records,
        "summary_parity_query_count": parity_query_count,
        "summary_parity_pass_count": parity_pass_count,
        "summary_parity_mismatch_count": len(mismatch_records),
        "mismatch_records": mismatch_records[:100],
        "original_bounded_query_seconds": original_total_seconds,
        "shadow_bounded_query_seconds": shadow_total_seconds,
        "aggregate_bounded_speedup_ratio": aggregate_speedup,
        "shadow_state_key_count": len(shadow.state),
        "shadow_update_row_count": shadow.update_row_count,
        "shadow_query_count": shadow.query_count,
        "architecture": architecture,
        "forecast_replay_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
        "history_physical_load_count": 1,
        "disk_events": disk_events,
    }

    evidence_path = (
        out_dir
        / "v148_cumulative_history_summary_shadow_evidence_v1239.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_cumulative_history_summary_shadow_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "history_load_seconds": history_load_seconds,
        "summary_parity_query_count": parity_query_count,
        "summary_parity_pass_count": parity_pass_count,
        "summary_parity_mismatch_count": len(mismatch_records),
        "aggregate_bounded_speedup_ratio": aggregate_speedup,
        "repeat_benchmark_records": repeat_records,
        "shadow_state_key_count": len(shadow.state),
        "shadow_update_row_count": shadow.update_row_count,
        "history_physical_load_count": 1,
        "forecast_replay_used": False,
        "full_history_materialization_authorized": False,
        "architecture": architecture,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_cumulative_history_summary_shadow_summary_v1239.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"history_load_seconds:         {history_load_seconds:.3f}")
    print(f"summary_parity_queries:       {parity_query_count}")
    print(f"summary_parity_passes:        {parity_pass_count}")
    print(f"summary_parity_mismatches:    {len(mismatch_records)}")
    print(
        f"aggregate_speedup_ratio:      "
        f"{aggregate_speedup:.2f}x"
        if aggregate_speedup is not None
        else
        "aggregate_speedup_ratio:      None"
    )
    print(f"shadow_state_keys:            {len(shadow.state)}")
    print(f"shadow_rows_advanced:         {shadow.update_row_count}")
    print("history_physical_load_count:  1")
    print("Forecast replay used:         False")
    print("full_history_authorized:      False")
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
