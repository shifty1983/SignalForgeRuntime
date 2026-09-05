
from __future__ import annotations

import argparse
import bisect
import collections
import dataclasses
import hashlib
import importlib
import inspect
import json
import math
import shutil
import sys
import time
import types
from pathlib import Path
from typing import Any, Iterator

VERSION = "1.0.252"

V1251_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_completed_proxy_iteration_contract_v1251/"
    "v148_completed_proxy_iteration_contract_summary_v1251.json"
)
V1245_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_corrected_rolling_summary_shadow_v1245/"
    "v148_corrected_rolling_history_summary_shadow_summary_v1245.json"
)
V1224_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_model_map_binding_v1224/"
    "frozen_v148_model_map_binding_summary_v1224.json"
)
V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
V1237_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_three_date_single_load_replay_v1237/"
    "v148_three_date_single_load_replay_summary_v1237.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_july10_final_proxy_forecast_parity_v1252"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"

DECISION_DATE = "2026-07-10"
REPLAY_FILENAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_PROXY_OPERATIONS = {
    "__bool__",
    "__getitem__",
    "__iter__",
    "summary_token",
}
EXPECTED_FIELDS = (
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
)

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


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def canonical_row(obj: dict[str, Any]) -> bytes:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def semantic_multiset_hash(path: Path) -> tuple[str, int]:
    row_hashes = []
    row_count = 0

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            row_hashes.append(
                hashlib.sha256(
                    canonical_row(obj)
                ).digest()
            )
            row_count += 1

    row_hashes.sort()

    h = hashlib.sha256()
    for digest in row_hashes:
        h.update(digest)

    return h.hexdigest(), row_count


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def profile_forecast_file(path: Path) -> dict[str, Any]:
    rows = 0
    symbols = set()
    horizons = set()
    dates = set()
    seen_keys = set()
    duplicate_keys = 0
    missing = {
        field: 0
        for field in EXPECTED_FIELDS
    }

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            rows += 1

            symbol = str(
                obj.get("symbol", "")
            ).strip().upper()

            if symbol:
                symbols.add(symbol)

            day = obj.get("decision_date")
            if day not in (None, ""):
                dates.add(str(day)[:10])

            raw_horizon = (
                obj.get("horizon_days")
                if obj.get("horizon_days") not in (None, "")
                else obj.get("horizon")
            )

            try:
                horizon = int(raw_horizon)
                horizons.add(horizon)
            except Exception:
                horizon = None

            if symbol and horizon is not None:
                key = (
                    symbol,
                    horizon,
                )
                if key in seen_keys:
                    duplicate_keys += 1
                seen_keys.add(key)

            forecast = obj.get("forecast")
            if not isinstance(forecast, dict):
                forecast = {}

            for field in EXPECTED_FIELDS:
                if not finite(
                    forecast.get(field)
                ):
                    missing[field] += 1

    semantic_hash, semantic_count = (
        semantic_multiset_hash(path)
    )

    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "semantic_multiset_sha256": semantic_hash,
        "semantic_row_count": semantic_count,
        "row_count": rows,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "decision_dates": sorted(dates),
        "duplicate_symbol_horizon_keys": duplicate_keys,
        "missing_required_surface_field_counts": missing,
    }


def profile_blockers(profile: dict[str, Any]) -> list[str]:
    blockers = []

    if profile["row_count"] != EXPECTED_ROWS:
        blockers.append(
            f"forecast_row_count_not_{EXPECTED_ROWS}:{profile['row_count']}"
        )

    if profile["symbol_count"] != EXPECTED_SYMBOLS:
        blockers.append(
            f"forecast_symbol_count_not_{EXPECTED_SYMBOLS}:"
            f"{profile['symbol_count']}"
        )

    if set(profile["horizons"]) != EXPECTED_HORIZONS:
        blockers.append(
            f"forecast_horizons_not_expected:{profile['horizons']}"
        )

    if (
        profile["decision_dates"]
        and profile["decision_dates"] != [DECISION_DATE]
    ):
        blockers.append(
            f"forecast_decision_dates_not_exact_July10:"
            f"{profile['decision_dates']}"
        )

    if profile["duplicate_symbol_horizon_keys"] != 0:
        blockers.append(
            "duplicate_symbol_horizon_keys:"
            f"{profile['duplicate_symbol_horizon_keys']}"
        )

    for field, count in profile[
        "missing_required_surface_field_counts"
    ].items():
        if count != 0:
            blockers.append(
                f"missing_or_nonfinite_{field}:{count}"
            )

    return blockers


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
        return cls(
            mean=mean,
            n=n,
        )
    except Exception:
        return cls(
            mean,
            n,
        )


def mapping_for_kind(store: Any, kind: str) -> Any:
    return {
        "global": store._global,
        "symbol": store._symbol,
        "regime": store._regime,
        "symbol_regime": store._symbol_regime,
    }[kind]


class FastCompletedProxy:
    """
    Exact minimal _completed result proxy proven by v1.0.251.

    Required public behavior:
        bool(proxy)
        proxy[-1]
        iter(proxy)
        patched _summarize(proxy)

    The proxy never materializes rows[:stop].
    """

    __slots__ = (
        "adapter",
        "kind",
        "key",
        "as_of",
        "rows",
        "stop",
    )

    def __init__(
        self,
        adapter: "FinalFastHistoryAdapter",
        kind: str,
        key: Any,
        as_of: Any,
        rows: Any,
        stop: int,
    ):
        self.adapter = adapter
        self.kind = kind
        self.key = key
        self.as_of = as_of
        self.rows = rows
        self.stop = int(stop)

    def __bool__(self) -> bool:
        self.adapter.proxy_bool_call_count += 1
        return self.stop > 0

    def __getitem__(self, index: Any) -> Any:
        self.adapter.proxy_getitem_call_count += 1

        if isinstance(index, slice):
            self.adapter.proxy_slice_attempt_count += 1
            raise TypeError(
                "FastCompletedProxy slicing is not authorized by v1.0.251"
            )

        if not isinstance(index, int):
            raise TypeError(
                "FastCompletedProxy only supports integer indexing"
            )

        original_index = index

        if index < 0:
            index = self.stop + index

        if index < 0 or index >= self.stop:
            raise IndexError(
                "FastCompletedProxy index out of range"
            )

        if original_index != -1:
            self.adapter.proxy_non_minus_one_index_count += 1

        return self.rows[index]

    def __iter__(self) -> Iterator[Any]:
        self.adapter.proxy_iter_call_count += 1

        for i in range(self.stop):
            self.adapter.proxy_iter_row_yield_count += 1
            yield self.rows[i]


class FinalFastHistoryAdapter:
    """
    Frozen-v1.4.8 shadow adapter.

    It replaces expensive physical prefix construction + repeated _summarize
    rescans with:
        * a lightweight completed-prefix proxy;
        * corrected rolling seeded-target summaries proven by v1.0.245.

    It preserves exact HistoryRow exposure for the three non-summary operations
    physically proven by v1.0.251.
    """

    def __init__(
        self,
        store: Any,
        original_completed: Any,
        original_summarize: Any,
    ):
        self.store = store
        self.original_completed = original_completed
        self.original_summarize = original_summarize

        self.default_summary = original_summarize(())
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

        self.summary_cache: dict[
            tuple[str, Any, Any],
            Any,
        ] = {}

        self.completed_call_count = 0
        self.summarize_proxy_call_count = 0
        self.summarize_nonproxy_call_count = 0

        self.rows_advanced = 0
        self.decreasing_asof_count = 0
        self.original_fallback_count = 0

        self.proxy_bool_call_count = 0
        self.proxy_getitem_call_count = 0
        self.proxy_iter_call_count = 0
        self.proxy_iter_row_yield_count = 0
        self.proxy_slice_attempt_count = 0
        self.proxy_non_minus_one_index_count = 0

        self.missing_scope_count = 0
        self.ignored_noncontract_value_count = 0

    def _ensure_state(
        self,
        kind: str,
        key: Any,
    ) -> dict[str, Any]:
        state_key = (
            kind,
            key,
        )

        if state_key not in self.state:
            self.state[state_key] = {
                "cursor": 0,
                "last_as_of": None,
                "sums": collections.Counter(),
                "counts": collections.Counter(),
            }

        return self.state[state_key]

    def completed(
        self,
        kind: str,
        key: Any,
        as_of: Any,
    ) -> FastCompletedProxy:
        self.completed_call_count += 1

        mapping = mapping_for_kind(
            self.store,
            kind,
        )
        rows = mapping.get(
            key,
            (),
        )

        target_dates = self.store._target_keys.get(
            (
                kind,
                key,
            ),
            (),
        )

        if not rows and not target_dates:
            self.missing_scope_count += 1

        stop = bisect.bisect_left(
            target_dates,
            as_of,
        )

        return FastCompletedProxy(
            adapter=self,
            kind=kind,
            key=key,
            as_of=as_of,
            rows=rows,
            stop=stop,
        )

    def summarize_proxy(
        self,
        proxy: FastCompletedProxy,
    ) -> Any:
        self.summarize_proxy_call_count += 1

        cache_key = (
            proxy.kind,
            proxy.key,
            proxy.as_of,
        )

        cached = self.summary_cache.get(
            cache_key
        )

        if cached is not None:
            return cached

        state = self._ensure_state(
            proxy.kind,
            proxy.key,
        )

        if (
            state["last_as_of"] is not None
            and proxy.as_of < state["last_as_of"]
        ):
            self.decreasing_asof_count += 1
            self.original_fallback_count += 1

            original = self.original_summarize(
                self.original_completed(
                    proxy.kind,
                    proxy.key,
                    proxy.as_of,
                )
            )

            self.summary_cache[
                cache_key
            ] = original

            return original

        rows = proxy.rows
        stop = proxy.stop

        while state["cursor"] < stop:
            row = rows[
                state["cursor"]
            ]

            for target, value in row.values.items():
                if target not in self.target_set:
                    if value is not None:
                        self.ignored_noncontract_value_count += 1
                    continue

                if value is not None:
                    state["sums"][target] += value
                    state["counts"][target] += 1

            state["cursor"] += 1
            self.rows_advanced += 1

        state["last_as_of"] = proxy.as_of

        out = {}

        for target in self.target_universe:
            n = int(
                state["counts"].get(
                    target,
                    0,
                )
            )

            if n > 0:
                out[target] = clone_summary(
                    self.default_summary[target],
                    mean=(
                        state["sums"][target]
                        / n
                    ),
                    n=n,
                )
            else:
                out[target] = self.default_summary[
                    target
                ]

        self.summary_cache[
            cache_key
        ] = out

        return out


def original_descriptor(
    cls: type,
    name: str,
) -> Any:
    descriptor = cls.__dict__.get(
        name
    )

    if descriptor is None:
        raise RuntimeError(
            f"{cls.__name__}.{name} descriptor missing"
        )

    return descriptor


def invoke_replay_main(
    replay_module: Any,
    argv: list[str],
) -> dict[str, Any]:
    fn = replay_module.main
    sig = inspect.signature(fn)
    prior_argv = list(
        sys.argv
    )
    start = time.perf_counter()

    try:
        if len(sig.parameters) == 0:
            sys.argv = [
                str(
                    getattr(
                        replay_module,
                        "__file__",
                        "calibrated_replay",
                    )
                ),
                *argv,
            ]
            result = fn()
        else:
            result = fn(
                argv
            )

        if result is None:
            code = 0
        elif isinstance(result, int):
            code = result
        else:
            try:
                code = int(
                    result
                )
            except Exception:
                code = 0

        return {
            "returncode": code,
            "elapsed_seconds": (
                time.perf_counter()
                - start
            ),
            "main_signature": str(
                sig
            ),
            "result_repr": repr(
                result
            ),
        }

    except SystemExit as exc:
        raw_code = exc.code
        if raw_code is None:
            raw_code = 0

        try:
            code = int(
                raw_code
            )
        except Exception:
            code = 1

        return {
            "returncode": code,
            "elapsed_seconds": (
                time.perf_counter()
                - start
            ),
            "main_signature": str(
                sig
            ),
            "system_exit": True,
        }

    finally:
        sys.argv = prior_argv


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
        "v1251_summary": repo / V1251_SUMMARY_REL,
        "v1245_summary": repo / V1245_SUMMARY_REL,
        "v1224_summary": repo / V1224_SUMMARY_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "v1237_summary": repo / V1237_SUMMARY_REL,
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

    disk_events = [
        disk_guard(
            repo,
            "v1252_start",
        )
    ]

    s1251 = read_json(
        required["v1251_summary"]
    )

    if (
        s1251.get("decision")
        != "V148_FINAL_MINIMAL_COMPLETED_PROXY_CONTRACT_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.251 final completed-proxy contract is not proven"
        )

    if (
        set(
            s1251.get(
                "required_operations"
            )
            or []
        )
        != EXPECTED_PROXY_OPERATIONS
    ):
        raise RuntimeError(
            "v1.0.251 required operations differ from final expected contract"
        )

    if (
        s1251.get(
            "index_expressions"
        )
        != ["-1"]
        or s1251.get(
            "returned_history_row_attributes"
        )
        != ["target_dt"]
        or s1251.get(
            "iteration_history_row_value_keys"
        )
        != ["expected_return"]
        or not s1251.get(
            "bounded_minimal_proxy_contract"
        )
    ):
        raise RuntimeError(
            "v1.0.251 exact proxy semantics are incomplete"
        )

    s1245 = read_json(
        required["v1245_summary"]
    )

    if (
        s1245.get("decision")
        != "CORRECTED_ROLLING_HISTORY_SUMMARY_SHADOW_PARITY_PROVEN"
        or s1245.get(
            "summary_parity_pass_count"
        ) != 70
        or s1245.get(
            "summary_parity_mismatch_count"
        ) != 0
        or not s1245.get(
            "repeat_query_parity_all"
        )
    ):
        raise RuntimeError(
            "v1.0.245 corrected rolling summary parity contract incomplete"
        )

    s1224 = read_json(
        required["v1224_summary"]
    )

    if (
        s1224.get("decision")
        != "FROZEN_V148_MODEL_MAP_BINDING_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.224 frozen model map binding is not proven"
        )

    ev1229 = read_json(
        required["v1229_evidence"]
    )
    s1237 = read_json(
        required["v1237_summary"]
    )

    history = Path(
        ev1229["history"]
    )
    model_map = Path(
        s1224["bound_model_map"]["path"]
    )
    reference = (
        Path(
            ev1229["canary"]["output_root"]
        )
        / REPLAY_FILENAME
    )

    for label, path in {
        "history": history,
        "model_map": model_map,
        "reference": reference,
    }.items():
        if not path.is_file():
            raise RuntimeError(
                f"required {label} missing: {path}"
            )

    baseline_july10_seconds = (
        (
            s1237.get(
                "date_results"
            )
            or {}
        )
        .get(
            DECISION_DATE,
            {},
        )
        .get(
            "elapsed_seconds"
        )
    )

    if baseline_july10_seconds is None:
        baseline_july10_seconds = 629.109

    src_root = str(
        repo / "src"
    )
    repo_text = str(
        repo
    )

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
            f"{HISTORY_CLASS_NAME} missing from {CORE_MODULE}"
        )

    print(
        "--- v1.4.8 July10 final-proxy Forecast parity v1.0.252 ---"
    )
    print(
        f"decision date:                {DECISION_DATE}"
    )
    print(
        f"history:                      {history}"
    )
    print(
        f"history bytes:                {history.stat().st_size}"
    )
    print(
        f"model map:                    {model_map}"
    )
    print(
        f"accepted reference:           {reference}"
    )
    print(
        f"baseline July10 seconds:      {baseline_july10_seconds}"
    )
    print(
        "proxy contract:               bool + [-1] + iter + summary"
    )
    print(
        "history physical load target: 1"
    )
    print(
        "process count:                1"
    )
    print(
        "frozen Forecast source edit:  NO"
    )
    print()

    print(
        "--- one-time Forecast history load ---",
        flush=True,
    )

    load_start = time.perf_counter()
    store = HistoryStore.from_jsonl(
        history
    )
    history_load_seconds = (
        time.perf_counter()
        - load_start
    )

    print(
        f"history load seconds:         "
        f"{history_load_seconds:.3f}",
        flush=True,
    )
    print()

    original_completed = (
        store._completed
    )
    original_summarize = (
        store._summarize
    )

    adapter = FinalFastHistoryAdapter(
        store=store,
        original_completed=original_completed,
        original_summarize=original_summarize,
    )

    default_contract = {
        str(target): normalize_summary_value(
            value
        )
        for target, value
        in adapter.default_summary.items()
    }

    if len(
        adapter.target_universe
    ) != 9:
        raise RuntimeError(
            f"expected 9 seeded Forecast targets; "
            f"found {len(adapter.target_universe)}"
        )

    if any(
        set(summary) != {"mean", "n"}
        for summary in default_contract.values()
    ):
        raise RuntimeError(
            "TargetSummary contract is not exact mean/n"
        )

    def patched_completed(
        self: Any,
        kind: str,
        key: Any,
        as_of: Any,
    ) -> FastCompletedProxy:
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
            FastCompletedProxy,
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

    original_from_jsonl_descriptor = (
        original_descriptor(
            HistoryStore,
            "from_jsonl",
        )
    )

    cached_loader_call_count = 0

    def cached_from_jsonl(
        cls: type,
        path: Any,
    ) -> Any:
        nonlocal cached_loader_call_count
        cached_loader_call_count += 1
        return store

    HistoryStore.from_jsonl = classmethod(
        cached_from_jsonl
    )

    out_dir = (
        repo / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_dir = (
        out_dir
        / ".replay_2026-07-10.tmp_v1252"
    )
    final_dir = (
        out_dir
        / "replay_2026-07-10"
    )

    if temp_dir.exists():
        shutil.rmtree(
            temp_dir
        )

    temp_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    argv = [
        "--repository-root",
        str(repo),
        "--history",
        str(history),
        "--model-map",
        str(model_map),
        "--decision-date",
        DECISION_DATE,
        "--output-root",
        str(temp_dir),
    ]

    print(
        "--- optimized July10 Forecast replay ---",
        flush=True,
    )

    try:
        invoke = invoke_replay_main(
            replay,
            argv,
        )
    finally:
        HistoryStore.from_jsonl = (
            original_from_jsonl_descriptor
        )
        store._completed = (
            original_completed
        )
        store._summarize = (
            original_summarize
        )

    candidate = (
        temp_dir
        / REPLAY_FILENAME
    )

    blockers = []
    warnings = []

    if invoke[
        "returncode"
    ] != 0:
        blockers.append(
            "optimized_replay_nonzero_exit:"
            f"{invoke['returncode']}"
        )

    candidate_profile = None

    if not candidate.is_file():
        blockers.append(
            f"expected_replay_file_missing:{candidate}"
        )
    else:
        candidate_profile = (
            profile_forecast_file(
                candidate
            )
        )
        blockers.extend(
            profile_blockers(
                candidate_profile
            )
        )

    reference_profile = (
        profile_forecast_file(
            reference
        )
    )

    reference_profile_blockers = (
        profile_blockers(
            reference_profile
        )
    )

    if reference_profile_blockers:
        blockers.extend(
            "reference_" + b
            for b in reference_profile_blockers
        )

    semantic_parity = False
    exact_byte_parity = False

    if candidate_profile is not None:
        semantic_parity = (
            candidate_profile[
                "semantic_multiset_sha256"
            ]
            == reference_profile[
                "semantic_multiset_sha256"
            ]
            and candidate_profile[
                "semantic_row_count"
            ]
            == reference_profile[
                "semantic_row_count"
            ]
        )

        exact_byte_parity = (
            candidate_profile[
                "sha256"
            ]
            == reference_profile[
                "sha256"
            ]
        )

        if not semantic_parity:
            blockers.append(
                "July10_semantic_persistence_parity_failed"
            )

        if not exact_byte_parity:
            blockers.append(
                "July10_exact_byte_persistence_parity_failed"
            )

    if cached_loader_call_count != 1:
        blockers.append(
            "cached_history_loader_call_count_not_one:"
            f"{cached_loader_call_count}"
        )

    if adapter.completed_call_count == 0:
        blockers.append(
            "fast_completed_proxy_never_used"
        )

    if adapter.summarize_proxy_call_count == 0:
        blockers.append(
            "fast_proxy_summary_never_used"
        )

    if (
        adapter.original_fallback_count
        != 0
    ):
        blockers.append(
            "fast_adapter_used_original_prefix_summary_fallback:"
            f"{adapter.original_fallback_count}"
        )

    if (
        adapter.decreasing_asof_count
        != 0
    ):
        blockers.append(
            "decreasing_asof_detected:"
            f"{adapter.decreasing_asof_count}"
        )

    if (
        adapter.proxy_slice_attempt_count
        != 0
    ):
        blockers.append(
            "unproven_proxy_slice_operation_attempted:"
            f"{adapter.proxy_slice_attempt_count}"
        )

    if (
        adapter.proxy_non_minus_one_index_count
        != 0
    ):
        blockers.append(
            "unproven_proxy_integer_index_operation_attempted:"
            f"{adapter.proxy_non_minus_one_index_count}"
        )

    # v1.0.251 physically proved all three non-summary behaviors. Requiring
    # their exercise in this exact July10 replay proves the final proxy path is
    # not merely dormant.
    if (
        adapter.proxy_bool_call_count
        == 0
    ):
        blockers.append(
            "proven_proxy_bool_contract_not_exercised"
        )

    if (
        adapter.proxy_getitem_call_count
        == 0
    ):
        blockers.append(
            "proven_proxy_getitem_contract_not_exercised"
        )

    if (
        adapter.proxy_iter_call_count
        == 0
    ):
        blockers.append(
            "proven_proxy_iter_contract_not_exercised"
        )

    replay_seconds = float(
        invoke[
            "elapsed_seconds"
        ]
    )

    speedup_ratio = (
        float(
            baseline_july10_seconds
        )
        / replay_seconds
        if replay_seconds > 0
        else None
    )

    if (
        speedup_ratio is not None
        and speedup_ratio <= 1.0
    ):
        warnings.append(
            "optimized July10 Forecast replay did not outperform "
            "v1.0.237 baseline"
        )

    if (
        adapter.ignored_noncontract_value_count
        != 0
    ):
        warnings.append(
            "non-null history values outside seeded Forecast target universe:"
            f"{adapter.ignored_noncontract_value_count}"
        )

    ready = not blockers

    if ready:
        decision = (
            "JULY10_FINAL_PROXY_FAST_HISTORY_FORECAST_EXACT_PARITY_PROVEN"
        )
        next_gate = (
            "BUILD_THREE_DATE_FINAL_PROXY_CHRONOLOGICAL_PARITY_CANARY"
        )
    else:
        decision = (
            "JULY10_FINAL_PROXY_FAST_HISTORY_FORECAST_PARITY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_FORECAST_PARITY_OR_FINAL_PROXY_RUNTIME_CONTRACT"
        )

    if ready:
        if final_dir.exists():
            shutil.rmtree(
                final_dir
            )

        temp_dir.replace(
            final_dir
        )

        candidate = (
            final_dir
            / REPLAY_FILENAME
        )

        candidate_profile = (
            profile_forecast_file(
                candidate
            )
        )

    disk_events.append(
        disk_guard(
            repo,
            "v1252_end",
        )
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_july10_final_proxy_fast_history_forecast_parity_evidence"
        ),
        "runtime_version": VERSION,
        "decision_date": DECISION_DATE,
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "model_map": str(model_map),
        "reference": str(reference),
        "history_load_seconds": history_load_seconds,
        "history_physical_load_count": 1,
        "cached_history_loader_call_count": (
            cached_loader_call_count
        ),
        "final_proxy_contract": {
            "required_operations": sorted(
                EXPECTED_PROXY_OPERATIONS
            ),
            "authorized_index_expressions": [
                "-1"
            ],
            "authorized_indexed_row_attributes": [
                "target_dt"
            ],
            "authorized_iteration_row_value_keys": [
                "expected_return"
            ],
        },
        "adapter": {
            "target_universe": [
                str(x)
                for x
                in adapter.target_universe
            ],
            "default_summary_contract": (
                default_contract
            ),
            "completed_call_count": (
                adapter.completed_call_count
            ),
            "summarize_proxy_call_count": (
                adapter.summarize_proxy_call_count
            ),
            "summarize_nonproxy_call_count": (
                adapter.summarize_nonproxy_call_count
            ),
            "state_key_count": len(
                adapter.state
            ),
            "summary_cache_count": len(
                adapter.summary_cache
            ),
            "rows_advanced": (
                adapter.rows_advanced
            ),
            "decreasing_asof_count": (
                adapter.decreasing_asof_count
            ),
            "original_fallback_count": (
                adapter.original_fallback_count
            ),
            "proxy_bool_call_count": (
                adapter.proxy_bool_call_count
            ),
            "proxy_getitem_call_count": (
                adapter.proxy_getitem_call_count
            ),
            "proxy_iter_call_count": (
                adapter.proxy_iter_call_count
            ),
            "proxy_iter_row_yield_count": (
                adapter.proxy_iter_row_yield_count
            ),
            "proxy_slice_attempt_count": (
                adapter.proxy_slice_attempt_count
            ),
            "proxy_non_minus_one_index_count": (
                adapter.proxy_non_minus_one_index_count
            ),
            "missing_scope_count": (
                adapter.missing_scope_count
            ),
            "ignored_noncontract_value_count": (
                adapter.ignored_noncontract_value_count
            ),
        },
        "invoke": invoke,
        "candidate_profile": candidate_profile,
        "reference_profile": reference_profile,
        "semantic_parity": semantic_parity,
        "exact_byte_parity": exact_byte_parity,
        "baseline_july10_seconds": (
            baseline_july10_seconds
        ),
        "optimized_replay_seconds": (
            replay_seconds
        ),
        "Forecast_replay_speedup_ratio": (
            speedup_ratio
        ),
        "frozen_forecast_source_modified": False,
        "full_history_materialization_authorized": False,
        "three_date_final_proxy_chronological_parity_authorized": ready,
        "disk_events": disk_events,
    }

    evidence_path = (
        out_dir
        / "v148_july10_final_proxy_fast_history_forecast_parity_evidence_v1252.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_july10_final_proxy_fast_history_forecast_parity_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "decision_date": DECISION_DATE,
        "history_load_seconds": (
            history_load_seconds
        ),
        "history_physical_load_count": 1,
        "cached_history_loader_call_count": (
            cached_loader_call_count
        ),
        "fast_completed_calls": (
            adapter.completed_call_count
        ),
        "fast_summarize_proxy_calls": (
            adapter.summarize_proxy_call_count
        ),
        "fast_original_fallback_count": (
            adapter.original_fallback_count
        ),
        "decreasing_asof_count": (
            adapter.decreasing_asof_count
        ),
        "proxy_bool_calls": (
            adapter.proxy_bool_call_count
        ),
        "proxy_getitem_calls": (
            adapter.proxy_getitem_call_count
        ),
        "proxy_iter_calls": (
            adapter.proxy_iter_call_count
        ),
        "proxy_iter_row_yields": (
            adapter.proxy_iter_row_yield_count
        ),
        "proxy_slice_attempts": (
            adapter.proxy_slice_attempt_count
        ),
        "proxy_non_minus_one_index_count": (
            adapter.proxy_non_minus_one_index_count
        ),
        "fast_state_key_count": len(
            adapter.state
        ),
        "fast_rows_advanced": (
            adapter.rows_advanced
        ),
        "candidate_row_count": (
            candidate_profile[
                "row_count"
            ]
            if candidate_profile
            else None
        ),
        "candidate_symbol_count": (
            candidate_profile[
                "symbol_count"
            ]
            if candidate_profile
            else None
        ),
        "candidate_horizons": (
            candidate_profile[
                "horizons"
            ]
            if candidate_profile
            else None
        ),
        "July10_semantic_parity": (
            semantic_parity
        ),
        "July10_exact_byte_parity": (
            exact_byte_parity
        ),
        "baseline_july10_seconds": (
            baseline_july10_seconds
        ),
        "optimized_replay_seconds": (
            replay_seconds
        ),
        "Forecast_replay_speedup_ratio": (
            speedup_ratio
        ),
        "three_date_final_proxy_chronological_parity_authorized": ready,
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
        / "v148_july10_final_proxy_fast_history_forecast_parity_summary_v1252.json"
    )
    write_json(
        summary_path,
        summary,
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
        f"history_load_seconds:         "
        f"{history_load_seconds:.3f}"
    )
    print(
        "history_physical_load_count:  1"
    )
    print(
        f"cached_loader_calls:          "
        f"{cached_loader_call_count}"
    )
    print(
        f"fast_completed_calls:         "
        f"{adapter.completed_call_count}"
    )
    print(
        f"fast_summarize_calls:         "
        f"{adapter.summarize_proxy_call_count}"
    )
    print(
        f"fast_original_fallbacks:      "
        f"{adapter.original_fallback_count}"
    )
    print(
        f"decreasing_asof_count:        "
        f"{adapter.decreasing_asof_count}"
    )
    print(
        f"proxy_bool_calls:             "
        f"{adapter.proxy_bool_call_count}"
    )
    print(
        f"proxy_getitem_calls:          "
        f"{adapter.proxy_getitem_call_count}"
    )
    print(
        f"proxy_iter_calls:             "
        f"{adapter.proxy_iter_call_count}"
    )
    print(
        f"proxy_iter_row_yields:        "
        f"{adapter.proxy_iter_row_yield_count}"
    )
    print(
        f"proxy_slice_attempts:         "
        f"{adapter.proxy_slice_attempt_count}"
    )
    print(
        f"proxy_non_minus_one_indices:  "
        f"{adapter.proxy_non_minus_one_index_count}"
    )
    print(
        f"fast_state_keys:              "
        f"{len(adapter.state)}"
    )
    print(
        f"fast_rows_advanced:           "
        f"{adapter.rows_advanced}"
    )
    print(
        f"candidate_rows:               "
        f"{candidate_profile['row_count'] if candidate_profile else None}"
    )
    print(
        f"candidate_symbols:            "
        f"{candidate_profile['symbol_count'] if candidate_profile else None}"
    )
    print(
        f"candidate_horizons:           "
        f"{candidate_profile['horizons'] if candidate_profile else None}"
    )
    print(
        f"July10_semantic_parity:       "
        f"{semantic_parity}"
    )
    print(
        f"July10_exact_byte_parity:     "
        f"{exact_byte_parity}"
    )
    print(
        f"baseline_july10_seconds:      "
        f"{baseline_july10_seconds}"
    )
    print(
        f"optimized_replay_seconds:     "
        f"{replay_seconds:.3f}"
    )

    if speedup_ratio is not None:
        print(
            f"Forecast_speedup_ratio:       "
            f"{speedup_ratio:.2f}x"
        )
    else:
        print(
            "Forecast_speedup_ratio:       None"
        )

    print(
        f"three_date_final_authorized:  "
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
