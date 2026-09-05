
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

VERSION = "1.0.240"

V1239_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_cumulative_history_summary_shadow_v1239/"
    "v148_cumulative_history_summary_shadow_summary_v1239.json"
)
V1239_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_cumulative_history_summary_shadow_v1239/"
    "v148_cumulative_history_summary_shadow_evidence_v1239.json"
)
V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_cumulative_history_summary_shadow_v1240"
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


def quantile_asofs(targets: Any) -> list[Any]:
    if not targets:
        return []

    n = len(targets)
    values = []

    for q in QUERY_QUANTILES:
        idx = min(n - 1, max(0, int(round(q * (n - 1)))))
        values.append(targets[idx])

    out = []
    seen = set()
    for dt in sorted(values):
        marker = repr(dt)
        if marker not in seen:
            seen.add(marker)
            out.append(dt)
    return out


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

    return {str(k): v for k, v in raw.items()}


def normalize_summary(mapping: Any) -> dict[str, dict[str, Any]]:
    return {
        str(target): normalize_summary_value(value)
        for target, value in mapping.items()
    }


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
                        problems.append(f"{target}.{field}:{ov}!={sv}")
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
    Chronology-safe monotone rolling summary.

    Exact accepted TargetSummary contract:
        mean
        n

    For every existing (kind, key):
      cursor advances monotonically;
      target_dt < as_of is reproduced by bisect_left;
      each newly completed row updates target sums and n exactly once.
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

    def query(
        self,
        kind: str,
        key: Any,
        as_of: Any,
    ) -> dict[str, dict[str, Any]]:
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
                f"for {(kind, key)!r}: "
                f"{as_of!r} < {state['last_as_of']!r}"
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
                "n": state["counts"][target],
            }
            for target in sorted(state["counts"])
        }


def original_summary_shape(store: Any) -> dict[str, Any]:
    mapping_by_kind = {
        "global": store._global,
        "symbol": store._symbol,
        "regime": store._regime,
        "symbol_regime": store._symbol_regime,
    }

    for kind in KINDS:
        mapping = mapping_by_kind[kind]

        for key in deterministic_sample_keys(mapping, 1):
            targets = store._target_keys[(kind, key)]
            if not targets:
                continue

            as_of = targets[-1]
            completed = store._completed(kind, key, as_of)
            summary = normalize_summary(
                store._summarize(completed)
            )

            if summary:
                target = sorted(summary)[0]
                return {
                    "kind": kind,
                    "key_repr": repr(key),
                    "target": target,
                    "fields": sorted(summary[target]),
                    "example": summary[target],
                }

    return {
        "kind": None,
        "key_repr": None,
        "target": None,
        "fields": [],
        "example": None,
    }


def classify_v1239_mismatches(ev1239: dict[str, Any]) -> dict[str, Any]:
    mismatch_records = ev1239.get("mismatch_records") or []
    total_problem_count = 0
    field_set_only_count = 0
    other_problem_count = 0
    examples = []

    for rec in mismatch_records:
        problems = rec.get("problems") or []
        for problem in problems:
            total_problem_count += 1
            if "summary_field_set_mismatch" in str(problem):
                field_set_only_count += 1
            else:
                other_problem_count += 1
                if len(examples) < 20:
                    examples.append(problem)

    return {
        "mismatch_record_count": len(mismatch_records),
        "total_problem_count": total_problem_count,
        "field_set_problem_count": field_set_only_count,
        "other_problem_count": other_problem_count,
        "other_problem_examples": examples,
        "all_recorded_problems_shape_only": (
            total_problem_count > 0
            and other_problem_count == 0
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1239_summary": repo / V1239_SUMMARY_REL,
        "v1239_evidence": repo / V1239_EVIDENCE_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    disk_events = [disk_guard(repo, "v1240_start")]

    s1239 = read_json(required["v1239_summary"])
    ev1239 = read_json(required["v1239_evidence"])

    if (
        s1239.get("decision")
        != "CUMULATIVE_HISTORY_SUMMARY_SHADOW_PARITY_BLOCKED"
    ):
        raise RuntimeError("v1.0.239 is not in expected contract-shape blocked state")

    if s1239.get("summary_parity_query_count") != 70:
        raise RuntimeError("unexpected v1.0.239 parity query count")

    if (
        (ev1239.get("original_summary_shape") or {}).get("fields")
        != ["mean", "n"]
    ):
        raise RuntimeError(
            "v1.0.239 did not prove exact TargetSummary fields ['mean','n']"
        )

    prior_mismatch_classification = classify_v1239_mismatches(ev1239)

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

    print("--- v1.4.8 cumulative history-summary shadow parity v1.0.240 ---")
    print("correction:                   TargetSummary n, not count")
    print(
        f"v1239 mismatches shape-only:  "
        f"{prior_mismatch_classification['all_recorded_problems_shape_only']}"
    )
    print(
        f"v1239 other problems:         "
        f"{prior_mismatch_classification['other_problem_count']}"
    )
    print(f"history:                      {history}")
    print(f"history bytes:                {history.stat().st_size}")
    print("Forecast replay:              NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print("history physical load target: 1")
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

    shape = original_summary_shape(store)

    print("--- exact TargetSummary contract ---")
    print(json.dumps(shape, indent=2, default=str))
    print()

    blockers = []
    warnings = []

    if shape["fields"] != ["mean", "n"]:
        blockers.append(
            "original_TargetSummary_shape_not_exact_mean_n:"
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
                original = normalize_summary(
                    store._summarize(completed)
                )
                original_seconds = time.perf_counter() - t1

                t2 = time.perf_counter()
                shadow_summary = shadow.query(kind, key, as_of)
                shadow_seconds = time.perf_counter() - t2

                equal, problems = summaries_equal(
                    original,
                    shadow_summary,
                )

                original_total_seconds += original_seconds
                shadow_total_seconds += shadow_seconds

                rec = {
                    "kind": kind,
                    "key_repr": repr(key),
                    "as_of": str(as_of),
                    "completed_row_count": len(completed),
                    "original_summary_target_count": len(original),
                    "shadow_summary_target_count": len(shadow_summary),
                    "original_seconds": original_seconds,
                    "shadow_seconds": shadow_seconds,
                    "parity": equal,
                    "problems": problems[:25],
                }
                query_records.append(rec)

                if not equal:
                    mismatch_records.append(rec)

    print()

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

            # Advance shadow to late date before repeat timing.
            shadow.query(kind, key, as_of)

            original_elapsed = 0.0
            shadow_elapsed = 0.0
            repeat_parity = True
            repeat_problems = []

            for _ in range(LATE_QUERY_REPEATS):
                t1 = time.perf_counter()
                completed = store._completed(kind, key, as_of)
                original = normalize_summary(
                    store._summarize(completed)
                )
                original_elapsed += time.perf_counter() - t1

                t2 = time.perf_counter()
                shadow_summary = shadow.query(kind, key, as_of)
                shadow_elapsed += time.perf_counter() - t2

                equal, problems = summaries_equal(
                    original,
                    shadow_summary,
                )

                if not equal:
                    repeat_parity = False
                    repeat_problems.extend(problems[:25])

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
                "parity": repeat_parity,
                "problems": repeat_problems[:25],
            }
            repeat_records.append(rec)

            if not repeat_parity:
                mismatch_records.append({
                    "phase": "late_repeat",
                    **rec,
                })

            if speedup is not None:
                print(
                    f"{kind}: original={original_elapsed:.6f}s "
                    f"shadow={shadow_elapsed:.6f}s "
                    f"speedup={speedup:.2f}x parity={repeat_parity}",
                    flush=True,
                )
            else:
                print(
                    f"{kind}: original={original_elapsed:.6f}s "
                    f"shadow={shadow_elapsed:.6f}s "
                    f"parity={repeat_parity}",
                    flush=True,
                )

    print()

    parity_query_count = len(query_records)
    parity_pass_count = sum(
        1 for rec in query_records if rec["parity"]
    )

    aggregate_speedup = (
        original_total_seconds / shadow_total_seconds
        if shadow_total_seconds > 0
        else None
    )

    if mismatch_records:
        blockers.append(
            f"summary_parity_mismatch_count:{len(mismatch_records)}"
        )

    if parity_query_count == 0:
        blockers.append("zero_summary_parity_queries")

    if shadow.update_row_count == 0:
        blockers.append("shadow_never_advanced_any_history_rows")

    if (
        prior_mismatch_classification["other_problem_count"] != 0
    ):
        warnings.append(
            "v1.0.239 contained non-shape mismatch problems; "
            "v1.0.240 parity is authoritative"
        )

    if (
        aggregate_speedup is not None
        and aggregate_speedup <= 1.0
    ):
        warnings.append(
            "aggregate bounded shadow queries did not outperform original"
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
            "RECONCILE_ONLY_REMAINING_SUMMARY_VALUE_PARITY"
        )

    architecture = {
        "TargetSummary_contract": ["mean", "n"],
        "optimization_type": (
            "monotone rolling cumulative sufficient statistics"
        ),
        "chronology_rule": (
            "target_dt < as_of exactly via bisect_left"
        ),
        "state_per_kind_key": (
            "cursor + cumulative sum per target + cumulative n per target"
        ),
        "requires_monotone_decision_dates": True,
        "frozen_v148_source_modified": False,
        "full_history_materialization_authorized": False,
        "forecast_level_parity_required_before_use": True,
    }

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_cumulative_history_summary_shadow_evidence"
        ),
        "runtime_version": VERSION,
        "v1239_prior_mismatch_classification": (
            prior_mismatch_classification
        ),
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "history_load_seconds": history_load_seconds,
        "history_class": HISTORY_CLASS_NAME,
        "original_summary_shape": shape,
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
        / "v148_cumulative_history_summary_shadow_evidence_v1240.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_cumulative_history_summary_shadow_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "TargetSummary_contract": ["mean", "n"],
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
        / "v148_cumulative_history_summary_shadow_summary_v1240.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print("TargetSummary_contract:       ['mean', 'n']")
    print(f"history_load_seconds:         {history_load_seconds:.3f}")
    print(f"summary_parity_queries:       {parity_query_count}")
    print(f"summary_parity_passes:        {parity_pass_count}")
    print(f"summary_parity_mismatches:    {len(mismatch_records)}")
    if aggregate_speedup is not None:
        print(
            f"aggregate_speedup_ratio:      "
            f"{aggregate_speedup:.2f}x"
        )
    else:
        print("aggregate_speedup_ratio:      None")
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
