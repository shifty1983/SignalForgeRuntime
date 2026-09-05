
from __future__ import annotations

import argparse
import bisect
import collections
import dataclasses
import importlib
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.243"

V1242_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_target_key_set_residual_trace_v1242/"
    "v148_target_key_set_residual_trace_evidence_v1242.json"
)
V1242_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_target_key_set_residual_trace_v1242/"
    "v148_target_key_set_residual_trace_summary_v1242.json"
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
    "artifacts/current_run/04_v148_cursor_boundary_residual_trace_v1243"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"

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


def normalize_summary(mapping: Any) -> dict[str, dict[str, Any]]:
    out = {}
    for target, value in mapping.items():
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
        out[str(target)] = raw
    return out


def row_descriptor(row: Any) -> dict[str, Any]:
    rec = {
        "type": type(row).__name__,
        "symbol": getattr(row, "symbol", None),
        "regime": getattr(row, "regime", None),
        "horizon": getattr(row, "horizon", None),
        "feature_dt": str(getattr(row, "feature_dt", None)),
        "target_dt": str(getattr(row, "target_dt", None)),
        "value_keys": sorted(
            str(k)
            for k, v in getattr(row, "values", {}).items()
            if v is not None
        ),
    }
    return rec


def find_actual_key(mapping: Any, key_repr: str) -> Any:
    matches = [
        key
        for key in mapping.keys()
        if repr(key) == key_repr
    ]
    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one key for repr={key_repr!r}, "
            f"found {len(matches)}"
        )
    return matches[0]


def find_as_of_object(targets: Any, as_of_text: str) -> Any:
    matches = [
        value
        for value in targets
        if str(value) == as_of_text
    ]
    if not matches:
        raise RuntimeError(
            f"as_of {as_of_text!r} not found in target keys"
        )
    return matches[0]


def query_sequence_for_scope(
    query_records: list[dict[str, Any]],
    kind: str,
    key_repr: str,
    through_as_of: str,
) -> list[dict[str, Any]]:
    out = []
    found_terminal = False

    for rec in query_records:
        if rec.get("kind") != kind:
            continue
        if rec.get("key_repr") != key_repr:
            continue

        out.append(rec)

        if rec.get("as_of") == through_as_of:
            found_terminal = True
            break

    if not found_terminal:
        raise RuntimeError(
            f"terminal query not found for {kind} {key_repr} {through_as_of}"
        )

    return out


def target_indices(
    rows: Any,
    target: str,
    stop: int,
) -> list[int]:
    indices = []

    for i in range(stop):
        values = getattr(rows[i], "values", {})
        value = values.get(target)
        if value is not None:
            indices.append(i)

    return indices


def simulate_counts(
    rows: Any,
    start: int,
    stop: int,
    sums: collections.Counter,
    counts: collections.Counter,
) -> None:
    for i in range(start, stop):
        row = rows[i]
        for target, value in row.values.items():
            if value is not None:
                sums[target] += value
                counts[target] += 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1242_evidence": repo / V1242_EVIDENCE_REL,
        "v1242_summary": repo / V1242_SUMMARY_REL,
        "v1240_evidence": repo / V1240_EVIDENCE_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    disk_events = [disk_guard(repo, "v1243_start")]

    s1242 = read_json(required["v1242_summary"])
    ev1242 = read_json(required["v1242_evidence"])
    ev1240 = read_json(required["v1240_evidence"])
    ev1229 = read_json(required["v1229_evidence"])

    if s1242.get("decision") != "V148_TARGET_KEY_SET_RESIDUAL_EXACTLY_TRACED":
        raise RuntimeError("v1.0.242 residual trace is not proven")

    if (
        s1242.get("residual_direction")
        != "shadow_missing_targets_present_in_original"
    ):
        raise RuntimeError(
            "v1.0.242 residual direction is not missing-from-shadow"
        )

    traced = ev1242.get("traced_records") or []
    if len(traced) != 5:
        raise RuntimeError(
            f"expected five traced residuals, found {len(traced)}"
        )

    history = Path(ev1229["history"])
    if not history.is_file():
        raise RuntimeError(f"Forecast history missing: {history}")

    src_root = str(repo / "src")
    if src_root not in sys.path:
        sys.path.insert(0, src_root)

    core = importlib.import_module(CORE_MODULE)
    HistoryStore = getattr(core, HISTORY_CLASS_NAME, None)
    if HistoryStore is None:
        raise RuntimeError(
            f"{HISTORY_CLASS_NAME} missing from {CORE_MODULE}"
        )

    print("--- v1.4.8 cursor/eligible-row residual trace v1.0.243 ---")
    print(f"history:                      {history}")
    print(f"history bytes:                {history.stat().st_size}")
    print("Forecast replay:              NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print("history physical load target: 1")
    print("residual scopes:              5")
    print()

    print("--- one-time history load ---", flush=True)
    t0 = time.perf_counter()
    store = HistoryStore.from_jsonl(history)
    history_load_seconds = time.perf_counter() - t0
    print(
        f"history load seconds:         {history_load_seconds:.3f}",
        flush=True,
    )
    print()

    query_records = ev1240.get("query_records") or []

    results = []
    blockers = []
    warnings = []

    for idx, residual in enumerate(traced, 1):
        kind = residual["kind"]
        key_repr = residual["key_repr"]
        as_of_text = residual["as_of"]
        parsed = residual.get("parsed_problem") or {}
        missing_targets = parsed.get("missing_from_shadow") or []

        mapping = mapping_for_kind(store, kind)
        key = find_actual_key(mapping, key_repr)
        rows = mapping.get(key, ())
        targets = store._target_keys[(kind, key)]

        if len(rows) != len(targets):
            warnings.append(
                f"{idx}:{kind}:{key_repr}:rows_targets_length_mismatch:"
                f"{len(rows)}!={len(targets)}"
            )

        sequence = query_sequence_for_scope(
            query_records,
            kind,
            key_repr,
            as_of_text,
        )

        sums = collections.Counter()
        counts = collections.Counter()
        cursor = 0
        sequence_trace = []

        for q in sequence:
            q_as_of_text = q["as_of"]
            q_as_of = find_as_of_object(
                targets,
                q_as_of_text,
            )
            stop = bisect.bisect_left(
                targets,
                q_as_of,
            )

            before_cursor = cursor
            before_targets = {
                str(t)
                for t in counts.keys()
            }

            simulate_counts(
                rows,
                cursor,
                stop,
                sums,
                counts,
            )
            cursor = stop

            after_targets = {
                str(t)
                for t in counts.keys()
            }

            original = normalize_summary(
                store._summarize(
                    store._completed(
                        kind,
                        key,
                        q_as_of,
                    )
                )
            )

            sequence_trace.append({
                "as_of": q_as_of_text,
                "before_cursor": before_cursor,
                "stop": stop,
                "after_cursor": cursor,
                "advanced_row_count": stop - before_cursor,
                "original_target_count": len(original),
                "simulated_target_count": len(after_targets),
                "missing_from_simulated": sorted(
                    set(original) - after_targets
                ),
                "extra_in_simulated": sorted(
                    after_targets - set(original)
                ),
                "new_targets_activated": sorted(
                    after_targets - before_targets
                ),
            })

        terminal = sequence_trace[-1]
        terminal_original = normalize_summary(
            store._summarize(
                store._completed(
                    kind,
                    key,
                    find_as_of_object(
                        targets,
                        as_of_text,
                    ),
                )
            )
        )
        terminal_simulated = {
            str(target): {
                "mean": sums[target] / counts[target],
                "n": counts[target],
            }
            for target in counts
        }

        target_details = []

        prev_stop = (
            sequence_trace[-2]["stop"]
            if len(sequence_trace) >= 2
            else 0
        )
        stop = terminal["stop"]

        for target in missing_targets:
            indices = target_indices(
                rows,
                target,
                stop,
            )
            prior_indices = [
                i for i in indices
                if i < prev_stop
            ]
            newly_eligible_indices = [
                i for i in indices
                if prev_stop <= i < stop
            ]

            samples = []
            for i in indices[:5]:
                samples.append({
                    "row_index": i,
                    "row": row_descriptor(rows[i]),
                    "target_key_at_same_position": (
                        str(targets[i])
                        if i < len(targets)
                        else None
                    ),
                    "target_value": getattr(
                        rows[i],
                        "values",
                        {},
                    ).get(target),
                })

            target_details.append({
                "target": target,
                "eligible_value_row_indices": indices,
                "prior_eligible_indices": prior_indices,
                "newly_eligible_indices": newly_eligible_indices,
                "eligible_value_row_count": len(indices),
                "present_in_simulated_terminal": (
                    target in terminal_simulated
                ),
                "present_in_original_terminal": (
                    target in terminal_original
                ),
                "samples": samples,
            })

        simulated_matches_original = (
            set(terminal_simulated)
            == set(terminal_original)
        )

        result = {
            "index": idx,
            "kind": kind,
            "key_repr": key_repr,
            "as_of": as_of_text,
            "row_count": len(rows),
            "target_key_count": len(targets),
            "query_sequence": sequence_trace,
            "terminal_prev_stop": prev_stop,
            "terminal_stop": stop,
            "terminal_advanced_row_count": stop - prev_stop,
            "reported_missing_targets": missing_targets,
            "target_details": target_details,
            "terminal_original_targets": sorted(
                terminal_original
            ),
            "terminal_simulated_targets": sorted(
                terminal_simulated
            ),
            "simulated_matches_original_target_set": (
                simulated_matches_original
            ),
        }
        results.append(result)

        print(
            f"[{idx}] kind={kind} key={key_repr} as_of={as_of_text}"
        )
        print(
            f"  rows={len(rows)} targets={len(targets)} "
            f"prev_stop={prev_stop} stop={stop} "
            f"advanced={stop - prev_stop}"
        )
        print(
            f"  simulated_matches_original="
            f"{simulated_matches_original}"
        )

        for detail in target_details:
            print(
                f"  {detail['target']}: "
                f"eligible={detail['eligible_value_row_count']} "
                f"prior={len(detail['prior_eligible_indices'])} "
                f"new={len(detail['newly_eligible_indices'])} "
                f"simulated={detail['present_in_simulated_terminal']} "
                f"original={detail['present_in_original_terminal']}"
            )
        print()

    all_simulated_match = all(
        r["simulated_matches_original_target_set"]
        for r in results
    )

    all_missing_rows_before_stop = all(
        detail["eligible_value_row_count"] > 0
        for r in results
        for detail in r["target_details"]
    )

    any_newly_eligible = any(
        bool(detail["newly_eligible_indices"])
        for r in results
        for detail in r["target_details"]
    )

    any_prior_eligible = any(
        bool(detail["prior_eligible_indices"])
        for r in results
        for detail in r["target_details"]
    )

    if all_simulated_match:
        root_class = (
            "v1240_shadow_state_implementation_or_state_collision_bug"
        )
        next_gate = (
            "REBUILD_SHADOW_STATE_KEYING_WITH_DIRECT_PER_SCOPE_PARITY"
        )
    elif not all_missing_rows_before_stop:
        root_class = (
            "reported_original_target_has_no_nonnull_value_in_eligible_prefix"
        )
        next_gate = (
            "TRACE_ONLY_ORIGINAL_SUMMARIZE_TARGET_CREATION_FOR_ANOMALOUS_ROWS"
        )
    elif any_newly_eligible:
        root_class = (
            "cursor_advance_or_newly_eligible_row_processing_bug"
        )
        next_gate = (
            "RECONCILE_ONLY_ROLLING_CURSOR_ADVANCE_FOR_FIVE_SCOPES"
        )
    elif any_prior_eligible:
        root_class = (
            "prior_state_target_activation_or_state_retention_bug"
        )
        next_gate = (
            "RECONCILE_ONLY_PRIOR_STATE_TARGET_ACTIVATION_FOR_FIVE_SCOPES"
        )
    else:
        root_class = "unclassified_boundary_mismatch"
        next_gate = "INSPECT_ONLY_FIVE_SCOPE_ROW_BOUNDARY_EVIDENCE"

    if not all_missing_rows_before_stop:
        blockers.append(
            "one_or_more_reported_missing_targets_have_no_nonnull_value_before_stop"
        )

    ready = not blockers

    decision = (
        "V148_CURSOR_AND_ELIGIBLE_ROW_RESIDUAL_EXACTLY_TRACED"
        if ready
        else
        "V148_CURSOR_ELIGIBLE_ROW_TRACE_BLOCKED"
    )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_cursor_eligible_row_residual_trace_evidence"
        ),
        "runtime_version": VERSION,
        "history": str(history),
        "history_load_seconds": history_load_seconds,
        "history_physical_load_count": 1,
        "results": results,
        "all_simulated_match_original_target_set": all_simulated_match,
        "all_missing_targets_have_eligible_rows_before_stop": (
            all_missing_rows_before_stop
        ),
        "any_missing_target_newly_eligible_at_failure": any_newly_eligible,
        "any_missing_target_already_eligible_before_failure": any_prior_eligible,
        "root_class": root_class,
        "forecast_replay_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
        "disk_events": disk_events,
    }

    evidence_path = (
        out_dir
        / "v148_cursor_eligible_row_residual_trace_evidence_v1243.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_cursor_eligible_row_residual_trace_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "residual_scope_count": len(results),
        "history_load_seconds": history_load_seconds,
        "history_physical_load_count": 1,
        "all_simulated_match_original_target_set": all_simulated_match,
        "all_missing_targets_have_eligible_rows_before_stop": (
            all_missing_rows_before_stop
        ),
        "any_missing_target_newly_eligible_at_failure": any_newly_eligible,
        "any_missing_target_already_eligible_before_failure": any_prior_eligible,
        "root_class": root_class,
        "full_history_materialization_authorized": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_cursor_eligible_row_residual_trace_summary_v1243.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"residual_scopes:              {len(results)}")
    print(f"history_load_seconds:         {history_load_seconds:.3f}")
    print("history_physical_load_count:  1")
    print(
        f"simulated_match_original:     {all_simulated_match}"
    )
    print(
        f"missing_targets_have_rows:    "
        f"{all_missing_rows_before_stop}"
    )
    print(
        f"any_newly_eligible:           {any_newly_eligible}"
    )
    print(
        f"any_prior_eligible:           {any_prior_eligible}"
    )
    print(f"root_class:                   {root_class}")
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
