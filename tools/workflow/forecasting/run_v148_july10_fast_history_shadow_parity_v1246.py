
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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VERSION = "1.0.246"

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

CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
REPLAY_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_replay.py"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_july10_fast_history_shadow_parity_v1246"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"
REPLAY_FILENAME = "signalforge_calibrated_forecast_replay_v148.jsonl"
DECISION_DATE = "2026-07-10"

EXPECTED_FIELDS = (
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
)

EXPECTED_HORIZONS = {5, 10, 20, 40, 60}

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


def canonical_row(obj: dict[str, Any]) -> bytes:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def semantic_multiset_hash(path: Path) -> tuple[str, int]:
    digests = []
    count = 0

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            digests.append(
                hashlib.sha256(
                    canonical_row(obj)
                ).digest()
            )
            count += 1

    digests.sort()

    h = hashlib.sha256()
    for digest in digests:
        h.update(digest)

    return h.hexdigest(), count


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def nested_get(obj: dict[str, Any], path: tuple[str, ...]) -> Any:
    current: Any = obj
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def profile_forecast_file(path: Path) -> dict[str, Any]:
    row_count = 0
    symbols = set()
    horizons = set()
    decision_dates = set()
    missing_counts = {
        field: 0
        for field in EXPECTED_FIELDS
    }
    duplicate_keys = 0
    seen = set()

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            row_count += 1

            symbol = str(
                obj.get("symbol", "")
            ).strip().upper()

            if symbol:
                symbols.add(symbol)

            day = obj.get("decision_date")
            if day not in (None, ""):
                decision_dates.add(str(day)[:10])

            hv = (
                obj.get("horizon_days")
                if obj.get("horizon_days") not in (None, "")
                else obj.get("horizon")
            )

            try:
                horizon = int(hv)
                horizons.add(horizon)
            except Exception:
                horizon = None

            if symbol and horizon is not None:
                key = (symbol, horizon)
                if key in seen:
                    duplicate_keys += 1
                seen.add(key)

            forecast = obj.get("forecast")
            if not isinstance(forecast, dict):
                forecast = {}

            for field in EXPECTED_FIELDS:
                if not finite(forecast.get(field)):
                    missing_counts[field] += 1

    semantic_hash, semantic_count = semantic_multiset_hash(path)

    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "semantic_multiset_sha256": semantic_hash,
        "semantic_row_count": semantic_count,
        "row_count": row_count,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "decision_dates": sorted(decision_dates),
        "duplicate_symbol_horizon_keys": duplicate_keys,
        "missing_required_surface_field_counts": missing_counts,
    }


def validate_profile(profile: dict[str, Any]) -> list[str]:
    blockers = []

    if profile["row_count"] <= 0:
        blockers.append("zero_forecast_rows")

    if set(profile["horizons"]) != EXPECTED_HORIZONS:
        blockers.append(
            f"unexpected_horizons:{profile['horizons']}"
        )

    if (
        profile["decision_dates"]
        and DECISION_DATE not in profile["decision_dates"]
    ):
        blockers.append(
            f"expected_decision_date_absent:{profile['decision_dates']}"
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
        return cls(mean=mean, n=n)
    except Exception:
        return cls(mean, n)


@dataclass(frozen=True)
class FastCompletedToken:
    kind: str
    key: Any
    as_of: Any


class FastHistorySummaryAdapter:
    """
    Forecast-level execution adapter.

    It keeps the accepted ChronologySafeForecastHistoryStore instance and
    changes no frozen source.

    _completed(kind,key,as_of) -> lightweight token
    _summarize(token) -> exact seeded TargetSummary mapping from rolling state

    If a query arrives earlier than the adapter's current state for that exact
    (kind,key), the adapter falls back to the original store for correctness.
    Acceptance requires zero fallbacks in the July10 canary.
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

        self.exact_query_cache: dict[
            tuple[str, Any, Any],
            Any,
        ] = {}

        self.completed_token_call_count = 0
        self.summarize_token_call_count = 0
        self.fallback_original_query_count = 0
        self.rows_advanced = 0
        self.ignored_noncontract_value_count = 0
        self.decreasing_asof_count = 0

    def _mapping(self, kind: str) -> Any:
        return {
            "global": self.store._global,
            "symbol": self.store._symbol,
            "regime": self.store._regime,
            "symbol_regime": self.store._symbol_regime,
        }[kind]

    def _ensure(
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
    ) -> FastCompletedToken:
        self.completed_token_call_count += 1

        return FastCompletedToken(
            kind=kind,
            key=key,
            as_of=as_of,
        )

    def summarize_token(
        self,
        token: FastCompletedToken,
    ) -> Any:
        self.summarize_token_call_count += 1

        query_key = (
            token.kind,
            token.key,
            token.as_of,
        )

        if query_key in self.exact_query_cache:
            return self.exact_query_cache[
                query_key
            ]

        state = self._ensure(
            token.kind,
            token.key,
        )

        if (
            state["last_as_of"] is not None
            and token.as_of < state["last_as_of"]
        ):
            self.decreasing_asof_count += 1
            self.fallback_original_query_count += 1

            original = self.original_summarize(
                self.original_completed(
                    token.kind,
                    token.key,
                    token.as_of,
                )
            )

            self.exact_query_cache[
                query_key
            ] = original

            return original

        mapping = self._mapping(
            token.kind
        )
        rows = mapping.get(
            token.key,
            (),
        )
        targets = self.store._target_keys[
            (
                token.kind,
                token.key,
            )
        ]

        stop = bisect.bisect_left(
            targets,
            token.as_of,
        )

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

        state["last_as_of"] = token.as_of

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

        self.exact_query_cache[
            query_key
        ] = out

        return out


def original_descriptor_and_bound(
    cls: type,
    name: str,
) -> tuple[Any, Any]:
    descriptor = cls.__dict__.get(name)

    if descriptor is None:
        raise RuntimeError(
            f"{cls.__name__}.{name} descriptor missing"
        )

    if isinstance(descriptor, classmethod):
        return descriptor, descriptor.__get__(
            None,
            cls,
        )

    if isinstance(descriptor, staticmethod):
        return descriptor, descriptor.__get__(
            None,
            cls,
        )

    return descriptor, getattr(
        cls,
        name,
    )


def preflight_completed_usage(
    paths: list[Path],
) -> dict[str, Any]:
    """
    Require every direct ._completed(...) use in the two accepted Forecast
    source files to be nested as an argument inside ._summarize(...).

    This proves replacing _completed's physical prefix with a lightweight
    token cannot leak into unrelated frozen logic.
    """
    import ast

    records = []
    unsafe = []

    for path in paths:
        source = path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )
        tree = ast.parse(source)

        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue

            func = node.func
            if not (
                isinstance(func, ast.Attribute)
                and func.attr == "_completed"
            ):
                continue

            parent = parents.get(node)

            nested_in_summarize = (
                isinstance(parent, ast.Call)
                and isinstance(parent.func, ast.Attribute)
                and parent.func.attr == "_summarize"
                and node in parent.args
            )

            rec = {
                "file": str(path),
                "line": getattr(
                    node,
                    "lineno",
                    None,
                ),
                "nested_directly_in_summarize": (
                    nested_in_summarize
                ),
            }
            records.append(rec)

            if not nested_in_summarize:
                unsafe.append(rec)

    return {
        "call_count": len(records),
        "unsafe_call_count": len(unsafe),
        "records": records,
        "unsafe": unsafe,
    }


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
            "elapsed_seconds": (
                time.perf_counter()
                - start
            ),
            "main_signature": str(sig),
            "result_repr": repr(result),
        }

    except SystemExit as exc:
        code = exc.code

        if code is None:
            code = 0

        try:
            code = int(code)
        except Exception:
            code = 1

        return {
            "returncode": code,
            "elapsed_seconds": (
                time.perf_counter()
                - start
            ),
            "main_signature": str(sig),
            "system_exit": True,
        }

    finally:
        sys.argv = prior_argv


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1245_summary": repo / V1245_SUMMARY_REL,
        "v1224_summary": repo / V1224_SUMMARY_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "v1237_summary": repo / V1237_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
        "core_source": repo / CORE_REL,
        "replay_source": repo / REPLAY_REL,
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
            "v1246_start",
        )
    ]

    s1245 = read_json(
        required["v1245_summary"]
    )

    if (
        s1245.get("decision")
        != "CORRECTED_ROLLING_HISTORY_SUMMARY_SHADOW_PARITY_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.245 corrected rolling summary parity is not proven"
        )

    if (
        s1245.get("summary_parity_pass_count")
        != 70
        or s1245.get(
            "summary_parity_mismatch_count"
        ) != 0
        or not s1245.get(
            "repeat_query_parity_all"
        )
    ):
        raise RuntimeError(
            "v1.0.245 parity contract is incomplete"
        )

    s1224 = read_json(
        required["v1224_summary"]
    )

    if (
        s1224.get("decision")
        != "FROZEN_V148_MODEL_MAP_BINDING_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.224 model map binding is not proven"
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
            s1237.get("date_results")
            or {}
        ).get(
            DECISION_DATE,
            {},
        ).get(
            "elapsed_seconds"
        )
    )

    # v1.0.237 compact output showed this exact accepted measurement.
    if baseline_july10_seconds is None:
        baseline_july10_seconds = 629.109

    preflight = preflight_completed_usage(
        [
            required["core_source"],
            required["replay_source"],
        ]
    )

    if preflight["unsafe_call_count"] != 0:
        raise RuntimeError(
            "unsafe _completed use detected outside direct _summarize nesting: "
            f"{preflight['unsafe']}"
        )

    src_root = str(
        repo / "src"
    )

    if src_root not in sys.path:
        sys.path.insert(
            0,
            src_root,
        )

    repo_text = str(
        repo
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
        "--- v1.4.8 July10 fast-history Forecast parity v1.0.246 ---"
    )
    print(
        f"decision date:               {DECISION_DATE}"
    )
    print(
        f"history:                     {history}"
    )
    print(
        f"history bytes:               {history.stat().st_size}"
    )
    print(
        f"model map:                   {model_map}"
    )
    print(
        f"reference:                   {reference}"
    )
    print(
        f"baseline July10 seconds:     {baseline_july10_seconds}"
    )
    print(
        f"_completed source calls:     {preflight['call_count']}"
    )
    print(
        f"unsafe _completed calls:     {preflight['unsafe_call_count']}"
    )
    print(
        "process count:               1"
    )
    print(
        "history physical load target:1"
    )
    print(
        "frozen Forecast source edit: NO"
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
        f"history load seconds:        "
        f"{history_load_seconds:.3f}",
        flush=True,
    )
    print()

    # Bind exact original instance methods before patch.
    original_completed = store._completed
    original_summarize = store._summarize

    adapter = FastHistorySummaryAdapter(
        store,
        original_completed,
        original_summarize,
    )

    default_norm = {
        str(target): normalize_summary_value(
            value
        )
        for target, value
        in adapter.default_summary.items()
    }

    if set(default_norm) != set(
        str(x)
        for x in adapter.target_universe
    ):
        raise RuntimeError(
            "default summary target-universe normalization mismatch"
        )

    if any(
        set(value) != {"mean", "n"}
        for value in default_norm.values()
    ):
        raise RuntimeError(
            "unexpected TargetSummary shape in fast Forecast canary"
        )

    def patched_completed(
        self: Any,
        kind: str,
        key: Any,
        as_of: Any,
    ) -> FastCompletedToken:
        return adapter.completed(
            kind,
            key,
            as_of,
        )

    def patched_summarize(
        self: Any,
        rows_or_token: Any,
    ) -> Any:
        if isinstance(
            rows_or_token,
            FastCompletedToken,
        ):
            return adapter.summarize_token(
                rows_or_token
            )

        # Preserve any non-hot-path calls exactly.
        return original_summarize(
            rows_or_token
        )

    store._completed = types.MethodType(
        patched_completed,
        store,
    )
    store._summarize = types.MethodType(
        patched_summarize,
        store,
    )

    original_from_jsonl_descriptor, _ = (
        original_descriptor_and_bound(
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
        repo
        / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_dir = (
        out_dir
        / ".replay_2026-07-10.tmp_v1246"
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
        # Restore class-level loader and instance-level methods.
        HistoryStore.from_jsonl = (
            original_from_jsonl_descriptor
        )
        store._completed = original_completed
        store._summarize = original_summarize

    candidate = (
        temp_dir
        / REPLAY_FILENAME
    )

    blockers = []
    warnings = []

    if invoke["returncode"] != 0:
        blockers.append(
            f"optimized_replay_nonzero_exit:{invoke['returncode']}"
        )

    if not candidate.is_file():
        blockers.append(
            f"expected_replay_file_missing:{candidate}"
        )
        candidate_profile = None
    else:
        candidate_profile = (
            profile_forecast_file(
                candidate
            )
        )
        blockers.extend(
            validate_profile(
                candidate_profile
            )
        )

    reference_profile = (
        profile_forecast_file(
            reference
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
                "row_count"
            ]
            == reference_profile[
                "row_count"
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

    if (
        adapter.completed_token_call_count
        == 0
        or adapter.summarize_token_call_count
        == 0
    ):
        blockers.append(
            "fast_history_adapter_not_exercised"
        )

    if (
        adapter.completed_token_call_count
        != adapter.summarize_token_call_count
    ):
        blockers.append(
            "completed_and_summarize_token_call_counts_differ:"
            f"{adapter.completed_token_call_count}!="
            f"{adapter.summarize_token_call_count}"
        )

    if (
        adapter.fallback_original_query_count
        != 0
    ):
        blockers.append(
            "fast_history_adapter_used_original_fallback:"
            f"{adapter.fallback_original_query_count}"
        )

    if (
        adapter.decreasing_asof_count
        != 0
    ):
        blockers.append(
            "decreasing_asof_detected_in_July10_replay:"
            f"{adapter.decreasing_asof_count}"
        )

    replay_seconds = float(
        invoke["elapsed_seconds"]
    )

    speedup_ratio = (
        float(baseline_july10_seconds)
        / replay_seconds
        if replay_seconds > 0
        else None
    )

    if (
        speedup_ratio is not None
        and speedup_ratio <= 1.0
    ):
        warnings.append(
            "optimized Forecast replay did not outperform v1.0.237 July10 baseline"
        )

    if (
        adapter.ignored_noncontract_value_count
        != 0
    ):
        warnings.append(
            "non-null row values outside seeded target universe observed:"
            f"{adapter.ignored_noncontract_value_count}"
        )

    ready = not blockers

    if ready:
        decision = (
            "JULY10_FAST_HISTORY_FORECAST_EXACT_PARITY_PROVEN"
        )
        next_gate = (
            "BUILD_THREE_DATE_FAST_HISTORY_CHRONOLOGICAL_PARITY_CANARY"
        )
    else:
        decision = (
            "JULY10_FAST_HISTORY_FORECAST_PARITY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_FORECAST_PARITY_OR_ADAPTER_CALL_CONTRACT"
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
            "v1246_end",
        )
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_july10_fast_history_forecast_parity_evidence"
        ),
        "runtime_version": VERSION,
        "decision_date": DECISION_DATE,
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "model_map": str(model_map),
        "reference": str(reference),
        "preflight_completed_usage": preflight,
        "history_load_seconds": history_load_seconds,
        "history_physical_load_count": 1,
        "cached_history_loader_call_count": (
            cached_loader_call_count
        ),
        "adapter": {
            "target_universe": [
                str(x)
                for x
                in adapter.target_universe
            ],
            "default_summary_contract": (
                default_norm
            ),
            "completed_token_call_count": (
                adapter.completed_token_call_count
            ),
            "summarize_token_call_count": (
                adapter.summarize_token_call_count
            ),
            "fallback_original_query_count": (
                adapter.fallback_original_query_count
            ),
            "decreasing_asof_count": (
                adapter.decreasing_asof_count
            ),
            "state_key_count": len(
                adapter.state
            ),
            "exact_query_cache_count": len(
                adapter.exact_query_cache
            ),
            "rows_advanced": (
                adapter.rows_advanced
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
        "optimized_replay_seconds": replay_seconds,
        "Forecast_replay_speedup_ratio": speedup_ratio,
        "frozen_forecast_source_modified": False,
        "full_history_materialization_authorized": False,
        "three_date_fast_chronological_parity_authorized": ready,
        "disk_events": disk_events,
    }

    evidence_path = (
        out_dir
        / "v148_july10_fast_history_forecast_parity_evidence_v1246.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_july10_fast_history_forecast_parity_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "decision_date": DECISION_DATE,
        "history_physical_load_count": 1,
        "history_load_seconds": history_load_seconds,
        "cached_history_loader_call_count": (
            cached_loader_call_count
        ),
        "fast_completed_calls": (
            adapter.completed_token_call_count
        ),
        "fast_summarize_calls": (
            adapter.summarize_token_call_count
        ),
        "fast_original_fallback_count": (
            adapter.fallback_original_query_count
        ),
        "decreasing_asof_count": (
            adapter.decreasing_asof_count
        ),
        "fast_state_key_count": len(
            adapter.state
        ),
        "fast_query_cache_count": len(
            adapter.exact_query_cache
        ),
        "fast_rows_advanced": (
            adapter.rows_advanced
        ),
        "candidate_row_count": (
            candidate_profile["row_count"]
            if candidate_profile
            else None
        ),
        "candidate_symbol_count": (
            candidate_profile["symbol_count"]
            if candidate_profile
            else None
        ),
        "candidate_horizons": (
            candidate_profile["horizons"]
            if candidate_profile
            else None
        ),
        "July10_semantic_parity": semantic_parity,
        "July10_exact_byte_parity": exact_byte_parity,
        "baseline_july10_seconds": (
            baseline_july10_seconds
        ),
        "optimized_replay_seconds": replay_seconds,
        "Forecast_replay_speedup_ratio": speedup_ratio,
        "three_date_fast_chronological_parity_authorized": ready,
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
        / "v148_july10_fast_history_forecast_parity_summary_v1246.json"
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
        f"{adapter.completed_token_call_count}"
    )
    print(
        f"fast_summarize_calls:         "
        f"{adapter.summarize_token_call_count}"
    )
    print(
        f"fast_original_fallbacks:      "
        f"{adapter.fallback_original_query_count}"
    )
    print(
        f"decreasing_asof_count:        "
        f"{adapter.decreasing_asof_count}"
    )
    print(
        f"fast_state_keys:              "
        f"{len(adapter.state)}"
    )
    print(
        f"fast_query_cache_count:       "
        f"{len(adapter.exact_query_cache)}"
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
        f"three_date_fast_authorized:   "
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
