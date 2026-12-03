from __future__ import annotations

import argparse
import hashlib
import io
import json
import zstandard as zstd
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from signalforge.engines.construction.bounded_candidate_generator import (
    GenerationBudget,
    generate_bounded_candidates,
    validate_core_contract,
)
from signalforge.engines.construction.frozen_v1546_validator_adapter import (
    validate_adapter_contract,
    validate_candidate_against_frozen_v1546,
)
from signalforge.engines.construction.opportunity_scheduler import (
    OpportunitySchedulingContext,
)
from signalforge.engines.construction.search_topology_registry import (
    MAX_CANDIDATES_GLOBAL,
    MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST,
    MAX_CANDIDATES_PER_REQUEST,
    operator_ids,
    validate_registry,
)
from signalforge.engines.construction.streaming_construction_v1546 import (
    StreamingRuleCompliantConstructionEngine,
)


ADAPTER_ID = "signalforge_explicit_single_date_historical_construction_adapter_v100"
ADAPTER_VERSION = "1.0.0"
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)
EXPECTED_OPPORTUNITY_SYMBOLS = 193
_CANONICAL_MARKET_PRICE_SOURCE = Path(__file__).resolve().parents[4] / "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/market_price/signalforge_qc_replay_market_price_behavior_input.json"
_MARKET_PRICE_INDEX: dict[tuple[str, str], float] | None = None


def _canonical_same_date_market_prices() -> dict[tuple[str, str], float]:
    global _MARKET_PRICE_INDEX
    if _MARKET_PRICE_INDEX is None:
        payload = json.loads(_CANONICAL_MARKET_PRICE_SOURCE.read_text(encoding="utf-8"))
        _MARKET_PRICE_INDEX = {
            (str(row.get("symbol", "")).strip().upper(), str(row.get("date", ""))[:10]): float(row["close"])
            for row in payload.get("price_rows", [])
            if row.get("symbol") and row.get("date") and row.get("close") is not None
        }
    return _MARKET_PRICE_INDEX


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_sha(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    raw = path.open("rb")
    stream = io.TextIOWrapper(zstd.ZstdDecompressor().stream_reader(raw), encoding="utf-8") if path.suffix == ".zst" else io.TextIOWrapper(raw, encoding="utf-8-sig")
    with stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"non_object_jsonl_row:{path}:{line_number}")
            rows.append(row)
    return rows


def load_opportunity(
    path: Path, decision_date: str
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    rows = read_jsonl(path)
    by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    keys: set[tuple[str, int]] = set()
    duplicates = 0
    wrong_dates = 0
    provenance_failures = 0
    for row in rows:
        symbol = str(row.get("symbol") or "").strip().upper()
        horizon = int(row["horizon_days"])
        wrong_dates += int(str(row.get("decision_date") or "")[:10] != decision_date)
        key = (symbol, horizon)
        duplicates += int(key in keys)
        keys.add(key)
        provenance = row.get("provenance") or {}
        provenance_failures += int(
            not provenance.get("forecast_source_sha256")
            or provenance.get("forecast_chain_key") != f"{decision_date}|{symbol}|{horizon}"
        )
        by_symbol[symbol].append(row)
    for symbol in by_symbol:
        by_symbol[symbol].sort(key=lambda row: int(row["horizon_days"]))
    horizons = sorted({int(row["horizon_days"]) for row in rows})
    stats = {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "row_count": len(rows),
        "symbol_count": len(by_symbol),
        "horizons": horizons,
        "duplicate_symbol_horizon_count": duplicates,
        "wrong_decision_date_row_count": wrong_dates,
        "forecast_chain_provenance_failure_count": provenance_failures,
        "exact_193x5_grain": (
            len(rows) == 965
            and len(by_symbol) == EXPECTED_OPPORTUNITY_SYMBOLS
            and horizons == list(EXPECTED_HORIZONS)
            and duplicates == 0
            and wrong_dates == 0
            and provenance_failures == 0
        ),
    }
    return dict(by_symbol), stats


def load_point_in_time_chain(
    path: Path, decision_date: str
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    keys: set[str] = set()
    duplicates = 0
    wrong_decision_dates = 0
    wrong_observation_dates = 0
    wrong_quote_dates = 0
    future_timestamp_count = 0
    expired_count = 0
    missing_required = Counter()
    timestamp_fields = ("quote_timestamp", "greeks_timestamp", "open_interest_timestamp")
    required_fields = (
        "symbol", "contract_id", "decision_date", "observation_date", "quote_date",
        "expiration", "right", "strike", "underlying_price", "delta",
    )
    decision_day = date.fromisoformat(decision_date)
    raw = path.open("rb")
    stream = io.TextIOWrapper(zstd.ZstdDecompressor().stream_reader(raw), encoding="utf-8") if path.suffix == ".zst" else io.TextIOWrapper(raw, encoding="utf-8-sig")
    with stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"non_object_chain_row:{path}:{line_number}")
            for field in required_fields:
                if row.get(field) is None or row.get(field) == "":
                    missing_required[field] += 1
            symbol = str(row.get("symbol") or "").strip().upper()
            # Some normalized Greeks rows carry an explicit zero sentinel for
            # the underlying.  Bind the exact same-date canonical market close
            # when available; never use a neighboring date or inferred value.
            spot = row.get("underlying_price")
            try:
                invalid_spot = spot is None or float(spot) <= 0
            except (TypeError, ValueError):
                invalid_spot = True
            if invalid_spot:
                canonical_spot = _canonical_same_date_market_prices().get((symbol, decision_date))
                if canonical_spot is not None and canonical_spot > 0:
                    row["underlying_price"] = canonical_spot
                    row["underlying_price_source"] = "canonical_market_price_close_same_date"
            contract_id = str(row.get("contract_id") or "")
            duplicates += int(contract_id in keys)
            keys.add(contract_id)
            wrong_decision_dates += int(str(row.get("decision_date") or "")[:10] != decision_date)
            wrong_observation_dates += int(str(row.get("observation_date") or "")[:10] != decision_date)
            wrong_quote_dates += int(str(row.get("quote_date") or "")[:10] != decision_date)
            for field in timestamp_fields:
                value = row.get(field)
                if value and datetime.fromisoformat(str(value)).date() > decision_day:
                    future_timestamp_count += 1
            expiration = row.get("expiration")
            if expiration and date.fromisoformat(str(expiration)[:10]) < decision_day:
                expired_count += 1
            by_symbol[symbol].append(row)
    stats = {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "contract_count": sum(len(rows) for rows in by_symbol.values()),
        "symbol_count": len(by_symbol),
        "duplicate_contract_id_count": duplicates,
        "wrong_decision_date_count": wrong_decision_dates,
        "wrong_observation_date_count": wrong_observation_dates,
        "wrong_quote_date_count": wrong_quote_dates,
        "future_source_timestamp_count": future_timestamp_count,
        "expired_contract_count": expired_count,
        "missing_required_field_counts": dict(sorted(missing_required.items())),
        "point_in_time_appropriate": (
            duplicates == 0
            and wrong_decision_dates == 0
            and wrong_observation_dates == 0
            and wrong_quote_dates == 0
            and future_timestamp_count == 0
            and expired_count == 0
            and not missing_required
        ),
    }
    return dict(by_symbol), stats


def forecast_rows_from_opportunity(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    output = []
    names = (
        "probability_up", "expected_return", "expected_absolute_move",
        "upside_tail", "downside_tail", "drawdown_before_upside",
    )
    for row in rows:
        features = row.get("features") or {}
        output.append({
            "horizon_days": int(row["horizon_days"]),
            "forecast": {name: features.get(f"forecast.{name}") for name in names},
        })
    return output


def scheduling_context(
    symbol: str, rows: Sequence[Mapping[str, Any]]
) -> OpportunitySchedulingContext:
    projection = tuple({
        "symbol": symbol,
        "horizon": int(row["horizon_days"]),
        "directionality": float(row["opportunity"]["directionality"]),
        "magnitude": float(row["opportunity"]["magnitude"]),
        "volatility_edge": float(row["opportunity"]["volatility_edge"]),
    } for row in rows)
    return OpportunitySchedulingContext(
        symbol=symbol,
        projection=projection,
        fingerprint=canonical_sha(projection),
    )


def run_single_date_construction(
    *,
    decision_date: str,
    opportunity_path: Path,
    chain_path: Path,
    output_path: Path,
) -> dict[str, Any]:
    opportunity_by_symbol, opportunity_stats = load_opportunity(opportunity_path, decision_date)
    chain_by_symbol, chain_stats = load_point_in_time_chain(chain_path, decision_date)
    # Opportunity has a native horizon ramp, while the production Construction
    # generator deliberately requires all five horizons. Preserve that seam as
    # an explicit stage disposition for legitimate early dates.
    active_horizons = tuple(opportunity_stats["horizons"])
    if active_horizons and active_horizons != EXPECTED_HORIZONS:
        if not set(active_horizons).issubset(set(EXPECTED_HORIZONS)):
            raise RuntimeError("opportunity_contains_unknown_forecast_horizon")
        if (
            opportunity_stats["symbol_count"] == EXPECTED_OPPORTUNITY_SYMBOLS
            and opportunity_stats["duplicate_symbol_horizon_count"] == 0
            and opportunity_stats["wrong_decision_date_row_count"] == 0
            and opportunity_stats["forecast_chain_provenance_failure_count"] == 0
            and len(opportunity_by_symbol) == EXPECTED_OPPORTUNITY_SYMBOLS
        ):
            return {
                "adapter_id": ADAPTER_ID,
                "adapter_version": ADAPTER_VERSION,
                "decision_date": decision_date,
                "is_ready": True,
                "decision": "CONSTRUCTION_NOT_YET_ELIGIBLE_INSUFFICIENT_FORECAST_HORIZON_SET",
                "disposition": "OPPORTUNITY_AVAILABLE_BUT_CONSTRUCTION_NOT_YET_ELIGIBLE",
                "active_horizons": list(active_horizons),
                "required_horizons": list(EXPECTED_HORIZONS),
                "opportunity": opportunity_stats,
                "option_chain": chain_stats,
                "candidate_count": 0,
                "duplicate_candidate_key_count": 0,
                "validation_failure_count": 0,
                "chronology_leakage_count": 0,
                "blocker_count": 0,
                "blockers": [],
            }
    blockers = list(validate_core_contract()) + list(validate_registry()) + list(validate_adapter_contract())
    if not opportunity_stats["exact_193x5_grain"]:
        blockers.append("opportunity_not_exact_193x5_with_physical_forecast_provenance")
    if not chain_stats["point_in_time_appropriate"]:
        blockers.append("option_chain_not_point_in_time_appropriate")
    chain_symbols = set(chain_by_symbol)
    opportunity_symbols = set(opportunity_by_symbol)
    unexpected_chain_symbols = sorted(chain_symbols - opportunity_symbols)
    if unexpected_chain_symbols:
        blockers.append("chain_symbols_outside_opportunity_authority")
    if blockers:
        raise RuntimeError(";".join(blockers))

    available_symbols = sorted(opportunity_symbols & chain_symbols)
    missing_symbols = sorted(opportunity_symbols - chain_symbols)
    budget = GenerationBudget()
    frozen_engine = StreamingRuleCompliantConstructionEngine()
    operator_counts: Counter[str] = Counter()
    request_counts: dict[str, int] = {}
    request_operator_counts: dict[str, dict[str, int]] = {}
    candidate_keys: set[str] = set()
    duplicate_candidate_keys = 0
    validation_failures = 0
    validation_reason_counts: Counter[str] = Counter()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with temporary_path.open("w", encoding="utf-8", newline="\n") as stream:
        for symbol in available_symbols:
            opportunity_rows = opportunity_by_symbol[symbol]
            per_request: Counter[str] = Counter()
            request_id = f"historical-construction-{decision_date}-{symbol}"
            generated_count = 0
            for candidate in generate_bounded_candidates(
                request_id=request_id,
                symbol=symbol,
                decision_date=decision_date,
                raw_contracts=chain_by_symbol[symbol],
                forecast_bundle=forecast_rows_from_opportunity(opportunity_rows),
                budget=budget,
                opportunity_scheduling_context=scheduling_context(symbol, opportunity_rows),
            ):
                key = str(candidate["candidate_key"])
                duplicate_candidate_keys += int(key in candidate_keys)
                candidate_keys.add(key)
                validation = validate_candidate_against_frozen_v1546(
                    candidate, engine=frozen_engine
                )
                if not validation.is_valid:
                    validation_failures += 1
                    validation_reason_counts[str(validation.reason)] += 1
                operator_id = str(candidate["operator_id"])
                operator_counts[operator_id] += 1
                per_request[operator_id] += 1
                generated_count += 1
                payload = {
                    **candidate,
                    "frozen_validation": validation.to_dict(),
                    "provenance": {
                        "historical_adapter_id": ADAPTER_ID,
                        "opportunity_source": str(opportunity_path.resolve()),
                        "opportunity_source_sha256": opportunity_stats["sha256"],
                        "opportunity_symbol_horizon_keys": [
                            f"{decision_date}|{symbol}|{h}" for h in EXPECTED_HORIZONS
                        ],
                        "option_chain_source": str(chain_path.resolve()),
                        "option_chain_source_sha256": chain_stats["sha256"],
                    },
                }
                stream.write(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str) + "\n")
            request_counts[symbol] = generated_count
            request_operator_counts[symbol] = dict(sorted(per_request.items()))
    temporary_path.replace(output_path)

    operator_coverage_by_request = {
        symbol: len(counts) for symbol, counts in request_operator_counts.items()
    }
    candidates_per_request = sorted(request_counts.values())
    result = {
        "is_ready": (
            len(available_symbols) > 0
            and duplicate_candidate_keys == 0
            and validation_failures == 0
            and all(count <= MAX_CANDIDATES_PER_REQUEST for count in request_counts.values())
            and all(count <= MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST for counts in request_operator_counts.values() for count in counts.values())
        ),
        "decision": "SINGLE_DATE_HISTORICAL_CONSTRUCTION_CANARY_ACCEPTED",
        "blockers": [],
        "blocker_count": 0,
        "adapter_id": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "adapter_path": str(Path(__file__).resolve()),
        "adapter_sha256": sha256_file(Path(__file__)),
        "decision_date": decision_date,
        "opportunity_input": opportunity_stats,
        "option_chain_input": chain_stats,
        "request_coverage": {
            "opportunity_symbol_count": len(opportunity_symbols),
            "chain_available_symbol_count": len(chain_symbols),
            "executed_request_count": len(available_symbols),
            "missing_chain_symbol_count": len(missing_symbols),
            "missing_chain_symbols": missing_symbols,
            "unexpected_chain_symbols": unexpected_chain_symbols,
            "fabricated_contract_count": 0,
        },
        "candidate_output": {
            "path": str(output_path.resolve()),
            "sha256": sha256_file(output_path),
            "candidate_count": len(candidate_keys),
            "duplicate_candidate_key_count": duplicate_candidate_keys,
            "candidates_per_request_min": min(candidates_per_request),
            "candidates_per_request_median": candidates_per_request[len(candidates_per_request) // 2],
            "candidates_per_request_max": max(candidates_per_request),
        },
        "operator_coverage": {
            "registered_operator_count": len(operator_ids()),
            "global_operator_count": len(operator_counts),
            "global_per_operator_counts": dict(sorted(operator_counts.items())),
            "per_request_operator_counts": request_operator_counts,
            "per_request_operator_coverage_min": min(operator_coverage_by_request.values()),
            "per_request_operator_coverage_max": max(operator_coverage_by_request.values()),
        },
        "frozen_validation": {
            "validated_candidate_count": len(candidate_keys),
            "validation_failure_count": validation_failures,
            "validation_reason_counts": dict(sorted(validation_reason_counts.items())),
        },
        "bounded_search_only": True,
        "full_cartesian_enumeration_used": False,
        "old_stage04_or_backtest_construction_mapping_used": False,
        "strategy_family_eligibility_live_filter_used": False,
        "historical_expectancy_filter_used": False,
        "expectancy_sign_filter_used": False,
        "opportunity_to_construction_physical_provenance": True,
        "valuation_executed": False,
        "execution_fill_executed": False,
        "portfolio_allocation_executed": False,
        "order_generation_executed": False,
        "production_limits": {
            "max_candidates_global": MAX_CANDIDATES_GLOBAL,
            "max_candidates_per_request": MAX_CANDIDATES_PER_REQUEST,
            "max_candidates_per_operator_per_request": MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST,
        },
        "next_gate": "RUN_SINGLE_DATE_HISTORICAL_FORECAST_CONDITIONED_VALUATION_CANARY",
    }
    if not result["is_ready"]:
        result["decision"] = "SINGLE_DATE_HISTORICAL_CONSTRUCTION_CANARY_BLOCKED"
        result["blockers"] = ["construction_output_invariant_failure"]
        result["blocker_count"] = 1
        result["next_gate"] = "RECONCILE_SINGLE_DATE_HISTORICAL_CONSTRUCTION_FAILURE"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Explicit single-date production Construction canary")
    parser.add_argument("--decision-date", required=True)
    parser.add_argument("--opportunity", required=True, type=Path)
    parser.add_argument("--option-chain", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--result", required=True, type=Path)
    args = parser.parse_args()
    result = run_single_date_construction(
        decision_date=args.decision_date,
        opportunity_path=args.opportunity,
        chain_path=args.option_chain,
        output_path=args.output,
    )
    args.result.parent.mkdir(parents=True, exist_ok=True)
    args.result.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
