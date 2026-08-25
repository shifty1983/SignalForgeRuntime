from __future__ import annotations

"""Streaming chronology-aware Expectancy sufficient statistics v1.5.33.

This store is designed for complete historical Construction streams:
- no candidate/outcome materialization is required after ingestion
- evidence is dated by when it became knowable
- exact ranking sufficient statistics are retained
- fine geometry remains scoped by its coarse parent

Exact retained statistics support:
    probability positive
    mean P&L
    P&L standard error
    mean return on debit
    labeled/all-row coverage
    hierarchical empirical-Bayes shrinkage

Median and tail quantiles are intentionally not represented in the exact
streaming sufficient-statistics contract. They are not authoritative ranking
features in v1.5.31a and would require a separate mergeable distribution sketch.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping

ENGINE_ID = "signalforge_streaming_chronology_expectancy_v1533"
ENGINE_VERSION = "1.5.33"
KAPPA_GRID = (0.25,0.5,1.0,2.0,4.0,8.0,16.0,32.0,64.0,128.0,256.0)


@dataclass
class SufficientStats:
    all_rows: int = 0
    labeled: int = 0
    positive: int = 0
    pnl_count: int = 0
    pnl_sum: float = 0.0
    pnl_sumsq: float = 0.0
    debit_count: int = 0
    debit_sum: float = 0.0

    def add_row(
        self,
        *,
        labeled: bool,
        positive: bool | None,
        pnl: float | None,
        debit_return: float | None,
    ) -> None:
        self.all_rows += 1
        if not labeled:
            return
        self.labeled += 1
        self.positive += int(positive is True)
        if pnl is not None:
            x = float(pnl)
            self.pnl_count += 1
            self.pnl_sum += x
            self.pnl_sumsq += x * x
        if debit_return is not None:
            self.debit_count += 1
            self.debit_sum += float(debit_return)

    def merge(self, other: "SufficientStats") -> None:
        self.all_rows += other.all_rows
        self.labeled += other.labeled
        self.positive += other.positive
        self.pnl_count += other.pnl_count
        self.pnl_sum += other.pnl_sum
        self.pnl_sumsq += other.pnl_sumsq
        self.debit_count += other.debit_count
        self.debit_sum += other.debit_sum

    @property
    def mean_pnl(self) -> float | None:
        return self.pnl_sum / self.pnl_count if self.pnl_count else None

    @property
    def mean_debit_return(self) -> float | None:
        return self.debit_sum / self.debit_count if self.debit_count else None

    @property
    def pnl_standard_error(self) -> float | None:
        if self.pnl_count < 2:
            return None
        n = self.pnl_count
        mean = self.pnl_sum / n
        variance = max(
            (self.pnl_sumsq - n * mean * mean) / (n - 1),
            0.0,
        )
        return math.sqrt(variance) / math.sqrt(n)

    def to_dict(self) -> dict[str, Any]:
        return {
            "all_rows": self.all_rows,
            "labeled": self.labeled,
            "positive": self.positive,
            "pnl_count": self.pnl_count,
            "pnl_sum": self.pnl_sum,
            "pnl_sumsq": self.pnl_sumsq,
            "debit_count": self.debit_count,
            "debit_sum": self.debit_sum,
        }

    @classmethod
    def from_dict(cls, row: Mapping[str, Any]) -> "SufficientStats":
        return cls(
            all_rows=int(row.get("all_rows", 0)),
            labeled=int(row.get("labeled", 0)),
            positive=int(row.get("positive", 0)),
            pnl_count=int(row.get("pnl_count", 0)),
            pnl_sum=float(row.get("pnl_sum", 0.0)),
            pnl_sumsq=float(row.get("pnl_sumsq", 0.0)),
            debit_count=int(row.get("debit_count", 0)),
            debit_sum=float(row.get("debit_sum", 0.0)),
        )


def fine_scope(coarse_key: str, fine_key: str) -> str:
    return f"{coarse_key}\x1f{fine_key}"


def evidence_available_date(
    row: Mapping[str, Any],
    *,
    unlabeled_tolerance_days: int = 3,
) -> date:
    """First conservative date at which this row may enter history."""
    realized_exit = row.get("realized_exit_date")
    if row.get("realized_pnl") is not None:
        if realized_exit is None:
            raise ValueError("labeled outcome missing realized_exit_date")
        return date.fromisoformat(str(realized_exit)[:10])

    # An unlabeled result is only knowable after the target lookup window has
    # been exhausted. This avoids leaking future missingness/coverage.
    target = date.fromisoformat(str(row["target_date"])[:10])
    return target + timedelta(days=unlabeled_tolerance_days)


def _beta_binomial_log_marginal(pos, n, parent_p, kappa):
    if n <= 0:
        return 0.0
    mu = min(max(parent_p, 1e-6), 1.0 - 1e-6)
    a = mu * kappa
    b = (1.0 - mu) * kappa
    neg = n - pos
    return (
        math.lgamma(n + 1)
        - math.lgamma(pos + 1)
        - math.lgamma(neg + 1)
        + math.lgamma(pos + a)
        + math.lgamma(neg + b)
        - math.lgamma(n + a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + math.lgamma(a + b)
    )


def _estimate_kappa(rows):
    usable = [r for r in rows if r[1] > 0 and r[2] is not None]
    if not usable:
        return 32.0
    best = KAPPA_GRID[0]
    best_score = float("-inf")
    for kappa in KAPPA_GRID:
        score = sum(
            _beta_binomial_log_marginal(pos, n, parent_p, kappa)
            for pos, n, parent_p in usable
        )
        if score > best_score:
            best = kappa
            best_score = score
    return best


def _posterior(stats, parent_p, kappa):
    if stats is None or stats.labeled == 0:
        return parent_p, 0.0
    n = stats.labeled
    return (
        (stats.positive + kappa * parent_p) / (n + kappa),
        n / (n + kappa),
    )


def _blend(child, child_n, parent, kappa):
    if child is None or child_n <= 0:
        return parent, 0.0
    if parent is None:
        return child, 1.0
    weight = child_n / (child_n + kappa)
    return weight * child + (1.0 - weight) * parent, weight


class StreamingCohortDeltaAccumulator:
    """Aggregate outcome rows directly into daily cohort deltas."""

    def __init__(self, *, unlabeled_tolerance_days: int = 3):
        self.unlabeled_tolerance_days = unlabeled_tolerance_days
        self._deltas: dict[
            tuple[date, str, str, str | None],
            SufficientStats,
        ] = {}
        self.ingested_rows = 0

    def ingest(self, row: Mapping[str, Any]) -> None:
        available = evidence_available_date(
            row,
            unlabeled_tolerance_days=self.unlabeled_tolerance_days,
        )
        cohorts = row["cohorts"]
        family_key = cohorts["family_horizon"]
        coarse_key = cohorts["coarse_geometry"]
        fine_key = cohorts["fine_geometry"]
        scoped_fine = fine_scope(coarse_key, fine_key)

        labeled = row.get("realized_pnl") is not None
        positive = row.get("positive_outcome")
        pnl = row.get("realized_pnl")
        debit_return = row.get("return_on_debit")

        entries = (
            ("family_horizon", family_key, None),
            ("coarse_geometry", coarse_key, family_key),
            ("fine_geometry", scoped_fine, coarse_key),
        )
        for level, key, parent in entries:
            delta_key = (available, level, key, parent)
            stats = self._deltas.setdefault(delta_key, SufficientStats())
            stats.add_row(
                labeled=labeled,
                positive=positive,
                pnl=pnl,
                debit_return=debit_return,
            )

        self.ingested_rows += 1

    def ingest_jsonl(self, path: str | Path) -> None:
        with Path(path).open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                self.ingest(json.loads(line))

    def write_daily_deltas(self, path: str | Path) -> int:
        target = Path(path)
        row_count = 0
        with target.open("w", encoding="utf-8") as fh:
            for (available, level, key, parent), stats in sorted(
                self._deltas.items(),
                key=lambda item: (
                    item[0][0],
                    item[0][1],
                    item[0][2],
                    item[0][3] or "",
                ),
            ):
                row = {
                    "available_date": available.isoformat(),
                    "level": level,
                    "key": key,
                    "parent_key": parent,
                    **stats.to_dict(),
                }
                fh.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")
                row_count += 1
        return row_count


class StreamingCohortSnapshot:
    """As-of cumulative sufficient statistics reconstructed from daily deltas."""

    def __init__(
        self,
        *,
        as_of: datetime,
        family_stats,
        coarse_stats,
        fine_stats,
        coarse_parent,
        fine_parent,
        source_delta_rows: int,
    ):
        self.as_of = as_of
        self.family_stats = family_stats
        self.coarse_stats = coarse_stats
        self.fine_stats = fine_stats
        self.coarse_parent = coarse_parent
        self.fine_parent = fine_parent
        self.source_delta_rows = source_delta_rows

        coarse_rows = []
        for coarse_key, stats in coarse_stats.items():
            family = family_stats.get(coarse_parent.get(coarse_key))
            if family is not None and family.labeled:
                family_p = (family.positive + 0.5) / (family.labeled + 1.0)
                coarse_rows.append((stats.positive, stats.labeled, family_p))
        self.coarse_kappa = _estimate_kappa(coarse_rows)

        fine_rows = []
        for scoped_fine_key, stats in fine_stats.items():
            coarse_key = fine_parent.get(scoped_fine_key)
            coarse = coarse_stats.get(coarse_key)
            family_key = coarse_parent.get(coarse_key)
            family = family_stats.get(family_key)
            if family is None or not family.labeled:
                continue
            family_p = (family.positive + 0.5) / (family.labeled + 1.0)
            coarse_p, _ = _posterior(coarse, family_p, self.coarse_kappa)
            fine_rows.append((stats.positive, stats.labeled, coarse_p))
        self.fine_kappa = _estimate_kappa(fine_rows)

    @classmethod
    def from_daily_deltas(
        cls,
        path: str | Path,
        *,
        as_of: datetime,
    ) -> "StreamingCohortSnapshot":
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

        with Path(path).open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                row = json.loads(line)
                source_rows += 1
                available = date.fromisoformat(row["available_date"])
                # Match frozen v1.5.31a current semantics: evidence must be
                # strictly known before the as-of date.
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
                    raise ValueError(f"unknown level={level}")

        return cls(
            as_of=as_of,
            family_stats=family_stats,
            coarse_stats=coarse_stats,
            fine_stats=fine_stats,
            coarse_parent=coarse_parent,
            fine_parent=fine_parent,
            source_delta_rows=source_rows,
        )

    def attach(
        self,
        *,
        family_key: str,
        coarse_key: str,
        fine_key: str,
    ) -> dict[str, Any]:
        family = self.family_stats.get(family_key)
        if family is None or family.labeled == 0:
            raise KeyError(f"No family+horizon evidence for {family_key}")

        family_p = (family.positive + 0.5) / (family.labeled + 1.0)
        family_mean_pnl = family.mean_pnl
        family_mean_debit = family.mean_debit_return

        coarse = self.coarse_stats.get(coarse_key)
        coarse_p, coarse_weight = _posterior(
            coarse, family_p, self.coarse_kappa
        )
        coarse_mean_pnl, coarse_pnl_weight = _blend(
            coarse.mean_pnl if coarse else None,
            coarse.labeled if coarse else 0,
            family_mean_pnl,
            self.coarse_kappa,
        )
        coarse_mean_debit, coarse_debit_weight = _blend(
            coarse.mean_debit_return if coarse else None,
            coarse.debit_count if coarse else 0,
            family_mean_debit,
            self.coarse_kappa,
        )

        scoped_fine = fine_scope(coarse_key, fine_key)
        fine = self.fine_stats.get(scoped_fine)
        fine_p, fine_weight = _posterior(
            fine, coarse_p, self.fine_kappa
        )
        fine_mean_pnl, fine_pnl_weight = _blend(
            fine.mean_pnl if fine else None,
            fine.labeled if fine else 0,
            coarse_mean_pnl,
            self.fine_kappa,
        )
        fine_mean_debit, fine_debit_weight = _blend(
            fine.mean_debit_return if fine else None,
            fine.debit_count if fine else 0,
            coarse_mean_debit,
            self.fine_kappa,
        )

        return {
            "hierarchical_probability_positive": fine_p,
            "hierarchical_mean_pnl": fine_mean_pnl,
            "hierarchical_mean_return_on_debit": fine_mean_debit,
            "family_labeled_support": family.labeled,
            "coarse_labeled_support": coarse.labeled if coarse else 0,
            "fine_labeled_support": fine.labeled if fine else 0,
            "coarse_local_probability_weight": coarse_weight,
            "fine_local_probability_weight": fine_weight,
            "coarse_local_pnl_weight": coarse_pnl_weight,
            "fine_local_pnl_weight": fine_pnl_weight,
            "coarse_local_debit_return_weight": coarse_debit_weight,
            "fine_local_debit_return_weight": fine_debit_weight,
            "coarse_kappa": self.coarse_kappa,
            "fine_kappa": self.fine_kappa,
        }
