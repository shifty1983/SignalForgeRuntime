from __future__ import annotations

"""Complete-history Expectancy attachment engine v1.5.49.

This is decision evidence, not an eligibility gate.

The engine attaches hierarchical historical Expectancy to a mechanically
constructed candidate. It never:
- removes a candidate
- requires positive expectancy
- requires local fine/coarse support
- changes strategy-family eligibility
- changes Construction identity

Fine evidence is resolved from a durable read-only SQLite lookup generated
from the proven v1.5.48a complete-history aggregate store.
"""

from dataclasses import dataclass
from functools import lru_cache
import hashlib
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping

from .cohorting_v1530 import cohort_key_string, cohort_keys
from .streaming_history_v1533 import (
    SufficientStats,
    _blend,
    _posterior,
    fine_scope,
)

ENGINE_ID = "signalforge_complete_historical_expectancy_attachment_v1549"
ENGINE_VERSION = "1.5.49"


@dataclass(frozen=True)
class CompleteExpectancyStoreConfig:
    sqlite_path: str
    coarse_kappa: float
    fine_kappa: float


class CompleteHistoricalExpectancyAttachmentEngine:
    """Attach complete-history Expectancy without filtering the candidate."""

    def __init__(
        self,
        *,
        config: CompleteExpectancyStoreConfig,
        family_stats: Mapping[str, SufficientStats],
        coarse_stats: Mapping[str, SufficientStats],
        coarse_parent: Mapping[str, str],
        fine_cache_size: int = 150_000,
    ):
        self.config = config
        self.family_stats = dict(family_stats)
        self.coarse_stats = dict(coarse_stats)
        self.coarse_parent = dict(coarse_parent)
        self._conn = sqlite3.connect(
            f"file:{Path(config.sqlite_path).resolve().as_posix()}?mode=ro&immutable=1",
            uri=True,
            timeout=60.0,
        )
        self._conn.execute("PRAGMA query_only=ON")
        self._conn.execute("PRAGMA cache_size=-65536")
        self._conn.execute("PRAGMA mmap_size=268435456")

        @lru_cache(maxsize=max(1, int(fine_cache_size)))
        def cached_fine(scoped_key: str):
            row = self._conn.execute(
                """
                SELECT parent_key,all_rows,labeled,positive,pnl_count,
                       pnl_sum,pnl_sumsq,debit_count,debit_sum
                FROM fine
                WHERE key=?
                """,
                (scoped_key,),
            ).fetchone()
            if row is None:
                return None
            return (
                str(row[0]),
                SufficientStats(
                    all_rows=int(row[1]),
                    labeled=int(row[2]),
                    positive=int(row[3]),
                    pnl_count=int(row[4]),
                    pnl_sum=float(row[5]),
                    pnl_sumsq=float(row[6]),
                    debit_count=int(row[7]),
                    debit_sum=float(row[8]),
                ),
            )

        self._cached_fine = cached_fine

    def close(self):
        self._cached_fine.cache_clear()
        self._conn.close()

    def attach(
        self,
        *,
        candidate: Any,
        underlying_price: float | None,
        horizon_days: int,
    ) -> dict[str, Any]:
        keys = cohort_keys(
            candidate,
            horizon_days=int(horizon_days),
            underlying_price=underlying_price,
        )
        family_key = cohort_key_string(keys["family_horizon"])
        coarse_key = cohort_key_string(keys["coarse_geometry"])
        fine_key = cohort_key_string(keys["fine_geometry"])
        scoped_fine = fine_scope(coarse_key, fine_key)

        family = self.family_stats.get(family_key)
        if family is None or family.labeled == 0:
            raise KeyError(f"No family+horizon evidence for {family_key}")

        expected_parent = self.coarse_parent.get(coarse_key)
        if expected_parent is not None and expected_parent != family_key:
            raise RuntimeError(
                f"coarse parent mismatch key={coarse_key}: "
                f"{expected_parent!r} != {family_key!r}"
            )

        family_p = (family.positive + 0.5) / (family.labeled + 1.0)
        family_mean_pnl = family.mean_pnl
        family_mean_debit = family.mean_debit_return

        coarse = self.coarse_stats.get(coarse_key)
        coarse_p, coarse_probability_weight = _posterior(
            coarse,
            family_p,
            self.config.coarse_kappa,
        )
        coarse_mean_pnl, coarse_pnl_weight = _blend(
            coarse.mean_pnl if coarse else None,
            coarse.labeled if coarse else 0,
            family_mean_pnl,
            self.config.coarse_kappa,
        )
        coarse_mean_debit, coarse_debit_weight = _blend(
            coarse.mean_debit_return if coarse else None,
            coarse.debit_count if coarse else 0,
            family_mean_debit,
            self.config.coarse_kappa,
        )

        fine_entry = self._cached_fine(scoped_fine)
        if fine_entry is None:
            fine = None
        else:
            fine_parent, fine = fine_entry
            if fine_parent != coarse_key:
                raise RuntimeError(
                    f"fine parent mismatch key={scoped_fine}: "
                    f"{fine_parent!r} != {coarse_key!r}"
                )

        fine_p, fine_probability_weight = _posterior(
            fine,
            coarse_p,
            self.config.fine_kappa,
        )
        fine_mean_pnl, fine_pnl_weight = _blend(
            fine.mean_pnl if fine else None,
            fine.labeled if fine else 0,
            coarse_mean_pnl,
            self.config.fine_kappa,
        )
        fine_mean_debit, fine_debit_weight = _blend(
            fine.mean_debit_return if fine else None,
            fine.debit_count if fine else 0,
            coarse_mean_debit,
            self.config.fine_kappa,
        )

        cohort_ref = hashlib.sha256(scoped_fine.encode("utf-8")).hexdigest()[:24]

        return {
            "cohort_ref": cohort_ref,
            "hierarchical_probability_positive": fine_p,
            "hierarchical_mean_pnl": fine_mean_pnl,
            "hierarchical_mean_return_on_debit": fine_mean_debit,
            "family_labeled_support": family.labeled,
            "coarse_labeled_support": coarse.labeled if coarse else 0,
            "fine_labeled_support": fine.labeled if fine else 0,
            "coarse_local_probability_weight": coarse_probability_weight,
            "fine_local_probability_weight": fine_probability_weight,
            "coarse_local_pnl_weight": coarse_pnl_weight,
            "fine_local_pnl_weight": fine_pnl_weight,
            "coarse_local_debit_return_weight": coarse_debit_weight,
            "fine_local_debit_return_weight": fine_debit_weight,
        }

    def attach_horizons(
        self,
        *,
        candidate: Any,
        underlying_price: float | None,
        horizons: Iterable[int] = (5, 10, 20, 40, 60),
    ) -> dict[str, dict[str, Any]]:
        return {
            str(int(horizon)): self.attach(
                candidate=candidate,
                underlying_price=underlying_price,
                horizon_days=int(horizon),
            )
            for horizon in horizons
        }
