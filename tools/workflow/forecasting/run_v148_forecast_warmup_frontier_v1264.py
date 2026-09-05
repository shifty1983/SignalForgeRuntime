
from __future__ import annotations

import argparse
import ast
import importlib
import importlib.util
import inspect
import json
import os
import shutil
import sys
import time
import types
from pathlib import Path
from typing import Any

VERSION = "1.0.264"

REPLAY_FILENAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

V1262_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_restart_timezone_boundary_repair_v1262/"
    "v148_restart_timezone_safe_eager_state_priming_summary_v1262.json"
)
V1257_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_sparse_wide_materialization_contract_reconciliation_v1257/"
    "v148_sparse_wide_materialization_contract_reconciliation_summary_v1257.json"
)
V1256_DATES_REL = Path(
    "artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/"
    "required_forecast_decision_dates_v1256.json"
)
V1224_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_model_map_binding_v1224/"
    "frozen_v148_model_map_binding_summary_v1224.json"
)
V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)
V1262_RUNNER_REL = Path(
    "tools/workflow/forecasting/"
    "run_v148_restart_timezone_boundary_repair_v1262.py"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_forecast_warmup_frontier_v1264"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"

TARGET = "expected_return"

EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_FIELDS = (
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )
    )


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        json.dumps(
            obj,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )


def disk_guard(repo: Path) -> dict[str, Any]:
    free = (
        shutil.disk_usage(repo).free
        / (1024 ** 3)
    )
    post = free - DISK_RESERVE_GIB

    rec = {
        "disk_free_gib": round(free, 3),
        "reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": round(post, 3),
        "hard_floor_gib": DISK_FLOOR_GIB,
    }

    if post < DISK_FLOOR_GIB:
        raise RuntimeError(
            "disk safety floor failed"
        )

    return rec


def finite(value: Any) -> bool:
    try:
        import math
        return math.isfinite(float(value))
    except Exception:
        return False


def profile(path: Path) -> dict[str, Any]:
    rows = 0
    symbols = set()
    horizons = set()
    dates = set()
    missing = {
        field: 0
        for field in EXPECTED_FIELDS
    }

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

            if not isinstance(
                obj,
                dict,
            ):
                continue

            rows += 1

            symbol = str(
                obj.get(
                    "symbol",
                    "",
                )
            ).strip().upper()

            if symbol:
                symbols.add(symbol)

            day = obj.get(
                "decision_date"
            )

            if day not in (
                None,
                "",
            ):
                dates.add(
                    str(day)[:10]
                )

            raw_h = (
                obj.get(
                    "horizon_days"
                )
                if obj.get(
                    "horizon_days"
                )
                not in (
                    None,
                    "",
                )
                else obj.get(
                    "horizon"
                )
            )

            try:
                horizons.add(
                    int(raw_h)
                )
            except Exception:
                pass

            fc = obj.get(
                "forecast"
            )

            if not isinstance(
                fc,
                dict,
            ):
                fc = {}

            for field in EXPECTED_FIELDS:
                if not finite(
                    fc.get(field)
                ):
                    missing[field] += 1

    return {
        "row_count": rows,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "decision_dates": sorted(dates),
        "missing_required_surface_field_counts": missing,
    }


def full_ready(
    rec: dict[str, Any],
    decision_date: str,
) -> bool:
    return (
        rec["row_count"] == EXPECTED_ROWS
        and rec["symbol_count"] == EXPECTED_SYMBOLS
        and set(rec["horizons"]) == EXPECTED_HORIZONS
        and rec["decision_dates"] == [decision_date]
        and all(
            count == 0
            for count in rec[
                "missing_required_surface_field_counts"
            ].values()
        )
    )


def exact_zero(
    rec: dict[str, Any],
) -> bool:
    return (
        rec["row_count"] == 0
        and rec["symbol_count"] == 0
        and rec["horizons"] == []
        and rec["decision_dates"] == []
    )


def load_module(path: Path) -> Any:
    name = "_signalforge_v1262_frontier_runtime"

    spec = (
        importlib.util.spec_from_file_location(
            name,
            path,
        )
    )

    if (
        spec is None
        or spec.loader is None
    ):
        raise RuntimeError(
            "unable to load accepted v1.0.262 runtime"
        )

    module = (
        importlib.util.module_from_spec(
            spec
        )
    )
    sys.modules[name] = module
    spec.loader.exec_module(
        module
    )

    return module


def original_descriptor(
    cls: type,
    name: str,
) -> Any:
    value = cls.__dict__.get(
        name
    )

    if value is None:
        raise RuntimeError(
            f"{cls.__name__}.{name} missing"
        )

    return value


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

    required = {
        "v1262_summary": (
            repo
            / V1262_SUMMARY_REL
        ),
        "v1257_summary": (
            repo
            / V1257_SUMMARY_REL
        ),
        "v1256_dates": (
            repo
            / V1256_DATES_REL
        ),
        "v1224_summary": (
            repo
            / V1224_SUMMARY_REL
        ),
        "v1229_evidence": (
            repo
            / V1229_EVIDENCE_REL
        ),
        "workflow": (
            repo
            / WORKFLOW_STATUS_REL
        ),
        "v1262_runner": (
            repo
            / V1262_RUNNER_REL
        ),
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

    s1262 = read_json(
        required["v1262_summary"]
    )

    if (
        s1262.get("decision")
        != "RESTART_TIMEZONE_SAFE_EAGER_STATE_PRIMING_EXACT_PARITY_PROVEN"
        or not s1262.get(
            "full_history_materialization_authorized"
        )
    ):
        raise RuntimeError(
            "v1.0.262 has not authorized full historical materialization"
        )

    s1257 = read_json(
        required["v1257_summary"]
    )

    if (
        s1257.get("decision")
        != "REQUIRED_DATE_SET_AND_SPARSE_WIDE_MATERIALIZATION_DESIGN_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.257 target-eligible date design is not proven"
        )

    manifest = read_json(
        required["v1256_dates"]
    )

    target_dates = list(
        manifest.get("dates")
        or []
    )

    if (
        len(target_dates) != 1282
        or target_dates
        != sorted(target_dates)
        or len(target_dates)
        != len(set(target_dates))
        or target_dates[0] != "2021-06-01"
        or target_dates[-1] != "2026-07-10"
    ):
        raise RuntimeError(
            "accepted target-eligible date manifest is not exact"
        )

    s1224 = read_json(
        required["v1224_summary"]
    )
    ev1229 = read_json(
        required["v1229_evidence"]
    )

    history = Path(
        ev1229["history"]
    )
    model_map = Path(
        s1224[
            "bound_model_map"
        ]["path"]
    )

    for label, path in {
        "history": history,
        "model_map": model_map,
    }.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing {label}: {path}"
            )

    disk = disk_guard(
        repo
    )

    out_dir = (
        repo
        / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest_path = (
        out_dir
        / "forecast_eligible_required_dates_v1264.json"
    )

    if manifest_path.is_file():
        existing = read_json(
            manifest_path
        )

        if (
            existing.get("decision")
            == "FORECAST_WARMUP_FRONTIER_BOUND"
        ):
            print(
                "--- existing warm-up frontier already bound ---"
            )
            print(
                f"is_ready:                     True"
            )
            print(
                f"decision:                     "
                f"{existing['decision']}"
            )
            print(
                f"target_eligible_dates:         "
                f"{existing['target_eligible_date_count']}"
            )
            print(
                f"warmup_excluded_dates:         "
                f"{existing['forecast_warmup_excluded_count']}"
            )
            print(
                f"first_forecast_eligible_date:  "
                f"{existing['first_forecast_eligible_date']}"
            )
            print(
                f"forecast_eligible_dates:       "
                f"{existing['forecast_eligible_date_count']}"
            )
            print(
                f"next_gate:                     "
                f"{existing['next_gate']}"
            )
            print(
                f"manifest:                      {manifest_path}"
            )
            return 0

    src_root = str(
        repo
        / "src"
    )
    repo_text = str(repo)

    if src_root not in sys.path:
        sys.path.insert(
            0,
            src_root,
        )

    if repo_text not in sys.path:
        sys.path.insert(
            0,
            repo_text,
        )

    accepted = load_module(
        required["v1262_runner"]
    )

    core = importlib.import_module(
        CORE_MODULE
    )
    replay = importlib.import_module(
        REPLAY_MODULE
    )

    HistoryStore = getattr(
        core,
        HISTORY_CLASS_NAME,
        None,
    )

    if HistoryStore is None:
        raise RuntimeError(
            f"{HISTORY_CLASS_NAME} missing"
        )

    print(
        "--- bind frozen v1.4.8 Forecast warm-up frontier v1.0.264 ---"
    )
    print(
        f"target-eligible date count:   {len(target_dates)}"
    )
    print(
        f"target date range:            {target_dates[0]} -> {target_dates[-1]}"
    )
    print(
        "history physical loads:       1"
    )
    print(
        "date multiprocessing:         NO"
    )
    print(
        "source mutation:              NO"
    )
    print()

    t0 = time.perf_counter()

    store = (
        HistoryStore.from_jsonl(
            history
        )
    )

    history_load_seconds = (
        time.perf_counter()
        - t0
    )

    original_completed = (
        store._completed
    )
    original_summarize = (
        store._summarize
    )

    adapter = (
        accepted.EagerPrimedHistoryAdapter(
            store,
            original_completed,
            original_summarize,
        )
    )

    prefix_cache = (
        accepted.ExpectedReturnPrefixValueCache(
            store
        )
    )

    def patched_completed(
        self: Any,
        kind: str,
        key: Any,
        as_of: Any,
    ) -> Any:
        return adapter.completed(
            kind,
            key,
            as_of,
        )

    def patched_summarize(
        self: Any,
        rows_or_proxy: Any,
    ) -> Any:
        if isinstance(
            rows_or_proxy,
            accepted.FastCompletedProxy,
        ):
            return adapter.summarize_proxy(
                rows_or_proxy
            )

        adapter.summarize_nonproxy_call_count += 1

        return original_summarize(
            rows_or_proxy
        )

    store._completed = types.MethodType(
        patched_completed,
        store,
    )
    store._summarize = types.MethodType(
        patched_summarize,
        store,
    )

    helper_nonproxy_fallbacks = 0

    def expected_return_helper(
        global_rows: Any,
    ) -> list[Any]:
        nonlocal helper_nonproxy_fallbacks

        if isinstance(
            global_rows,
            accepted.FastCompletedProxy,
        ):
            return prefix_cache.get(
                global_rows.key,
                global_rows.as_of,
            )

        helper_nonproxy_fallbacks += 1

        return [
            row.values[TARGET]
            for row in global_rows
            if row.values[TARGET] is not None
        ]

    core_source = Path(
        core.__file__
    ).read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )

    hotpath = accepted.find_hotpath(
        core_source,
        ast.parse(
            core_source
        ),
    )

    hot_restore = (
        accepted.build_patched_function(
            core,
            hotpath,
            expected_return_helper,
        )
    )

    loader_descriptor = (
        original_descriptor(
            HistoryStore,
            "from_jsonl",
        )
    )

    cached_loader_calls = 0

    def cached_from_jsonl(
        cls: type,
        path: Any,
    ) -> Any:
        nonlocal cached_loader_calls
        cached_loader_calls += 1
        return store

    HistoryStore.from_jsonl = classmethod(
        cached_from_jsonl
    )

    warmup_dates = []
    probe_records = []
    first_ready = None
    first_ready_profile = None

    try:
        for idx, decision_date in enumerate(
            target_dates
        ):
            temp_dir = (
                out_dir
                / (
                    ".tmp_frontier_date="
                    + decision_date
                )
            )

            if temp_dir.exists():
                shutil.rmtree(
                    temp_dir
                )

            temp_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            print(
                f"[frontier {idx + 1:04d}] "
                f"{decision_date} START",
                flush=True,
            )

            before_rows = (
                adapter.rows_advanced
            )

            argv = [
                "--repository-root",
                str(repo),
                "--history",
                str(history),
                "--model-map",
                str(model_map),
                "--decision-date",
                decision_date,
                "--output-root",
                str(temp_dir),
            ]

            invoke = accepted.invoke_replay_main(
                replay,
                argv,
            )

            replay_path = (
                temp_dir
                / REPLAY_FILENAME
            )

            if not replay_path.is_file():
                raise RuntimeError(
                    "frontier probe replay missing: "
                    f"{decision_date}"
                )

            rec = profile(
                replay_path
            )

            probe = {
                "decision_date": decision_date,
                "index_1_based": idx + 1,
                "elapsed_seconds": (
                    invoke["elapsed_seconds"]
                ),
                "returncode": (
                    invoke["returncode"]
                ),
                "profile": rec,
                "rows_advanced": (
                    adapter.rows_advanced
                    - before_rows
                ),
            }

            probe_records.append(
                probe
            )

            if (
                invoke["returncode"]
                != 0
            ):
                raise RuntimeError(
                    "frontier probe nonzero exit at "
                    f"{decision_date}: "
                    f"{invoke['returncode']}"
                )

            if full_ready(
                rec,
                decision_date,
            ):
                first_ready = (
                    decision_date
                )
                first_ready_profile = (
                    rec
                )

                ready_dir = (
                    out_dir
                    / (
                        "first_forecast_eligible_"
                        + decision_date
                    )
                )

                if ready_dir.exists():
                    shutil.rmtree(
                        ready_dir
                    )

                temp_dir.replace(
                    ready_dir
                )

                print(
                    f"[frontier] {decision_date} "
                    "FIRST 965-ROW FORECAST",
                    flush=True,
                )

                break

            if exact_zero(
                rec
            ):
                warmup_dates.append(
                    decision_date
                )

                print(
                    f"[frontier] {decision_date} "
                    "WARMUP_UNAVAILABLE rows=0",
                    flush=True,
                )

                shutil.rmtree(
                    temp_dir
                )

                # Keep cumulative history state, discard date-local summaries.
                adapter.summary_cache.clear()

                continue

            raise RuntimeError(
                "frontier probe produced neither exact zero-row warm-up "
                "nor normal 965-row Forecast at "
                f"{decision_date}: {rec}"
            )

    finally:
        HistoryStore.from_jsonl = (
            loader_descriptor
        )
        accepted.restore_patched_function(
            hot_restore
        )
        store._completed = (
            original_completed
        )
        store._summarize = (
            original_summarize
        )

    if first_ready is None:
        raise RuntimeError(
            "no Forecast-eligible date found in 1,282 target-eligible dates"
        )

    first_index = (
        target_dates.index(
            first_ready
        )
    )

    forecast_dates = (
        target_dates[
            first_index:
        ]
    )

    if (
        warmup_dates
        != target_dates[
            :first_index
        ]
    ):
        raise RuntimeError(
            "warm-up excluded dates are not the exact leading target-date prefix"
        )

    if helper_nonproxy_fallbacks != 0:
        raise RuntimeError(
            "expected_return helper used nonproxy fallback during frontier probing"
        )

    result = {
        "artifact_type": (
            "signalforge_v148_forecast_eligible_required_date_manifest"
        ),
        "runtime_version": VERSION,
        "is_ready": True,
        "decision": (
            "FORECAST_WARMUP_FRONTIER_BOUND"
        ),
        "target_eligible_date_count": (
            len(target_dates)
        ),
        "target_eligible_first_date": (
            target_dates[0]
        ),
        "target_eligible_last_date": (
            target_dates[-1]
        ),
        "forecast_warmup_excluded_count": (
            len(warmup_dates)
        ),
        "forecast_warmup_excluded_dates": (
            warmup_dates
        ),
        "first_forecast_eligible_date": (
            first_ready
        ),
        "first_forecast_eligible_profile": (
            first_ready_profile
        ),
        "forecast_eligible_date_count": (
            len(forecast_dates)
        ),
        "dates": (
            forecast_dates
        ),
        "last_forecast_eligible_date": (
            forecast_dates[-1]
        ),
        "membership_rule": (
            "date must first be v220 target-eligible; leading dates are "
            "excluded only while exact frozen v1.4.8 replay emits zero rows. "
            "The first normal 965-row date begins the Forecast-eligible panel. "
            "Any later zero/non-965 output remains a hard blocker."
        ),
        "history_load_seconds": (
            history_load_seconds
        ),
        "history_physical_load_count": 1,
        "cached_loader_calls": (
            cached_loader_calls
        ),
        "probe_count": (
            len(probe_records)
        ),
        "probe_records": (
            probe_records
        ),
        "adapter_rows_advanced": (
            adapter.rows_advanced
        ),
        "expected_return_proxy_iter_row_yields": (
            adapter.proxy_iter_row_yield_count
        ),
        "expected_return_nonproxy_fallbacks": (
            helper_nonproxy_fallbacks
        ),
        "disk": disk,
        "full_forecast_eligible_materialization_authorized": True,
        "next_gate": (
            "RUN_FULL_FORECAST_ELIGIBLE_HISTORICAL_MATERIALIZATION_V1265"
        ),
    }

    write_json(
        manifest_path,
        result,
    )

    summary_path = (
        out_dir
        / "forecast_warmup_frontier_summary_v1264.json"
    )

    write_json(
        summary_path,
        {
            key: value
            for key, value in result.items()
            if key != "probe_records"
        },
    )

    print()
    print(
        "--- compact result ---"
    )
    print(
        "is_ready:                     True"
    )
    print(
        "decision:                     FORECAST_WARMUP_FRONTIER_BOUND"
    )
    print(
        f"target_eligible_dates:         {len(target_dates)}"
    )
    print(
        f"warmup_excluded_dates:         {len(warmup_dates)}"
    )
    print(
        f"first_forecast_eligible_date:  {first_ready}"
    )
    print(
        f"forecast_eligible_dates:       {len(forecast_dates)}"
    )
    print(
        f"last_forecast_eligible_date:   {forecast_dates[-1]}"
    )
    print(
        f"frontier_probe_count:          {len(probe_records)}"
    )
    print(
        "full_materialization_authorized: True"
    )
    print(
        "next_gate:                    "
        "RUN_FULL_FORECAST_ELIGIBLE_HISTORICAL_MATERIALIZATION_V1265"
    )
    print(
        f"manifest:                      {manifest_path}"
    )
    print(
        f"summary:                       {summary_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
