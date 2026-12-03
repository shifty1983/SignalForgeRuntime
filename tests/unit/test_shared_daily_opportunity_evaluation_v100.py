from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import pytest

from signalforge.decision_architecture.contracts import DecisionContext, ForecastBundle, MarketState
from signalforge.decision_architecture.shared_daily_opportunity_evaluation_v100 import (
    ActualExecutionState, ActualOrderState, AvailabilityBasis, CapitalConstraintContext,
    DecisionContractError, DecisionEvaluationRequest, EconomicAmount, EvidenceBinding,
    EvidenceStatus, ExecutionFeasibility, ExistingPositionInput, MarketObservationEvidence,
    NewStructureInput, OpportunityAlternative, StructureLeg, evaluate, result_sha256,
)

ROOT = Path(__file__).resolve().parents[2]
EVENT = datetime(2026, 8, 27, 20, 0, tzinfo=timezone.utc)
ZERO = "0" * 64


def _binding(role: str, *, source="fixture", path="fixture.json", digest=ZERO,
             record="r1", status=EvidenceStatus.AVAILABLE, observed=EVENT,
             effective_date="2026-08-27", available=EVENT, basis=AvailabilityBasis.OBSERVED_TIMESTAMP,
             disposition=None):
    return EvidenceBinding(role, source, path, digest, record, observed, effective_date,
                          available, status, basis, disposition)


def _amount(value=None, unit="UNAVAILABLE"):
    return EconomicAmount(value, unit, False)


def _alternative(action):
    return OpportunityAlternative(
        action=action, outcome_distribution=None,
        execution=ExecutionFeasibility(
            "UNRESOLVED", _binding("EXECUTION", status=EvidenceStatus.UNSUPPORTED,
                                   disposition="NO_EXECUTION_CLAIM"),
            "OBSERVED_QUOTE_ONLY_NOT_FILL"),
        capital_requirement=_amount(), uncertainty={"status": "NOT_ESTIMATED"},
        constraints=(),
    )


def _request(*, incumbent=False, future_state=False, include_real=False):
    candidate_row = state_row = forecast_row = None
    if include_real:
        candidate_path = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100/date_partitions_v100/2026-08-26/candidate_evidence.jsonl"
        for line in candidate_path.open(encoding="utf-8-sig"):
            row = json.loads(line)
            if (row.get("candidate_identity", {}).get("candidate_key") ==
                    "66626aa38c9d67dd32d630c8503f87edc5e7c5b2e019adc5eac206159750e762"):
                candidate_row = row
                break
        assert candidate_row is not None
        state_path = ROOT / "artifacts/current_run/02_forecast/02A_numeric_daily_state/signalforge_daily_option_market_state_v143_current.jsonl"
        for line in state_path.open(encoding="utf-8-sig"):
            row = json.loads(line)
            if row.get("underlying_symbol") == "SCHV" and row.get("quote_date") == "2026-08-27":
                state_row = row
                break
        forecast_path = ROOT / "artifacts/current_run/02_forecast/02C_frozen_v148/signalforge_calibrated_forecast_replay_v148.jsonl"
        for line in forecast_path.open(encoding="utf-8-sig"):
            row = json.loads(line)
            if row.get("symbol") == "SCHV" and row.get("decision_date") == "2026-08-27" and row.get("horizon_days") == 5:
                forecast_row = row
                break
        assert state_row is not None and forecast_row is not None
        assert forecast_row.get("provenance", {}).get("chronology_rule") == "target_end_strictly_before_decision_as_of"

    symbol = "SCHV"
    context = DecisionContext(EVENT, symbol, "daily-event-2026-08-27-SCHV")
    state = MarketState(EVENT, symbol, regime="bounded-canary",
                        features=state_row or {"test": True},
                        provenance=({"source_authority": state_row.get("source_authority"),
                                     "quote_date": state_row.get("quote_date")}
                                    if state_row else {"source": "same-event"}))
    f = (forecast_row or {}).get("forecast", {})
    forecast = ForecastBundle(EVENT, symbol, expected_return=f.get("expected_return", .001),
                              probability_up=f.get("probability_up", .52),
                              expected_absolute_move=f.get("expected_absolute_move", .01),
                              downside_tail=f.get("downside_tail", -.03),
                              upside_tail=f.get("upside_tail", .03),
                              iv_realized_spread=f.get("iv_realized_spread", .02),
                              provenance=(forecast_row or {}).get("provenance", {"source": "same-event"}))

    state_path = ROOT / "artifacts/current_run/02_forecast/02A_numeric_daily_state/signalforge_daily_option_market_state_v143_current.jsonl"
    forecast_path = ROOT / "artifacts/current_run/02_forecast/02C_frozen_v148/signalforge_calibrated_forecast_replay_v148.jsonl"
    def filehash(path):
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    state_bind = _binding("STATE", source="daily-state-v143", path=str(state_path),
                          digest=filehash(state_path) if include_real else ZERO,
                          record="SCHV|2026-08-27", observed=None,
                          basis=AvailabilityBasis.COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED)
    forecast_bind = _binding("FORECAST", source="calibrated-forecast-v148", path=str(forecast_path),
                             digest=filehash(forecast_path) if include_real else ZERO,
                             record="SCHV|2026-08-27|5", observed=None,
                             basis=AvailabilityBasis.COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED)
    missing_roles = {"MARKET_BEHAVIOR", "ASSET_BEHAVIOR", "OPTIONS_BEHAVIOR"}
    bindings = []
    for role in ("MARKET_BEHAVIOR", "ASSET_BEHAVIOR", "OPTIONS_BEHAVIOR", "STATE",
                 "FORECAST", "OPPORTUNITY", "VALUATION", "EXECUTION", "PORTFOLIO"):
        if role == "STATE": binding = state_bind
        elif role == "FORECAST": binding = forecast_bind
        elif role == "OPPORTUNITY": binding = _binding(role, source="DERIVED_BY_FORECAST_NATIVE_OPPORTUNITY_ENGINE")
        elif role in missing_roles or role in {"VALUATION", "PORTFOLIO"}:
            binding = _binding(role, status=EvidenceStatus.MISSING, observed=None,
                               available=None, basis=AvailabilityBasis.MISSING,
                               disposition=f"{role}_NOT_BOUND_IN_BOUNDED_COHORT")
        else: binding = _binding(role, status=EvidenceStatus.UNSUPPORTED,
                                 disposition="NO_EXECUTION_MODEL_CLAIM")
        bindings.append(binding)
    capital = CapitalConstraintContext("UNAVAILABLE", next(b for b in bindings if b.role == "PORTFOLIO"),
                                       None, None, None, "NO_SAME_EVENT_CAPITAL_SNAPSHOT")

    legs = (StructureLeg("SCHV|2026-09-18|put|36.00000000", "2026-09-18", "SHORT", 1, "put", 36),
            StructureLeg("SCHV|2026-09-18|put|39.00000000", "2026-09-18", "LONG", 1, "put", 39))
    candidate_source = _binding("RULE_COMPLIANT_CONSTRUCTION",
                                source="stage06-frozen-candidate", path="package563/candidate_evidence.jsonl",
                                digest=filehash(candidate_path) if include_real else ZERO,
                                record="66626aa38c9d67dd32d630c8503f87edc5e7c5b2e019adc5eac206159750e762",
                                observed=None, basis=AvailabilityBasis.COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED)
    new_item = NewStructureInput("66626aa38c9d67dd32d630c8503f87edc5e7c5b2e019adc5eac206159750e762",
                                 "bear_put_debit_spread", legs, True, candidate_source,
                                 (_alternative("OPEN"), _alternative("DO_NOTHING")))
    observations = ()
    if candidate_row:
        observations = tuple(MarketObservationEvidence(
            "DAILY_OPTION_QUOTE",
            _binding("OPTION_QUOTE_OBSERVATION", source="theta-d1-asof-v1576",
                     path=candidate_row["D1_checkpoint_verified"]["archive_path"],
                     digest=candidate_row["D1_checkpoint_verified"]["archive_physical_sha256"],
                     record=leg["source_row_sha256"],
                     observed=datetime.fromisoformat(leg["quote_timestamp"]),
                     effective_date="2026-08-27", available=EVENT),
            leg["contract_identifier"], "2026-08-27", leg["bid"], leg["ask"], leg["midpoint"])
            for leg in candidate_row["D1_quote_legs"])
    positions = ()
    if incumbent:
        snapshot = {"artifact_type": "signalforge_current_incumbent_positions_snapshot_v100",
                    "schema_version": "1.0.0", "snapshot_id": "SIM-POS-1",
                    "as_of_timestamp": EVENT.isoformat(), "environment": "SIMULATED",
                    "source_system": "isolated parity fixture",
                    "positions": [{"position_id": "SIM-POS-1", "symbol": symbol,
                                   "structure_quantity": 1,
                                   "legs": [{"contract_identifier": l.contract_id, "side": l.side,
                                             "structure_leg_quantity": l.quantity} for l in legs]}]}
        positions = (ExistingPositionInput(
            "SIM-POS-1", snapshot,
            _binding("PORTFOLIO_POSITION_SNAPSHOT", source="simulated-fixture", record="SIM-POS-1"),
            _binding("ACTUAL_ORDER_STATE", source="simulated-empty-order-state", record="SIM-POS-1"),
            _binding("ACTUAL_EXECUTION_STATE", source="simulated-empty-execution-state", record="SIM-POS-1"),
            (), (), legs, (_alternative("HOLD"), _alternative("CLOSE"), _alternative("DO_NOTHING"))),)
    if future_state:
        bindings[3] = replace(state_bind, effective_date="2026-08-28")
    return DecisionEvaluationRequest(context.decision_id, context, state, forecast, tuple(bindings),
                                     capital, (new_item,), positions, observations)


def test_shared_candidate_and_simulated_incumbent_use_same_forward_opportunity():
    result = evaluate(_request(incumbent=True))
    assert [x.population for x in result.items] == ["NEW_STRUCTURE", "INCUMBENT_POSITION"]
    assert result.items[0].shared_opportunity == result.items[1].shared_opportunity
    assert result.items[0].alternatives[0].opportunity.status == "UNAVAILABLE"
    assert not result.action_selected and not result.portfolio_optimized and not result.orders_emitted


def test_real_frozen_candidate_quote_and_common_event_canary():
    request = _request(include_real=True)
    result1 = evaluate(request)
    result2 = evaluate(request)
    assert result_sha256(result1) == result_sha256(result2)
    assert len(result1.market_observations) == 2
    assert all(x.binding.source_sha256 == "c4ada4e01271a0a5274afc049a8c86c09bd64e6b9a93b484264812f4db3784ca"
               for x in result1.market_observations)
    assert {x.contract_id for x in result1.market_observations} == {
        "SCHV|2026-09-18|put|36.00000000", "SCHV|2026-09-18|put|39.00000000"}
    assert all(x.session_date == "2026-08-27" and
               x.binding.observed_at.isoformat() <= "2026-08-27T15:45:00-04:00"
               for x in result1.market_observations)
    assert result1.items[0].alternatives[0].opportunity.disposition == "NO_SUPPORTED_CONDITIONAL_OUTCOME_DISTRIBUTION"


def test_future_effective_date_rejected():
    with pytest.raises(DecisionContractError, match="FUTURE_EFFECTIVE_DATE"):
        evaluate(_request(future_state=True))


def test_unverified_dollars_rejected():
    amount = EconomicAmount(100.0, "USD_VERIFIED", False)
    with pytest.raises(DecisionContractError, match="verified_dollar_authority_required"):
        amount.validate(EVENT, "test")


def test_future_quote_observation_rejected():
    request = _request(include_real=True)
    obs = request.market_observations[0]
    bad = replace(obs, binding=replace(obs.binding, observed_at=datetime(2026, 8, 28, tzinfo=timezone.utc)))
    with pytest.raises(DecisionContractError, match="FUTURE_OBSERVATION"):
        evaluate(replace(request, market_observations=(bad, *request.market_observations[1:])))


def test_unbound_contract_quote_rejected():
    request = _request(include_real=True)
    bad = replace(request.market_observations[0], contract_id="SCHV|2026-09-18|put|35.00000000")
    with pytest.raises(DecisionContractError, match="market_observation_contract_not_bound"):
        evaluate(replace(request, market_observations=(bad, *request.market_observations[1:])))
