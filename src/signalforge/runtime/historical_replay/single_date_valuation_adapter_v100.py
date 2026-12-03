from __future__ import annotations

"""Bounded single-date orchestration over accepted production valuation owners."""

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterable

from signalforge.engines.valuation.production_contract_specific_scenario_iv_v100 import ContractScenarioIVInput
from signalforge.engines.valuation.production_current_iv_market_anchor_authority_v100 import CurrentIVMarketAnchorInput, resolve_current_iv_market_anchor
from signalforge.engines.valuation.production_forecast_conditioned_structure_valuation_v100 import (
    ProductionLegScenarioMark, ProductionStructureLeg,
    ProductionStructureScenarioRequest, aggregate_structure_metrics,
    build_structure_scenario_valuation,
)
from signalforge.engines.valuation.production_market_anchored_repricing_v100 import ProductionRepricingRequest, production_market_anchored_reprice
from signalforge.engines.valuation.production_nonnegative_scenario_iv_boundary_resolver_v100 import resolve_contract_scenario_iv_nonnegative
from signalforge.runtime.historical_replay.explicit_date_forecast_scenario_adapter_v100 import ExplicitDateHistoricalScenarioRequest, build_distribution
from signalforge.runtime.historical_replay.historical_physical_multiplier_authority_v100 import load_historical_multiplier_authority


ADAPTER_ID = "signalforge_single_date_historical_forecast_conditioned_valuation_v100"
ADAPTER_VERSION = "1.0.0"
HORIZONS = (5, 10, 20, 40, 60)
REFERENCE_DTE_DAYS = 30.0


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(row: Any) -> str:
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _load_jsonl(path: Path) -> Iterable[dict]:
    if path.suffix == ".zst":
        import zstandard as zstd
        with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as decoded:
            import io
            for line in io.TextIOWrapper(decoded, encoding="utf-8-sig"):
                if line.strip():
                    yield json.loads(line)
    else:
        with path.open("r", encoding="utf-8-sig") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)


def _intrinsic(right: str, spot: float, strike: float) -> float:
    return max(0.0, spot - strike) if str(right).lower() == "call" else max(0.0, strike - spot)


def run_single_date_valuation(*, decision_date: str, forecast_path: Path, construction_path: Path,
                              chain_path: Path, surface_path: Path, output_path: Path | None,
                              multiplier_authority_path: Path | None = None) -> dict:
    if not isinstance(decision_date, str) or len(decision_date) != 10:
        raise ValueError("decision_date must be an explicit ISO date")
    forecasts = {(r["symbol"], int(r["horizon_days"])): r for r in _load_jsonl(forecast_path)}
    scenarios = {}
    for key, row in forecasts.items():
        scenarios[key] = build_distribution(ExplicitDateHistoricalScenarioRequest(decision_date, row))

    candidates_by_symbol: dict[str, list[dict]] = defaultdict(list)
    candidate_keys: set[str] = set()
    required_contracts: set[str] = set()
    candidate_count = duplicate_candidates = 0
    for candidate in _load_jsonl(construction_path):
        candidate_count += 1
        key = candidate["candidate_key"]
        duplicate_candidates += key in candidate_keys
        candidate_keys.add(key)
        candidates_by_symbol[candidate["symbol"]].append(candidate)
        required_contracts.update(leg["contract_id"] for leg in candidate["legs"])

    chain = {}
    for row in _load_jsonl(chain_path):
        if row["contract_id"] in required_contracts:
            chain[row["contract_id"]] = row
    surfaces = {r["symbol"]: r for r in _load_jsonl(surface_path) if r.get("decision_date") == decision_date}

    missing_anchor_count = sum(contract_id not in chain for contract_id in required_contracts)
    missing_forecast_keys = [(s, h) for s in candidates_by_symbol for h in HORIZONS if (s, h) not in forecasts]
    missing_surface_symbols = [s for s in candidates_by_symbol if s not in surfaces]
    if missing_anchor_count or missing_forecast_keys or missing_surface_symbols or duplicate_candidates:
        raise ValueError(f"input coverage failure anchors={missing_anchor_count} forecast={len(missing_forecast_keys)} surface={len(missing_surface_symbols)} duplicates={duplicate_candidates}")

    multiplier_authority = load_historical_multiplier_authority(
        multiplier_authority_path, required_contracts
    )

    anchors = {}
    anchor_failures = 0
    for contract_id, row in chain.items():
        # Contracts already expired by every requested horizon are governed by
        # settlement semantics and never enter the repricing/IV-anchor path.
        if float(row["dte"]) <= 0.0:
            continue
        try:
            anchors[contract_id] = resolve_current_iv_market_anchor(CurrentIVMarketAnchorInput(
                contract_id=contract_id, right=row["right"], strike=float(row["strike"]),
                current_spot=float(row["underlying_price"]), current_dte_days=float(row["dte"]),
                raw_vendor_iv=float(row["implied_volatility"]), current_market_mark=float(row["mid_price"]),
            ))
        except Exception:
            anchor_failures += 1

    counters = Counter()
    output_hash = hashlib.sha256()
    candidate_horizon_keys = set()
    seen_candidates = set()
    invalid_nonfinite = formula_failures = iv_failures = 0
    output_file = output_path.open("w", encoding="utf-8", newline="\n") if output_path else None
    try:
        for symbol in sorted(candidates_by_symbol):
            surface = surfaces[symbol]
            symbol_candidates = candidates_by_symbol[symbol]
            symbol_contracts = {leg["contract_id"] for c in symbol_candidates for leg in c["legs"]}
            for horizon in HORIZONS:
                distribution = scenarios[(symbol, horizon)]
                mark_cache = {}
                for contract_id in symbol_contracts:
                    row = chain[contract_id]
                    for node in distribution.nodes:
                        scenario_spot = float(row["underlying_price"]) * (1.0 + float(node.terminal_return))
                        remaining = float(row["dte"]) - horizon
                        if remaining <= 0.0:
                            mark = ProductionLegScenarioMark(contract_id, "SETTLED_INTRINSIC", horizon,
                                scenario_spot, _intrinsic(row["right"], scenario_spot, float(row["strike"])),
                                None, None, None, None)
                        else:
                            try:
                                anchor = anchors[contract_id]
                                iv = resolve_contract_scenario_iv_nonnegative(ContractScenarioIVInput(
                                    contract_id=contract_id, option_type=row["right"], contract_delta=float(row["delta"]),
                                    remaining_dte_days=remaining, scenario_atm_iv=float(surface["atm_iv_30d"]),
                                    scenario_atm_reference_dte_days=REFERENCE_DTE_DAYS,
                                    scenario_skew_25delta=float(surface["skew_25delta"]),
                                    scenario_atm_term_slope_per_year=float(surface["atm_term_slope"]),
                                ))
                                counters["iv_boundary_projection"] += int(iv.boundary_projection_applied)
                                repriced = production_market_anchored_reprice(ProductionRepricingRequest(
                                    contract_id=contract_id, right=row["right"], strike=float(row["strike"]),
                                    current_spot=float(row["underlying_price"]), current_dte=float(row["dte"]),
                                    current_iv=float(anchor.current_iv_used), current_market_mark=float(row["mid_price"]),
                                    valuation_days_forward=float(horizon), scenario_spot=scenario_spot,
                                    scenario_iv=float(iv.scenario_iv_used),
                                ))
                                if repriced.settlement_required or repriced.scenario_market_anchored_mark is None:
                                    raise ValueError("repricing unexpectedly requested settlement")
                                mark = ProductionLegScenarioMark(contract_id, "REPRICED", horizon, scenario_spot,
                                    float(repriced.scenario_market_anchored_mark), float(iv.scenario_iv_used),
                                    0.0, float(surface["skew_25delta"]), float(surface["atm_term_slope"]))
                            except Exception:
                                iv_failures += 1
                                continue
                        mark_cache[(contract_id, node.scenario_id)] = mark

                for candidate in symbol_candidates:
                    key = (candidate["candidate_key"], horizon)
                    candidate_horizon_keys.add(key)
                    seen_candidates.add(candidate["candidate_key"])
                    legs = tuple(ProductionStructureLeg(
                        contract_id=leg["contract_id"], side=leg["side"], quantity=float(leg["quantity"]),
                        entry_market_mark=float(chain[leg["contract_id"]]["mid_price"]),
                        multiplier=multiplier_authority[leg["contract_id"]].multiplier,
                    ) for leg in candidate["legs"])
                    values = []
                    scenario_evidence = []
                    try:
                        for node in distribution.nodes:
                            marks = tuple(mark_cache[(leg.contract_id, node.scenario_id)] for leg in legs)
                            value = build_structure_scenario_valuation(ProductionStructureScenarioRequest(
                                family_id=candidate["operator_id"], request_id=f"{candidate['candidate_key']}|h{horizon}",
                                scenario_id=node.scenario_id, scenario_probability=float(node.probability),
                                legs=legs, leg_marks=marks,
                            ))
                            values.append(value)
                            dispositions = Counter(x.disposition for x in value.leg_results)
                            counters.update(dispositions)
                            scenario_evidence.append({"scenario_id": node.scenario_id, "probability": node.probability,
                                                      "pnl": value.pnl, "dispositions": dict(sorted(dispositions.items()))})
                        metrics = aggregate_structure_metrics(values)
                        numeric = [v.pnl for v in values] + [v for v in metrics.values() if isinstance(v, (int, float))]
                        if not all(math.isfinite(float(v)) for v in numeric):
                            invalid_nonfinite += 1
                        record = {"candidate_key": candidate["candidate_key"], "symbol": symbol,
                                  "operator_id": candidate["operator_id"], "horizon_days": horizon,
                                  "scenario_count": len(values), "metrics": metrics,
                                  "scenario_values": scenario_evidence,
                                  "provenance": {"construction_candidate": True, "forecast_key": f"{decision_date}|{symbol}|{horizon}",
                                                 "historical_chain_contracts": [leg.contract_id for leg in legs]}}
                        encoded = (canonical(record) + "\n").encode("utf-8")
                        output_hash.update(encoded)
                        if output_file:
                            output_file.write(encoded.decode("utf-8"))
                    except Exception:
                        formula_failures += 1
    finally:
        if output_file:
            output_file.close()

    unit_count = len(candidate_horizon_keys)
    result = {
        "candidate_count": candidate_count, "construction_symbol_count": len(candidates_by_symbol),
        "forecast_horizon_count": len(HORIZONS), "horizons": list(HORIZONS),
        "candidate_horizon_unit_count": unit_count, "scenario_nodes_per_candidate_horizon": 6,
        "scenario_valuation_count": unit_count * 6 - formula_failures * 6,
        "disposition_counts": dict(sorted((k, v) for k, v in counters.items() if k != "iv_boundary_projection")),
        "iv_boundary_projection_count": counters["iv_boundary_projection"],
        "duplicate_candidate_horizon_key_count": candidate_count * len(HORIZONS) - unit_count,
        "missing_construction_candidate_count": candidate_count - len(seen_candidates),
        "missing_candidate_horizon_count": candidate_count * len(HORIZONS) - unit_count,
        "invalid_nonfinite_result_count": invalid_nonfinite, "valuation_formula_failure_count": formula_failures,
        "iv_boundary_failure_count": iv_failures, "current_iv_anchor_failure_count": anchor_failures,
        "missing_historical_market_anchor_count": missing_anchor_count,
        "output_sha256": output_hash.hexdigest(),
    }
    return result
