from __future__ import annotations

"""Hierarchical partial-pooling Expectancy evidence v1.5.31a.

Hotfix for v1.5.31:
A fine geometry signature is not assumed to have a globally unique coarse
parent. Fine statistics are internally scoped by (coarse_key, fine_key).

This preserves the v1.5.30 cohort definitions and historical sample exactly.
No historical sample rebuild is required.
"""

from dataclasses import dataclass
from datetime import date, datetime
import json
import math
import statistics
from pathlib import Path
from typing import Sequence

from .contracts_v1528 import (
    CandidateExpectancyAttachment,
    ExpectancyCohortKey,
    ExpectancyEvidence,
)

ENGINE_ID = "signalforge_hierarchical_expectancy_aggregation_v1531a"
ENGINE_VERSION = "1.5.31a"
KAPPA_GRID = (0.25,0.5,1.0,2.0,4.0,8.0,16.0,32.0,64.0,128.0,256.0)


@dataclass
class _Stats:
    all_rows: int = 0
    labeled: int = 0
    positive: int = 0
    pnl_values: list[float] | None = None
    debit_return_values: list[float] | None = None

    def __post_init__(self):
        if self.pnl_values is None:
            self.pnl_values = []
        if self.debit_return_values is None:
            self.debit_return_values = []

    @property
    def negative_or_zero(self):
        return self.labeled - self.positive

    @property
    def mean_pnl(self):
        return statistics.mean(self.pnl_values) if self.pnl_values else None

    @property
    def median_pnl(self):
        return statistics.median(self.pnl_values) if self.pnl_values else None

    @property
    def mean_return_on_debit(self):
        return statistics.mean(self.debit_return_values) if self.debit_return_values else None


def _percentile(values: Sequence[float], q: float):
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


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


def _key_from_string(s: str):
    family, hpart, rest = s.split("|", 2)
    horizon = int(hpart.split("=", 1)[1])
    if "|c=" in rest:
        gpart, cpart = rest.rsplit("|c=", 1)
    else:
        gpart, cpart = rest, "none"
    geometry = gpart[2:] if gpart.startswith("g=") else gpart
    return ExpectancyCohortKey(
        family_id=family,
        horizon_days=horizon,
        geometry_signature=geometry,
        conditioning_signature=None if cpart == "none" else cpart,
    )


def _fine_scope(coarse_key: str, fine_key: str) -> str:
    """Internal key only; output cohort identity remains the original fine key."""
    return f"{coarse_key}\x1f{fine_key}"


class HierarchicalExpectancyStore:
    def __init__(
        self,
        *,
        history_cutoff,
        family_stats,
        coarse_stats,
        fine_stats,
        coarse_parent,
        fine_parent,
        fine_original_key,
        excluded_labeled_after_cutoff,
        included_labeled_rows,
        included_unlabeled_rows,
        fine_parent_collision_count_avoided,
    ):
        self.history_cutoff = history_cutoff
        self.family_stats = dict(family_stats)
        self.coarse_stats = dict(coarse_stats)
        self.fine_stats = dict(fine_stats)
        self.coarse_parent = dict(coarse_parent)
        self.fine_parent = dict(fine_parent)
        self.fine_original_key = dict(fine_original_key)
        self.excluded_labeled_after_cutoff = excluded_labeled_after_cutoff
        self.included_labeled_rows = included_labeled_rows
        self.included_unlabeled_rows = included_unlabeled_rows
        self.fine_parent_collision_count_avoided = fine_parent_collision_count_avoided

        coarse_rows = []
        for coarse_key, stats in self.coarse_stats.items():
            parent = self.family_stats.get(self.coarse_parent[coarse_key])
            if parent is not None and parent.labeled:
                parent_p = (parent.positive + 0.5) / (parent.labeled + 1.0)
                coarse_rows.append((stats.positive, stats.labeled, parent_p))
        self.coarse_kappa = _estimate_kappa(coarse_rows)

        fine_rows = []
        for scoped_key, stats in self.fine_stats.items():
            coarse_key = self.fine_parent[scoped_key]
            family_key = self.coarse_parent.get(coarse_key)
            family = self.family_stats.get(family_key) if family_key else None
            if family is None or not family.labeled:
                continue
            family_p = (family.positive + 0.5) / (family.labeled + 1.0)
            coarse_p, _ = _posterior(
                self.coarse_stats.get(coarse_key),
                family_p,
                self.coarse_kappa,
            )
            fine_rows.append((stats.positive, stats.labeled, coarse_p))
        self.fine_kappa = _estimate_kappa(fine_rows)

    @classmethod
    def from_outcome_jsonl(cls, path, *, history_cutoff):
        family_stats = {}
        coarse_stats = {}
        fine_stats = {}
        coarse_parent = {}
        fine_parent = {}
        fine_original_key = {}

        # Diagnostic only: count original fine signatures observed under >1
        # coarse parent. These are legal under v1.5.30 and are now scoped.
        original_fine_parents = {}

        excluded = 0
        included_labeled = 0
        included_unlabeled = 0
        cutoff = history_cutoff.date()

        def stat(mapping, key):
            if key not in mapping:
                mapping[key] = _Stats()
            return mapping[key]

        with Path(path).open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                row = json.loads(line)
                cohorts = row["cohorts"]
                family_key = cohorts["family_horizon"]
                coarse_key = cohorts["coarse_geometry"]
                fine_key = cohorts["fine_geometry"]
                scoped_fine_key = _fine_scope(coarse_key, fine_key)

                labeled = row.get("realized_pnl") is not None
                if labeled:
                    realized_exit = row.get("realized_exit_date")
                    if realized_exit is None:
                        continue
                    if date.fromisoformat(str(realized_exit)[:10]) >= cutoff:
                        excluded += 1
                        continue
                    included_labeled += 1
                else:
                    included_unlabeled += 1

                coarse_parent.setdefault(coarse_key, family_key)
                if coarse_parent[coarse_key] != family_key:
                    raise ValueError(
                        "coarse cohort mapped to multiple family+horizon parents"
                    )

                fine_parent[scoped_fine_key] = coarse_key
                fine_original_key[scoped_fine_key] = fine_key
                original_fine_parents.setdefault(fine_key, set()).add(coarse_key)

                for stats in (
                    stat(family_stats, family_key),
                    stat(coarse_stats, coarse_key),
                    stat(fine_stats, scoped_fine_key),
                ):
                    stats.all_rows += 1
                    if not labeled:
                        continue
                    stats.labeled += 1
                    stats.positive += int(row.get("positive_outcome") is True)
                    stats.pnl_values.append(float(row["realized_pnl"]))
                    if row.get("return_on_debit") is not None:
                        stats.debit_return_values.append(
                            float(row["return_on_debit"])
                        )

        avoided = sum(
            1 for parents in original_fine_parents.values()
            if len(parents) > 1
        )

        return cls(
            history_cutoff=history_cutoff,
            family_stats=family_stats,
            coarse_stats=coarse_stats,
            fine_stats=fine_stats,
            coarse_parent=coarse_parent,
            fine_parent=fine_parent,
            fine_original_key=fine_original_key,
            excluded_labeled_after_cutoff=excluded,
            included_labeled_rows=included_labeled,
            included_unlabeled_rows=included_unlabeled,
            fine_parent_collision_count_avoided=avoided,
        )

    def attach(
        self,
        *,
        candidate_id,
        as_of,
        family_key,
        coarse_key,
        fine_key,
    ):
        if as_of != self.history_cutoff:
            raise ValueError("attachment as_of must equal store history_cutoff")

        family = self.family_stats.get(family_key)
        if family is None or family.labeled == 0:
            raise KeyError(f"No family+horizon evidence for {family_key}")

        family_p = (family.positive + 0.5) / (family.labeled + 1.0)
        family_mean_pnl = family.mean_pnl
        family_mean_debit = family.mean_return_on_debit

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
            coarse.mean_return_on_debit if coarse else None,
            len(coarse.debit_return_values) if coarse else 0,
            family_mean_debit,
            self.coarse_kappa,
        )

        scoped_fine_key = _fine_scope(coarse_key, fine_key)
        fine = self.fine_stats.get(scoped_fine_key)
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
            fine.mean_return_on_debit if fine else None,
            len(fine.debit_return_values) if fine else 0,
            coarse_mean_debit,
            self.fine_kappa,
        )

        levels = (
            ("family_horizon", family_key, family, family_p, 1.0),
            ("coarse_geometry", coarse_key, coarse, coarse_p, coarse_weight),
            ("fine_geometry", fine_key, fine, fine_p, fine_weight),
        )

        evidence = []
        for level_name, key_string, stats, posterior_p, local_weight in levels:
            stats = stats or _Stats()
            evidence.append(
                ExpectancyEvidence(
                    candidate_id=candidate_id,
                    as_of=as_of,
                    history_cutoff=self.history_cutoff,
                    cohort=_key_from_string(key_string),
                    sample_size=stats.labeled,
                    labeled_fraction=(
                        stats.labeled / stats.all_rows
                        if stats.all_rows else None
                    ),
                    probability_positive=posterior_p,
                    mean_pnl=stats.mean_pnl,
                    median_pnl=stats.median_pnl,
                    mean_return_on_debit=stats.mean_return_on_debit,
                    mean_return_on_defined_risk=None,
                    downside_quantile=_percentile(stats.pnl_values, 0.10),
                    upside_quantile=_percentile(stats.pnl_values, 0.90),
                    standard_error=(
                        statistics.stdev(stats.pnl_values)
                        / math.sqrt(len(stats.pnl_values))
                        if len(stats.pnl_values) >= 2 else None
                    ),
                    confidence=local_weight,
                    features={
                        "hierarchy_level": level_name,
                        "all_history_rows": stats.all_rows,
                        "labeled_history_rows": stats.labeled,
                        "negative_or_zero_labeled": stats.negative_or_zero,
                        "local_data_weight": local_weight,
                        "fine_internal_parent_scoped": (
                            level_name == "fine_geometry"
                        ),
                    },
                    provenance={
                        "engine_id": ENGINE_ID,
                        "engine_version": ENGINE_VERSION,
                        "eligibility_gate_used": False,
                        "positive_negative_expectancy_gate_used": False,
                        "history_cutoff_strict": True,
                    },
                )
            )

        return CandidateExpectancyAttachment(
            candidate_id=candidate_id,
            evidence=tuple(evidence),
            ranking_features={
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
            },
            provenance={
                "engine_id": ENGINE_ID,
                "engine_version": ENGINE_VERSION,
                "eligibility_gate_used": False,
                "candidate_removed_for_negative_expectancy": False,
                "candidate_removed_for_sparse_history": False,
                "fine_geometry_parent_scoped": True,
            },
        )
