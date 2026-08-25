from __future__ import annotations

"""Partitioned chronology-aware cohort snapshot store v1.5.34."""

from datetime import date, datetime
import json
from pathlib import Path

from .streaming_history_v1533 import (
    SufficientStats,
    StreamingCohortSnapshot,
)


class PartitionedCohortSnapshot(StreamingCohortSnapshot):
    @classmethod
    def from_partition_directory(
        cls,
        directory: str | Path,
        *,
        as_of: datetime,
        pattern: str = "entry_*.jsonl",
    ) -> "PartitionedCohortSnapshot":
        directory = Path(directory)
        cutoff = as_of.date()
        family_stats = {}
        coarse_stats = {}
        fine_stats = {}
        coarse_parent = {}
        fine_parent = {}
        source_rows = 0

        def merge(mapping, key, row):
            stats = mapping.setdefault(key, SufficientStats())
            stats.merge(SufficientStats.from_dict(row))

        for path in sorted(directory.glob(pattern)):
            with path.open("r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    row = json.loads(line)
                    source_rows += 1
                    available = date.fromisoformat(row["available_date"])
                    if available >= cutoff:
                        continue
                    level = row["level"]
                    key = row["key"]
                    parent = row.get("parent_key")
                    if level == "family_horizon":
                        merge(family_stats, key, row)
                    elif level == "coarse_geometry":
                        coarse_parent.setdefault(key, parent)
                        if coarse_parent[key] != parent:
                            raise ValueError("coarse parent collision")
                        merge(coarse_stats, key, row)
                    elif level == "fine_geometry":
                        fine_parent.setdefault(key, parent)
                        if fine_parent[key] != parent:
                            raise ValueError("scoped fine parent collision")
                        merge(fine_stats, key, row)
                    else:
                        raise ValueError(f"unknown level={level!r}")

        return cls(
            as_of=as_of,
            family_stats=family_stats,
            coarse_stats=coarse_stats,
            fine_stats=fine_stats,
            coarse_parent=coarse_parent,
            fine_parent=fine_parent,
            source_delta_rows=source_rows,
        )
