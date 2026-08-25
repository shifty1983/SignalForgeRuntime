import json
from datetime import datetime, timezone

from signalforge.engines.expectancy.streaming_history_v1533 import (
    StreamingCohortDeltaAccumulator,
    StreamingCohortSnapshot,
    evidence_available_date,
)


def row(*, pnl, exit_date, target="2025-01-20", fine="fineA", coarse="coarseA"):
    return {
        "target_date": target,
        "realized_exit_date": exit_date,
        "realized_pnl": pnl,
        "return_on_debit": 0.5 if pnl is not None else None,
        "positive_outcome": (pnl > 0) if pnl is not None else None,
        "cohorts": {
            "family_horizon": "long_call|h=20|g=family_only|c=none",
            "coarse_geometry": f"long_call|h=20|g={coarse}|c=none",
            "fine_geometry": f"long_call|h=20|g={fine}|c=none",
        },
    }


def test_unlabeled_availability_waits_for_target_window():
    r = row(pnl=None, exit_date=None)
    assert evidence_available_date(r).isoformat() == "2025-01-23"


def test_labeled_availability_uses_realized_exit():
    r = row(pnl=100.0, exit_date="2025-01-18")
    assert evidence_available_date(r).isoformat() == "2025-01-18"


def test_streaming_snapshot_is_strictly_asof(tmp_path):
    acc = StreamingCohortDeltaAccumulator()
    acc.ingest(row(pnl=100.0, exit_date="2025-01-18"))
    acc.ingest(row(pnl=-50.0, exit_date="2025-01-25"))
    p = tmp_path / "d.jsonl"
    acc.write_daily_deltas(p)

    snap = StreamingCohortSnapshot.from_daily_deltas(
        p,
        as_of=datetime(2025,1,20,tzinfo=timezone.utc),
    )
    family = snap.family_stats[
        "long_call|h=20|g=family_only|c=none"
    ]
    assert family.labeled == 1
    assert family.positive == 1


def test_fine_parent_is_scoped(tmp_path):
    acc = StreamingCohortDeltaAccumulator()
    acc.ingest(row(
        pnl=100.0,
        exit_date="2025-01-18",
        fine="samefine",
        coarse="below",
    ))
    acc.ingest(row(
        pnl=-50.0,
        exit_date="2025-01-18",
        fine="samefine",
        coarse="near",
    ))
    p = tmp_path / "d.jsonl"
    acc.write_daily_deltas(p)
    snap = StreamingCohortSnapshot.from_daily_deltas(
        p,
        as_of=datetime(2025,2,1,tzinfo=timezone.utc),
    )
    assert len(snap.fine_stats) == 2


def test_attachment_never_needs_minimum_n(tmp_path):
    acc = StreamingCohortDeltaAccumulator()
    acc.ingest(row(pnl=100.0, exit_date="2025-01-18"))
    acc.ingest(row(pnl=-50.0, exit_date="2025-01-18", fine="fineB"))
    p = tmp_path / "d.jsonl"
    acc.write_daily_deltas(p)
    snap = StreamingCohortSnapshot.from_daily_deltas(
        p,
        as_of=datetime(2025,2,1,tzinfo=timezone.utc),
    )
    features = snap.attach(
        family_key="long_call|h=20|g=family_only|c=none",
        coarse_key="long_call|h=20|g=coarseA|c=none",
        fine_key="long_call|h=20|g=unseen|c=none",
    )
    assert features["fine_labeled_support"] == 0
    assert 0.0 < features["hierarchical_probability_positive"] < 1.0
