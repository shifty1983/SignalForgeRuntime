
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

VERSION = "1.0.261"

RESUME_FLOOR_TEXT = "2024-01-02"
DECISION_DATE = "2026-07-10"
REPLAY_FILENAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

V1260_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_final_pre_full_history_canary_v1260/"
    "v148_final_pre_full_history_canary_summary_v1260.json"
)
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
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_restart_eager_state_priming_repair_v1261"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"

TARGET = "expected_return"
HELPER_NAME = "__sf_expected_return_prefix_values_v1261"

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
    hashes = []
    count = 0

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            hashes.append(
                hashlib.sha256(
                    canonical_row(obj)
                ).digest()
            )
            count += 1

    hashes.sort()

    h = hashlib.sha256()
    for digest in hashes:
        h.update(digest)

    return h.hexdigest(), count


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
    seen = set()
    duplicates = 0
    missing = {field: 0 for field in EXPECTED_FIELDS}

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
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
                if key in seen:
                    duplicates += 1
                seen.add(key)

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
        "duplicate_symbol_horizon_keys": duplicates,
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
            f"forecast_symbol_count_not_{EXPECTED_SYMBOLS}:{profile['symbol_count']}"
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
            f"forecast_decision_dates_not_exact_July10:{profile['decision_dates']}"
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


def clone_summary(default_obj: Any, *, mean: float, n: int) -> Any:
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
        adapter: "EagerPrimedHistoryAdapter",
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


class EagerPrimedHistoryAdapter:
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
        self.target_universe = tuple(self.default_summary.keys())
        self.target_set = set(self.target_universe)

        self.state: dict[tuple[str, Any], dict[str, Any]] = {}
        self.summary_cache: dict[tuple[str, Any, Any], Any] = {}

        self.completed_call_count = 0
        self.summarize_proxy_call_count = 0
        self.summarize_nonproxy_call_count = 0

        self.rows_primed = 0
        self.primed_state_key_count = 0
        self.rows_advanced = 0

        self.decreasing_asof_count = 0
        self.original_fallback_count = 0

        self.proxy_bool_call_count = 0
        self.proxy_getitem_call_count = 0
        self.proxy_iter_call_count = 0
        self.proxy_iter_row_yield_count = 0
        self.proxy_slice_attempt_count = 0
        self.proxy_non_minus_one_index_count = 0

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

    def eager_prime_all(
        self,
        resume_floor: Any,
    ) -> dict[str, Any]:
        start = time.perf_counter()

        kind_counts = {}
        kind_rows = {}

        for kind in (
            "global",
            "symbol",
            "regime",
            "symbol_regime",
        ):
            mapping = mapping_for_kind(
                self.store,
                kind,
            )

            kcount = 0
            rcount = 0

            for key, rows in mapping.items():
                target_dates = self.store._target_keys.get(
                    (kind, key),
                    (),
                )

                stop = bisect.bisect_left(
                    target_dates,
                    resume_floor,
                )

                state = self._new_state()

                for idx in range(stop):
                    self._apply_row(
                        state,
                        rows[idx],
                    )

                state["cursor"] = stop
                state["last_as_of"] = resume_floor

                self.state[
                    (kind, key)
                ] = state

                self.primed_state_key_count += 1
                self.rows_primed += stop

                kcount += 1
                rcount += stop

            kind_counts[kind] = kcount
            kind_rows[kind] = rcount

        return {
            "resume_floor": str(resume_floor),
            "elapsed_seconds": time.perf_counter() - start,
            "state_key_count": self.primed_state_key_count,
            "rows_primed": self.rows_primed,
            "kind_state_key_counts": kind_counts,
            "kind_rows_primed": kind_rows,
        }

    def completed(
        self,
        kind: str,
        key: Any,
        as_of: Any,
    ) -> FastCompletedProxy:
        self.completed_call_count += 1

        rows = mapping_for_kind(
            self.store,
            kind,
        ).get(key, ())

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

        state_key = (
            proxy.kind,
            proxy.key,
        )

        state = self.state.get(
            state_key
        )

        if state is None:
            # This should be unusual after eager priming, but missing runtime
            # scope keys are still initialized safely at zero.
            state = self._new_state()
            self.state[state_key] = state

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
        self.dates = {}
        self.values = {}
        self.current_stop = {}
        self.current_prefix = {}

        self.query_count = 0
        self.hit_count = 0
        self.miss_count = 0
        self.prefix_values_copied = 0

        self.build_rows_scanned = 0
        self.build_nonnull_values = 0
        self.build_monotone_failures = 0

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
                self.build_nonnull_values += 1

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
            self.current_stop.get(key) == stop
            and key in self.current_prefix
        ):
            self.hit_count += 1
            return self.current_prefix[key]

        self.miss_count += 1

        prefix = list(
            values[:stop]
        )
        self.prefix_values_copied += stop

        self.current_stop[key] = stop
        self.current_prefix[key] = prefix

        return prefix


def seg(source: str, node: ast.AST | None) -> str:
    if node is None:
        return ""

    try:
        return ast.get_source_segment(
            source,
            node,
        ) or ast.unparse(node)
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
        if not isinstance(
            node,
            ast.ListComp,
        ):
            continue

        text = seg(
            source,
            node,
        )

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
                    (
                        ast.FunctionDef,
                        ast.AsyncFunctionDef,
                    ),
                )
            ):
                fn = current

            if isinstance(
                current,
                ast.ClassDef,
            ):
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

    if matches[0]["function"] is None:
        raise RuntimeError(
            "hotpath containing function not found"
        )

    return matches[0]


class HotpathTransformer(ast.NodeTransformer):
    def __init__(
        self,
        target_lineno: int,
    ):
        self.target_lineno = target_lineno
        self.replacement_count = 0

    def visit_ListComp(
        self,
        node: ast.ListComp,
    ) -> Any:
        if node.lineno == self.target_lineno:
            self.replacement_count += 1

            return ast.copy_location(
                ast.Call(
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
                ),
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
        descriptor = module.__dict__.get(
            name
        )
        return module, name, descriptor, descriptor

    cls = getattr(
        module,
        class_node.name,
        None,
    )

    if cls is None:
        raise RuntimeError(
            f"runtime class missing: {class_node.name}"
        )

    descriptor = cls.__dict__.get(
        name
    )

    if descriptor is None:
        raise RuntimeError(
            f"runtime descriptor missing: {class_node.name}.{name}"
        )

    if isinstance(
        descriptor,
        staticmethod,
    ):
        fn = descriptor.__func__
    elif isinstance(
        descriptor,
        classmethod,
    ):
        fn = descriptor.__func__
    else:
        fn = descriptor

    if not inspect.isfunction(fn):
        raise RuntimeError(
            f"hotpath owner not Python function: "
            f"{class_node.name}.{name}"
        )

    return cls, name, descriptor, fn


def build_patched_function(
    module: Any,
    hotpath: dict[str, Any],
    helper: Any,
) -> dict[str, Any]:
    fn_node = copy.deepcopy(
        hotpath["function"]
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
            f"hotpath function has freevars: "
            f"{original_fn.__code__.co_freevars}"
        )

    transformer = HotpathTransformer(
        hotpath["node"].lineno
    )
    fn_node = transformer.visit(
        fn_node
    )

    if transformer.replacement_count != 1:
        raise RuntimeError(
            f"hotpath replacement count not one: "
            f"{transformer.replacement_count}"
        )

    fn_node.decorator_list = []

    mod_ast = ast.Module(
        body=[fn_node],
        type_ignores=[],
    )
    ast.fix_missing_locations(
        mod_ast
    )

    globals_dict = module.__dict__
    prior_helper_present = (
        HELPER_NAME in globals_dict
    )
    prior_helper = globals_dict.get(
        HELPER_NAME
    )

    globals_dict[
        HELPER_NAME
    ] = helper

    temp_ns = {}

    exec(
        compile(
            mod_ast,
            filename=str(
                getattr(
                    module,
                    "__file__",
                    "<calibrated_multi_target>",
                )
            ),
            mode="exec",
        ),
        globals_dict,
        temp_ns,
    )

    patched_fn = temp_ns.get(
        name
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

    if isinstance(
        descriptor,
        staticmethod,
    ):
        replacement = staticmethod(
            patched_fn
        )
    elif isinstance(
        descriptor,
        classmethod,
    ):
        replacement = classmethod(
            patched_fn
        )
    else:
        replacement = patched_fn

    setattr(
        owner,
        name,
        replacement,
    )

    return {
        "owner": owner,
        "name": name,
        "descriptor": descriptor,
        "globals_dict": globals_dict,
        "prior_helper_present": prior_helper_present,
        "prior_helper": prior_helper,
        "hotpath_source": hotpath["source"],
        "hotpath_line": hotpath["node"].lineno,
    }


def restore_patched_function(
    restoration: dict[str, Any],
) -> None:
    setattr(
        restoration["owner"],
        restoration["name"],
        restoration["descriptor"],
    )

    globals_dict = restoration[
        "globals_dict"
    ]

    if restoration[
        "prior_helper_present"
    ]:
        globals_dict[
            HELPER_NAME
        ] = restoration[
            "prior_helper"
        ]
    else:
        globals_dict.pop(
            HELPER_NAME,
            None,
        )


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


def invoke_replay_main(
    replay_module: Any,
    argv: list[str],
) -> dict[str, Any]:
    fn = replay_module.main
    sig = inspect.signature(
        fn
    )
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
        elif isinstance(
            result,
            int,
        ):
            code = result
        else:
            try:
                code = int(result)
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
        raw = (
            0
            if exc.code is None
            else exc.code
        )

        try:
            code = int(
                raw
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
        "v1260_summary": repo / V1260_SUMMARY_REL,
        "v1259_summary": repo / V1259_SUMMARY_REL,
        "v1257_summary": repo / V1257_SUMMARY_REL,
        "v1245_summary": repo / V1245_SUMMARY_REL,
        "v1224_summary": repo / V1224_SUMMARY_REL,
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
        wf.get(
            "active_next_stage_id"
        )
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    disk_events = [
        disk_guard(
            repo,
            "v1261_start",
        )
    ]

    s1260 = read_json(
        required[
            "v1260_summary"
        ]
    )
    s1259 = read_json(
        required[
            "v1259_summary"
        ]
    )
    s1257 = read_json(
        required[
            "v1257_summary"
        ]
    )
    s1245 = read_json(
        required[
            "v1245_summary"
        ]
    )
    s1224 = read_json(
        required[
            "v1224_summary"
        ]
    )
    ev1229 = read_json(
        required[
            "v1229_evidence"
        ]
    )

    # Phase A is accepted and MUST NOT be rerun.
    if not (
        s1260.get(
            "phase_a_three_date_ready"
        )
        and s1260.get(
            "phase_a_all_semantic_parity"
        )
        and s1260.get(
            "phase_a_all_exact_byte_parity"
        )
        and int(
            s1260.get(
                "phase_a_proxy_iter_row_yields"
            )
            or 0
        ) == 0
    ):
        raise RuntimeError(
            "v1.0.260 Phase A is not fully accepted; "
            "this repair must not broaden scope"
        )

    if (
        s1259.get(
            "decision"
        )
        != "JULY10_EXPECTED_RETURN_CACHE_FORECAST_EXACT_PARITY_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.259 cache Forecast parity is not proven"
        )

    if (
        s1257.get(
            "decision"
        )
        != "REQUIRED_DATE_SET_AND_SPARSE_WIDE_MATERIALIZATION_DESIGN_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.257 required-date design is not proven"
        )

    if (
        int(
            s1257.get(
                "required_decision_date_count"
            )
            or 0
        )
        != 1282
    ):
        raise RuntimeError(
            "required full materialization date count is not 1282"
        )

    if (
        s1245.get(
            "decision"
        )
        != "CORRECTED_ROLLING_HISTORY_SUMMARY_SHADOW_PARITY_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.245 rolling summary parity is not proven"
        )

    if (
        s1224.get(
            "decision"
        )
        != "FROZEN_V148_MODEL_MAP_BINDING_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.224 model map binding is not proven"
        )

    history = Path(
        ev1229[
            "history"
        ]
    )
    model_map = Path(
        s1224[
            "bound_model_map"
        ]["path"]
    )
    reference = (
        Path(
            ev1229[
                "canary"
            ]["output_root"]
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
                f"missing required {label}: {path}"
            )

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
            f"{HISTORY_CLASS_NAME} missing"
        )

    print(
        "--- v1.4.8 restart eager-state priming repair v1.0.261 ---"
    )
    print(
        "v1.0.260 Phase A rerun:       NO"
    )
    print(
        "restart floor:                "
        f"{RESUME_FLOOR_TEXT}"
    )
    print(
        "restart test date:            "
        f"{DECISION_DATE}"
    )
    print(
        "prior Forecast dates replayed: 0"
    )
    print(
        "history physical load target: 1"
    )
    print(
        "frozen source mutation:       NO"
    )
    print()

    print(
        "--- fresh Forecast history load ---",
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

    # Bind exact chronology type from native history.
    sample_dt = None

    for dates in store._target_keys.values():
        if dates:
            sample_dt = dates[0]
            break

    if sample_dt is None:
        raise RuntimeError(
            "unable to bind native Forecast target_dt type"
        )

    if hasattr(
        type(sample_dt),
        "fromisoformat",
    ):
        resume_floor = type(
            sample_dt
        ).fromisoformat(
            RESUME_FLOOR_TEXT
        )
    else:
        resume_floor = (
            RESUME_FLOOR_TEXT
        )

    print(
        f"history load seconds:         "
        f"{history_load_seconds:.3f}"
    )
    print(
        f"native target_dt type:        "
        f"{type(sample_dt).__name__}"
    )
    print(
        f"native resume floor:          "
        f"{repr(resume_floor)}"
    )
    print()

    original_completed = (
        store._completed
    )
    original_summarize = (
        store._summarize
    )

    adapter = EagerPrimedHistoryAdapter(
        store,
        original_completed,
        original_summarize,
    )

    print(
        "--- eager reconstruct rolling state to restart floor ---",
        flush=True,
    )

    prime = adapter.eager_prime_all(
        resume_floor
    )

    print(
        f"prime seconds:                "
        f"{prime['elapsed_seconds']:.3f}"
    )
    print(
        f"primed state keys:            "
        f"{prime['state_key_count']}"
    )
    print(
        f"rows primed:                  "
        f"{prime['rows_primed']}"
    )
    print(
        f"kind state keys:              "
        f"{prime['kind_state_key_counts']}"
    )
    print(
        f"kind rows primed:             "
        f"{prime['kind_rows_primed']}"
    )
    print()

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

    helper_calls = 0
    helper_proxy_calls = 0
    helper_nonproxy_fallbacks = 0

    def expected_return_helper(
        global_rows: Any,
    ) -> list[Any]:
        nonlocal helper_calls
        nonlocal helper_proxy_calls
        nonlocal helper_nonproxy_fallbacks

        helper_calls += 1

        if isinstance(
            global_rows,
            FastCompletedProxy,
        ):
            helper_proxy_calls += 1

            return prefix_cache.get(
                global_rows.key,
                global_rows.as_of,
            )

        helper_nonproxy_fallbacks += 1

        return [
            row.values[
                TARGET
            ]
            for row in global_rows
            if row.values[
                TARGET
            ] is not None
        ]

    core_source = Path(
        core.__file__
    ).read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    hotpath = find_hotpath(
        core_source,
        ast.parse(
            core_source
        ),
    )
    hot_restore = build_patched_function(
        core,
        hotpath,
        expected_return_helper,
    )

    loader_descriptor = original_descriptor(
        HistoryStore,
        "from_jsonl",
    )
    loader_calls = 0

    def cached_from_jsonl(
        cls: type,
        path: Any,
    ) -> Any:
        nonlocal loader_calls
        loader_calls += 1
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
        / ".restart_primed_2026-07-10.tmp_v1261"
    )
    final_dir = (
        out_dir
        / "restart_primed_2026-07-10"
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
        "--- run ONLY restart July10 Forecast ---",
        flush=True,
    )

    try:
        invoke = invoke_replay_main(
            replay,
            argv,
        )
    finally:
        HistoryStore.from_jsonl = (
            loader_descriptor
        )
        restore_patched_function(
            hot_restore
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
            "restart_replay_nonzero_exit:"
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

    blockers.extend(
        "reference_" + blocker
        for blocker in profile_blockers(
            reference_profile
        )
    )

    semantic_parity = False
    exact_byte_parity = False

    if (
        candidate_profile
        is not None
    ):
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
                "restart_semantic_parity_failed"
            )

        if not exact_byte_parity:
            blockers.append(
                "restart_exact_byte_parity_failed"
            )

    if loader_calls != 1:
        blockers.append(
            "cached_history_loader_calls_not_one:"
            f"{loader_calls}"
        )

    if prime[
        "state_key_count"
    ] <= 0:
        blockers.append(
            "eager_state_priming_produced_zero_state_keys"
        )

    if prime[
        "rows_primed"
    ] <= 0:
        blockers.append(
            "eager_state_priming_produced_zero_rows"
        )

    if adapter[
        "state"
    ] if False else False:
        pass

    if adapter.summarize_proxy_call_count == 0:
        blockers.append(
            "restart_proxy_summarize_not_exercised"
        )

    if adapter.completed_call_count == 0:
        blockers.append(
            "restart_completed_proxy_not_exercised"
        )

    if adapter.original_fallback_count != 0:
        blockers.append(
            "restart_original_summary_fallbacks:"
            f"{adapter.original_fallback_count}"
        )

    if adapter.decreasing_asof_count != 0:
        blockers.append(
            "restart_decreasing_asof_count:"
            f"{adapter.decreasing_asof_count}"
        )

    if adapter.proxy_iter_call_count != 0:
        blockers.append(
            "restart_proxy_iter_calls_not_zero:"
            f"{adapter.proxy_iter_call_count}"
        )

    if adapter.proxy_iter_row_yield_count != 0:
        blockers.append(
            "restart_proxy_iter_yields_not_zero:"
            f"{adapter.proxy_iter_row_yield_count}"
        )

    if helper_calls == 0:
        blockers.append(
            "restart_expected_return_helper_not_used"
        )

    if helper_nonproxy_fallbacks != 0:
        blockers.append(
            "restart_expected_return_nonproxy_fallbacks:"
            f"{helper_nonproxy_fallbacks}"
        )

    if prefix_cache.miss_count > 5:
        blockers.append(
            "restart_cache_misses_exceed_five:"
            f"{prefix_cache.miss_count}"
        )

    if prefix_cache.hit_count <= 0:
        blockers.append(
            "restart_cache_has_zero_hits"
        )

    ready = not blockers

    if ready:
        decision = (
            "RESTART_EAGER_DIRECT_STATE_PRIMING_EXACT_PARITY_PROVEN"
        )
        next_gate = (
            "RUN_FULL_1282_DATE_FORECAST_MATERIALIZATION"
        )
        full_authorized = True
    else:
        decision = (
            "RESTART_EAGER_DIRECT_STATE_PRIMING_PARITY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_RESTART_STATE_VISIBILITY_OR_BOUNDARY"
        )
        full_authorized = False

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
            "v1261_end",
        )
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_restart_eager_state_priming_repair_evidence"
        ),
        "runtime_version": VERSION,
        "v1260_phase_a_reused_not_rerun": True,
        "v1260_phase_a_three_date_ready": (
            s1260.get(
                "phase_a_three_date_ready"
            )
        ),
        "v1260_phase_a_all_exact_byte_parity": (
            s1260.get(
                "phase_a_all_exact_byte_parity"
            )
        ),
        "restart_floor_text": (
            RESUME_FLOOR_TEXT
        ),
        "native_resume_floor_repr": (
            repr(
                resume_floor
            )
        ),
        "native_target_dt_type": (
            type(
                sample_dt
            ).__name__
        ),
        "decision_date": (
            DECISION_DATE
        ),
        "prior_forecast_dates_replayed": 0,
        "history_load_seconds": (
            history_load_seconds
        ),
        "history_physical_load_count": 1,
        "prime": prime,
        "cache": {
            "build_seconds": (
                prefix_cache.build_seconds
            ),
            "global_key_count": len(
                prefix_cache.values
            ),
            "query_count": (
                prefix_cache.query_count
            ),
            "hit_count": (
                prefix_cache.hit_count
            ),
            "miss_count": (
                prefix_cache.miss_count
            ),
            "prefix_values_copied": (
                prefix_cache.prefix_values_copied
            ),
        },
        "adapter": {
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
            "rows_primed": (
                adapter.rows_primed
            ),
            "rows_advanced": (
                adapter.rows_advanced
            ),
            "original_fallback_count": (
                adapter.original_fallback_count
            ),
            "decreasing_asof_count": (
                adapter.decreasing_asof_count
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
        },
        "helper": {
            "calls": helper_calls,
            "proxy_calls": helper_proxy_calls,
            "nonproxy_fallbacks": (
                helper_nonproxy_fallbacks
            ),
        },
        "invoke": invoke,
        "candidate_profile": (
            candidate_profile
        ),
        "reference_profile": (
            reference_profile
        ),
        "semantic_parity": (
            semantic_parity
        ),
        "exact_byte_parity": (
            exact_byte_parity
        ),
        "frozen_forecast_source_modified_on_disk": False,
        "full_history_materialization_authorized": (
            full_authorized
        ),
        "disk_events": disk_events,
    }

    evidence_path = (
        out_dir
        / "v148_restart_eager_state_priming_repair_evidence_v1261.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_restart_eager_state_priming_repair_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "v1260_phase_a_reused_not_rerun": True,
        "restart_floor": (
            RESUME_FLOOR_TEXT
        ),
        "decision_date": (
            DECISION_DATE
        ),
        "prior_forecast_dates_replayed": 0,
        "history_load_seconds": (
            history_load_seconds
        ),
        "history_physical_load_count": 1,
        "prime_seconds": (
            prime[
                "elapsed_seconds"
            ]
        ),
        "primed_state_key_count": (
            prime[
                "state_key_count"
            ]
        ),
        "rows_primed": (
            prime[
                "rows_primed"
            ]
        ),
        "rows_advanced": (
            adapter.rows_advanced
        ),
        "cache_hits": (
            prefix_cache.hit_count
        ),
        "cache_misses": (
            prefix_cache.miss_count
        ),
        "proxy_iter_row_yields": (
            adapter.proxy_iter_row_yield_count
        ),
        "restart_semantic_parity": (
            semantic_parity
        ),
        "restart_exact_byte_parity": (
            exact_byte_parity
        ),
        "restart_replay_seconds": (
            invoke[
                "elapsed_seconds"
            ]
        ),
        "full_history_materialization_authorized": (
            full_authorized
        ),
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
        / "v148_restart_eager_state_priming_repair_summary_v1261.json"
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
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{decision}"
    )
    print(
        "v1260_phase_a_rerun:          False"
    )
    print(
        "prior_forecast_dates_replayed: 0"
    )
    print(
        f"history_load_seconds:         "
        f"{history_load_seconds:.3f}"
    )
    print(
        "history_physical_load_count:  1"
    )
    print(
        f"prime_seconds:                "
        f"{prime['elapsed_seconds']:.3f}"
    )
    print(
        f"primed_state_keys:            "
        f"{prime['state_key_count']}"
    )
    print(
        f"rows_primed:                  "
        f"{prime['rows_primed']}"
    )
    print(
        f"rows_advanced:                "
        f"{adapter.rows_advanced}"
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
        f"cache_hits:                   "
        f"{prefix_cache.hit_count}"
    )
    print(
        f"cache_misses:                 "
        f"{prefix_cache.miss_count}"
    )
    print(
        f"proxy_iter_row_yields:        "
        f"{adapter.proxy_iter_row_yield_count}"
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
        f"restart_semantic_parity:      "
        f"{semantic_parity}"
    )
    print(
        f"restart_exact_byte_parity:    "
        f"{exact_byte_parity}"
    )
    print(
        f"restart_replay_seconds:       "
        f"{invoke['elapsed_seconds']:.3f}"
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
