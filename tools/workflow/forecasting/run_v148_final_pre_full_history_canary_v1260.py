
from __future__ import annotations

import argparse
import ast
import bisect
import collections
import copy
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

VERSION = "1.0.260"

DATES = (
    "2022-06-01",
    "2024-01-02",
    "2026-07-10",
)
RESTART_FLOOR = "2024-01-02"
RESTART_TEST_DATE = "2026-07-10"

REPLAY_FILENAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

V1259_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_july10_expected_return_cache_integration_v1259/"
    "v148_july10_expected_return_cache_forecast_integration_summary_v1259.json"
)
V1257_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_sparse_wide_materialization_contract_reconciliation_v1257/"
    "v148_sparse_wide_materialization_contract_reconciliation_summary_v1257.json"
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
    "artifacts/current_run/04_v148_final_pre_full_history_canary_v1260"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"

TARGET = "expected_return"
HELPER_NAME = "__sf_expected_return_prefix_values_v1260"

EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_FIELDS = (
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
)

BASELINE_SECONDS_FALLBACK = {
    "2022-06-01": 100.527,
    "2024-01-02": 289.789,
    "2026-07-10": 629.109,
}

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
    missing = {field: 0 for field in EXPECTED_FIELDS}

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            rows += 1

            symbol = str(obj.get("symbol", "")).strip().upper()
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
                key = (symbol, horizon)
                if key in seen_keys:
                    duplicate_keys += 1
                seen_keys.add(key)

            forecast = obj.get("forecast")
            if not isinstance(forecast, dict):
                forecast = {}

            for field in EXPECTED_FIELDS:
                if not finite(forecast.get(field)):
                    missing[field] += 1

    semantic_hash, semantic_count = semantic_multiset_hash(path)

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


def profile_blockers(
    profile: dict[str, Any],
    decision_date: str,
) -> list[str]:
    blockers = []

    if profile["row_count"] != EXPECTED_ROWS:
        blockers.append(
            f"forecast_row_count_not_{EXPECTED_ROWS}:{profile['row_count']}"
        )

    if profile["symbol_count"] != EXPECTED_SYMBOLS:
        blockers.append(
            f"forecast_symbol_count_not_{EXPECTED_SYMBOLS}:{profile['symbol_count']}"
        )

    if set(profile["horizons"]) != EXPECTED_HORIZONS:
        blockers.append(
            f"forecast_horizons_not_expected:{profile['horizons']}"
        )

    if (
        profile["decision_dates"]
        and profile["decision_dates"] != [decision_date]
    ):
        blockers.append(
            f"forecast_decision_dates_not_exact_{decision_date}:"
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

    return {str(k): v for k, v in raw.items()}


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


def mapping_for_kind(store: Any, kind: str) -> Any:
    return {
        "global": store._global,
        "symbol": store._symbol,
        "regime": store._regime,
        "symbol_regime": store._symbol_regime,
    }[kind]


class FastCompletedProxy:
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
                "FastCompletedProxy slicing is not authorized"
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
    def __init__(
        self,
        store: Any,
        original_completed: Any,
        original_summarize: Any,
        resume_floor: Any | None = None,
    ):
        self.store = store
        self.original_completed = original_completed
        self.original_summarize = original_summarize
        self.resume_floor = resume_floor

        self.default_summary = original_summarize(())
        self.target_universe = tuple(self.default_summary.keys())
        self.target_set = set(self.target_universe)

        self.state: dict[tuple[str, Any], dict[str, Any]] = {}
        self.summary_cache: dict[tuple[str, Any, Any], Any] = {}

        self.completed_call_count = 0
        self.summarize_proxy_call_count = 0
        self.summarize_nonproxy_call_count = 0

        self.rows_advanced = 0
        self.rows_primed = 0
        self.primed_state_key_count = 0

        self.decreasing_asof_count = 0
        self.original_fallback_count = 0

        self.proxy_bool_call_count = 0
        self.proxy_getitem_call_count = 0
        self.proxy_iter_call_count = 0
        self.proxy_iter_row_yield_count = 0
        self.proxy_slice_attempt_count = 0
        self.proxy_non_minus_one_index_count = 0

    def counters(self) -> dict[str, int]:
        return {
            "completed_call_count": self.completed_call_count,
            "summarize_proxy_call_count": self.summarize_proxy_call_count,
            "summarize_nonproxy_call_count": self.summarize_nonproxy_call_count,
            "rows_advanced": self.rows_advanced,
            "rows_primed": self.rows_primed,
            "primed_state_key_count": self.primed_state_key_count,
            "decreasing_asof_count": self.decreasing_asof_count,
            "original_fallback_count": self.original_fallback_count,
            "proxy_bool_call_count": self.proxy_bool_call_count,
            "proxy_getitem_call_count": self.proxy_getitem_call_count,
            "proxy_iter_call_count": self.proxy_iter_call_count,
            "proxy_iter_row_yield_count": self.proxy_iter_row_yield_count,
            "proxy_slice_attempt_count": self.proxy_slice_attempt_count,
            "proxy_non_minus_one_index_count": self.proxy_non_minus_one_index_count,
            "state_key_count": len(self.state),
        }

    @staticmethod
    def delta(
        before: dict[str, int],
        after: dict[str, int],
    ) -> dict[str, int]:
        return {
            key: int(after.get(key, 0)) - int(before.get(key, 0))
            for key in sorted(set(before) | set(after))
        }

    def _new_state(self) -> dict[str, Any]:
        return {
            "cursor": 0,
            "last_as_of": None,
            "sums": collections.Counter(),
            "counts": collections.Counter(),
        }

    def _apply_row(
        self,
        state: dict[str, Any],
        row: Any,
    ) -> None:
        for target, value in row.values.items():
            if target not in self.target_set:
                continue

            if value is not None:
                state["sums"][target] += value
                state["counts"][target] += 1

    def _ensure_state(
        self,
        kind: str,
        key: Any,
        rows: Any,
    ) -> dict[str, Any]:
        state_key = (kind, key)

        if state_key in self.state:
            return self.state[state_key]

        state = self._new_state()

        if self.resume_floor is not None:
            target_dates = self.store._target_keys.get(
                (kind, key),
                (),
            )
            prime_stop = bisect.bisect_left(
                target_dates,
                self.resume_floor,
            )

            for idx in range(prime_stop):
                self._apply_row(
                    state,
                    rows[idx],
                )

            state["cursor"] = prime_stop
            state["last_as_of"] = self.resume_floor

            self.rows_primed += prime_stop
            self.primed_state_key_count += 1

        self.state[state_key] = state
        return state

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
        rows = mapping.get(key, ())

        target_dates = self.store._target_keys.get(
            (kind, key),
            (),
        )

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
            proxy.rows,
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
            self.summary_cache[cache_key] = original
            return original

        while state["cursor"] < proxy.stop:
            row = proxy.rows[state["cursor"]]
            self._apply_row(
                state,
                row,
            )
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
                    mean=state["sums"][target] / n,
                    n=n,
                )
            else:
                out[target] = self.default_summary[target]

        self.summary_cache[cache_key] = out
        return out


class ExpectedReturnPrefixValueCache:
    def __init__(self, store: Any):
        self.dates: dict[Any, list[Any]] = {}
        self.values: dict[Any, list[Any]] = {}

        self.current_stop: dict[Any, int] = {}
        self.current_prefix: dict[Any, list[Any]] = {}

        self.build_rows_scanned = 0
        self.build_nonnull_values = 0
        self.build_monotone_failures = 0

        self.query_count = 0
        self.hit_count = 0
        self.miss_count = 0
        self.prefix_values_copied = 0

        start = time.perf_counter()

        for key, rows in store._global.items():
            dates = []
            values = []
            last_dt = None

            for row in rows:
                self.build_rows_scanned += 1

                if (
                    last_dt is not None
                    and row.target_dt < last_dt
                ):
                    self.build_monotone_failures += 1

                last_dt = row.target_dt

                value = row.values.get(TARGET)

                if value is None:
                    continue

                dates.append(row.target_dt)
                values.append(value)
                self.build_nonnull_values += 1

            self.dates[key] = dates
            self.values[key] = values

        self.build_seconds = time.perf_counter() - start

    def get(
        self,
        key: Any,
        as_of: Any,
    ) -> list[Any]:
        self.query_count += 1

        dates = self.dates.get(key, [])
        values = self.values.get(key, [])

        stop = bisect.bisect_left(
            dates,
            as_of,
        )

        if (
            self.current_stop.get(key) == stop
            and key in self.current_prefix
        ):
            self.hit_count += 1
            return self.current_prefix[key]

        self.miss_count += 1

        prefix = list(values[:stop])
        self.prefix_values_copied += stop

        self.current_stop[key] = stop
        self.current_prefix[key] = prefix

        return prefix


def seg(source: str, node: ast.AST | None) -> str:
    if node is None:
        return ""

    try:
        return ast.get_source_segment(source, node) or ast.unparse(node)
    except Exception:
        return ""


def parent_map(root: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}

    for node in ast.walk(root):
        for child in ast.iter_child_nodes(node):
            out[child] = node

    return out


def find_hotpath(
    source: str,
    tree: ast.Module,
) -> dict[str, Any]:
    parents = parent_map(tree)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.ListComp):
            continue

        text = seg(source, node)

        if (
            "global_rows" not in text
            or "expected_return" not in text
        ):
            continue

        current: ast.AST = node
        fn = None
        cls = None

        while current in parents:
            current = parents[current]

            if (
                fn is None
                and isinstance(
                    current,
                    (ast.FunctionDef, ast.AsyncFunctionDef),
                )
            ):
                fn = current

            if isinstance(current, ast.ClassDef):
                cls = current
                break

        matches.append({
            "node": node,
            "function": fn,
            "class": cls,
            "source": text,
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one global_rows expected_return ListComp; "
            f"found {len(matches)}"
        )

    rec = matches[0]

    if rec["function"] is None:
        raise RuntimeError(
            "expected_return ListComp containing function not found"
        )

    return rec


class HotpathTransformer(ast.NodeTransformer):
    def __init__(self, target_lineno: int):
        self.target_lineno = target_lineno
        self.replacement_count = 0

    def visit_ListComp(self, node: ast.ListComp) -> Any:
        if node.lineno == self.target_lineno:
            self.replacement_count += 1

            call = ast.Call(
                func=ast.Name(
                    id=HELPER_NAME,
                    ctx=ast.Load(),
                ),
                args=[
                    ast.Name(
                        id="global_rows",
                        ctx=ast.Load(),
                    )
                ],
                keywords=[],
            )

            return ast.copy_location(
                call,
                node,
            )

        return self.generic_visit(node)


def runtime_owner_and_descriptor(
    module: Any,
    class_node: ast.ClassDef | None,
    function_node: ast.FunctionDef,
) -> tuple[Any, str, Any, Any]:
    name = function_node.name

    if class_node is None:
        owner = module
        descriptor = module.__dict__.get(name)
        function_obj = descriptor
        return owner, name, descriptor, function_obj

    cls = getattr(module, class_node.name, None)

    if cls is None:
        raise RuntimeError(
            f"runtime class missing: {class_node.name}"
        )

    descriptor = cls.__dict__.get(name)

    if descriptor is None:
        raise RuntimeError(
            f"runtime descriptor missing: {class_node.name}.{name}"
        )

    if isinstance(descriptor, staticmethod):
        function_obj = descriptor.__func__
    elif isinstance(descriptor, classmethod):
        function_obj = descriptor.__func__
    else:
        function_obj = descriptor

    if not inspect.isfunction(function_obj):
        raise RuntimeError(
            f"runtime hotpath owner is not a Python function: "
            f"{class_node.name}.{name}"
        )

    return cls, name, descriptor, function_obj


def build_patched_function(
    module: Any,
    hotpath: dict[str, Any],
    helper: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    fn_node = copy.deepcopy(
        hotpath["function"]
    )

    if not isinstance(fn_node, ast.FunctionDef):
        raise RuntimeError(
            "hotpath function is not synchronous FunctionDef"
        )

    owner, name, descriptor, original_fn = (
        runtime_owner_and_descriptor(
            module,
            hotpath["class"],
            hotpath["function"],
        )
    )

    if original_fn.__code__.co_freevars:
        raise RuntimeError(
            "hotpath function has freevars:"
            f"{original_fn.__code__.co_freevars}"
        )

    transformer = HotpathTransformer(
        hotpath["node"].lineno
    )
    fn_node = transformer.visit(fn_node)

    if transformer.replacement_count != 1:
        raise RuntimeError(
            f"expected one hotpath replacement; "
            f"got {transformer.replacement_count}"
        )

    fn_node.decorator_list = []

    module_ast = ast.Module(
        body=[fn_node],
        type_ignores=[],
    )
    ast.fix_missing_locations(module_ast)

    globals_dict = module.__dict__
    prior_helper_present = HELPER_NAME in globals_dict
    prior_helper = globals_dict.get(HELPER_NAME)

    globals_dict[HELPER_NAME] = helper

    temp_ns: dict[str, Any] = {}

    code = compile(
        module_ast,
        filename=str(
            getattr(
                module,
                "__file__",
                "<calibrated_multi_target>",
            )
        ),
        mode="exec",
    )

    exec(
        code,
        globals_dict,
        temp_ns,
    )

    patched_fn = temp_ns.get(name)

    if not inspect.isfunction(patched_fn):
        raise RuntimeError(
            f"shadow compile did not produce function {name}"
        )

    patched_fn.__defaults__ = original_fn.__defaults__
    patched_fn.__kwdefaults__ = original_fn.__kwdefaults__
    patched_fn.__annotations__ = dict(
        getattr(
            original_fn,
            "__annotations__",
            {},
        )
    )
    patched_fn.__doc__ = original_fn.__doc__
    patched_fn.__module__ = original_fn.__module__
    patched_fn.__qualname__ = original_fn.__qualname__

    if isinstance(descriptor, staticmethod):
        replacement_descriptor = staticmethod(patched_fn)
    elif isinstance(descriptor, classmethod):
        replacement_descriptor = classmethod(patched_fn)
    else:
        replacement_descriptor = patched_fn

    setattr(
        owner,
        name,
        replacement_descriptor,
    )

    restoration = {
        "owner": owner,
        "name": name,
        "descriptor": descriptor,
        "globals_dict": globals_dict,
        "prior_helper_present": prior_helper_present,
        "prior_helper": prior_helper,
    }

    info = {
        "class_name": (
            hotpath["class"].name
            if hotpath["class"] is not None
            else None
        ),
        "function_name": name,
        "listcomp_line": hotpath["node"].lineno,
        "listcomp_source": hotpath["source"],
        "replacement_count": transformer.replacement_count,
    }

    return restoration, info


def restore_patched_function(restoration: dict[str, Any]) -> None:
    setattr(
        restoration["owner"],
        restoration["name"],
        restoration["descriptor"],
    )

    globals_dict = restoration["globals_dict"]

    if restoration["prior_helper_present"]:
        globals_dict[HELPER_NAME] = restoration["prior_helper"]
    else:
        globals_dict.pop(HELPER_NAME, None)


def original_descriptor(cls: type, name: str) -> Any:
    descriptor = cls.__dict__.get(name)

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
    prior_argv = list(sys.argv)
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
            result = fn(argv)

        if result is None:
            code = 0
        elif isinstance(result, int):
            code = result
        else:
            try:
                code = int(result)
            except Exception:
                code = 0

        return {
            "returncode": code,
            "elapsed_seconds": time.perf_counter() - start,
            "main_signature": str(sig),
            "result_repr": repr(result),
        }

    except SystemExit as exc:
        raw_code = exc.code
        if raw_code is None:
            raw_code = 0

        try:
            code = int(raw_code)
        except Exception:
            code = 1

        return {
            "returncode": code,
            "elapsed_seconds": time.perf_counter() - start,
            "main_signature": str(sig),
            "system_exit": True,
        }

    finally:
        sys.argv = prior_argv


def extract_possible_paths(obj: Any) -> list[Path]:
    paths = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str):
            if REPLAY_FILENAME in value:
                paths.append(Path(value))

    walk(obj)
    return paths


def find_v1237_reference(
    summary_path: Path,
    s1237: dict[str, Any],
    decision_date: str,
) -> Path:
    for path in extract_possible_paths(s1237):
        if (
            decision_date in str(path)
            and path.name == REPLAY_FILENAME
            and path.is_file()
        ):
            return path

    root = summary_path.parent

    candidates = [
        p
        for p in root.rglob(REPLAY_FILENAME)
        if decision_date in str(p)
        and p.is_file()
    ]

    if len(candidates) == 1:
        return candidates[0]

    if len(candidates) > 1:
        candidates.sort(
            key=lambda p: (
                len(str(p)),
                str(p),
            )
        )
        return candidates[0]

    raise RuntimeError(
        f"v1.0.237 reference replay not found for {decision_date}"
    )


def baseline_seconds_for_date(
    s1237: dict[str, Any],
    decision_date: str,
) -> float:
    date_results = s1237.get("date_results") or {}

    if isinstance(date_results, dict):
        rec = date_results.get(decision_date) or {}

        if isinstance(rec, dict):
            value = rec.get("elapsed_seconds")

            if value is not None:
                try:
                    return float(value)
                except Exception:
                    pass

    return BASELINE_SECONDS_FALLBACK[decision_date]


def install_session(
    core: Any,
    HistoryStore: type,
    store: Any,
    resume_floor: Any | None = None,
) -> dict[str, Any]:
    original_completed = store._completed
    original_summarize = store._summarize

    adapter = FinalFastHistoryAdapter(
        store=store,
        original_completed=original_completed,
        original_summarize=original_summarize,
        resume_floor=resume_floor,
    )

    prefix_cache = ExpectedReturnPrefixValueCache(
        store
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
        if isinstance(rows_or_proxy, FastCompletedProxy):
            return adapter.summarize_proxy(
                rows_or_proxy
            )

        adapter.summarize_nonproxy_call_count += 1
        return original_summarize(rows_or_proxy)

    store._completed = types.MethodType(
        patched_completed,
        store,
    )
    store._summarize = types.MethodType(
        patched_summarize,
        store,
    )

    helper_counters = {
        "calls": 0,
        "proxy_calls": 0,
        "nonproxy_fallbacks": 0,
    }

    def expected_return_helper(
        global_rows: Any,
    ) -> list[Any]:
        helper_counters["calls"] += 1

        if isinstance(global_rows, FastCompletedProxy):
            if global_rows.kind != "global":
                raise RuntimeError(
                    "expected_return helper received non-global proxy"
                )

            helper_counters["proxy_calls"] += 1

            return prefix_cache.get(
                global_rows.key,
                global_rows.as_of,
            )

        helper_counters["nonproxy_fallbacks"] += 1

        return [
            row.values[TARGET]
            for row in global_rows
            if row.values[TARGET] is not None
        ]

    core_source = Path(core.__file__).read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    hotpath = find_hotpath(
        core_source,
        ast.parse(core_source),
    )

    hotpath_restoration, patch_info = build_patched_function(
        core,
        hotpath,
        expected_return_helper,
    )

    loader_descriptor = original_descriptor(
        HistoryStore,
        "from_jsonl",
    )

    loader_counter = {"calls": 0}

    def cached_from_jsonl(
        cls: type,
        path: Any,
    ) -> Any:
        loader_counter["calls"] += 1
        return store

    HistoryStore.from_jsonl = classmethod(
        cached_from_jsonl
    )

    return {
        "store": store,
        "adapter": adapter,
        "prefix_cache": prefix_cache,
        "helper_counters": helper_counters,
        "loader_counter": loader_counter,
        "patch_info": patch_info,
        "restore": {
            "HistoryStore": HistoryStore,
            "loader_descriptor": loader_descriptor,
            "hotpath_restoration": hotpath_restoration,
            "original_completed": original_completed,
            "original_summarize": original_summarize,
        },
    }


def restore_session(session: dict[str, Any]) -> None:
    restore = session["restore"]

    restore["HistoryStore"].from_jsonl = restore[
        "loader_descriptor"
    ]

    restore_patched_function(
        restore["hotpath_restoration"]
    )

    session["store"]._completed = restore[
        "original_completed"
    ]
    session["store"]._summarize = restore[
        "original_summarize"
    ]


def run_one_date(
    repo: Path,
    replay: Any,
    history: Path,
    model_map: Path,
    session: dict[str, Any],
    decision_date: str,
    reference: Path,
    out_dir: Path,
    phase_label: str,
) -> dict[str, Any]:
    adapter = session["adapter"]
    prefix_cache = session["prefix_cache"]
    helper_counters = session["helper_counters"]

    before_adapter = adapter.counters()
    before_cache = {
        "query_count": prefix_cache.query_count,
        "hit_count": prefix_cache.hit_count,
        "miss_count": prefix_cache.miss_count,
        "prefix_values_copied": prefix_cache.prefix_values_copied,
    }
    before_helper = dict(helper_counters)

    temp_dir = (
        out_dir
        / f".{phase_label}_{decision_date}.tmp_v1260"
    )
    final_dir = (
        out_dir
        / f"{phase_label}_{decision_date}"
    )

    if temp_dir.exists():
        shutil.rmtree(temp_dir)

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
        decision_date,
        "--output-root",
        str(temp_dir),
    ]

    invoke = invoke_replay_main(
        replay,
        argv,
    )

    after_adapter = adapter.counters()
    after_cache = {
        "query_count": prefix_cache.query_count,
        "hit_count": prefix_cache.hit_count,
        "miss_count": prefix_cache.miss_count,
        "prefix_values_copied": prefix_cache.prefix_values_copied,
    }
    after_helper = dict(helper_counters)

    adapter_delta = FinalFastHistoryAdapter.delta(
        before_adapter,
        after_adapter,
    )
    cache_delta = {
        key: after_cache[key] - before_cache[key]
        for key in after_cache
    }
    helper_delta = {
        key: after_helper[key] - before_helper[key]
        for key in after_helper
    }

    candidate = temp_dir / REPLAY_FILENAME

    blockers = []

    if invoke["returncode"] != 0:
        blockers.append(
            f"optimized_replay_nonzero_exit:{invoke['returncode']}"
        )

    candidate_profile = None

    if not candidate.is_file():
        blockers.append(
            f"expected_replay_file_missing:{candidate}"
        )
    else:
        candidate_profile = profile_forecast_file(
            candidate
        )
        blockers.extend(
            profile_blockers(
                candidate_profile,
                decision_date,
            )
        )

    reference_profile = profile_forecast_file(
        reference
    )
    blockers.extend(
        "reference_" + b
        for b in profile_blockers(
            reference_profile,
            decision_date,
        )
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
            candidate_profile["sha256"]
            == reference_profile["sha256"]
        )

        if not semantic_parity:
            blockers.append(
                "semantic_persistence_parity_failed"
            )

        if not exact_byte_parity:
            blockers.append(
                "exact_byte_persistence_parity_failed"
            )

    if adapter_delta["original_fallback_count"] != 0:
        blockers.append(
            "date_used_original_summary_fallback:"
            f"{adapter_delta['original_fallback_count']}"
        )

    if adapter_delta["decreasing_asof_count"] != 0:
        blockers.append(
            "date_has_decreasing_asof:"
            f"{adapter_delta['decreasing_asof_count']}"
        )

    if adapter_delta["proxy_iter_call_count"] != 0:
        blockers.append(
            "date_expected_return_proxy_iteration_not_eliminated:"
            f"{adapter_delta['proxy_iter_call_count']}"
        )

    if adapter_delta["proxy_iter_row_yield_count"] != 0:
        blockers.append(
            "date_expected_return_row_yields_not_zero:"
            f"{adapter_delta['proxy_iter_row_yield_count']}"
        )

    if helper_delta["nonproxy_fallbacks"] != 0:
        blockers.append(
            "date_expected_return_nonproxy_fallbacks:"
            f"{helper_delta['nonproxy_fallbacks']}"
        )

    if helper_delta["calls"] == 0:
        blockers.append(
            "date_expected_return_helper_not_used"
        )

    if cache_delta["miss_count"] > 5:
        blockers.append(
            "date_cache_miss_count_exceeds_five:"
            f"{cache_delta['miss_count']}"
        )

    if cache_delta["hit_count"] <= 0:
        blockers.append(
            "date_cache_has_zero_hits"
        )

    ready = not blockers

    if ready:
        if final_dir.exists():
            shutil.rmtree(final_dir)

        temp_dir.replace(final_dir)

        candidate = final_dir / REPLAY_FILENAME
        candidate_profile = profile_forecast_file(
            candidate
        )

    return {
        "is_ready": ready,
        "decision_date": decision_date,
        "reference": str(reference),
        "invoke": invoke,
        "candidate_profile": candidate_profile,
        "reference_profile": reference_profile,
        "semantic_parity": semantic_parity,
        "exact_byte_parity": exact_byte_parity,
        "adapter_delta": adapter_delta,
        "cache_delta": cache_delta,
        "helper_delta": helper_delta,
        "blockers": blockers,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1259_summary": repo / V1259_SUMMARY_REL,
        "v1257_summary": repo / V1257_SUMMARY_REL,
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

    workflow = read_json(required["workflow"])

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
            "v1260_start",
        )
    ]

    s1259 = read_json(required["v1259_summary"])
    s1257 = read_json(required["v1257_summary"])
    s1245 = read_json(required["v1245_summary"])
    s1224 = read_json(required["v1224_summary"])
    ev1229 = read_json(required["v1229_evidence"])
    s1237 = read_json(required["v1237_summary"])

    if (
        s1259.get("decision")
        != "JULY10_EXPECTED_RETURN_CACHE_FORECAST_EXACT_PARITY_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.259 July10 cache Forecast parity is not proven"
        )

    if (
        s1257.get("decision")
        != "REQUIRED_DATE_SET_AND_SPARSE_WIDE_MATERIALIZATION_DESIGN_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.257 required-date/materialization design is not proven"
        )

    if (
        int(s1257.get("required_decision_date_count") or 0)
        != 1282
    ):
        raise RuntimeError(
            "v1.0.257 required decision-date count is not 1282"
        )

    if (
        s1245.get("decision")
        != "CORRECTED_ROLLING_HISTORY_SUMMARY_SHADOW_PARITY_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.245 rolling summary parity is not proven"
        )

    if (
        s1224.get("decision")
        != "FROZEN_V148_MODEL_MAP_BINDING_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.224 model map binding is not proven"
        )

    history = Path(
        ev1229["history"]
    )
    model_map = Path(
        s1224["bound_model_map"]["path"]
    )

    if not history.is_file():
        raise RuntimeError(
            f"Forecast history missing: {history}"
        )

    if not model_map.is_file():
        raise RuntimeError(
            f"model map missing: {model_map}"
        )

    references = {
        decision_date: find_v1237_reference(
            required["v1237_summary"],
            s1237,
            decision_date,
        )
        for decision_date in DATES
    }

    baselines = {
        decision_date: baseline_seconds_for_date(
            s1237,
            decision_date,
        )
        for decision_date in DATES
    }

    src_root = str(repo / "src")
    repo_text = str(repo)

    if src_root not in sys.path:
        sys.path.insert(0, src_root)

    if repo_text not in sys.path:
        sys.path.insert(0, repo_text)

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

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print(
        "--- v1.4.8 FINAL pre-full-history canary v1.0.260 ---"
    )
    print(
        f"chronological dates:          {list(DATES)}"
    )
    print(
        f"restart floor:                {RESTART_FLOOR}"
    )
    print(
        f"restart test date:            {RESTART_TEST_DATE}"
    )
    print(
        f"required full-run dates:      "
        f"{s1257.get('required_decision_date_count')}"
    )
    print(
        "full-run date multiprocessing: NO"
    )
    print(
        "frozen source mutation:       NO"
    )
    print()

    # ------------------------------------------------------------------
    # PHASE A: one chronological session across all three dates.
    # ------------------------------------------------------------------
    print(
        "=== PHASE A: three-date chronological cache carry-forward ===",
        flush=True,
    )

    t0 = time.perf_counter()
    store_a = HistoryStore.from_jsonl(
        history
    )
    history_load_a_seconds = (
        time.perf_counter() - t0
    )

    session_a = install_session(
        core,
        HistoryStore,
        store_a,
        resume_floor=None,
    )

    phase_a_results = {}
    phase_a_blockers = []

    try:
        for decision_date in DATES:
            rec = run_one_date(
                repo=repo,
                replay=replay,
                history=history,
                model_map=model_map,
                session=session_a,
                decision_date=decision_date,
                reference=references[decision_date],
                out_dir=out_dir,
                phase_label="chronological",
            )

            phase_a_results[
                decision_date
            ] = rec

            if rec["blockers"]:
                phase_a_blockers.extend(
                    f"{decision_date}:{b}"
                    for b in rec["blockers"]
                )

            print(
                f"{decision_date}: "
                f"ready={rec['is_ready']} "
                f"semantic={rec['semantic_parity']} "
                f"bytes={rec['exact_byte_parity']} "
                f"elapsed={rec['invoke']['elapsed_seconds']:.3f}s "
                f"cache_hits={rec['cache_delta']['hit_count']} "
                f"cache_misses={rec['cache_delta']['miss_count']} "
                f"iter_yields={rec['adapter_delta']['proxy_iter_row_yield_count']}",
                flush=True,
            )

    finally:
        restore_session(
            session_a
        )

    phase_a_loader_calls = (
        session_a["loader_counter"]["calls"]
    )

    if phase_a_loader_calls != len(DATES):
        phase_a_blockers.append(
            "chronological_cached_loader_calls_not_three:"
            f"{phase_a_loader_calls}"
        )

    phase_a_all_exact = all(
        phase_a_results[d]["exact_byte_parity"]
        for d in DATES
    )
    phase_a_all_semantic = all(
        phase_a_results[d]["semantic_parity"]
        for d in DATES
    )

    phase_a_adapter = session_a[
        "adapter"
    ]
    phase_a_cache = session_a[
        "prefix_cache"
    ]

    if phase_a_adapter.original_fallback_count != 0:
        phase_a_blockers.append(
            "chronological_original_fallback_count_nonzero:"
            f"{phase_a_adapter.original_fallback_count}"
        )

    if phase_a_adapter.decreasing_asof_count != 0:
        phase_a_blockers.append(
            "chronological_decreasing_asof_count_nonzero:"
            f"{phase_a_adapter.decreasing_asof_count}"
        )

    if phase_a_adapter.proxy_iter_row_yield_count != 0:
        phase_a_blockers.append(
            "chronological_expected_return_row_yields_nonzero:"
            f"{phase_a_adapter.proxy_iter_row_yield_count}"
        )

    phase_a_ready = (
        phase_a_all_exact
        and phase_a_all_semantic
        and not phase_a_blockers
    )

    print(
        f"PHASE A ready:                {phase_a_ready}"
    )
    print()

    # ------------------------------------------------------------------
    # PHASE B: fresh history load + direct rolling-state priming.
    # No prior Forecast date replay occurs in this session.
    # ------------------------------------------------------------------
    print(
        "=== PHASE B: fresh restart + direct state priming ===",
        flush=True,
    )

    t1 = time.perf_counter()
    store_b = HistoryStore.from_jsonl(
        history
    )
    history_load_b_seconds = (
        time.perf_counter() - t1
    )

    # Use the same native type as Forecast as_of values. _target_keys are
    # chronology-sorted and contain the exact comparison type.
    global_target_dates = []

    for (kind, key), dates in store_b._target_keys.items():
        if kind == "global" and dates:
            global_target_dates = list(dates)
            break

    if not global_target_dates:
        raise RuntimeError(
            "unable to bind Forecast history date type for restart floor"
        )

    # Parse resume floor by reusing the type of the target_dt field.
    sample_dt = global_target_dates[0]

    if hasattr(sample_dt, "fromisoformat"):
        resume_floor = type(sample_dt).fromisoformat(
            RESTART_FLOOR
        )
    else:
        resume_floor = RESTART_FLOOR

    session_b = install_session(
        core,
        HistoryStore,
        store_b,
        resume_floor=resume_floor,
    )

    phase_b_blockers = []

    try:
        restart_result = run_one_date(
            repo=repo,
            replay=replay,
            history=history,
            model_map=model_map,
            session=session_b,
            decision_date=RESTART_TEST_DATE,
            reference=references[RESTART_TEST_DATE],
            out_dir=out_dir,
            phase_label="restart_primed",
        )

        phase_b_blockers.extend(
            restart_result["blockers"]
        )

    finally:
        restore_session(
            session_b
        )

    phase_b_loader_calls = (
        session_b["loader_counter"]["calls"]
    )

    if phase_b_loader_calls != 1:
        phase_b_blockers.append(
            "restart_cached_loader_calls_not_one:"
            f"{phase_b_loader_calls}"
        )

    phase_b_adapter = session_b[
        "adapter"
    ]
    phase_b_cache = session_b[
        "prefix_cache"
    ]

    if phase_b_adapter.primed_state_key_count == 0:
        phase_b_blockers.append(
            "restart_direct_state_priming_not_exercised"
        )

    if phase_b_adapter.rows_primed == 0:
        phase_b_blockers.append(
            "restart_direct_state_priming_rows_zero"
        )

    if phase_b_adapter.original_fallback_count != 0:
        phase_b_blockers.append(
            "restart_original_fallback_count_nonzero:"
            f"{phase_b_adapter.original_fallback_count}"
        )

    if phase_b_adapter.decreasing_asof_count != 0:
        phase_b_blockers.append(
            "restart_decreasing_asof_count_nonzero:"
            f"{phase_b_adapter.decreasing_asof_count}"
        )

    if phase_b_adapter.proxy_iter_row_yield_count != 0:
        phase_b_blockers.append(
            "restart_expected_return_row_yields_nonzero:"
            f"{phase_b_adapter.proxy_iter_row_yield_count}"
        )

    phase_b_ready = (
        restart_result["semantic_parity"]
        and restart_result["exact_byte_parity"]
        and not phase_b_blockers
    )

    print(
        f"restart ready:                {phase_b_ready}"
    )
    print(
        f"restart exact bytes:          "
        f"{restart_result['exact_byte_parity']}"
    )
    print(
        f"restart primed state keys:    "
        f"{phase_b_adapter.primed_state_key_count}"
    )
    print(
        f"restart rows primed:          "
        f"{phase_b_adapter.rows_primed}"
    )
    print(
        f"restart rows advanced:        "
        f"{phase_b_adapter.rows_advanced}"
    )
    print(
        f"restart cache hits:           "
        f"{phase_b_cache.hit_count}"
    )
    print(
        f"restart cache misses:         "
        f"{phase_b_cache.miss_count}"
    )
    print()

    blockers = []
    warnings = []

    blockers.extend(
        f"phase_a:{b}"
        for b in phase_a_blockers
    )
    blockers.extend(
        f"phase_b:{b}"
        for b in phase_b_blockers
    )

    if not phase_a_ready:
        blockers.append(
            "three_date_cache_chronological_parity_not_proven"
        )

    if not phase_b_ready:
        blockers.append(
            "fresh_restart_direct_state_priming_parity_not_proven"
        )

    phase_a_optimized_seconds = sum(
        phase_a_results[d]["invoke"]["elapsed_seconds"]
        for d in DATES
    )
    phase_a_baseline_seconds = sum(
        baselines.values()
    )

    phase_a_speedup = (
        phase_a_baseline_seconds
        / phase_a_optimized_seconds
        if phase_a_optimized_seconds > 0
        else None
    )

    restart_seconds = float(
        restart_result["invoke"]["elapsed_seconds"]
    )

    if (
        phase_a_speedup is not None
        and phase_a_speedup <= 1.0
    ):
        warnings.append(
            "three-date cache chronological replay did not outperform "
            "v1.0.237 aggregate baseline"
        )

    ready = not blockers

    if ready:
        decision = (
            "FINAL_PRE_FULL_HISTORY_CACHE_AND_RESTART_EXACT_PARITY_PROVEN"
        )
        next_gate = (
            "RUN_FULL_1282_DATE_FORECAST_MATERIALIZATION"
        )
        full_authorized = True
    else:
        decision = (
            "FINAL_PRE_FULL_HISTORY_CACHE_OR_RESTART_PARITY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_CACHE_CARRY_FORWARD_OR_RESTART_PRIMING"
        )
        full_authorized = False

    disk_events.append(
        disk_guard(
            repo,
            "v1260_end",
        )
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_final_pre_full_history_canary_evidence"
        ),
        "runtime_version": VERSION,
        "required_full_materialization_date_count": 1282,
        "phase_a_chronological": {
            "history_load_seconds": history_load_a_seconds,
            "history_physical_load_count": 1,
            "cached_loader_calls": phase_a_loader_calls,
            "dates": list(DATES),
            "date_results": phase_a_results,
            "all_semantic_parity": phase_a_all_semantic,
            "all_exact_byte_parity": phase_a_all_exact,
            "adapter_final": phase_a_adapter.counters(),
            "cache_final": {
                "build_seconds": phase_a_cache.build_seconds,
                "query_count": phase_a_cache.query_count,
                "hit_count": phase_a_cache.hit_count,
                "miss_count": phase_a_cache.miss_count,
                "prefix_values_copied": phase_a_cache.prefix_values_copied,
            },
            "aggregate_baseline_seconds": phase_a_baseline_seconds,
            "aggregate_optimized_seconds": phase_a_optimized_seconds,
            "aggregate_speedup_ratio": phase_a_speedup,
            "is_ready": phase_a_ready,
            "blockers": phase_a_blockers,
        },
        "phase_b_restart_priming": {
            "resume_floor": RESTART_FLOOR,
            "test_date": RESTART_TEST_DATE,
            "history_load_seconds": history_load_b_seconds,
            "history_physical_load_count": 1,
            "cached_loader_calls": phase_b_loader_calls,
            "Forecast_dates_replayed_before_test_date": 0,
            "direct_state_priming_used": True,
            "primed_state_key_count": (
                phase_b_adapter.primed_state_key_count
            ),
            "rows_primed": phase_b_adapter.rows_primed,
            "rows_advanced_after_priming": phase_b_adapter.rows_advanced,
            "restart_result": restart_result,
            "adapter_final": phase_b_adapter.counters(),
            "cache_final": {
                "build_seconds": phase_b_cache.build_seconds,
                "query_count": phase_b_cache.query_count,
                "hit_count": phase_b_cache.hit_count,
                "miss_count": phase_b_cache.miss_count,
                "prefix_values_copied": phase_b_cache.prefix_values_copied,
            },
            "restart_replay_seconds": restart_seconds,
            "is_ready": phase_b_ready,
            "blockers": phase_b_blockers,
        },
        "frozen_forecast_source_modified_on_disk": False,
        "full_history_materialization_authorized": full_authorized,
        "disk_events": disk_events,
    }

    evidence_path = (
        out_dir
        / "v148_final_pre_full_history_canary_evidence_v1260.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_final_pre_full_history_canary_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "required_full_materialization_date_count": 1282,
        "phase_a_three_date_ready": phase_a_ready,
        "phase_a_all_semantic_parity": phase_a_all_semantic,
        "phase_a_all_exact_byte_parity": phase_a_all_exact,
        "phase_a_history_load_seconds": history_load_a_seconds,
        "phase_a_history_physical_load_count": 1,
        "phase_a_cached_loader_calls": phase_a_loader_calls,
        "phase_a_cache_hits": phase_a_cache.hit_count,
        "phase_a_cache_misses": phase_a_cache.miss_count,
        "phase_a_proxy_iter_row_yields": (
            phase_a_adapter.proxy_iter_row_yield_count
        ),
        "phase_a_aggregate_baseline_seconds": (
            phase_a_baseline_seconds
        ),
        "phase_a_aggregate_optimized_seconds": (
            phase_a_optimized_seconds
        ),
        "phase_a_aggregate_speedup_ratio": (
            phase_a_speedup
        ),
        "phase_b_restart_ready": phase_b_ready,
        "phase_b_restart_semantic_parity": (
            restart_result["semantic_parity"]
        ),
        "phase_b_restart_exact_byte_parity": (
            restart_result["exact_byte_parity"]
        ),
        "phase_b_history_load_seconds": history_load_b_seconds,
        "phase_b_history_physical_load_count": 1,
        "phase_b_cached_loader_calls": phase_b_loader_calls,
        "phase_b_prior_forecast_dates_replayed": 0,
        "phase_b_primed_state_key_count": (
            phase_b_adapter.primed_state_key_count
        ),
        "phase_b_rows_primed": phase_b_adapter.rows_primed,
        "phase_b_rows_advanced": phase_b_adapter.rows_advanced,
        "phase_b_cache_hits": phase_b_cache.hit_count,
        "phase_b_cache_misses": phase_b_cache.miss_count,
        "phase_b_proxy_iter_row_yields": (
            phase_b_adapter.proxy_iter_row_yield_count
        ),
        "phase_b_restart_replay_seconds": restart_seconds,
        "full_history_materialization_authorized": full_authorized,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_final_pre_full_history_canary_summary_v1260.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print("required_full_dates:          1282")
    print(
        f"phase_a_three_date_ready:     "
        f"{phase_a_ready}"
    )
    print(
        f"phase_a_all_semantic_parity:  "
        f"{phase_a_all_semantic}"
    )
    print(
        f"phase_a_all_exact_byte_parity:"
        f"  {phase_a_all_exact}"
    )
    print(
        f"phase_a_history_load_seconds: "
        f"{history_load_a_seconds:.3f}"
    )
    print(
        f"phase_a_cache_hits:           "
        f"{phase_a_cache.hit_count}"
    )
    print(
        f"phase_a_cache_misses:         "
        f"{phase_a_cache.miss_count}"
    )
    print(
        f"phase_a_proxy_iter_yields:    "
        f"{phase_a_adapter.proxy_iter_row_yield_count}"
    )
    print(
        f"phase_a_optimized_seconds:    "
        f"{phase_a_optimized_seconds:.3f}"
    )

    if phase_a_speedup is not None:
        print(
            f"phase_a_speedup_ratio:        "
            f"{phase_a_speedup:.2f}x"
        )
    else:
        print(
            "phase_a_speedup_ratio:        None"
        )

    print(
        f"phase_b_restart_ready:        "
        f"{phase_b_ready}"
    )
    print(
        f"phase_b_semantic_parity:      "
        f"{restart_result['semantic_parity']}"
    )
    print(
        f"phase_b_exact_byte_parity:    "
        f"{restart_result['exact_byte_parity']}"
    )
    print(
        "phase_b_prior_dates_replayed: 0"
    )
    print(
        f"phase_b_primed_state_keys:    "
        f"{phase_b_adapter.primed_state_key_count}"
    )
    print(
        f"phase_b_rows_primed:          "
        f"{phase_b_adapter.rows_primed}"
    )
    print(
        f"phase_b_rows_advanced:        "
        f"{phase_b_adapter.rows_advanced}"
    )
    print(
        f"phase_b_cache_hits:           "
        f"{phase_b_cache.hit_count}"
    )
    print(
        f"phase_b_cache_misses:         "
        f"{phase_b_cache.miss_count}"
    )
    print(
        f"phase_b_proxy_iter_yields:    "
        f"{phase_b_adapter.proxy_iter_row_yield_count}"
    )
    print(
        f"phase_b_replay_seconds:       "
        f"{restart_seconds:.3f}"
    )
    print(
        f"full_history_authorized:      "
        f"{full_authorized}"
    )
    print(
        f"warning_count:                "
        f"{len(warnings)}"
    )

    for warning in warnings:
        print(f"  WARNING: {warning}")

    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
