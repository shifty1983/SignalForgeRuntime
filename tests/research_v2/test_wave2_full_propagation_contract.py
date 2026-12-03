from datetime import datetime, timezone, timedelta

from signalforge.research.v2.producer_timing import ProducerTiming


def test_derived_availability_excludes_self_value():
    event = datetime(2026, 9, 24, 9, tzinfo=timezone.utc)
    available = event + timedelta(seconds=1)
    record = ProducerTiming("W2-01", "test", event, available, "PRE_DECISION")
    assert record.derived_availability() == event


def test_decision_time_can_be_eligible_before_cutoff():
    event = datetime(2026, 9, 24, 9, tzinfo=timezone.utc)
    record = ProducerTiming("W2-02", "test", event, event, "DECISION_TIME")
    assert record.eligible(datetime(2026, 9, 24, 10, tzinfo=timezone.utc))


def test_unknown_timing_is_not_eligible():
    record = ProducerTiming("W2-05", "surface", None, None, "VALUATION_TIME")
    assert not record.eligible(datetime(2026, 9, 24, 10, tzinfo=timezone.utc))
