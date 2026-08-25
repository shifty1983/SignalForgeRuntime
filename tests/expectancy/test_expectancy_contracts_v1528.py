from datetime import datetime, timezone

from signalforge.engines.expectancy.contracts_v1528 import (
    CandidateExpectancyAttachment,
    ExpectancyCohortKey,
    ExpectancyEvidence,
    StructureOutcomePolicy,
)


def test_expectancy_contract_has_no_eligibility_gate():
    fields = set(ExpectancyEvidence.__dataclass_fields__)
    forbidden = {
        "eligible", "selected", "pass", "reject", "positive_expectancy_required",
        "strategy_family_eligible",
    }
    assert not (fields & forbidden)


def test_default_outcome_policy_is_executable_quote_conservative():
    p = StructureOutcomePolicy(horizon_days=20)
    assert p.entry_long_price == "ask"
    assert p.entry_short_price == "bid"
    assert p.exit_long_price == "bid"
    assert p.exit_short_price == "ask"
    assert p.expiration_fallback == "intrinsic_value_from_underlying"


def test_evidence_can_exist_with_negative_statistics():
    cohort = ExpectancyCohortKey(
        family_id="long_call",
        horizon_days=20,
        geometry_signature="example",
    )
    evidence = ExpectancyEvidence(
        candidate_id="abc",
        as_of=datetime(2026, 7, 10, tzinfo=timezone.utc),
        history_cutoff=datetime(2026, 7, 10, tzinfo=timezone.utc),
        cohort=cohort,
        sample_size=100,
        labeled_fraction=0.9,
        probability_positive=0.35,
        mean_pnl=-12.0,
        median_pnl=-5.0,
        mean_return_on_debit=-0.08,
        mean_return_on_defined_risk=None,
        downside_quantile=-0.5,
        upside_quantile=0.4,
        standard_error=0.03,
        confidence=0.8,
    )
    attachment = CandidateExpectancyAttachment(
        candidate_id="abc",
        evidence=(evidence,),
    )
    assert attachment.evidence[0].mean_pnl < 0
    assert attachment.evidence[0].sample_size == 100
