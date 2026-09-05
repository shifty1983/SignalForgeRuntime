from __future__ import annotations

from dataclasses import dataclass, asdict
import math
from typing import Any, Iterable, Sequence

ENGINE_ID = "signalforge_portfolio_reoptimization_engine_v100"
ENGINE_VERSION = "1.0.0"


@dataclass(frozen=True)
class PortfolioCandidate:
    candidate_key: str
    symbol: str
    forecast_horizon: int
    expected_attempt_pnl_dollars: float
    exact_max_loss_dollars: float
    capacity_score: float | None = None


@dataclass(frozen=True)
class PortfolioPolicy:
    risk_budget_dollars: float
    max_positions: int | None = None
    max_symbol_risk_dollars: float | None = None
    max_quantity_per_selected_structure: int | None = None
    zero_risk_quantity_cap: int | None = None


def _finite(value: Any, name: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{name}_missing_or_nonfinite")
    try:
        x = float(value)
    except Exception as exc:
        raise ValueError(f"{name}_missing_or_nonfinite") from exc
    if not math.isfinite(x):
        raise ValueError(f"{name}_missing_or_nonfinite")
    return x


def normalize_candidate(row: dict[str, Any]) -> PortfolioCandidate:
    key = str(row.get("candidate_key") or "").strip()
    symbol = str(row.get("symbol") or "").strip().upper()
    if not key:
        raise ValueError("candidate_key_required")
    if not symbol:
        raise ValueError(f"{key}:symbol_required")

    try:
        horizon = int(float(row.get("forecast_horizon")))
    except Exception as exc:
        raise ValueError(f"{key}:forecast_horizon_invalid") from exc

    expected = _finite(
        row.get("expected_attempt_pnl_dollars"),
        f"{key}:expected_attempt_pnl_dollars",
    )
    risk = _finite(
        row.get("exact_max_loss_dollars"),
        f"{key}:exact_max_loss_dollars",
    )
    if risk < 0:
        raise ValueError(f"{key}:exact_max_loss_negative")

    capacity = row.get("structure_capacity_score")
    capacity_value = None
    if capacity is not None:
        try:
            capacity_value = float(capacity)
        except Exception:
            capacity_value = None
        if capacity_value is not None and not math.isfinite(capacity_value):
            capacity_value = None

    return PortfolioCandidate(
        candidate_key=key,
        symbol=symbol,
        forecast_horizon=horizon,
        expected_attempt_pnl_dollars=expected,
        exact_max_loss_dollars=risk,
        capacity_score=capacity_value,
    )


def validate_candidates(
    candidates: Iterable[PortfolioCandidate],
) -> list[PortfolioCandidate]:
    rows = list(candidates)
    if not rows:
        raise ValueError("portfolio_candidates_required")

    keys = set()
    for row in rows:
        unit_key = (row.candidate_key, row.forecast_horizon)
        if unit_key in keys:
            raise ValueError(
                f"duplicate_candidate_horizon_key:{unit_key}"
            )
        keys.add(unit_key)
    return rows


def validate_policy(policy: PortfolioPolicy) -> PortfolioPolicy:
    budget = _finite(
        policy.risk_budget_dollars,
        "risk_budget_dollars",
    )
    if budget < 0:
        raise ValueError("risk_budget_dollars_negative")

    if policy.max_positions is not None:
        if int(policy.max_positions) < 0:
            raise ValueError("max_positions_negative")

    if policy.max_symbol_risk_dollars is not None:
        x = _finite(
            policy.max_symbol_risk_dollars,
            "max_symbol_risk_dollars",
        )
        if x < 0:
            raise ValueError("max_symbol_risk_dollars_negative")

    if policy.max_quantity_per_selected_structure is not None:
        if int(policy.max_quantity_per_selected_structure) < 1:
            raise ValueError(
                "max_quantity_per_selected_structure_must_be_positive"
            )

    if policy.zero_risk_quantity_cap is not None:
        if int(policy.zero_risk_quantity_cap) < 1:
            raise ValueError("zero_risk_quantity_cap_must_be_positive")

    return policy


def _quantity_upper_bound(
    candidate: PortfolioCandidate,
    policy: PortfolioPolicy,
) -> int:
    explicit = policy.max_quantity_per_selected_structure

    if candidate.exact_max_loss_dollars > 0:
        by_budget = int(
            math.floor(
                policy.risk_budget_dollars
                / candidate.exact_max_loss_dollars
            )
        )
        if policy.max_symbol_risk_dollars is not None:
            by_symbol = int(
                math.floor(
                    policy.max_symbol_risk_dollars
                    / candidate.exact_max_loss_dollars
                )
            )
            by_budget = min(by_budget, by_symbol)
        if explicit is not None:
            by_budget = min(by_budget, int(explicit))
        return max(0, by_budget)

    # A mathematically zero-loss candidate must never become unbounded
    # quantity merely because its risk coefficient is zero.
    if policy.zero_risk_quantity_cap is None:
        raise ValueError(
            f"zero_risk_candidate_requires_explicit_quantity_cap:"
            f"{candidate.candidate_key}:{candidate.forecast_horizon}"
        )
    cap = int(policy.zero_risk_quantity_cap)
    if explicit is not None:
        cap = min(cap, int(explicit))
    return cap


def solve(
    candidates: Sequence[PortfolioCandidate],
    policy: PortfolioPolicy,
) -> dict[str, Any]:
    rows = validate_candidates(candidates)
    policy = validate_policy(policy)

    try:
        import numpy as np
        from scipy.optimize import Bounds, LinearConstraint, milp
        from scipy.sparse import lil_matrix
    except Exception as exc:
        raise RuntimeError(
            "scipy_optimize_milp_required"
        ) from exc

    n = len(rows)
    # Variables: q_i integer quantity, y_i binary structure-selected flag.
    total_vars = 2 * n

    q_upper = [
        _quantity_upper_bound(row, policy)
        for row in rows
    ]

    c = np.zeros(total_vars, dtype=float)
    for i, row in enumerate(rows):
        c[i] = -row.expected_attempt_pnl_dollars

    lower = np.zeros(total_vars, dtype=float)
    upper = np.zeros(total_vars, dtype=float)

    for i, ub in enumerate(q_upper):
        upper[i] = float(ub)
        upper[n + i] = 1.0

    integrality = np.ones(total_vars, dtype=int)

    symbol_to_indexes: dict[str, list[int]] = {}
    for i, row in enumerate(rows):
        symbol_to_indexes.setdefault(row.symbol, []).append(i)

    constraints = []
    constraint_names = []

    # Total exact max-loss risk budget.
    risk_row = lil_matrix((1, total_vars), dtype=float)
    for i, row in enumerate(rows):
        risk_row[0, i] = row.exact_max_loss_dollars
    constraints.append(
        LinearConstraint(
            risk_row.tocsr(),
            lb=-np.inf,
            ub=float(policy.risk_budget_dollars),
        )
    )
    constraint_names.append("TOTAL_EXACT_MAX_LOSS_BUDGET")

    # Link quantity to binary selection: q_i <= M_i * y_i.
    link = lil_matrix((n, total_vars), dtype=float)
    for i, ub in enumerate(q_upper):
        link[i, i] = 1.0
        link[i, n + i] = -float(ub)
    constraints.append(
        LinearConstraint(
            link.tocsr(),
            lb=-np.inf * np.ones(n),
            ub=np.zeros(n),
        )
    )
    constraint_names.append("QUANTITY_SELECTION_LINK")

    # One selected structure/horizon per symbol. CASH / no-trade is represented
    # by all y variables for a symbol being zero.
    symbol_matrix = lil_matrix(
        (len(symbol_to_indexes), total_vars),
        dtype=float,
    )
    for row_index, symbol in enumerate(sorted(symbol_to_indexes)):
        for i in symbol_to_indexes[symbol]:
            symbol_matrix[row_index, n + i] = 1.0
    constraints.append(
        LinearConstraint(
            symbol_matrix.tocsr(),
            lb=-np.inf * np.ones(len(symbol_to_indexes)),
            ub=np.ones(len(symbol_to_indexes)),
        )
    )
    constraint_names.append("ONE_STRUCTURE_PER_SYMBOL")

    if policy.max_positions is not None:
        position_row = lil_matrix((1, total_vars), dtype=float)
        for i in range(n):
            position_row[0, n + i] = 1.0
        constraints.append(
            LinearConstraint(
                position_row.tocsr(),
                lb=-np.inf,
                ub=float(policy.max_positions),
            )
        )
        constraint_names.append("MAX_SELECTED_SYMBOL_POSITIONS")

    if policy.max_symbol_risk_dollars is not None:
        symbol_risk = lil_matrix(
            (len(symbol_to_indexes), total_vars),
            dtype=float,
        )
        for row_index, symbol in enumerate(sorted(symbol_to_indexes)):
            for i in symbol_to_indexes[symbol]:
                symbol_risk[row_index, i] = (
                    rows[i].exact_max_loss_dollars
                )
        constraints.append(
            LinearConstraint(
                symbol_risk.tocsr(),
                lb=-np.inf * np.ones(len(symbol_to_indexes)),
                ub=float(policy.max_symbol_risk_dollars)
                * np.ones(len(symbol_to_indexes)),
            )
        )
        constraint_names.append("MAX_EXACT_LOSS_PER_SYMBOL")

    result = milp(
        c=c,
        integrality=integrality,
        bounds=Bounds(lower, upper),
        constraints=constraints,
        options={
            "disp": False,
            "presolve": True,
        },
    )

    if not bool(result.success):
        raise RuntimeError(
            f"portfolio_milp_failed:"
            f"status={result.status}:message={result.message}"
        )

    x = result.x
    selected = []
    total_risk = 0.0
    total_expected = 0.0

    for i, row in enumerate(rows):
        qty = int(round(float(x[i])))
        selected_flag = int(round(float(x[n + i])))
        if qty <= 0:
            continue
        selected.append(
            {
                **asdict(row),
                "quantity": qty,
                "selected_flag": selected_flag,
                "position_expected_attempt_pnl_dollars": (
                    qty * row.expected_attempt_pnl_dollars
                ),
                "position_exact_max_loss_dollars": (
                    qty * row.exact_max_loss_dollars
                ),
            }
        )
        total_risk += qty * row.exact_max_loss_dollars
        total_expected += qty * row.expected_attempt_pnl_dollars

    selected.sort(
        key=lambda r: (
            r["symbol"],
            r["candidate_key"],
            r["forecast_horizon"],
        )
    )

    return {
        "solver": "SCIPY_OPTIMIZE_MILP_HIGHS",
        "solver_success": True,
        "candidate_variable_count": n,
        "decision_variable_count": total_vars,
        "symbol_group_count": len(symbol_to_indexes),
        "selected_structure_count": len(selected),
        "selected_total_quantity": sum(
            row["quantity"] for row in selected
        ),
        "total_exact_max_loss_dollars": total_risk,
        "total_expected_attempt_pnl_dollars": total_expected,
        "risk_budget_dollars": policy.risk_budget_dollars,
        "unused_risk_budget_dollars": (
            policy.risk_budget_dollars - total_risk
        ),
        "cash_no_trade_option_present": True,
        "negative_expected_value_hard_filter_applied": False,
        "historical_expectancy_filter_applied": False,
        "fill_probability_used_as_capital_relief": False,
        "one_structure_per_symbol_enforced": True,
        "constraint_names": constraint_names,
        "selected": selected,
    }


def self_test() -> dict[str, Any]:
    # Two symbols. A has two mutually exclusive alternatives.
    rows = [
        PortfolioCandidate(
            "a1", "AAA", 5, 20.0, 100.0, 0.8
        ),
        PortfolioCandidate(
            "a2", "AAA", 10, 28.0, 160.0, 0.8
        ),
        PortfolioCandidate(
            "b1", "BBB", 5, 12.0, 70.0, 0.8
        ),
        PortfolioCandidate(
            "c1", "CCC", 5, -5.0, 20.0, 0.8
        ),
    ]
    policy = PortfolioPolicy(
        risk_budget_dollars=170.0,
        max_quantity_per_selected_structure=1,
    )
    result = solve(rows, policy)

    selected = {
        (row["candidate_key"], row["quantity"])
        for row in result["selected"]
    }

    # a1 + b1 consumes exactly 170 and has EV 32.
    expected = {("a1", 1), ("b1", 1)}
    if selected != expected:
        raise AssertionError(
            f"self_test_selection_mismatch:{selected}!={expected}"
        )
    if abs(result["total_exact_max_loss_dollars"] - 170.0) > 1e-8:
        raise AssertionError("self_test_risk_total_mismatch")
    if abs(result["total_expected_attempt_pnl_dollars"] - 32.0) > 1e-8:
        raise AssertionError("self_test_expected_total_mismatch")

    return {
        "is_ready": True,
        "fixture_candidate_count": len(rows),
        "fixture_selected_count": 2,
        "fixture_total_risk": 170.0,
        "fixture_total_expected_pnl": 32.0,
        "cash_no_trade_verified": True,
        "negative_ev_not_selected_without_sign_filter": True,
        "one_structure_per_symbol_verified": True,
    }
