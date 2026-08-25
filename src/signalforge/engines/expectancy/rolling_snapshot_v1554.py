from __future__ import annotations

"""Rolling chronology-safe Expectancy infrastructure v1.5.54.

Historical Expectancy evidence may enter a decision snapshot only when:
    available_date < decision_date

The complete historical entry-date partitions remain the authority.
The availability index stores only byte ranges into those immutable files.
"""

from collections import Counter
from datetime import date, datetime
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping

from signalforge.engines.expectancy.streaming_history_v1533 import (
    SufficientStats,
    _estimate_kappa,
    _posterior,
    _blend,
    fine_scope,
)

ENGINE_ID = "signalforge_rolling_expectancy_snapshot_v1554"
ENGINE_VERSION = "1.5.54a"

INTEGER_FIELDS = ("all_rows", "labeled", "positive", "pnl_count", "debit_count")
FLOAT_FIELDS = ("pnl_sum", "pnl_sumsq", "debit_sum")


def empty_stats():
    return {
        "all_rows": 0,
        "labeled": 0,
        "positive": 0,
        "pnl_count": 0,
        "pnl_sum": 0.0,
        "pnl_sumsq": 0.0,
        "debit_count": 0,
        "debit_sum": 0.0,
    }


def add_stats(dst, row):
    for field in INTEGER_FIELDS:
        dst[field] += int(row.get(field, 0))
    for field in FLOAT_FIELDS:
        dst[field] += float(row.get(field, 0.0))


class RollingExpectancyStore:
    """SQLite-backed rolling sufficient stats for full walk-forward replay."""

    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=120.0)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA temp_store=MEMORY")
        self.conn.execute("PRAGMA cache_size=-262144")
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS stats(
                level TEXT NOT NULL,
                key TEXT NOT NULL,
                parent_key TEXT,
                all_rows INTEGER NOT NULL,
                labeled INTEGER NOT NULL,
                positive INTEGER NOT NULL,
                pnl_count INTEGER NOT NULL,
                pnl_sum REAL NOT NULL,
                pnl_sumsq REAL NOT NULL,
                debit_count INTEGER NOT NULL,
                debit_sum REAL NOT NULL,
                PRIMARY KEY(level,key)
            ) WITHOUT ROWID
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS meta(
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            ) WITHOUT ROWID
        """)
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_stats_parent_key "
            "ON stats(parent_key)"
        )
        self.conn.execute("PRAGMA mmap_size=268435456")
        self.conn.commit()

    def close(self):
        self.conn.close()

    def reset(self):
        self.conn.execute("DELETE FROM stats")
        self.conn.execute("DELETE FROM meta")
        self.conn.commit()

    def apply_rows(self, rows: Iterable[Mapping[str, Any]]) -> int:
        sql = """
            INSERT INTO stats(
                level,key,parent_key,all_rows,labeled,positive,pnl_count,
                pnl_sum,pnl_sumsq,debit_count,debit_sum
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(level,key) DO UPDATE SET
                parent_key=CASE
                    WHEN stats.parent_key IS NULL THEN excluded.parent_key
                    WHEN excluded.parent_key IS NULL THEN stats.parent_key
                    WHEN stats.parent_key=excluded.parent_key THEN stats.parent_key
                    ELSE '__PARENT_COLLISION__'
                END,
                all_rows=stats.all_rows+excluded.all_rows,
                labeled=stats.labeled+excluded.labeled,
                positive=stats.positive+excluded.positive,
                pnl_count=stats.pnl_count+excluded.pnl_count,
                pnl_sum=stats.pnl_sum+excluded.pnl_sum,
                pnl_sumsq=stats.pnl_sumsq+excluded.pnl_sumsq,
                debit_count=stats.debit_count+excluded.debit_count,
                debit_sum=stats.debit_sum+excluded.debit_sum
        """
        batch = []
        count = 0
        for row in rows:
            batch.append((
                row["level"],
                row["key"],
                row.get("parent_key"),
                int(row.get("all_rows", 0)),
                int(row.get("labeled", 0)),
                int(row.get("positive", 0)),
                int(row.get("pnl_count", 0)),
                float(row.get("pnl_sum", 0.0)),
                float(row.get("pnl_sumsq", 0.0)),
                int(row.get("debit_count", 0)),
                float(row.get("debit_sum", 0.0)),
            ))
            count += 1
            if len(batch) >= 5000:
                self.conn.executemany(sql, batch)
                batch.clear()
        if batch:
            self.conn.executemany(sql, batch)
        collision = self.conn.execute(
            "SELECT COUNT(*) FROM stats WHERE parent_key='__PARENT_COLLISION__'"
        ).fetchone()[0]
        if collision:
            self.conn.rollback()
            raise RuntimeError(f"rolling Expectancy parent collisions={collision}")
        self.conn.commit()
        return count

    def level_integer_totals(self):
        result = {}
        for level in ("family_horizon", "coarse_geometry", "fine_geometry"):
            row = self.conn.execute(
                """
                SELECT
                    COALESCE(SUM(all_rows),0),
                    COALESCE(SUM(labeled),0),
                    COALESCE(SUM(positive),0),
                    COALESCE(SUM(pnl_count),0),
                    COALESCE(SUM(debit_count),0)
                FROM stats WHERE level=?
                """,
                (level,),
            ).fetchone()
            result[level] = dict(zip(INTEGER_FIELDS, map(int, row)))
        return result

    def snapshot_parameters(self):
        family = {}
        coarse = {}
        coarse_parent = {}

        for row in self.conn.execute("""
            SELECT key,all_rows,labeled,positive,pnl_count,pnl_sum,pnl_sumsq,
                   debit_count,debit_sum
            FROM stats WHERE level='family_horizon'
        """):
            family[row[0]] = SufficientStats(
                all_rows=row[1], labeled=row[2], positive=row[3],
                pnl_count=row[4], pnl_sum=row[5], pnl_sumsq=row[6],
                debit_count=row[7], debit_sum=row[8],
            )

        for row in self.conn.execute("""
            SELECT key,parent_key,all_rows,labeled,positive,pnl_count,pnl_sum,
                   pnl_sumsq,debit_count,debit_sum
            FROM stats WHERE level='coarse_geometry'
        """):
            coarse_parent[row[0]] = row[1]
            coarse[row[0]] = SufficientStats(
                all_rows=row[2], labeled=row[3], positive=row[4],
                pnl_count=row[5], pnl_sum=row[6], pnl_sumsq=row[7],
                debit_count=row[8], debit_sum=row[9],
            )

        coarse_rows = []
        for key, stats in coarse.items():
            parent = family.get(coarse_parent.get(key))
            if parent is not None and parent.labeled:
                parent_p = (parent.positive + 0.5) / (parent.labeled + 1.0)
                coarse_rows.append((stats.positive, stats.labeled, parent_p))
        coarse_kappa = _estimate_kappa(coarse_rows)

        fine_rows = []
        for row in self.conn.execute("""
            SELECT key,parent_key,labeled,positive
            FROM stats
            WHERE level='fine_geometry' AND labeled>0
        """):
            _fine_key, coarse_key, labeled, positive = row
            coarse_stats = coarse.get(coarse_key)
            family_key = coarse_parent.get(coarse_key)
            family_stats = family.get(family_key)
            if family_stats is None or not family_stats.labeled:
                continue
            family_p = (
                family_stats.positive + 0.5
            ) / (family_stats.labeled + 1.0)
            coarse_p, _ = _posterior(
                coarse_stats, family_p, coarse_kappa
            )
            fine_rows.append((int(positive), int(labeled), coarse_p))
        fine_kappa = _estimate_kappa(fine_rows)

        return {
            "family_stats": family,
            "coarse_stats": coarse,
            "coarse_parent": coarse_parent,
            "coarse_kappa": coarse_kappa,
            "fine_kappa": fine_kappa,
            "family_key_count": len(family),
            "coarse_key_count": len(coarse),
            "fine_key_count": self.conn.execute(
                "SELECT COUNT(*) FROM stats WHERE level='fine_geometry'"
            ).fetchone()[0],
        }
