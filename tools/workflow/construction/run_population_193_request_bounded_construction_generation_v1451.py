
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import inspect
import json
import math
import os
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterator, Mapping

VERSION = "1.0.451"

DECISION_DATE = "2026-08-27"
EXPECTED_REQUEST_COUNT = 193
EXPECTED_FORECAST_ROW_COUNT = 965
EXPECTED_OPPORTUNITY_ROW_COUNT = 965
EXPECTED_UNIVERSE_COUNT = 168416
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)

MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST = 64
MAX_CANDIDATES_PER_REQUEST = 512
MAX_CANDIDATES_GLOBAL = 98816
MAX_UNIQUE_EXPIRIES_PER_REQUEST = 10
MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST = 10
MAX_STRIKES_PER_RIGHT_PER_EXPIRY = 24
MAX_BOUNDED_CONTRACT_REFERENCES_PER_REQUEST = 480

HARD_FREE_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

V1450_REL = Path(
    "artifacts/current_run/"
    "06_193_request_bounded_generation_readiness_workflow_closure_v1450/"
    "193_request_bounded_generation_readiness_workflow_closure_result_v1450.json"
)

ENVELOPES_REL = Path(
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
ADAPTER_REL = Path(
    "src/signalforge/engines/construction/frozen_v1546_validator_adapter.py"
)
REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_population_193_request_bounded_construction_generation_v1451"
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
                row = json.loads(text)
            except Exception as exc:
                raise RuntimeError(
                    f"invalid JSONL at {path}:{line_number}: {exc}"
                ) from exc

            if not isinstance(row, dict):
                raise RuntimeError(
                    f"non-object JSONL row at {path}:{line_number}"
                )

            yield row


def first_scalar(
    obj: Any,
    keys: tuple[str, ...],
) -> Any:
    lowered = {key.lower() for key in keys}

    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if (
                str(key).lower() in lowered
                and value is not None
                and not isinstance(
                    value,
                    (dict, list, tuple),
                )
            ):
                return value

        for value in obj.values():
            found = first_scalar(
                value,
                keys,
            )
            if found is not None:
                return found

    elif isinstance(obj, (list, tuple)):
        for value in obj:
            found = first_scalar(
                value,
                keys,
            )
            if found is not None:
                return found

    return None


def numeric_leaf(
    obj: Any,
    leaf_name: str,
) -> float | None:
    target = leaf_name.lower()

    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if str(key).lower() == target:
                try:
                    number = float(value)
                except Exception:
                    number = None

                if number is not None and math.isfinite(number):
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
    return str(
        first_scalar(
            row,
            ("symbol", "underlying_symbol"),
        )
        or ""
    ).strip().upper()


def row_decision_date(row: Mapping[str, Any]) -> str:
    return str(
        first_scalar(
            row,
            (
                "decision_date",
                "observation_date",
                "quote_date",
                "as_of",
            ),
        )
        or ""
    )[:10]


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


def import_module(
    repo: Path,
    module_name: str,
    expected_path: Path,
):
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


def validate_v1450(result: dict[str, Any]) -> list[str]:
    blockers = []

    expected = {
        "is_ready": True,
        "decision":
            "POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_"
            "DOCUMENTED_COMPLETE_ACCEPTED",
        "population_193_request_generation_readiness_status":
            "COMPLETE_ACCEPTED",
        "construction_search_rebuild_overall_status":
            "ACTIVE_UPDATE",
        "request_count": 193,
        "request_unique_symbol_count": 193,
        "universe_contract_count": 168416,
        "universe_symbol_count": 193,
        "forecast_row_count": 965,
        "forecast_symbol_count": 193,
        "opportunity_row_count": 965,
        "opportunity_symbol_count": 193,
        "forecast_opportunity_exact_key_join": True,
        "bounded_pool_preflight_request_count": 193,
        "bounded_pool_preflight_error_count": 0,
        "max_selected_expiry_count": 9,
        "max_ordered_expiry_pair_count": 10,
        "max_bounded_contract_reference_count": 432,
        "max_strike_pool_size": 24,
        "max_candidates_per_operator_per_request": 64,
        "max_candidates_per_request": 512,
        "max_candidates_global": 98816,
        "population_worst_case_candidate_count": 98816,
        "opportunity_consumed_by_generator": True,
        "scheduler_role": "DETERMINISTIC_TIEBREAK_ONLY",
        "operator_membership_preserved": True,
        "hard_cap_mutation": False,
        "strategy_family_eligibility_authority": False,
        "historical_expectancy_search_input": False,
        "old_stage04_strategy_mapping_used": False,
        "full_cartesian_materialization": False,
        "population_candidate_generation_executed": False,
        "population_wide_193_request_generation_authorized": True,
        "forecast_conditioned_valuation_authorized": False,
        "construction_layer_close_authorized": False,
        "execution_fill_advance_authorized": False,
    }

    for key, expected_value in expected.items():
        actual = result.get(key)

        if actual != expected_value:
            blockers.append(
                f"v1450_{key}_mismatch:"
                f"{actual}!={expected_value}"
            )

    return blockers


def load_envelopes(path: Path) -> dict[str, dict[str, Any]]:
    rows = list(jsonl_rows(path))

    if len(rows) != EXPECTED_REQUEST_COUNT:
        raise RuntimeError(
            f"request envelope count {len(rows)} "
            f"!= {EXPECTED_REQUEST_COUNT}"
        )

    out = {}

    for row in rows:
        symbol = row_symbol(row)
        decision = row_decision_date(row)

        if not symbol:
            raise RuntimeError(
                "request envelope missing symbol"
            )

        if decision != DECISION_DATE:
            raise RuntimeError(
                f"request envelope {symbol} decision date "
                f"{decision} != {DECISION_DATE}"
            )

        if symbol in out:
            raise RuntimeError(
                f"duplicate request envelope symbol: {symbol}"
            )

        out[symbol] = row

    if len(out) != EXPECTED_REQUEST_COUNT:
        raise RuntimeError(
            "request unique symbol count mismatch"
        )

    return out


def load_contracts(
    path: Path,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    by_symbol = defaultdict(list)
    rights = Counter()
    row_count = 0
    decision_dates = set()

    for row in jsonl_rows(path):
        row_count += 1
        symbol = row_symbol(row)

        if not symbol:
            raise RuntimeError(
                "option universe row missing symbol"
            )

        by_symbol[symbol].append(row)
        rights[row_right(row)] += 1

        decision = row_decision_date(row)
        if decision:
            decision_dates.add(decision)

    if row_count != EXPECTED_UNIVERSE_COUNT:
        raise RuntimeError(
            f"option universe row count {row_count} "
            f"!= {EXPECTED_UNIVERSE_COUNT}"
        )

    if len(by_symbol) != EXPECTED_REQUEST_COUNT:
        raise RuntimeError(
            f"option universe symbol count {len(by_symbol)} "
            f"!= {EXPECTED_REQUEST_COUNT}"
        )

    if rights.get("call") != 84208:
        raise RuntimeError(
            f"call count {rights.get('call')} != 84208"
        )

    if rights.get("put") != 84208:
        raise RuntimeError(
            f"put count {rights.get('put')} != 84208"
        )

    if DECISION_DATE not in decision_dates:
        raise RuntimeError(
            f"option universe missing decision date {DECISION_DATE}"
        )

    return dict(by_symbol), {
        "row_count": row_count,
        "symbol_count": len(by_symbol),
        "right_counts": dict(sorted(rights.items())),
        "decision_dates": sorted(decision_dates),
    }


def load_horizon_rows(
    path: Path,
    *,
    expected_row_count: int,
    require_expected_move: bool,
) -> tuple[
    dict[str, dict[int, dict[str, Any]]],
    dict[str, Any],
]:
    by_symbol = defaultdict(dict)
    row_count = 0

    for row in jsonl_rows(path):
        row_count += 1
        symbol = row_symbol(row)
        decision = row_decision_date(row)
        horizon = row_horizon(row)

        if not symbol:
            raise RuntimeError(
                f"{path.name} row missing symbol"
            )

        if decision != DECISION_DATE:
            raise RuntimeError(
                f"{path.name} {symbol} decision date "
                f"{decision} != {DECISION_DATE}"
            )

        if horizon not in EXPECTED_HORIZONS:
            raise RuntimeError(
                f"{path.name} {symbol} unexpected horizon {horizon}"
            )

        if horizon in by_symbol[symbol]:
            raise RuntimeError(
                f"{path.name} duplicate key "
                f"{symbol}|{DECISION_DATE}|{horizon}"
            )

        if require_expected_move:
            move = numeric_leaf(
                row,
                "expected_absolute_move",
            )

            if move is None:
                raise RuntimeError(
                    f"{path.name} {symbol} h{horizon} "
                    "missing expected_absolute_move"
                )

        by_symbol[symbol][horizon] = row

    if row_count != expected_row_count:
        raise RuntimeError(
            f"{path.name} row count {row_count} "
            f"!= {expected_row_count}"
        )

    if len(by_symbol) != EXPECTED_REQUEST_COUNT:
        raise RuntimeError(
            f"{path.name} symbol count {len(by_symbol)} "
            f"!= {EXPECTED_REQUEST_COUNT}"
        )

    for symbol, rows in by_symbol.items():
        if tuple(sorted(rows)) != EXPECTED_HORIZONS:
            raise RuntimeError(
                f"{path.name} {symbol} horizons "
                f"{tuple(sorted(rows))} != {EXPECTED_HORIZONS}"
            )

    return {
        symbol: dict(rows)
        for symbol, rows in by_symbol.items()
    }, {
        "row_count": row_count,
        "symbol_count": len(by_symbol),
    }


def opportunity_payload(
    parameter_name: str,
    *,
    symbol: str,
    rows: list[dict[str, Any]],
) -> Any:
    if parameter_name in {
        "opportunity_bundle",
        "opportunity_rows",
    }:
        return rows

    if parameter_name in {
        "opportunity_context",
        "opportunity",
    }:
        return {
            "symbol": symbol,
            "decision_date": DECISION_DATE,
            "horizons": {
                int(row_horizon(row)): row
                for row in rows
            },
            "rows": rows,
            "role": "DETERMINISTIC_TIEBREAK_ONLY",
        }

    raise RuntimeError(
        "unsupported Opportunity parameter name on bounded generator: "
        f"{parameter_name}"
    )


def resolve_generator_invocation(
    generator: Any,
) -> dict[str, Any]:
    func = generator.generate_bounded_candidates
    sig = inspect.signature(func)

    base_names = {
        "request_id",
        "symbol",
        "decision_date",
        "raw_contracts",
        "forecast_bundle",
        "budget",
    }

    opportunity_names = [
        name
        for name in sig.parameters
        if "opportunity" in name.lower()
    ]

    # v1.0.445mfbb: exclude scheduler-only Opportunity parameter from legacy resolver
    opportunity_names = [
        _name for _name in opportunity_names
        if _name != "opportunity_scheduling_context"
    ]
    if len(opportunity_names) != 1:
        raise RuntimeError(
            "expected exactly one Opportunity parameter on "
            "generate_bounded_candidates; found "
            f"{opportunity_names}; signature={sig}"
        )

    opportunity_name = opportunity_names[0]

    unsupported_required = []

    for name, param in sig.parameters.items():
        if name in base_names:
            continue

        if name == opportunity_name:
            continue

        if (
            param.default is inspect._empty
            and param.kind
            not in {
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            }
        ):
            unsupported_required.append(name)

    if unsupported_required:
        raise RuntimeError(
            "bounded generator exposes unsupported required parameters: "
            f"{unsupported_required}; signature={sig}"
        )

    return {
        "signature": str(sig),
        "opportunity_parameter_name": opportunity_name,
    }



def _signalforge_build_opportunity_scheduling_contexts_v1445me():
    import hashlib as _sf_hashlib
    import json as _sf_json
    from pathlib import Path as _SfPath

    from signalforge.engines.construction.opportunity_scheduler import (
        OpportunitySchedulingContext as _SfOpportunitySchedulingContext,
    )

    _source = _SfPath(__file__).resolve().parents[3] / 'artifacts\\current_run\\03_opportunity\\signalforge_forecast_native_opportunity_v1519.jsonl'
    if not _source.exists():
        raise RuntimeError(
            f"Opportunity characterization source missing: {_source}"
        )

    def _flatten(_obj, _prefix=""):
        _out = {}
        if isinstance(_obj, dict):
            for _k, _v in _obj.items():
                _q = f"{_prefix}.{_k}" if _prefix else str(_k)
                if isinstance(_v, dict):
                    _out.update(_flatten(_v, _q))
                else:
                    _out[_q] = _v
        return _out

    def _pick(_flat, *_names):
        for _name in _names:
            if _name in _flat:
                return _flat[_name]
        for _name in _names:
            _vals = [
                _v for _k, _v in _flat.items()
                if _k.endswith("." + _name)
            ]
            if len(_vals) == 1:
                return _vals[0]
        return None

    _rows = []
    with _source.open("r", encoding="utf-8-sig") as _f:
        for _line in _f:
            if not _line.strip():
                continue
            _x = _sf_json.loads(_line)
            if not isinstance(_x, dict):
                raise RuntimeError(
                    "Opportunity characterization row is not an object"
                )

            _flat = _flatten(_x)
            _symbol = _pick(
                _flat,
                "symbol",
                "underlying_symbol",
                "request_symbol",
            )
            _horizon = _pick(
                _flat,
                "horizon",
                "horizon_days",
                "forecast_horizon",
            )
            _directionality = _pick(
                _flat,
                "opportunity.directionality",
                "directionality",
            )
            _magnitude = _pick(
                _flat,
                "opportunity.magnitude",
                "magnitude",
            )
            _volatility_edge = _pick(
                _flat,
                "opportunity.volatility_edge",
                "volatility_edge",
            )

            if any(
                _v is None
                for _v in (
                    _symbol,
                    _horizon,
                    _directionality,
                    _magnitude,
                    _volatility_edge,
                )
            ):
                raise RuntimeError(
                    "Opportunity characterization row missing scheduler fields"
                )

            _rows.append({
                "symbol": str(_symbol).strip().upper(),
                "horizon": int(_horizon),
                "directionality": float(_directionality),
                "magnitude": float(_magnitude),
                "volatility_edge": float(_volatility_edge),
            })

    if len(_rows) != 965:
        raise RuntimeError(
            f"Opportunity characterization row count {len(_rows)} != 965"
        )

    _keys = [(_r["symbol"], _r["horizon"]) for _r in _rows]
    if len(_keys) != len(set(_keys)):
        raise RuntimeError("Duplicate Opportunity symbol/horizon keys")

    _by_symbol = {}
    for _row in _rows:
        _by_symbol.setdefault(_row["symbol"], []).append(_row)

    if len(_by_symbol) != 193:
        raise RuntimeError(
            f"Opportunity characterization symbol count {len(_by_symbol)} != 193"
        )

    _contexts = {}
    for _symbol, _bundle in _by_symbol.items():
        _projection = tuple(
            sorted(_bundle, key=lambda _r: _r["horizon"])
        )
        _horizons = tuple(_r["horizon"] for _r in _projection)
        if _horizons != (5, 10, 20, 40, 60):
            raise RuntimeError(
                f"Unexpected Opportunity horizons for {_symbol}: {_horizons!r}"
            )

        _fingerprint = _sf_hashlib.sha256(
            _sf_json.dumps(
                list(_projection),
                separators=(",", ":"),
                sort_keys=True,
                default=str,
            ).encode("utf-8")
        ).hexdigest()

        _contexts[_symbol] = _SfOpportunitySchedulingContext(
            symbol=_symbol,
            projection=_projection,
            fingerprint=_fingerprint,
        )

    return _contexts

# v1.0.445mfea: canonical scheduler fingerprint -> legacy tie-break context
def _signalforge_bridge_legacy_opportunity_context_v1445mfea(generator_kwargs, scheduling_context):
    bridged_kwargs = dict(generator_kwargs)

    if "opportunity_context" not in bridged_kwargs:
        raise RuntimeError(
            "legacy opportunity_context missing from generator invocation kwargs"
        )

    legacy_context = dict(
        bridged_kwargs["opportunity_context"] or {}
    )
    expected_fingerprint = str(
        getattr(scheduling_context, "fingerprint", "") or ""
    ).strip()

    if not expected_fingerprint:
        raise RuntimeError(
            "scheduler Opportunity context fingerprint missing before legacy bridge"
        )

    existing_fingerprint = str(
        legacy_context.get("context_fingerprint") or ""
    ).strip()

    if (
        existing_fingerprint
        and existing_fingerprint != expected_fingerprint
    ):
        raise RuntimeError(
            "legacy Opportunity context fingerprint conflicts with canonical scheduler fingerprint"
        )

    legacy_context["context_fingerprint"] = expected_fingerprint
    bridged_kwargs["opportunity_context"] = legacy_context
    return bridged_kwargs

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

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
            "disk governance blocked: "
            f"free_gib={free_gib:.3f}, "
            f"reserve_gib={RESERVE_GIB:.3f}, "
            f"post_reserve_free_gib={post_reserve_free_gib:.3f}, "
            f"hard_floor_gib={HARD_FREE_FLOOR_GIB:.3f}"
        )

    v1450_path = repo / V1450_REL
    envelopes_path = repo / ENVELOPES_REL
    universe_path = repo / UNIVERSE_REL
    forecast_path = repo / FORECAST_REL
    opportunity_path = repo / OPPORTUNITY_REL
    generator_path = repo / GENERATOR_REL
    adapter_path = repo / ADAPTER_REL
    registry_path = repo / REGISTRY_REL

    for label, path in (
        ("v1450 readiness closure", v1450_path),
        ("v1413 request envelopes", envelopes_path),
        ("v1120 full option universe", universe_path),
        ("accepted current Forecast", forecast_path),
        ("accepted current Opportunity", opportunity_path),
        ("bounded candidate generator", generator_path),
        ("frozen validator adapter", adapter_path),
        ("topology registry", registry_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    v1450 = read_json(
        v1450_path
    )

    preflight_blockers = validate_v1450(
        v1450
    )

    if preflight_blockers:
        raise RuntimeError(
            "v1451 preflight blocked: "
            + "; ".join(preflight_blockers)
        )

    envelopes = load_envelopes(
        envelopes_path
    )
    contracts_by_symbol, universe_summary = (
        load_contracts(
            universe_path
        )
    )
    forecast_by_symbol, forecast_summary = (
        load_horizon_rows(
            forecast_path,
            expected_row_count=EXPECTED_FORECAST_ROW_COUNT,
            require_expected_move=True,
        )
    )
    opportunity_by_symbol, opportunity_summary = (
        load_horizon_rows(
            opportunity_path,
            expected_row_count=EXPECTED_OPPORTUNITY_ROW_COUNT,
            require_expected_move=False,
        )
    )

    symbol_sets = {
        "requests": set(envelopes),
        "universe": set(contracts_by_symbol),
        "forecast": set(forecast_by_symbol),
        "opportunity": set(opportunity_by_symbol),
    }

    baseline = symbol_sets["requests"]

    for name, values in symbol_sets.items():
        if values != baseline:
            raise RuntimeError(
                f"population symbol-set mismatch for {name}: "
                f"missing={sorted(baseline - values)}; "
                f"extra={sorted(values - baseline)}"
            )

    for symbol in sorted(baseline):
        if (
            set(forecast_by_symbol[symbol])
            != set(opportunity_by_symbol[symbol])
        ):
            raise RuntimeError(
                f"Forecast/Opportunity horizon-key mismatch for {symbol}"
            )

    generator = import_module(
        repo,
        "signalforge.engines.construction.bounded_candidate_generator",
        generator_path,
    )
    adapter = import_module(
        repo,
        "signalforge.engines.construction.frozen_v1546_validator_adapter",
        adapter_path,
    )
    registry = import_module(
        repo,
        "signalforge.engines.construction.search_topology_registry",
        registry_path,
    )

    gv = tuple(
        generator.validate_core_contract()
    )
    av = tuple(
        adapter.validate_adapter_contract()
    )
    rv = tuple(
        registry.validate_registry()
    )

    if gv or av or rv:
        raise RuntimeError(
            "core/binding self-validation blocked: "
            f"generator={gv}; adapter={av}; registry={rv}"
        )

    invocation = resolve_generator_invocation(
        generator
    )
    opportunity_parameter_name = (
        invocation["opportunity_parameter_name"]
    )

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    candidate_final = (
        out_dir
        / "population_193_request_bounded_candidates_v1451.jsonl"
    )
    validation_final = (
        out_dir
        / "population_193_request_frozen_validation_v1451.jsonl"
    )
    request_summary_final = (
        out_dir
        / "population_193_request_generation_summary_v1451.jsonl"
    )

    candidate_tmp = candidate_final.with_suffix(
        candidate_final.suffix + ".tmp"
    )
    validation_tmp = validation_final.with_suffix(
        validation_final.suffix + ".tmp"
    )
    request_summary_tmp = request_summary_final.with_suffix(
        request_summary_final.suffix + ".tmp"
    )

    for path in (
        candidate_tmp,
        validation_tmp,
        request_summary_tmp,
    ):
        if path.exists():
            path.unlink()

    global_budget = generator.GenerationBudget(
        global_remaining=MAX_CANDIDATES_GLOBAL
    )

    population_blockers = []
    global_candidate_keys = set()
    duplicate_candidate_key_count = 0
    total_candidate_count = 0
    total_valid_count = 0
    total_invalid_count = 0
    total_validation_exception_count = 0
    total_input_validator_invocations = 0
    total_frozen_generator_invocations = 0

    population_operator_counts = Counter()
    population_operator_valid = Counter()
    population_operator_invalid = Counter()

    request_summaries = []

    max_request_candidate_count = 0
    max_request_operator_count = 0
    max_selected_expiry_count = 0
    max_ordered_expiry_pair_count = 0
    max_bounded_contract_reference_count = 0
    max_strike_pool_size = 0

    zero_candidate_requests = []
    request_error_rows = []

    symbols = sorted(
        envelopes
    )

    with (
        candidate_tmp.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as candidate_fh,
        validation_tmp.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as validation_fh,
        request_summary_tmp.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as request_fh,
    ):
        _signalforge_opportunity_scheduling_contexts_v1445me = _signalforge_build_opportunity_scheduling_contexts_v1445me()
        for request_index, symbol in enumerate(symbols):
            request_id = (
                first_scalar(
                    envelopes[symbol],
                    (
                        "request_id",
                        "construction_request_id",
                        "search_request_id",
                    ),
                )
                or f"{symbol}|{DECISION_DATE}"
            )

            contracts = contracts_by_symbol[symbol]

            forecast_rows = [
                forecast_by_symbol[symbol][h]
                for h in EXPECTED_HORIZONS
            ]
            opportunity_rows = [
                opportunity_by_symbol[symbol][h]
                for h in EXPECTED_HORIZONS
            ]

            request_blockers = []

            try:
                pools = generator.build_bounded_contract_pools(
                    contracts,
                    symbol=symbol,
                    decision_date=DECISION_DATE,
                    forecast_bundle=forecast_rows,
                )

                selected_expiry_count = len(
                    pools["expiry_dtes"]
                )
                ordered_pair_count = len(
                    pools["ordered_expiry_pairs"]
                )
                bounded_reference_count = int(
                    pools["bounded_contract_reference_count"]
                )
                request_max_strike_pool = max(
                    (
                        len(pool)
                        for pool in pools[
                            "strike_pools"
                        ].values()
                    ),
                    default=0,
                )

                if (
                    selected_expiry_count
                    > MAX_UNIQUE_EXPIRIES_PER_REQUEST
                ):
                    request_blockers.append(
                        f"expiry_cap_exceeded:"
                        f"{selected_expiry_count}"
                    )

                if (
                    ordered_pair_count
                    > MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST
                ):
                    request_blockers.append(
                        f"expiry_pair_cap_exceeded:"
                        f"{ordered_pair_count}"
                    )

                if (
                    bounded_reference_count
                    > MAX_BOUNDED_CONTRACT_REFERENCES_PER_REQUEST
                ):
                    request_blockers.append(
                        f"bounded_contract_reference_cap_exceeded:"
                        f"{bounded_reference_count}"
                    )

                if (
                    request_max_strike_pool
                    > MAX_STRIKES_PER_RIGHT_PER_EXPIRY
                ):
                    request_blockers.append(
                        f"strike_pool_cap_exceeded:"
                        f"{request_max_strike_pool}"
                    )

                kwargs = {
                    "request_id":
                        str(request_id),
                    "symbol":
                        symbol,
                    "decision_date":
                        DECISION_DATE,
                    "raw_contracts":
                        contracts,
                    "forecast_bundle":
                        forecast_rows,
                    "budget":
                        global_budget,
                    opportunity_parameter_name:
                        opportunity_payload(
                            opportunity_parameter_name,
                            symbol=symbol,
                            rows=opportunity_rows,
                        ),
                }

                request_candidates = list(
                    generator.generate_bounded_candidates(
                        opportunity_scheduling_context=_signalforge_opportunity_scheduling_contexts_v1445me[str(symbol).upper()],
                        **_signalforge_bridge_legacy_opportunity_context_v1445mfea((kwargs), (_signalforge_opportunity_scheduling_contexts_v1445me[str(symbol).upper()]))
                    )
                )

            except Exception as exc:
                request_error_rows.append({
                    "request_index":
                        request_index,
                    "request_id":
                        str(request_id),
                    "symbol":
                        symbol,
                    "exception_type":
                        type(exc).__name__,
                    "exception":
                        str(exc),
                })

                request_summaries.append({
                    "request_index":
                        request_index,
                    "request_id":
                        str(request_id),
                    "symbol":
                        symbol,
                    "candidate_count":
                        0,
                    "operator_coverage_count":
                        0,
                    "valid_count":
                        0,
                    "invalid_count":
                        0,
                    "validation_exception_count":
                        1,
                    "status":
                        "REQUEST_EXCEPTION",
                })

                request_fh.write(
                    json.dumps(
                        request_summaries[-1],
                        sort_keys=True,
                    )
                    + "\n"
                )

                continue

            request_candidate_count = len(
                request_candidates
            )

            if request_candidate_count == 0:
                zero_candidate_requests.append(
                    symbol
                )
                request_blockers.append(
                    "candidate_count_zero"
                )

            if (
                request_candidate_count
                > MAX_CANDIDATES_PER_REQUEST
            ):
                request_blockers.append(
                    f"request_candidate_cap_exceeded:"
                    f"{request_candidate_count}"
                )

            by_operator = Counter(
                candidate["operator_id"]
                for candidate in request_candidates
            )

            request_max_operator = (
                max(by_operator.values())
                if by_operator
                else 0
            )

            if (
                request_max_operator
                > MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST
            ):
                request_blockers.append(
                    f"operator_cap_exceeded:"
                    f"{request_max_operator}"
                )

            request_duplicate_count = 0
            request_equal_strike_diagonal_count = 0
            request_valid_count = 0
            request_invalid_count = 0
            request_validation_exception_count = 0

            for candidate_index, candidate in enumerate(
                request_candidates
            ):
                candidate_key = str(
                    candidate["candidate_key"]
                )

                if candidate_key in global_candidate_keys:
                    duplicate_candidate_key_count += 1
                    request_duplicate_count += 1
                else:
                    global_candidate_keys.add(
                        candidate_key
                    )

                if candidate["operator_id"] in {
                    "call_diagonal",
                    "put_diagonal",
                }:
                    legs = candidate.get("legs") or []

                    if (
                        len(legs) == 2
                        and float(legs[0]["strike"])
                        == float(legs[1]["strike"])
                    ):
                        request_equal_strike_diagonal_count += 1

                candidate_fh.write(
                    json.dumps(
                        {
                            "population_request_index":
                                request_index,
                            "population_candidate_index":
                                total_candidate_count,
                            **candidate,
                        },
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )

                try:
                    validation = (
                        adapter.validate_candidate_against_frozen_v1546(
                            candidate
                        )
                    )
                    validation_row = {
                        "population_request_index":
                            request_index,
                        "request_candidate_index":
                            candidate_index,
                        "request_id":
                            str(request_id),
                        "symbol":
                            symbol,
                        **validation.to_dict(),
                    }

                    if validation.is_valid:
                        request_valid_count += 1
                        total_valid_count += 1
                        population_operator_valid[
                            candidate["operator_id"]
                        ] += 1
                    else:
                        request_invalid_count += 1
                        total_invalid_count += 1
                        population_operator_invalid[
                            candidate["operator_id"]
                        ] += 1

                    total_input_validator_invocations += int(
                        validation.input_validator_invoked
                    )
                    total_frozen_generator_invocations += int(
                        validation.frozen_generator_invoked
                    )

                except Exception as exc:
                    request_validation_exception_count += 1
                    total_validation_exception_count += 1

                    validation_row = {
                        "population_request_index":
                            request_index,
                        "request_candidate_index":
                            candidate_index,
                        "request_id":
                            str(request_id),
                        "symbol":
                            symbol,
                        "candidate_key":
                            candidate_key,
                        "operator_id":
                            candidate.get("operator_id"),
                        "validation_exception":
                            True,
                        "exception_type":
                            type(exc).__name__,
                        "exception":
                            str(exc),
                    }

                validation_fh.write(
                    json.dumps(
                        validation_row,
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )

                total_candidate_count += 1
                population_operator_counts[
                    candidate["operator_id"]
                ] += 1

            if request_duplicate_count:
                request_blockers.append(
                    f"duplicate_candidate_keys:"
                    f"{request_duplicate_count}"
                )

            if request_equal_strike_diagonal_count:
                request_blockers.append(
                    f"equal_strike_diagonals:"
                    f"{request_equal_strike_diagonal_count}"
                )

            if request_invalid_count:
                request_blockers.append(
                    f"frozen_invalid_candidates:"
                    f"{request_invalid_count}"
                )

            if request_validation_exception_count:
                request_blockers.append(
                    f"frozen_validation_exceptions:"
                    f"{request_validation_exception_count}"
                )

            if (
                request_valid_count
                != request_candidate_count
            ):
                request_blockers.append(
                    f"frozen_valid_count:"
                    f"{request_valid_count}!="
                    f"{request_candidate_count}"
                )

            max_request_candidate_count = max(
                max_request_candidate_count,
                request_candidate_count,
            )
            max_request_operator_count = max(
                max_request_operator_count,
                request_max_operator,
            )
            max_selected_expiry_count = max(
                max_selected_expiry_count,
                selected_expiry_count,
            )
            max_ordered_expiry_pair_count = max(
                max_ordered_expiry_pair_count,
                ordered_pair_count,
            )
            max_bounded_contract_reference_count = max(
                max_bounded_contract_reference_count,
                bounded_reference_count,
            )
            max_strike_pool_size = max(
                max_strike_pool_size,
                request_max_strike_pool,
            )

            request_summary = {
                "request_index":
                    request_index,
                "request_id":
                    str(request_id),
                "symbol":
                    symbol,
                "raw_contract_count":
                    len(contracts),
                "selected_expiry_count":
                    selected_expiry_count,
                "ordered_expiry_pair_count":
                    ordered_pair_count,
                "bounded_contract_reference_count":
                    bounded_reference_count,
                "max_strike_pool_size":
                    request_max_strike_pool,
                "candidate_count":
                    request_candidate_count,
                "operator_coverage_count":
                    len(by_operator),
                "max_operator_candidate_count":
                    request_max_operator,
                "operator_candidate_counts":
                    dict(sorted(by_operator.items())),
                "valid_count":
                    request_valid_count,
                "invalid_count":
                    request_invalid_count,
                "validation_exception_count":
                    request_validation_exception_count,
                "duplicate_candidate_key_count":
                    request_duplicate_count,
                "equal_strike_diagonal_count":
                    request_equal_strike_diagonal_count,
                "remaining_global_budget":
                    global_budget.global_remaining,
                "blocker_count":
                    len(request_blockers),
                "blockers":
                    request_blockers,
                "status": (
                    "PASS"
                    if not request_blockers
                    else "BLOCKED"
                ),
            }

            request_summaries.append(
                request_summary
            )

            request_fh.write(
                json.dumps(
                    request_summary,
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )

            if request_blockers:
                population_blockers.append(
                    f"{symbol}:"
                    + ",".join(request_blockers)
                )

            if (
                (request_index + 1) % 25 == 0
                or request_index + 1
                == EXPECTED_REQUEST_COUNT
            ):
                print(
                    f"population generation: "
                    f"{request_index + 1}/{EXPECTED_REQUEST_COUNT} "
                    f"candidates={total_candidate_count} "
                    f"valid={total_valid_count} "
                    f"remaining_global_budget="
                    f"{global_budget.global_remaining}"
                )

    if request_error_rows:
        for row in request_error_rows:
            population_blockers.append(
                f"{row['symbol']}:request_exception:"
                f"{row['exception_type']}:{row['exception']}"
            )

    if len(request_summaries) != EXPECTED_REQUEST_COUNT:
        population_blockers.append(
            f"processed_request_count:"
            f"{len(request_summaries)}!="
            f"{EXPECTED_REQUEST_COUNT}"
        )

    if total_candidate_count > MAX_CANDIDATES_GLOBAL:
        population_blockers.append(
            f"global_candidate_cap_exceeded:"
            f"{total_candidate_count}>{MAX_CANDIDATES_GLOBAL}"
        )

    if duplicate_candidate_key_count:
        population_blockers.append(
            f"population_duplicate_candidate_key_count:"
            f"{duplicate_candidate_key_count}"
        )

    if total_invalid_count:
        population_blockers.append(
            f"population_frozen_invalid_count:"
            f"{total_invalid_count}"
        )

    if total_validation_exception_count:
        population_blockers.append(
            f"population_validation_exception_count:"
            f"{total_validation_exception_count}"
        )

    if total_valid_count != total_candidate_count:
        population_blockers.append(
            f"population_frozen_valid_count:"
            f"{total_valid_count}!={total_candidate_count}"
        )

    if (
        total_input_validator_invocations
        != total_candidate_count
    ):
        population_blockers.append(
            "population_input_validator_invocation_count:"
            f"{total_input_validator_invocations}!="
            f"{total_candidate_count}"
        )

    if (
        total_frozen_generator_invocations
        != total_candidate_count
    ):
        population_blockers.append(
            "population_frozen_generator_invocation_count:"
            f"{total_frozen_generator_invocations}!="
            f"{total_candidate_count}"
        )

    if zero_candidate_requests:
        population_blockers.append(
            "zero_candidate_requests:"
            + ",".join(zero_candidate_requests)
        )

    if max_selected_expiry_count > MAX_UNIQUE_EXPIRIES_PER_REQUEST:
        population_blockers.append(
            f"population_max_selected_expiry_count:"
            f"{max_selected_expiry_count}>"
            f"{MAX_UNIQUE_EXPIRIES_PER_REQUEST}"
        )

    if (
        max_ordered_expiry_pair_count
        > MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST
    ):
        population_blockers.append(
            f"population_max_ordered_expiry_pair_count:"
            f"{max_ordered_expiry_pair_count}>"
            f"{MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST}"
        )

    if (
        max_bounded_contract_reference_count
        > MAX_BOUNDED_CONTRACT_REFERENCES_PER_REQUEST
    ):
        population_blockers.append(
            f"population_max_bounded_contract_reference_count:"
            f"{max_bounded_contract_reference_count}>"
            f"{MAX_BOUNDED_CONTRACT_REFERENCES_PER_REQUEST}"
        )

    if max_strike_pool_size > MAX_STRIKES_PER_RIGHT_PER_EXPIRY:
        population_blockers.append(
            f"population_max_strike_pool_size:"
            f"{max_strike_pool_size}>"
            f"{MAX_STRIKES_PER_RIGHT_PER_EXPIRY}"
        )

    if max_request_candidate_count > MAX_CANDIDATES_PER_REQUEST:
        population_blockers.append(
            f"population_max_request_candidate_count:"
            f"{max_request_candidate_count}>"
            f"{MAX_CANDIDATES_PER_REQUEST}"
        )

    if (
        max_request_operator_count
        > MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST
    ):
        population_blockers.append(
            f"population_max_request_operator_count:"
            f"{max_request_operator_count}>"
            f"{MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST}"
        )

    # Deduplicate blocker strings while preserving order.
    deduped_blockers = []
    seen_blockers = set()

    for blocker in population_blockers:
        if blocker in seen_blockers:
            continue
        seen_blockers.add(blocker)
        deduped_blockers.append(blocker)

    population_blockers = deduped_blockers
    ready = not population_blockers

    if ready:
        os.replace(
            candidate_tmp,
            candidate_final,
        )
        os.replace(
            validation_tmp,
            validation_final,
        )
        os.replace(
            request_summary_tmp,
            request_summary_final,
        )
    else:
        candidate_partial = (
            out_dir
            / "population_193_request_bounded_candidates_v1451.partial.jsonl"
        )
        validation_partial = (
            out_dir
            / "population_193_request_frozen_validation_v1451.partial.jsonl"
        )
        request_summary_partial = (
            out_dir
            / "population_193_request_generation_summary_v1451.partial.jsonl"
        )

        os.replace(
            candidate_tmp,
            candidate_partial,
        )
        os.replace(
            validation_tmp,
            validation_partial,
        )
        os.replace(
            request_summary_tmp,
            request_summary_partial,
        )

    candidate_artifact = (
        candidate_final
        if ready
        else out_dir
        / "population_193_request_bounded_candidates_v1451.partial.jsonl"
    )
    validation_artifact = (
        validation_final
        if ready
        else out_dir
        / "population_193_request_frozen_validation_v1451.partial.jsonl"
    )
    request_summary_artifact = (
        request_summary_final
        if ready
        else out_dir
        / "population_193_request_generation_summary_v1451.partial.jsonl"
    )

    request_candidate_counts = [
        int(row.get("candidate_count") or 0)
        for row in request_summaries
    ]

    request_operator_coverage_counts = [
        int(row.get("operator_coverage_count") or 0)
        for row in request_summaries
    ]

    status_counts = Counter(
        row.get("status")
        for row in request_summaries
    )

    result = {
        "artifact_type":
            "signalforge_population_193_request_bounded_construction_generation_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "POPULATION_193_REQUEST_BOUNDED_CONSTRUCTION_GENERATION_ACCEPTED"
            if ready
            else "POPULATION_193_REQUEST_BOUNDED_CONSTRUCTION_GENERATION_BLOCKED"
        ),
        "decision_date":
            DECISION_DATE,
        "disk_governance": {
            "free_gib":
                round(free_gib, 6),
            "reserve_gib":
                RESERVE_GIB,
            "post_reserve_free_gib":
                round(post_reserve_free_gib, 6),
            "hard_floor_gib":
                HARD_FREE_FLOOR_GIB,
        },
        "population_inputs": {
            "request_count":
                len(envelopes),
            "request_unique_symbol_count":
                len(envelopes),
            "request_order":
                "SYMBOL_ASCENDING",
            "universe_contract_count":
                universe_summary["row_count"],
            "universe_symbol_count":
                universe_summary["symbol_count"],
            "forecast_row_count":
                forecast_summary["row_count"],
            "forecast_symbol_count":
                forecast_summary["symbol_count"],
            "opportunity_row_count":
                opportunity_summary["row_count"],
            "opportunity_symbol_count":
                opportunity_summary["symbol_count"],
            "forecast_opportunity_exact_key_join":
                True,
        },
        "generator_binding": {
            "signature":
                invocation["signature"],
            "opportunity_parameter_name":
                opportunity_parameter_name,
            "opportunity_consumed_by_generator":
                True,
            "scheduler_role":
                "DETERMINISTIC_TIEBREAK_ONLY",
            "global_budget_shared_across_requests":
                True,
            "initial_global_budget":
                MAX_CANDIDATES_GLOBAL,
            "remaining_global_budget":
                global_budget.global_remaining,
        },
        "population_generation": {
            "processed_request_count":
                len(request_summaries),
            "passed_request_count":
                status_counts.get("PASS", 0),
            "blocked_request_count":
                len(request_summaries)
                - status_counts.get("PASS", 0),
            "request_exception_count":
                len(request_error_rows),
            "zero_candidate_request_count":
                len(zero_candidate_requests),
            "zero_candidate_symbols":
                zero_candidate_requests,
            "candidate_count":
                total_candidate_count,
            "global_candidate_cap":
                MAX_CANDIDATES_GLOBAL,
            "global_cap_utilization_fraction":
                (
                    total_candidate_count
                    / MAX_CANDIDATES_GLOBAL
                ),
            "unique_candidate_key_count":
                len(global_candidate_keys),
            "duplicate_candidate_key_count":
                duplicate_candidate_key_count,
            "operator_coverage_count":
                len(population_operator_counts),
            "operator_candidate_counts":
                dict(
                    sorted(
                        population_operator_counts.items()
                    )
                ),
            "request_candidate_count_min":
                min(request_candidate_counts)
                if request_candidate_counts
                else 0,
            "request_candidate_count_median":
                statistics_median(
                    request_candidate_counts
                ),
            "request_candidate_count_max":
                max(request_candidate_counts)
                if request_candidate_counts
                else 0,
            "request_operator_coverage_min":
                min(request_operator_coverage_counts)
                if request_operator_coverage_counts
                else 0,
            "request_operator_coverage_median":
                statistics_median(
                    request_operator_coverage_counts
                ),
            "request_operator_coverage_max":
                max(request_operator_coverage_counts)
                if request_operator_coverage_counts
                else 0,
            "max_operator_candidate_count_per_request":
                max_request_operator_count,
            "max_selected_expiry_count":
                max_selected_expiry_count,
            "max_ordered_expiry_pair_count":
                max_ordered_expiry_pair_count,
            "max_bounded_contract_reference_count":
                max_bounded_contract_reference_count,
            "max_strike_pool_size":
                max_strike_pool_size,
        },
        "frozen_validation": {
            "validation_result_count":
                total_candidate_count
                - total_validation_exception_count,
            "validation_exception_count":
                total_validation_exception_count,
            "valid_count":
                total_valid_count,
            "invalid_count":
                total_invalid_count,
            "parity_fraction":
                (
                    total_valid_count
                    / total_candidate_count
                    if total_candidate_count
                    else 0.0
                ),
            "input_validator_invoked_count":
                total_input_validator_invocations,
            "frozen_family_generator_invoked_count":
                total_frozen_generator_invocations,
            "operator_valid_counts":
                dict(
                    sorted(
                        population_operator_valid.items()
                    )
                ),
            "operator_invalid_counts":
                dict(
                    sorted(
                        population_operator_invalid.items()
                    )
                ),
        },
        "artifacts": {
            "candidates":
                str(candidate_artifact.resolve()),
            "candidates_sha256":
                sha256_file(candidate_artifact),
            "frozen_validation":
                str(validation_artifact.resolve()),
            "frozen_validation_sha256":
                sha256_file(validation_artifact),
            "request_summary":
                str(request_summary_artifact.resolve()),
            "request_summary_sha256":
                sha256_file(request_summary_artifact),
        },
        "governance": {
            "population_candidate_generation_executed":
                True,
            "population_wide_193_request_generation_authorized":
                True,
            "opportunity_consumed_by_generator":
                True,
            "scheduler_role":
                "DETERMINISTIC_TIEBREAK_ONLY",
            "operator_membership_preserved":
                True,
            "hard_cap_mutation":
                False,
            "strategy_family_eligibility_authority":
                False,
            "historical_expectancy_search_input":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "full_cartesian_materialization":
                False,
            "forecast_conditioned_valuation_authorized":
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
        "request_errors":
            request_error_rows,
        "blocker_count":
            len(population_blockers),
        "blockers":
            population_blockers,
        "next_gate": (
            "DOCUMENT_POPULATION_193_REQUEST_BOUNDED_GENERATION_COMPLETE_ACCEPTED"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1451_POPULATION_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "population_193_request_bounded_construction_generation_result_v1451.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Population-wide 193-request bounded Construction generation "
        "v1.0.451 ---"
    )
    print(
        f"is_ready:                         "
        f"{ready}"
    )
    print(
        f"decision:                         "
        f"{result['decision']}"
    )
    print(
        f"decision_date:                    "
        f"{DECISION_DATE}"
    )
    print(
        f"request_count:                    "
        f"{len(envelopes)}"
    )
    print(
        f"processed_request_count:          "
        f"{len(request_summaries)}"
    )
    print(
        f"passed_request_count:             "
        f"{status_counts.get('PASS', 0)}"
    )
    print(
        f"blocked_request_count:            "
        f"{len(request_summaries) - status_counts.get('PASS', 0)}"
    )
    print(
        f"request_exception_count:          "
        f"{len(request_error_rows)}"
    )
    print(
        f"zero_candidate_request_count:     "
        f"{len(zero_candidate_requests)}"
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
        f"forecast_row_count:               "
        f"{forecast_summary['row_count']}"
    )
    print(
        f"opportunity_row_count:            "
        f"{opportunity_summary['row_count']}"
    )
    print(
        "forecast_opportunity_exact_key_join:True"
    )
    print(
        f"generator_signature:              "
        f"{invocation['signature']}"
    )
    print(
        f"opportunity_parameter_name:       "
        f"{opportunity_parameter_name}"
    )
    print(
        "opportunity_consumed_by_generator:True"
    )
    print(
        "scheduler_role:                   "
        "DETERMINISTIC_TIEBREAK_ONLY"
    )
    print(
        f"candidate_count:                  "
        f"{total_candidate_count}"
    )
    print(
        f"max_candidates_global:            "
        f"{MAX_CANDIDATES_GLOBAL}"
    )
    print(
        f"remaining_global_budget:          "
        f"{global_budget.global_remaining}"
    )
    print(
        f"global_cap_utilization_fraction:  "
        f"{total_candidate_count / MAX_CANDIDATES_GLOBAL:.6f}"
    )
    print(
        f"operator_coverage_count:          "
        f"{len(population_operator_counts)}"
    )
    print(
        f"request_candidate_count_min:      "
        f"{min(request_candidate_counts) if request_candidate_counts else 0}"
    )
    print(
        f"request_candidate_count_median:   "
        f"{statistics_median(request_candidate_counts)}"
    )
    print(
        f"request_candidate_count_max:      "
        f"{max(request_candidate_counts) if request_candidate_counts else 0}"
    )
    print(
        f"request_operator_coverage_min:    "
        f"{min(request_operator_coverage_counts) if request_operator_coverage_counts else 0}"
    )
    print(
        f"request_operator_coverage_median: "
        f"{statistics_median(request_operator_coverage_counts)}"
    )
    print(
        f"request_operator_coverage_max:    "
        f"{max(request_operator_coverage_counts) if request_operator_coverage_counts else 0}"
    )
    print(
        f"max_operator_candidate_count_per_request:"
        f"{max_request_operator_count}"
    )
    print(
        f"max_selected_expiry_count:        "
        f"{max_selected_expiry_count}"
    )
    print(
        f"max_ordered_expiry_pair_count:    "
        f"{max_ordered_expiry_pair_count}"
    )
    print(
        f"max_bounded_contract_reference_count:"
        f"{max_bounded_contract_reference_count}"
    )
    print(
        f"max_strike_pool_size:             "
        f"{max_strike_pool_size}"
    )
    print(
        f"duplicate_candidate_key_count:    "
        f"{duplicate_candidate_key_count}"
    )
    print(
        f"frozen_validation_exception_count:"
        f"{total_validation_exception_count}"
    )
    print(
        f"frozen_valid_count:               "
        f"{total_valid_count}"
    )
    print(
        f"frozen_invalid_count:             "
        f"{total_invalid_count}"
    )
    print(
        f"frozen_parity_fraction:           "
        f"{(total_valid_count / total_candidate_count if total_candidate_count else 0.0):.6f}"
    )
    print(
        f"frozen_input_validator_invoked_count:"
        f"{total_input_validator_invocations}"
    )
    print(
        f"frozen_family_generator_invoked_count:"
        f"{total_frozen_generator_invocations}"
    )

    print()
    print("--- population candidates by operator ---")

    for operator_id, count in sorted(
        population_operator_counts.items()
    ):
        print(
            f"{operator_id}: total={count} "
            f"valid={population_operator_valid.get(operator_id, 0)} "
            f"invalid={population_operator_invalid.get(operator_id, 0)}"
        )

    print()
    print("--- governance ---")
    print(
        "population_candidate_generation_executed:True"
    )
    print(
        "population_wide_193_request_generation_authorized:True"
    )
    print(
        "strategy_family_eligibility_authority:False"
    )
    print(
        "historical_expectancy_search_input:False"
    )
    print(
        "old_stage04_strategy_mapping_used:False"
    )
    print(
        "full_cartesian_materialization:   False"
    )
    print(
        "forecast_conditioned_valuation_authorized:False"
    )
    print(
        "construction_layer_close_authorized:False"
    )
    print(
        "execution_fill_advance_authorized:False"
    )
    print(
        "source_mutation:                  False"
    )
    print(
        "workflow_mutation:                False"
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
        f"blocker_count:                     "
        f"{len(population_blockers)}"
    )

    for blocker in population_blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"candidates:                        "
        f"{candidate_artifact}"
    )
    print(
        f"validation:                        "
        f"{validation_artifact}"
    )
    print(
        f"request_summary:                   "
        f"{request_summary_artifact}"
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


def statistics_median(values: list[int]) -> float | int:
    if not values:
        return 0

    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2

    if n % 2:
        return ordered[mid]

    return (
        ordered[mid - 1]
        + ordered[mid]
    ) / 2


if __name__ == "__main__":
    raise SystemExit(main())
