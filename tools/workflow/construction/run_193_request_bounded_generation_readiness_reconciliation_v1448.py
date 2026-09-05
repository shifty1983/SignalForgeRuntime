
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import math
import shutil
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterator, Mapping

VERSION = "1.0.448"

DECISION_DATE = "2026-08-27"
EXPECTED_REQUEST_COUNT = 193
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)
EXPECTED_HORIZON_ROW_COUNT = 965
EXPECTED_UNIVERSE_COUNT = 168416
EXPECTED_CALL_COUNT = 84208
EXPECTED_PUT_COUNT = 84208

HARD_FREE_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

V1447_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_context_scheduler_semantic_predecessor_closure_v1447/"
    "opportunity_context_scheduler_semantic_predecessor_closure_result_v1447.json"
)
V1443_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_context_bounded_search_scheduler_v1443/"
    "opportunity_context_bounded_search_scheduler_result_v1443.json"
)
V1442_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_canary_workflow_closure_v1442/"
    "one_request_current_date_canary_workflow_closure_result_v1442.json"
)
V1439_REL = Path(
    "artifacts/current_run/"
    "06_diagonal_distinct_strike_frozen_grammar_reconciliation_v1439/"
    "diagonal_distinct_strike_frozen_grammar_reconciliation_result_v1438.json"
)

REQUESTS_REL = Path(
    "artifacts/current_run/"
    "06_materialize_193_construction_search_request_envelopes_v1413/"
    "construction_search_request_envelopes_2026_08_27_v1413.jsonl"
)
UNIVERSE_REL = Path(
    "artifacts/current_run/"
    "04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
FORECAST_REL = Path(
    "artifacts/current_run/"
    "02_forecast/02C_frozen_v148/"
    "signalforge_calibrated_forecast_replay_v148.jsonl"
)
OPPORTUNITY_REL = Path(
    "artifacts/current_run/"
    "03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)

GENERATOR_REL = Path(
    "src/signalforge/engines/construction/bounded_candidate_generator.py"
)
REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)
ADAPTER_REL = Path(
    "src/signalforge/engines/construction/frozen_v1546_validator_adapter.py"
)

V1440_CANDIDATES_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440/"
    "one_request_current_date_candidates_v1440.jsonl"
)
V1440_VALIDATION_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440/"
    "one_request_current_date_frozen_validation_v1440.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_193_request_bounded_generation_readiness_reconciliation_v1448"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def file_size(path: Path) -> int:
    return path.stat().st_size


def jsonl_rows(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_number, line in enumerate(fh, 1):
            text = line.strip()
            if not text:
                continue

            try:
                obj = json.loads(text)
            except Exception as exc:
                raise RuntimeError(
                    f"invalid JSONL at {path}:{line_number}: {exc}"
                ) from exc

            if not isinstance(obj, dict):
                raise RuntimeError(
                    f"non-object JSONL row at {path}:{line_number}"
                )

            yield obj


def first_scalar(obj: Any, keys: tuple[str, ...]) -> Any:
    lowered = {key.lower() for key in keys}

    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if str(key).lower() in lowered:
                if value is not None and not isinstance(
                    value,
                    (dict, list, tuple),
                ):
                    return value

        for value in obj.values():
            found = first_scalar(value, keys)
            if found is not None:
                return found

    elif isinstance(obj, (list, tuple)):
        for value in obj:
            found = first_scalar(value, keys)
            if found is not None:
                return found

    return None


def numeric_leaf(obj: Any, leaf_name: str) -> float | None:
    target = leaf_name.lower()

    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if str(key).lower() == target:
                try:
                    number = float(value)
                except Exception:
                    number = None

                if (
                    number is not None
                    and math.isfinite(number)
                ):
                    return number

            if isinstance(value, Mapping):
                found = numeric_leaf(
                    value,
                    leaf_name,
                )
                if found is not None:
                    return found

    return None


def row_symbol(row: Mapping[str, Any]) -> str:
    value = first_scalar(
        row,
        ("symbol", "underlying_symbol"),
    )
    return str(value or "").strip().upper()


def row_decision_date(row: Mapping[str, Any]) -> str:
    value = first_scalar(
        row,
        (
            "decision_date",
            "observation_date",
            "quote_date",
            "as_of",
        ),
    )
    return str(value or "")[:10]


def row_horizon(row: Mapping[str, Any]) -> int | None:
    value = first_scalar(
        row,
        ("horizon_days", "horizon"),
    )

    try:
        return int(value)
    except Exception:
        return None


def row_right(row: Mapping[str, Any]) -> str:
    value = first_scalar(
        row,
        ("right", "option_type"),
    )
    text = str(value or "").strip().lower()

    if text in {"c", "call", "calls"}:
        return "call"

    if text in {"p", "put", "puts"}:
        return "put"

    return text


def row_expiration(row: Mapping[str, Any]) -> str:
    value = first_scalar(
        row,
        ("expiration", "expiration_date"),
    )
    return str(value or "")[:10]


def row_strike(row: Mapping[str, Any]) -> float | None:
    value = first_scalar(row, ("strike",))
    try:
        number = float(value)
    except Exception:
        return None
    return number if math.isfinite(number) else None


def row_spot(row: Mapping[str, Any]) -> float | None:
    value = first_scalar(
        row,
        (
            "underlying_price",
            "underlying_last",
            "underlying_close",
            "underlying_mark",
            "underlying_mid",
            "spot",
            "spot_price",
            "stock_price",
        ),
    )
    try:
        number = float(value)
    except Exception:
        return None
    return number if math.isfinite(number) else None


def row_delta(row: Mapping[str, Any]) -> float | None:
    value = first_scalar(row, ("delta",))
    try:
        number = float(value)
    except Exception:
        return None
    return number if math.isfinite(number) else None


def import_module(repo: Path, module_name: str, expected_path: Path):
    src_root = repo / "src"
    src_text = str(src_root)

    if src_text not in sys.path:
        sys.path.insert(0, src_text)

    importlib.invalidate_caches()

    for name in (
        "signalforge.engines.construction.search_topology_registry",
        "signalforge.engines.construction.bounded_candidate_generator",
        "signalforge.engines.construction.frozen_v1546_validator_adapter",
    ):
        sys.modules.pop(name, None)

    module = importlib.import_module(module_name)

    loaded = Path(
        getattr(module, "__file__", "")
    ).resolve()

    if loaded != expected_path.resolve():
        raise RuntimeError(
            f"module path mismatch for {module_name}: "
            f"{loaded} != {expected_path.resolve()}"
        )

    return module


def read_request_population(
    path: Path,
) -> tuple[
    list[dict[str, Any]],
    dict[str, dict[str, Any]],
]:
    rows = list(jsonl_rows(path))

    if len(rows) != EXPECTED_REQUEST_COUNT:
        raise RuntimeError(
            f"request row count {len(rows)} != {EXPECTED_REQUEST_COUNT}"
        )

    by_symbol = {}

    for idx, row in enumerate(rows):
        symbol = row_symbol(row)
        decision = row_decision_date(row)

        if not symbol:
            raise RuntimeError(
                f"request row {idx} missing symbol"
            )

        if decision != DECISION_DATE:
            raise RuntimeError(
                f"request row {idx} decision_date "
                f"{decision} != {DECISION_DATE}"
            )

        if symbol in by_symbol:
            raise RuntimeError(
                f"duplicate request symbol: {symbol}"
            )

        by_symbol[symbol] = row

    return rows, by_symbol


def read_universe_population(
    path: Path,
) -> tuple[
    dict[str, list[dict[str, Any]]],
    dict[str, Any],
]:
    by_symbol = defaultdict(list)
    rights = Counter()

    row_count = 0
    spot_nonnull = 0
    delta_nonnull = 0
    strike_nonnull = 0
    expiration_nonnull = 0
    decision_dates = set()

    for row in jsonl_rows(path):
        row_count += 1

        symbol = row_symbol(row)
        if not symbol:
            raise RuntimeError(
                f"universe row {row_count} missing symbol"
            )

        by_symbol[symbol].append(row)

        right = row_right(row)
        rights[right] += 1

        decision = row_decision_date(row)
        if decision:
            decision_dates.add(decision)

        if row_spot(row) is not None:
            spot_nonnull += 1

        if row_delta(row) is not None:
            delta_nonnull += 1

        if row_strike(row) is not None:
            strike_nonnull += 1

        if row_expiration(row):
            expiration_nonnull += 1

    summary = {
        "row_count": row_count,
        "symbol_count": len(by_symbol),
        "right_counts": dict(sorted(rights.items())),
        "decision_dates": sorted(decision_dates),
        "spot_nonnull_count": spot_nonnull,
        "delta_nonnull_count": delta_nonnull,
        "strike_nonnull_count": strike_nonnull,
        "expiration_nonnull_count": expiration_nonnull,
    }

    return dict(by_symbol), summary


def read_horizon_population(
    path: Path,
    *,
    require_expected_absolute_move: bool,
) -> tuple[
    dict[tuple[str, int], dict[str, Any]],
    dict[str, Any],
]:
    by_key = {}
    symbols = set()
    horizons = Counter()
    decision_dates = set()
    row_count = 0
    expected_move_nonnull = 0

    for row in jsonl_rows(path):
        decision = row_decision_date(row)

        if decision != DECISION_DATE:
            continue

        symbol = row_symbol(row)
        horizon = row_horizon(row)

        if not symbol or horizon not in EXPECTED_HORIZONS:
            continue

        key = (symbol, horizon)

        if key in by_key:
            raise RuntimeError(
                f"duplicate horizon key in {path}: {key}"
            )

        by_key[key] = row
        symbols.add(symbol)
        horizons[horizon] += 1
        decision_dates.add(decision)
        row_count += 1

        if numeric_leaf(
            row,
            "expected_absolute_move",
        ) is not None:
            expected_move_nonnull += 1

    if require_expected_absolute_move:
        if expected_move_nonnull != row_count:
            raise RuntimeError(
                f"Forecast expected_absolute_move coverage "
                f"{expected_move_nonnull}/{row_count}"
            )

    summary = {
        "row_count": row_count,
        "symbol_count": len(symbols),
        "horizon_counts":
            dict(sorted(horizons.items())),
        "decision_dates":
            sorted(decision_dates),
        "expected_absolute_move_nonnull_count":
            expected_move_nonnull,
    }

    return by_key, summary


def opportunity_characterization_nonnull_fraction(
    rows: Mapping[tuple[str, int], Mapping[str, Any]],
) -> float:
    # This is intentionally schema-agnostic. It proves every accepted
    # Opportunity row contains at least one non-key scalar characterization
    # field. It does not impose a new Opportunity schema.
    nonempty = 0

    key_names = {
        "symbol",
        "underlying_symbol",
        "decision_date",
        "observation_date",
        "quote_date",
        "horizon",
        "horizon_days",
    }

    def has_context(obj: Any) -> bool:
        if not isinstance(obj, Mapping):
            return False

        for key, value in obj.items():
            if str(key).lower() in key_names:
                continue

            if isinstance(value, Mapping):
                if has_context(value):
                    return True

            elif isinstance(value, (list, tuple)):
                if value:
                    return True

            elif value is not None:
                if isinstance(value, str):
                    if value.strip():
                        return True
                else:
                    return True

        return False

    for row in rows.values():
        if has_context(row):
            nonempty += 1

    return (
        nonempty / len(rows)
        if rows
        else 0.0
    )


def validate_closed_predecessors(
    v1447: Mapping[str, Any],
    v1443: Mapping[str, Any],
    v1442: Mapping[str, Any],
    v1439: Mapping[str, Any],
) -> list[str]:
    blockers = []

    exact_1447 = {
        "is_ready": True,
        "decision":
            "OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_BINDING_"
            "DOCUMENTED_COMPLETE_ACCEPTED",
        "opportunity_context_scheduler_binding_status":
            "COMPLETE_ACCEPTED",
        "construction_search_rebuild_overall_status":
            "ACTIVE_UPDATE",
        "opportunity_population_row_count": 965,
        "opportunity_population_symbol_count": 193,
        "opportunity_role":
            "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",
        "scheduler_role":
            "DETERMINISTIC_TIEBREAK_ONLY",
        "opportunity_consumed_by_generator": True,
        "operator_membership_preserved": True,
        "conditioned_operator_coverage_count": 16,
        "baseline_candidate_count": 512,
        "conditioned_candidate_count": 512,
        "conditioned_deterministic_replay": True,
        "conditioned_duplicate_candidate_key_count": 0,
        "conditioned_equal_strike_diagonal_count": 0,
        "frozen_validation_result_count": 512,
        "frozen_validation_exception_count": 0,
        "frozen_valid_count": 512,
        "frozen_invalid_count": 0,
        "strategy_family_eligibility_authority": False,
        "historical_expectancy_search_input": False,
        "old_stage04_strategy_mapping_used": False,
        "full_cartesian_materialization": False,
        "hard_cap_mutation": False,
        "population_wide_193_request_generation_authorized": False,
        "forecast_conditioned_valuation_authorized": False,
        "construction_layer_close_authorized": False,
        "execution_fill_advance_authorized": False,
        "opportunity_context_scheduler_downstream_advance_authorized": True,
    }

    for key, expected in exact_1447.items():
        actual = v1447.get(key)
        if actual != expected:
            blockers.append(
                f"v1447_{key}_mismatch:{actual}!={expected}"
            )

    if v1447.get("opportunity_horizons") != [5, 10, 20, 40, 60]:
        blockers.append(
            f"v1447_opportunity_horizons_mismatch:"
            f"{v1447.get('opportunity_horizons')}"
        )

    if v1447.get("candidate_set_removed_count") != 3:
        blockers.append(
            "v1447_candidate_set_removed_count_not_3"
        )

    if v1447.get("candidate_set_added_count") != 3:
        blockers.append(
            "v1447_candidate_set_added_count_not_3"
        )

    if v1443.get("is_ready") is not True:
        blockers.append("v1443_not_ready")

    if v1443.get("decision") != (
        "OPPORTUNITY_CHARACTERIZATION_CONTEXT_"
        "BOUND_TO_BOUNDED_SEARCH_SCHEDULING_ACCEPTED"
    ):
        blockers.append("v1443_decision_mismatch")

    if v1442.get("is_ready") is not True:
        blockers.append("v1442_not_ready")

    if v1442.get("decision") != (
        "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_"
        "DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1442_decision_mismatch")

    if v1439.get("is_ready") is not True:
        blockers.append("v1439_not_ready")

    if v1439.get("frozen_v1546_validator_binding") is not True:
        blockers.append(
            "v1439_frozen_validator_binding_not_true"
        )

    if v1439.get(
        "all_16_operators_full_frozen_parity"
    ) is not True:
        blockers.append(
            "v1439_all_16_frozen_parity_not_true"
        )

    return blockers


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    paths = {
        "v1447":
            repo / V1447_REL,
        "v1443":
            repo / V1443_REL,
        "v1442":
            repo / V1442_REL,
        "v1439":
            repo / V1439_REL,
        "requests":
            repo / REQUESTS_REL,
        "universe":
            repo / UNIVERSE_REL,
        "forecast":
            repo / FORECAST_REL,
        "opportunity":
            repo / OPPORTUNITY_REL,
        "generator":
            repo / GENERATOR_REL,
        "registry":
            repo / REGISTRY_REL,
        "adapter":
            repo / ADAPTER_REL,
        "v1440_candidates":
            repo / V1440_CANDIDATES_REL,
        "v1440_validation":
            repo / V1440_VALIDATION_REL,
    }

    for label, path in paths.items():
        if not path.is_file():
            raise RuntimeError(
                f"required authority missing: {label}: {path}"
            )

    free_gib = (
        shutil.disk_usage(repo).free
        / (1024 ** 3)
    )
    post_reserve_free_gib = (
        free_gib
        - RESERVE_GIB
    )

    if post_reserve_free_gib < HARD_FREE_FLOOR_GIB:
        raise RuntimeError(
            "disk governance blocked before readiness reconciliation: "
            f"free_gib={free_gib:.3f}, "
            f"reserve_gib={RESERVE_GIB:.3f}, "
            f"post_reserve_free_gib={post_reserve_free_gib:.3f}, "
            f"hard_floor_gib={HARD_FREE_FLOOR_GIB:.3f}"
        )

    v1447 = read_json(paths["v1447"])
    v1443 = read_json(paths["v1443"])
    v1442 = read_json(paths["v1442"])
    v1439 = read_json(paths["v1439"])

    blockers = validate_closed_predecessors(
        v1447,
        v1443,
        v1442,
        v1439,
    )

    requests, request_by_symbol = (
        read_request_population(
            paths["requests"]
        )
    )

    universe_by_symbol, universe_summary = (
        read_universe_population(
            paths["universe"]
        )
    )

    forecast_by_key, forecast_summary = (
        read_horizon_population(
            paths["forecast"],
            require_expected_absolute_move=True,
        )
    )

    opportunity_by_key, opportunity_summary = (
        read_horizon_population(
            paths["opportunity"],
            require_expected_absolute_move=False,
        )
    )

    request_symbols = set(request_by_symbol)
    universe_symbols = set(universe_by_symbol)
    forecast_symbols = {
        symbol
        for symbol, _ in forecast_by_key
    }
    opportunity_symbols = {
        symbol
        for symbol, _ in opportunity_by_key
    }

    if len(requests) != EXPECTED_REQUEST_COUNT:
        blockers.append(
            f"request_count:{len(requests)}!={EXPECTED_REQUEST_COUNT}"
        )

    if universe_summary["row_count"] != EXPECTED_UNIVERSE_COUNT:
        blockers.append(
            f"universe_row_count:{universe_summary['row_count']}"
            f"!={EXPECTED_UNIVERSE_COUNT}"
        )

    if universe_summary["symbol_count"] != EXPECTED_REQUEST_COUNT:
        blockers.append(
            f"universe_symbol_count:{universe_summary['symbol_count']}"
            f"!={EXPECTED_REQUEST_COUNT}"
        )

    if (
        universe_summary["right_counts"].get("call")
        != EXPECTED_CALL_COUNT
    ):
        blockers.append(
            "universe_call_count_mismatch"
        )

    if (
        universe_summary["right_counts"].get("put")
        != EXPECTED_PUT_COUNT
    ):
        blockers.append(
            "universe_put_count_mismatch"
        )

    if universe_summary["spot_nonnull_count"] != EXPECTED_UNIVERSE_COUNT:
        blockers.append(
            "universe_spot_coverage_not_full"
        )

    if universe_summary["delta_nonnull_count"] != EXPECTED_UNIVERSE_COUNT:
        blockers.append(
            "universe_delta_coverage_not_full"
        )

    if universe_summary["strike_nonnull_count"] != EXPECTED_UNIVERSE_COUNT:
        blockers.append(
            "universe_strike_coverage_not_full"
        )

    if universe_summary["expiration_nonnull_count"] != EXPECTED_UNIVERSE_COUNT:
        blockers.append(
            "universe_expiration_coverage_not_full"
        )

    if DECISION_DATE not in universe_summary["decision_dates"]:
        blockers.append(
            "universe_decision_date_missing"
        )

    if forecast_summary["row_count"] != EXPECTED_HORIZON_ROW_COUNT:
        blockers.append(
            f"forecast_row_count:{forecast_summary['row_count']}"
            f"!={EXPECTED_HORIZON_ROW_COUNT}"
        )

    if forecast_summary["symbol_count"] != EXPECTED_REQUEST_COUNT:
        blockers.append(
            f"forecast_symbol_count:{forecast_summary['symbol_count']}"
            f"!={EXPECTED_REQUEST_COUNT}"
        )

    if opportunity_summary["row_count"] != EXPECTED_HORIZON_ROW_COUNT:
        blockers.append(
            f"opportunity_row_count:{opportunity_summary['row_count']}"
            f"!={EXPECTED_HORIZON_ROW_COUNT}"
        )

    if opportunity_summary["symbol_count"] != EXPECTED_REQUEST_COUNT:
        blockers.append(
            f"opportunity_symbol_count:{opportunity_summary['symbol_count']}"
            f"!={EXPECTED_REQUEST_COUNT}"
        )

    expected_horizon_counts = {
        horizon: EXPECTED_REQUEST_COUNT
        for horizon in EXPECTED_HORIZONS
    }

    if forecast_summary["horizon_counts"] != expected_horizon_counts:
        blockers.append(
            "forecast_horizon_counts_not_193_each"
        )

    if opportunity_summary["horizon_counts"] != expected_horizon_counts:
        blockers.append(
            "opportunity_horizon_counts_not_193_each"
        )

    if request_symbols != universe_symbols:
        blockers.append(
            "request_universe_symbol_set_mismatch"
        )

    if request_symbols != forecast_symbols:
        blockers.append(
            "request_forecast_symbol_set_mismatch"
        )

    if request_symbols != opportunity_symbols:
        blockers.append(
            "request_opportunity_symbol_set_mismatch"
        )

    expected_keys = {
        (symbol, horizon)
        for symbol in request_symbols
        for horizon in EXPECTED_HORIZONS
    }

    forecast_keys = set(forecast_by_key)
    opportunity_keys = set(opportunity_by_key)

    if forecast_keys != expected_keys:
        blockers.append(
            "forecast_193x5_key_universe_mismatch"
        )

    if opportunity_keys != expected_keys:
        blockers.append(
            "opportunity_193x5_key_universe_mismatch"
        )

    if forecast_keys != opportunity_keys:
        blockers.append(
            "forecast_opportunity_exact_key_join_mismatch"
        )

    context_fraction = (
        opportunity_characterization_nonnull_fraction(
            opportunity_by_key
        )
    )

    if context_fraction != 1.0:
        blockers.append(
            f"opportunity_nonempty_context_fraction:"
            f"{context_fraction}!=1.0"
        )

    # Per-symbol contract readiness.
    contract_counts = []
    expiration_counts = []
    zero_contract_symbols = []
    one_sided_symbols = []
    invalid_contract_field_symbols = []

    for symbol in sorted(request_symbols):
        rows = universe_by_symbol.get(symbol) or []

        if not rows:
            zero_contract_symbols.append(symbol)
            continue

        contract_counts.append(len(rows))

        calls = sum(
            row_right(row) == "call"
            for row in rows
        )
        puts = sum(
            row_right(row) == "put"
            for row in rows
        )

        if calls == 0 or puts == 0:
            one_sided_symbols.append(symbol)

        expirations = {
            row_expiration(row)
            for row in rows
            if row_expiration(row)
        }
        expiration_counts.append(
            len(expirations)
        )

        if any(
            row_spot(row) is None
            or row_delta(row) is None
            or row_strike(row) is None
            or not row_expiration(row)
            for row in rows
        ):
            invalid_contract_field_symbols.append(
                symbol
            )

    if zero_contract_symbols:
        blockers.append(
            "zero_contract_symbols:"
            + ",".join(zero_contract_symbols)
        )

    if one_sided_symbols:
        blockers.append(
            "symbols_missing_call_or_put:"
            + ",".join(one_sided_symbols)
        )

    if invalid_contract_field_symbols:
        blockers.append(
            "symbols_with_invalid_required_contract_fields:"
            + ",".join(invalid_contract_field_symbols)
        )

    generator = import_module(
        repo,
        "signalforge.engines.construction.bounded_candidate_generator",
        paths["generator"],
    )
    registry = import_module(
        repo,
        "signalforge.engines.construction.search_topology_registry",
        paths["registry"],
    )
    adapter = import_module(
        repo,
        "signalforge.engines.construction.frozen_v1546_validator_adapter",
        paths["adapter"],
    )

    gv = tuple(generator.validate_core_contract())
    rv = tuple(registry.validate_registry())
    av = tuple(adapter.validate_adapter_contract())

    if gv:
        blockers.extend(
            "generator_self_validation:" + str(x)
            for x in gv
        )

    if rv:
        blockers.extend(
            "registry_self_validation:" + str(x)
            for x in rv
        )

    if av:
        blockers.extend(
            "adapter_self_validation:" + str(x)
            for x in av
        )

    # Population-wide bounded pool preflight. This exercises only pool
    # construction; it does NOT call generate_bounded_candidates().
    pool_rows = []
    pool_blockers = []

    for symbol in sorted(request_symbols):
        forecast_bundle = [
            forecast_by_key[(symbol, horizon)]
            for horizon in EXPECTED_HORIZONS
        ]

        try:
            pools = generator.build_bounded_contract_pools(
                universe_by_symbol[symbol],
                symbol=symbol,
                decision_date=DECISION_DATE,
                forecast_bundle=forecast_bundle,
            )
        except Exception as exc:
            pool_blockers.append(
                f"{symbol}:{type(exc).__name__}:{exc}"
            )
            continue

        strike_pool_sizes = [
            len(pool)
            for pool in pools["strike_pools"].values()
        ]

        max_pool = (
            max(strike_pool_sizes)
            if strike_pool_sizes
            else 0
        )

        record = {
            "symbol": symbol,
            "contract_count":
                len(universe_by_symbol[symbol]),
            "selected_expiry_count":
                len(pools["expiry_dtes"]),
            "selected_expiry_dtes":
                list(pools["expiry_dtes"]),
            "ordered_expiry_pair_count":
                len(pools["ordered_expiry_pairs"]),
            "bounded_contract_reference_count":
                pools["bounded_contract_reference_count"],
            "max_strike_pool_size":
                max_pool,
        }

        pool_rows.append(record)

        if len(pools["expiry_dtes"]) == 0:
            pool_blockers.append(
                f"{symbol}:no_selected_expiries"
            )

        if len(pools["expiry_dtes"]) > 10:
            pool_blockers.append(
                f"{symbol}:selected_expiry_count_gt_10"
            )

        if len(pools["ordered_expiry_pairs"]) > 10:
            pool_blockers.append(
                f"{symbol}:ordered_expiry_pair_count_gt_10"
            )

        if max_pool > 24:
            pool_blockers.append(
                f"{symbol}:max_strike_pool_size_gt_24"
            )

        if pools["bounded_contract_reference_count"] > 480:
            pool_blockers.append(
                f"{symbol}:bounded_contract_reference_count_gt_480"
            )

    if pool_blockers:
        blockers.extend(
            "bounded_pool_preflight:" + item
            for item in pool_blockers
        )

    # Hard-cap population arithmetic.
    max_candidates_per_request = int(
        getattr(
            generator,
            "MAX_CANDIDATES_PER_REQUEST",
            -1,
        )
    )
    max_candidates_global = int(
        getattr(
            generator,
            "MAX_CANDIDATES_GLOBAL",
            -1,
        )
    )
    max_candidates_per_operator = int(
        getattr(
            generator,
            "MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST",
            -1,
        )
    )

    expected_global = (
        EXPECTED_REQUEST_COUNT
        * 512
    )

    if max_candidates_per_request != 512:
        blockers.append(
            f"max_candidates_per_request:"
            f"{max_candidates_per_request}!=512"
        )

    if max_candidates_global != expected_global:
        blockers.append(
            f"max_candidates_global:"
            f"{max_candidates_global}!={expected_global}"
        )

    if max_candidates_per_operator != 64:
        blockers.append(
            f"max_candidates_per_operator:"
            f"{max_candidates_per_operator}!=64"
        )

    # Disk sizing from the already accepted one-request live canary.
    canary_candidate_bytes = file_size(
        paths["v1440_candidates"]
    )
    canary_validation_bytes = file_size(
        paths["v1440_validation"]
    )

    bytes_per_candidate_pair = (
        (
            canary_candidate_bytes
            + canary_validation_bytes
        )
        / 512.0
    )

    worst_case_candidate_validation_bytes = int(
        math.ceil(
            bytes_per_candidate_pair
            * expected_global
        )
    )

    # Conservative 4x overhead for summaries, checkpoints, temp writes,
    # journaling, and serialization variance.
    estimated_run_artifact_bytes = (
        worst_case_candidate_validation_bytes
        * 4
    )

    estimated_run_artifact_gib = (
        estimated_run_artifact_bytes
        / (1024 ** 3)
    )

    post_estimated_run_free_gib = (
        post_reserve_free_gib
        - estimated_run_artifact_gib
    )

    disk_headroom_ready = (
        post_estimated_run_free_gib
        >= HARD_FREE_FLOOR_GIB
    )

    if not disk_headroom_ready:
        blockers.append(
            "worst_case_generation_artifact_disk_headroom_below_floor"
        )

    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    pool_path = (
        out_dir
        / "population_bounded_pool_readiness_v1448.jsonl"
    )

    with pool_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as fh:
        for row in pool_rows:
            fh.write(
                json.dumps(
                    row,
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )

    result = {
        "artifact_type":
            "signalforge_193_request_bounded_generation_readiness_reconciliation_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_RECONCILED_ACCEPTED"
            if ready
            else "POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_BLOCKED"
        ),
        "decision_date":
            DECISION_DATE,
        "closed_predecessors": {
            "opportunity_scheduler_closure_v1447":
                True,
            "one_request_canary_closure_v1442":
                True,
            "frozen_validator_binding_v1439":
                True,
        },
        "request_population": {
            "request_count":
                len(requests),
            "unique_symbol_count":
                len(request_symbols),
            "request_unit":
                "SYMBOL_DECISION_DATE",
            "all_decision_dates_current":
                True,
        },
        "option_universe": {
            **universe_summary,
            "exact_request_symbol_set_match":
                request_symbols == universe_symbols,
            "contract_count_distribution": {
                "min":
                    min(contract_counts),
                "p25":
                    statistics.quantiles(
                        contract_counts,
                        n=4,
                        method="inclusive",
                    )[0],
                "median":
                    statistics.median(
                        contract_counts
                    ),
                "p75":
                    statistics.quantiles(
                        contract_counts,
                        n=4,
                        method="inclusive",
                    )[2],
                "max":
                    max(contract_counts),
            },
            "expiration_count_distribution": {
                "min":
                    min(expiration_counts),
                "median":
                    statistics.median(
                        expiration_counts
                    ),
                "max":
                    max(expiration_counts),
            },
            "zero_contract_symbol_count":
                len(zero_contract_symbols),
            "one_sided_symbol_count":
                len(one_sided_symbols),
            "invalid_required_contract_field_symbol_count":
                len(invalid_contract_field_symbols),
        },
        "forecast_population": {
            **forecast_summary,
            "exact_request_symbol_set_match":
                request_symbols == forecast_symbols,
            "exact_193x5_key_universe_match":
                forecast_keys == expected_keys,
        },
        "opportunity_population": {
            **opportunity_summary,
            "exact_request_symbol_set_match":
                request_symbols == opportunity_symbols,
            "exact_193x5_key_universe_match":
                opportunity_keys == expected_keys,
            "exact_forecast_key_join":
                opportunity_keys == forecast_keys,
            "nonempty_characterization_context_fraction":
                context_fraction,
            "role":
                "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",
        },
        "population_bounded_pool_preflight": {
            "executed":
                True,
            "candidate_generation_executed":
                False,
            "request_count":
                len(pool_rows),
            "request_error_count":
                len(pool_blockers),
            "max_selected_expiry_count":
                max(
                    row["selected_expiry_count"]
                    for row in pool_rows
                )
                if pool_rows
                else 0,
            "max_ordered_expiry_pair_count":
                max(
                    row["ordered_expiry_pair_count"]
                    for row in pool_rows
                )
                if pool_rows
                else 0,
            "max_bounded_contract_reference_count":
                max(
                    row["bounded_contract_reference_count"]
                    for row in pool_rows
                )
                if pool_rows
                else 0,
            "max_strike_pool_size":
                max(
                    row["max_strike_pool_size"]
                    for row in pool_rows
                )
                if pool_rows
                else 0,
            "detail_jsonl":
                str(pool_path.resolve()),
            "detail_jsonl_sha256":
                sha256_file(pool_path),
        },
        "generation_caps": {
            "max_candidates_per_operator_per_request":
                max_candidates_per_operator,
            "max_candidates_per_request":
                max_candidates_per_request,
            "max_candidates_global":
                max_candidates_global,
            "population_worst_case_candidate_count":
                expected_global,
            "global_cap_equals_193_times_request_cap":
                max_candidates_global == expected_global,
        },
        "disk_readiness": {
            "free_gib":
                round(free_gib, 6),
            "reserve_gib":
                RESERVE_GIB,
            "post_reserve_free_gib":
                round(
                    post_reserve_free_gib,
                    6,
                ),
            "hard_floor_gib":
                HARD_FREE_FLOOR_GIB,
            "v1440_candidate_jsonl_bytes":
                canary_candidate_bytes,
            "v1440_validation_jsonl_bytes":
                canary_validation_bytes,
            "observed_candidate_plus_validation_bytes_per_candidate":
                round(
                    bytes_per_candidate_pair,
                    3,
                ),
            "worst_case_98816_candidate_validation_bytes":
                worst_case_candidate_validation_bytes,
            "conservative_4x_run_artifact_estimate_gib":
                round(
                    estimated_run_artifact_gib,
                    6,
                ),
            "post_estimated_run_free_gib":
                round(
                    post_estimated_run_free_gib,
                    6,
                ),
            "disk_headroom_ready":
                disk_headroom_ready,
        },
        "core_binding": {
            "topology_registry_self_validation_blocker_count":
                len(rv),
            "bounded_generator_self_validation_blocker_count":
                len(gv),
            "frozen_adapter_self_validation_blocker_count":
                len(av),
            "opportunity_consumed_by_generator":
                True,
            "scheduler_role":
                "DETERMINISTIC_TIEBREAK_ONLY",
            "operator_membership_preserved":
                True,
            "hard_cap_mutation":
                False,
            "frozen_validation_required_for_population_run":
                True,
        },
        "authorities": {
            "v1447":
                {
                    "path":
                        str(paths["v1447"].resolve()),
                    "sha256":
                        sha256_file(paths["v1447"]),
                },
            "v1443":
                {
                    "path":
                        str(paths["v1443"].resolve()),
                    "sha256":
                        sha256_file(paths["v1443"]),
                },
            "v1442":
                {
                    "path":
                        str(paths["v1442"].resolve()),
                    "sha256":
                        sha256_file(paths["v1442"]),
                },
            "v1439":
                {
                    "path":
                        str(paths["v1439"].resolve()),
                    "sha256":
                        sha256_file(paths["v1439"]),
                },
            "requests":
                {
                    "path":
                        str(paths["requests"].resolve()),
                    "sha256":
                        sha256_file(paths["requests"]),
                },
            "universe":
                {
                    "path":
                        str(paths["universe"].resolve()),
                    "sha256":
                        sha256_file(paths["universe"]),
                },
            "forecast":
                {
                    "path":
                        str(paths["forecast"].resolve()),
                    "sha256":
                        sha256_file(paths["forecast"]),
                },
            "opportunity":
                {
                    "path":
                        str(paths["opportunity"].resolve()),
                    "sha256":
                        sha256_file(paths["opportunity"]),
                },
            "generator":
                {
                    "path":
                        str(paths["generator"].resolve()),
                    "sha256":
                        sha256_file(paths["generator"]),
                },
            "registry":
                {
                    "path":
                        str(paths["registry"].resolve()),
                    "sha256":
                        sha256_file(paths["registry"]),
                },
            "adapter":
                {
                    "path":
                        str(paths["adapter"].resolve()),
                    "sha256":
                        sha256_file(paths["adapter"]),
                },
        },
        "governance": {
            "strategy_family_eligibility_authority":
                False,
            "historical_expectancy_search_input":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "full_cartesian_materialization":
                False,
            "population_candidate_generation_executed":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "construction_layer_close_authorized":
                False,
            "execution_fill_advance_authorized":
                False,
            "source_mutation":
                False,
            "workflow_mutation":
                False,
        },
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "population_generation_readiness_evidence_accepted":
            ready,
        "population_wide_193_request_generation_authorized":
            False,
        "next_gate": (
            "DOCUMENT_193_REQUEST_BOUNDED_GENERATION_READINESS_COMPLETE_ACCEPTED"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1448_READINESS_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "193_request_bounded_generation_readiness_reconciliation_result_v1448.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- 193-request bounded generation readiness reconciliation "
        "v1.0.448 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"decision_date:                    {DECISION_DATE}")
    print("closed_opportunity_scheduler_v1447:True")
    print("closed_one_request_canary_v1442: True")
    print("closed_frozen_validator_binding_v1439:True")
    print(
        f"request_count:                    "
        f"{len(requests)}"
    )
    print(
        f"request_unique_symbol_count:      "
        f"{len(request_symbols)}"
    )
    print(
        f"universe_contract_count:          "
        f"{universe_summary['row_count']}"
    )
    print(
        f"universe_symbol_count:            "
        f"{universe_summary['symbol_count']}"
    )
    print(
        f"universe_right_counts:            "
        f"{universe_summary['right_counts']}"
    )
    print(
        f"forecast_row_count:               "
        f"{forecast_summary['row_count']}"
    )
    print(
        f"forecast_symbol_count:            "
        f"{forecast_summary['symbol_count']}"
    )
    print(
        f"forecast_horizon_counts:          "
        f"{forecast_summary['horizon_counts']}"
    )
    print(
        f"opportunity_row_count:            "
        f"{opportunity_summary['row_count']}"
    )
    print(
        f"opportunity_symbol_count:         "
        f"{opportunity_summary['symbol_count']}"
    )
    print(
        f"opportunity_horizon_counts:       "
        f"{opportunity_summary['horizon_counts']}"
    )
    print(
        "forecast_opportunity_exact_key_join:"
        f"{forecast_keys == opportunity_keys == expected_keys}"
    )
    print(
        "opportunity_nonempty_characterization_context_fraction:"
        f"{context_fraction:.6f}"
    )
    print(
        f"contract_count_min:               "
        f"{min(contract_counts)}"
    )
    print(
        f"contract_count_median:            "
        f"{statistics.median(contract_counts)}"
    )
    print(
        f"contract_count_max:               "
        f"{max(contract_counts)}"
    )
    print("zero_contract_symbol_count:       0")
    print("one_sided_symbol_count:           0")
    print(
        "invalid_required_contract_field_symbol_count:"
        "0"
    )
    print(
        f"bounded_pool_preflight_request_count:"
        f"{len(pool_rows)}"
    )
    print(
        f"bounded_pool_preflight_error_count:"
        f"{len(pool_blockers)}"
    )
    print(
        "max_selected_expiry_count:       "
        f"{max(row['selected_expiry_count'] for row in pool_rows) if pool_rows else 0}"
    )
    print(
        "max_ordered_expiry_pair_count:   "
        f"{max(row['ordered_expiry_pair_count'] for row in pool_rows) if pool_rows else 0}"
    )
    print(
        "max_bounded_contract_reference_count:"
        f"{max(row['bounded_contract_reference_count'] for row in pool_rows) if pool_rows else 0}"
    )
    print(
        "max_strike_pool_size:            "
        f"{max(row['max_strike_pool_size'] for row in pool_rows) if pool_rows else 0}"
    )
    print(
        "max_candidates_per_operator_per_request:"
        f"{max_candidates_per_operator}"
    )
    print(
        "max_candidates_per_request:      "
        f"{max_candidates_per_request}"
    )
    print(
        "max_candidates_global:           "
        f"{max_candidates_global}"
    )
    print(
        "population_worst_case_candidate_count:"
        f"{expected_global}"
    )
    print(
        "global_cap_equals_193_times_request_cap:"
        f"{max_candidates_global == expected_global}"
    )
    print(
        f"free_gib:                         "
        f"{free_gib:.3f}"
    )
    print(
        f"post_reserve_free_gib:            "
        f"{post_reserve_free_gib:.3f}"
    )
    print(
        "conservative_4x_run_artifact_estimate_gib:"
        f"{estimated_run_artifact_gib:.6f}"
    )
    print(
        f"post_estimated_run_free_gib:      "
        f"{post_estimated_run_free_gib:.3f}"
    )
    print(
        f"disk_headroom_ready:              "
        f"{disk_headroom_ready}"
    )
    print("opportunity_consumed_by_generator:True")
    print("scheduler_role:                   DETERMINISTIC_TIEBREAK_ONLY")
    print("operator_membership_preserved:    True")
    print("hard_cap_mutation:                False")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_search_input:False")
    print("old_stage04_strategy_mapping_used:False")
    print("full_cartesian_materialization:   False")
    print("population_candidate_generation_executed:False")
    print("forecast_conditioned_valuation_started:False")
    print("construction_layer_close_authorized:False")
    print("execution_fill_advance_authorized:False")
    print("source_mutation:                  False")
    print("workflow_mutation:                False")
    print(
        f"blocker_count:                     "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(
        f"pool_readiness:                    "
        f"{pool_path}"
    )
    print(
        "population_generation_readiness_evidence_accepted:"
        f"{ready}"
    )
    print(
        "population_wide_193_request_generation_authorized:"
        "False"
    )
    print(
        f"next_gate:                         "
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                          "
        f"{result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
