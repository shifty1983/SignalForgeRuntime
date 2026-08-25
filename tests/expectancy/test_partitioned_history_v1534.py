import json
from datetime import datetime, timezone

from signalforge.engines.expectancy.partitioned_history_v1534 import (
    PartitionedCohortSnapshot,
)
from signalforge.engines.expectancy.streaming_history_v1533 import (
    StreamingCohortDeltaAccumulator,
)


def outcome(pnl, exit_date, fine):
    return {
        "target_date": "2025-01-20",
        "realized_exit_date": exit_date,
        "realized_pnl": pnl,
        "return_on_debit": 0.1 if pnl is not None else None,
        "positive_outcome": (pnl > 0) if pnl is not None else None,
        "cohorts": {
            "family_horizon": "long_call|h=20|g=family_only|c=none",
            "coarse_geometry": "long_call|h=20|g=coarseA|c=none",
            "fine_geometry": f"long_call|h=20|g={fine}|c=none",
        },
    }


def write_partition(path, rows):
    acc = StreamingCohortDeltaAccumulator()
    for row in rows:
        acc.ingest(row)
    acc.write_daily_deltas(path)


def test_partitioned_snapshot_merges_entry_files(tmp_path):
    write_partition(
        tmp_path / "entry_20250101.jsonl",
        [outcome(100.0, "2025-01-18", "fineA")],
    )
    write_partition(
        tmp_path / "entry_20250102.jsonl",
        [outcome(-50.0, "2025-01-19", "fineB")],
    )
    snap = PartitionedCohortSnapshot.from_partition_directory(
        tmp_path,
        as_of=datetime(2025,2,1,tzinfo=timezone.utc),
    )
    family = snap.family_stats[
        "long_call|h=20|g=family_only|c=none"
    ]
    assert family.labeled == 2
    assert family.positive == 1


def test_partitioned_snapshot_is_asof(tmp_path):
    write_partition(
        tmp_path / "entry_20250101.jsonl",
        [
            outcome(100.0, "2025-01-18", "fineA"),
            outcome(-50.0, "2025-02-10", "fineB"),
        ],
    )
    snap = PartitionedCohortSnapshot.from_partition_directory(
        tmp_path,
        as_of=datetime(2025,2,1,tzinfo=timezone.utc),
    )
    family = snap.family_stats[
        "long_call|h=20|g=family_only|c=none"
    ]
    assert family.labeled == 1
