"""Core execution translation rulebook for historical replay and current decisions.

This module owns execution-rule translation. Backtesting and daily workflows should
call this module rather than recreate strategy entry, exit, defense, and sizing logic.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .capacity_policy import (
    HYBRID_BALANCED_EXECUTION_CAPACITY_POLICY,
    STRICT_BINARY_EXECUTION_CAPACITY_POLICY,
    apply_execution_capacity_policy,
    entry_max_loss_per_contract,
    normalize_execution_capacity_policy,
)


HISTORICAL_REPLAY_MODE = "historical_replay"
CURRENT_DECISION_MODE = "current_decision"
VALID_EXECUTION_TRANSLATION_MODES = (
    HISTORICAL_REPLAY_MODE,
    CURRENT_DECISION_MODE,
)

CONTRACT_MULTIPLIER = 100.0
DEFAULT_BASE_STRATEGY_MAP_PATH = Path(
    "config/options_execution/base_strategy_execution_map_v1.json"
)

SYSTEM_BLOCKER_PREFIXES = (
    "invalid_",
    "missing_base_strategy_",
    "missing_resolved_execution_rule",
    "duplicate_resolved_execution_rule",
    "current_mode_realized_outcome_present",
    "position_sizing_summary_not_ready",
    "position_sizing_mode_mismatch",
)

STRATEGY_ALIASES = {
    "bull_call_spread": "bull_call_debit_spread",
    "call_debit_spread": "bull_call_debit_spread",
    "bear_put_spread": "bear_put_debit_spread",
    "put_debit_spread": "bear_put_debit_spread",
    "put_credit": "put_credit_spread",
    "call_credit": "call_credit_spread",
    "condor": "iron_condor",
    "iron_fly": "iron_butterfly",
    "short_iron_butterfly": "iron_butterfly",
    "butterfly": "iron_butterfly",
    "calendar": "calendar_spread",
    "diagonal": "diagonal_spread",
}

EXPECTED_LEG_COUNTS = {
    "long_call": 1,
    "long_put": 1,
    "bull_call_debit_spread": 2,
    "bear_put_debit_spread": 2,
    "put_credit_spread": 2,
    "call_credit_spread": 2,
    "iron_condor": 4,
    "iron_butterfly": 4,
    "calendar_spread": 2,
    "diagonal_spread": 2,
}

DEBIT_STRATEGIES = {
    "long_call",
    "long_put",
    "bull_call_debit_spread",
    "bear_put_debit_spread",
    "calendar_spread",
    "diagonal_spread",
}

CREDIT_STRATEGIES = {
    "put_credit_spread",
    "call_credit_spread",
    "iron_condor",
    "iron_butterfly",
}

CURRENT_OUTCOME_FIELDS = (
    "realized_return",
    "realized_pnl_dollars",
    "selected_strategy_adjusted_return",
    "equity_after_trade",
    "outcome_date",
    "selected_outcome_availability_date",
)


@dataclass(frozen=True)
class ExecutionTranslationResult:
    rows: list[dict[str, Any]]
    summary: dict[str, Any]
    rulebook: dict[str, Any]


def read_json(path: str | Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            value = json.loads(stripped)
            if not isinstance(value, dict):
                raise ValueError(f"Expected object at {path}:{line_number}")
            rows.append(value)
    return rows


def write_json(path: str | Path, value: Mapping[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(dict(value), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def write_jsonl(path: str | Path, rows: Iterable[Mapping[str, Any]]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), sort_keys=True) + "\n")


def _as_float(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _as_int(value: Any) -> int | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = int(float(value))
    except (TypeError, ValueError):
        return None
    return parsed


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if item not in (None, "")]
    return [str(value)]


def _first_present(row: Mapping[str, Any], fields: Sequence[str]) -> Any:
    for field in fields:
        value = row.get(field)
        if value not in (None, "", [], {}):
            return value
    return None


def _nested_sources(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    sources: list[Mapping[str, Any]] = [row]
    for key in (
        "source_row",
        "source_candidate",
        "source_sequence_row",
        "selected_candidate",
        "candidate",
    ):
        value = row.get(key)
        if isinstance(value, Mapping):
            sources.append(value)
    return sources


def _find_in_sources(row: Mapping[str, Any], fields: Sequence[str]) -> Any:
    for source in _nested_sources(row):
        value = _first_present(source, fields)
        if value not in (None, "", [], {}):
            return value
    return None


def _normalize_mode(mode: str) -> str:
    normalized = str(mode or "").strip().lower()
    if normalized not in VALID_EXECUTION_TRANSLATION_MODES:
        raise ValueError(
            f"Unsupported execution translation mode: {mode!r}; "
            f"expected one of {VALID_EXECUTION_TRANSLATION_MODES}"
        )
    return normalized


def _normalize_strategy(value: Any, alias_map: Mapping[str, str] | None = None) -> str:
    strategy = str(value or "").strip().lower()
    aliases = dict(STRATEGY_ALIASES)
    if alias_map:
        aliases.update({str(k).lower(): str(v).lower() for k, v in alias_map.items()})
    return aliases.get(strategy, strategy)


def _symbol(row: Mapping[str, Any]) -> str:
    return str(
        _find_in_sources(
            row,
            ("symbol", "underlying_symbol", "asset_symbol", "market_symbol", "ticker"),
        )
        or ""
    ).strip().upper()


def _decision_date(row: Mapping[str, Any]) -> str:
    return str(
        _find_in_sources(
            row,
            ("decision_date", "quote_date", "asof_quote_date", "trade_date", "date"),
        )
        or ""
    ).strip()[:10]


def _strategy(row: Mapping[str, Any], alias_map: Mapping[str, str]) -> str:
    return _normalize_strategy(
        _find_in_sources(
            row,
            (
                "selected_strategy",
                "selected_strategy_name",
                "strategy_name",
                "strategy",
                "candidate_strategy",
            ),
        ),
        alias_map,
    )


def _resolved_rule_key(row: Mapping[str, Any], alias_map: Mapping[str, str]) -> tuple[str, str, str]:
    return _symbol(row), _decision_date(row), _strategy(row, alias_map)


def _validate_base_strategy_map(base_strategy_map: Mapping[str, Any]) -> dict[str, Any]:
    blockers: list[str] = []
    warnings: list[str] = []
    strategies = base_strategy_map.get("strategies")
    if not isinstance(strategies, list) or not strategies:
        blockers.append("invalid_base_strategy_map_strategies")
        strategies = []

    required = {
        "strategy",
        "enabled",
        "entry",
        "liquidity",
        "greeks",
        "risk",
        "entry_price",
        "exit",
        "defense",
        "skip_conditions",
    }
    seen: set[str] = set()
    enabled_count = 0
    for index, raw in enumerate(strategies):
        if not isinstance(raw, Mapping):
            blockers.append(f"invalid_base_strategy_row_{index}")
            continue
        strategy = str(raw.get("strategy") or "").strip()
        if not strategy:
            blockers.append(f"missing_base_strategy_name_{index}")
            continue
        if strategy in seen:
            blockers.append(f"duplicate_base_strategy_{strategy}")
        seen.add(strategy)
        if raw.get("enabled") is True:
            enabled_count += 1
        for field in sorted(required - set(raw)):
            blockers.append(f"missing_base_strategy_field:{strategy}:{field}")
        if not raw.get("exit"):
            blockers.append(f"missing_base_strategy_exit_rules:{strategy}")
        if not raw.get("defense"):
            blockers.append(f"missing_base_strategy_defense_rules:{strategy}")

    configured_names = base_strategy_map.get("system_strategy_names")
    if isinstance(configured_names, list):
        missing = sorted(set(map(str, configured_names)) - seen)
        if missing:
            blockers.append("missing_system_strategy_names:" + ",".join(missing))

    return {
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "strategy_count": len(seen),
        "enabled_strategy_count": enabled_count,
    }


def _strategy_index(
    base_strategy_map: Mapping[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    by_name: dict[str, dict[str, Any]] = {}
    aliases: dict[str, str] = dict(STRATEGY_ALIASES)
    for raw in base_strategy_map.get("strategies", []):
        if not isinstance(raw, Mapping):
            continue
        row = dict(raw)
        name = str(row.get("strategy") or "").strip().lower()
        if not name:
            continue
        by_name[name] = row
        for alias in _as_list(row.get("aliases")):
            aliases[alias.lower()] = name
    return by_name, aliases


def build_execution_translation_rulebook(
    base_strategy_map: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the static execution rulebook owned by the core engine."""

    validation = _validate_base_strategy_map(base_strategy_map)
    strategies: list[dict[str, Any]] = []
    close_mapped = 0
    defense_mapped = 0
    enabled_count = 0

    for raw in base_strategy_map.get("strategies", []):
        if not isinstance(raw, Mapping):
            continue
        row = dict(raw)
        strategy = str(row.get("strategy") or "").strip()
        if row.get("enabled") is True:
            enabled_count += 1
        if isinstance(row.get("exit"), Mapping) and row.get("exit"):
            close_mapped += 1
        if isinstance(row.get("defense"), Mapping) and row.get("defense"):
            defense_mapped += 1

        strategies.append(
            {
                "strategy": strategy,
                "enabled": bool(row.get("enabled")),
                "directional_bias": row.get("directional_bias"),
                "position_type": row.get("position_type"),
                "entry_rules": dict(row.get("entry") or {}),
                "liquidity_rules": dict(row.get("liquidity") or {}),
                "greek_rules": dict(row.get("greeks") or {}),
                "risk_rules": dict(row.get("risk") or {}),
                "entry_price_rules": dict(row.get("entry_price") or {}),
                "close_rules": dict(row.get("exit") or {}),
                "defense_rules": dict(row.get("defense") or {}),
                "skip_conditions": list(row.get("skip_conditions") or []),
                "aliases": list(row.get("aliases") or []),
            }
        )

    strategy_count = len(strategies)
    broker_warnings = [
        "paper_orders_require_manual_approval",
        "broker_native_combo_order_translation_not_validated",
        "live_close_and_defense_order_lifecycle_not_validated",
    ]

    return {
        "adapter_type": "portfolio_execution_translation_rulebook_builder",
        "artifact_type": "signalforge_portfolio_execution_translation_rulebook",
        "contract": "portfolio_execution_translation_rulebook",
        "schema_version": "signalforge_execution_translation_rulebook.v1",
        "base_strategy_map_version": base_strategy_map.get("version"),
        "is_ready": validation["is_ready"],
        "blocker_count": validation["blocker_count"],
        "blockers": validation["blockers"],
        "warning_count": validation["warning_count"] + len(broker_warnings),
        "warnings": validation["warnings"] + broker_warnings,
        "strategy_count": strategy_count,
        "enabled_strategy_count": enabled_count,
        "close_rule_mapped_strategy_count": close_mapped,
        "defense_rule_mapped_strategy_count": defense_mapped,
        "broker_capability_warning_count": len(broker_warnings),
        "broker_capability_warnings": broker_warnings,
        "execution_gap_resolution": {
            "open_rules_available": strategy_count > 0,
            "close_rules_available": close_mapped == strategy_count and strategy_count > 0,
            "defense_rules_available": defense_mapped == strategy_count and strategy_count > 0,
            "unmapped_exit_logic_resolved_for_mapped_strategies": (
                close_mapped == strategy_count and defense_mapped == strategy_count and strategy_count > 0
            ),
            "paper_trade_supported": validation["is_ready"],
            "live_trade_supported": False,
        },
        "requires_manual_approval": True,
        "paper_trade_supported": validation["is_ready"],
        "live_trade_supported": False,
        "strategies": strategies,
        "explicit_exclusions": [
            "automatic_order_submission",
            "live_broker_routing",
            "automatic_maintenance_actions",
            "automatic_defense_actions",
            "fill_reconciliation",
        ],
    }


def _normalize_leg(raw: Mapping[str, Any]) -> dict[str, Any]:
    action = str(raw.get("action") or raw.get("side") or "").strip().upper()
    if action in {"BOT", "BUY_TO_OPEN", "BTO"}:
        action = "BUY"
    elif action in {"SLD", "SELL_TO_OPEN", "STO"}:
        action = "SELL"

    right = str(raw.get("option_right") or raw.get("right") or "").strip().lower()
    if right in {"c", "call"}:
        right = "call"
    elif right in {"p", "put"}:
        right = "put"

    return {
        "role": raw.get("role"),
        "action": action,
        "quantity": _as_int(raw.get("quantity")) or 1,
        "option_symbol": raw.get("option_symbol") or raw.get("symbol"),
        "option_right": right or None,
        "expiration": str(raw.get("expiration") or "")[:10] or None,
        "dte": _as_int(raw.get("dte")),
        "strike": _as_float(raw.get("strike")),
        "bid": _as_float(raw.get("bid")),
        "ask": _as_float(raw.get("ask")),
        "mid_price": _as_float(raw.get("mid_price") or raw.get("mid")),
        "delta": _as_float(raw.get("delta")),
        "gamma": _as_float(raw.get("gamma")),
        "theta": _as_float(raw.get("theta")),
        "vega": _as_float(raw.get("vega")),
        "open_interest": _as_int(raw.get("open_interest")),
        "volume": _as_int(raw.get("volume")),
        "spread_pct": _as_float(
            raw.get("spread_pct")
            if raw.get("spread_pct") is not None
            else raw.get("bid_ask_spread_pct")
        ),
    }


def _selected_legs(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    value = _find_in_sources(
        row,
        ("selected_legs", "entry_legs", "selected_entry_legs", "option_legs"),
    )
    if not isinstance(value, list):
        return []
    return [_normalize_leg(item) for item in value if isinstance(item, Mapping)]


def _signed_price(legs: Sequence[Mapping[str, Any]], field_by_action: Mapping[str, str]) -> float | None:
    total = 0.0
    for leg in legs:
        action = str(leg.get("action") or "").upper()
        field = field_by_action.get(action)
        if field is None:
            return None
        price = _as_float(leg.get(field))
        quantity = _as_int(leg.get("quantity")) or 1
        if price is None:
            return None
        total += price * quantity if action == "BUY" else -price * quantity
    return total


def _net_mid_debit(row: Mapping[str, Any], legs: Sequence[Mapping[str, Any]]) -> float | None:
    explicit = _as_float(_find_in_sources(row, ("entry_net_mid_debit", "net_mid_debit")))
    if explicit is not None:
        return explicit
    return _signed_price(legs, {"BUY": "mid_price", "SELL": "mid_price"})


def _net_natural_debit(legs: Sequence[Mapping[str, Any]]) -> float | None:
    return _signed_price(legs, {"BUY": "ask", "SELL": "bid"})


def _strategy_width(strategy: str, legs: Sequence[Mapping[str, Any]]) -> float | None:
    strikes = [
        _as_float(leg.get("strike"))
        for leg in legs
        if _as_float(leg.get("strike")) is not None
    ]
    if strategy in {
        "bull_call_debit_spread",
        "bear_put_debit_spread",
        "put_credit_spread",
        "call_credit_spread",
    }:
        return abs(max(strikes) - min(strikes)) if len(strikes) >= 2 else None

    if strategy in {"iron_condor", "iron_butterfly"}:
        widths: list[float] = []
        for right in ("put", "call"):
            side_strikes = [
                _as_float(leg.get("strike"))
                for leg in legs
                if leg.get("option_right") == right and _as_float(leg.get("strike")) is not None
            ]
            if len(side_strikes) >= 2:
                widths.append(abs(max(side_strikes) - min(side_strikes)))
        return max(widths) if widths else None

    return None


def _max_loss_per_contract(
    strategy: str,
    net_mid_debit: float | None,
    width: float | None,
) -> tuple[float | None, str]:
    if net_mid_debit is None:
        return None, "missing_entry_net_mid_price"

    if strategy in DEBIT_STRATEGIES:
        if net_mid_debit <= 0:
            return None, "invalid_debit_strategy_net_price"
        return net_mid_debit * CONTRACT_MULTIPLIER, "debit_paid"

    if strategy in CREDIT_STRATEGIES:
        credit = -net_mid_debit if net_mid_debit < 0 else None
        if credit is None or credit <= 0:
            return None, "invalid_credit_strategy_net_price"
        if width is None or width <= 0:
            return None, "missing_defined_risk_width"
        max_loss = (width - credit) * CONTRACT_MULTIPLIER
        if max_loss <= 0:
            return None, "invalid_credit_strategy_max_loss"
        return max_loss, "defined_risk_width_less_credit"

    return None, "unsupported_strategy_risk_model"


def _price_instruction(
    strategy: str,
    rule: Mapping[str, Any],
    resolved_rule: Mapping[str, Any],
    net_mid_debit: float | None,
    natural_debit: float | None,
    width: float | None,
) -> dict[str, Any]:
    entry_price = dict(rule.get("entry_price") or {})
    slippage = _as_float(entry_price.get("slippage_buffer_pct")) or 0.0
    price_kind: str | None = None
    limit_price: float | None = None
    mid_price: float | None = None
    natural_price: float | None = None

    entry_rules = dict(rule.get("entry") or {})
    max_debit_pct_of_width = _as_float(
        entry_rules.get("max_debit_pct_of_width")
    )
    maximum_debit_price = (
        width * max_debit_pct_of_width
        if (
            width is not None
            and width > 0
            and max_debit_pct_of_width is not None
        )
        else None
    )

    if strategy in DEBIT_STRATEGIES and net_mid_debit is not None and net_mid_debit > 0:
        price_kind = "net_debit"
        mid_price = net_mid_debit
        natural_price = natural_debit if natural_debit is not None and natural_debit > 0 else None
        buffered = mid_price * (1.0 + slippage)
        limit_price = (
            min(buffered, natural_price)
            if natural_price is not None
            else buffered
        )

        if maximum_debit_price is not None:
            limit_price = min(
                limit_price,
                maximum_debit_price,
            )
    elif strategy in CREDIT_STRATEGIES and net_mid_debit is not None and net_mid_debit < 0:
        price_kind = "net_credit"
        mid_price = -net_mid_debit
        natural_price = -natural_debit if natural_debit is not None and natural_debit < 0 else None
        buffered = mid_price * (1.0 - slippage)
        limit_price = max(buffered, natural_price) if natural_price is not None else buffered

    return {
        "order_type": "limit",
        "price_kind": price_kind,
        "entry_price_rule": entry_price.get("rule"),
        "fill_price_mode": resolved_rule.get("fill_price_mode"),
        "slippage_buffer_pct": slippage,
        "max_debit_pct_of_width": max_debit_pct_of_width,
        "maximum_debit_price": (
            round(maximum_debit_price, 6)
            if maximum_debit_price is not None
            else None
        ),
        "mid_price_within_max_debit": (
            mid_price <= maximum_debit_price
            if (
                mid_price is not None
                and maximum_debit_price is not None
            )
            else None
        ),
        "mid_price": round(mid_price, 6) if mid_price is not None else None,
        "natural_price": round(natural_price, 6) if natural_price is not None else None,
        "initial_limit_price": round(limit_price, 6) if limit_price is not None else None,
        "automatic_price_chasing_allowed": False,
    }


def _exit_instruction(
    strategy: str,
    rule: Mapping[str, Any],
    net_mid_debit: float | None,
    width: float | None,
) -> dict[str, Any]:
    close_rules = dict(rule.get("exit") or {})
    instruction: dict[str, Any] = {
        "close_rules": close_rules,
        "profit_target_price": None,
        "loss_stop_price": None,
        "dte_exit": close_rules.get("dte_exit"),
        "front_dte_exit": close_rules.get("front_dte_exit"),
        "automatic_close_allowed": False,
    }

    if net_mid_debit is None:
        return instruction

    if strategy in DEBIT_STRATEGIES and net_mid_debit > 0:
        if _as_float(close_rules.get("profit_take_pct_of_debit")) is not None:
            pct = float(close_rules["profit_take_pct_of_debit"])
            instruction["profit_target_price"] = round(net_mid_debit * (1.0 + pct), 6)
        elif _as_float(close_rules.get("profit_take_pct_of_max_profit")) is not None and width:
            pct = float(close_rules["profit_take_pct_of_max_profit"])
            max_profit = max(width - net_mid_debit, 0.0)
            instruction["profit_target_price"] = round(net_mid_debit + pct * max_profit, 6)

        if _as_float(close_rules.get("loss_stop_pct_of_debit")) is not None:
            pct = float(close_rules["loss_stop_pct_of_debit"])
            instruction["loss_stop_price"] = round(max(net_mid_debit * (1.0 - pct), 0.0), 6)

    elif strategy in CREDIT_STRATEGIES and net_mid_debit < 0:
        credit = -net_mid_debit
        if _as_float(close_rules.get("profit_take_pct_of_credit")) is not None:
            pct = float(close_rules["profit_take_pct_of_credit"])
            instruction["profit_target_price"] = round(max(credit * (1.0 - pct), 0.0), 6)
        if _as_float(close_rules.get("loss_stop_multiple_of_credit")) is not None:
            multiple = float(close_rules["loss_stop_multiple_of_credit"])
            instruction["loss_stop_price"] = round(credit * multiple, 6)

    return instruction


def _validate_selected_legs(
    *,
    strategy: str,
    legs: Sequence[Mapping[str, Any]],
    base_rule: Mapping[str, Any],
    resolved_rule: Mapping[str, Any],
    mode: str,
) -> tuple[list[str], list[str]]:
    blockers: list[str] = []
    warnings: list[str] = []
    expected = EXPECTED_LEG_COUNTS.get(strategy)
    if expected is not None and len(legs) != expected:
        blockers.append(f"selected_leg_count_mismatch:{len(legs)}:{expected}")

    liquidity = dict(base_rule.get("liquidity") or {})
    greek_rule = dict(base_rule.get("greeks") or {})
    max_base_spread = _as_float(liquidity.get("max_bid_ask_spread_pct"))
    max_overlay_spread = _as_float(resolved_rule.get("max_allowed_relative_spread"))
    spread_limits = [value for value in (max_base_spread, max_overlay_spread) if value is not None]
    max_spread = min(spread_limits) if spread_limits else None
    min_oi = _as_int(liquidity.get("min_open_interest"))
    min_volume = _as_int(liquidity.get("min_volume"))

    for index, leg in enumerate(legs):
        prefix = f"leg_{index + 1}"
        if leg.get("action") not in {"BUY", "SELL"}:
            blockers.append(f"{prefix}_invalid_action")
        if not leg.get("option_symbol"):
            blockers.append(f"{prefix}_missing_option_symbol")
        if _as_float(leg.get("strike")) is None:
            blockers.append(f"{prefix}_missing_strike")
        if not leg.get("expiration"):
            blockers.append(f"{prefix}_missing_expiration")

        if liquidity.get("require_bid_ask") is True:
            if _as_float(leg.get("bid")) is None or _as_float(leg.get("ask")) is None:
                blockers.append(f"{prefix}_missing_bid_ask")

        spread = _as_float(leg.get("spread_pct"))
        if max_spread is not None:
            if spread is None:
                blockers.append(f"{prefix}_missing_spread_pct")
            elif spread > max_spread:
                blockers.append(f"{prefix}_spread_above_limit")

        oi = _as_int(leg.get("open_interest"))
        if min_oi is not None:
            if oi is None:
                warnings.append(f"{prefix}_open_interest_missing")
            elif oi < min_oi:
                blockers.append(f"{prefix}_open_interest_below_minimum")

        volume = _as_int(leg.get("volume"))
        if min_volume is not None:
            if volume is None:
                warnings.append(f"{prefix}_volume_missing")
            elif volume < min_volume:
                blockers.append(f"{prefix}_volume_below_minimum")

        if greek_rule.get("required_for_entry") is True and _as_float(leg.get("delta")) is None:
            policy = str(greek_rule.get("missing_greeks_policy") or "")
            if mode == HISTORICAL_REPLAY_MODE and policy == "reject_contract_or_use_proxy_backtest_only":
                warnings.append(f"{prefix}_missing_delta_proxy_backtest_only")
            else:
                blockers.append(f"{prefix}_missing_required_delta")

    return sorted(set(blockers)), sorted(set(warnings))


def _resolved_state(
    resolved_rule: Mapping[str, Any],
    mode: str,
) -> tuple[str, list[str], list[str]]:
    state = str(resolved_rule.get("final_execution_state") or "unknown").strip().lower()
    blockers = _as_list(resolved_rule.get("blockers") or resolved_rule.get("execution_blockers"))
    warnings = _as_list(resolved_rule.get("warnings") or resolved_rule.get("execution_warnings"))

    if state == "block":
        blockers.append("resolved_execution_rule_blocked")
    elif state == "manual_review":
        if mode == HISTORICAL_REPLAY_MODE:
            blockers.append("manual_review_not_historical_replay_qualified")
        else:
            warnings.append("resolved_execution_rule_requires_manual_review")
    elif state not in {"allowed", "conditional"}:
        blockers.append(f"unsupported_resolved_execution_state:{state}")
    elif state == "conditional":
        warnings.append("resolved_execution_rule_conditional")

    if mode == HISTORICAL_REPLAY_MODE and not bool(
        resolved_rule.get("can_backtest_new_entry", state in {"allowed", "conditional"})
    ):
        blockers.append("resolved_execution_rule_not_backtest_qualified")

    return state, sorted(set(blockers)), sorted(set(warnings))


def _current_outcome_leakage(row: Mapping[str, Any]) -> list[str]:
    flags: list[str] = []
    for source in _nested_sources(row):
        for field in CURRENT_OUTCOME_FIELDS:
            if source.get(field) not in (None, "", [], {}):
                flags.append(f"current_mode_realized_outcome_present:{field}")
    return sorted(set(flags))


def _is_system_blocker(reason: str) -> bool:
    return reason.startswith(SYSTEM_BLOCKER_PREFIXES)


def _translate_row(
    *,
    row: Mapping[str, Any],
    mode: str,
    base_rules: Mapping[str, Mapping[str, Any]],
    aliases: Mapping[str, str],
    resolved_rules: Mapping[tuple[str, str, str], Mapping[str, Any]],
    index: int,
    execution_capacity_policy: str | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    symbol = _symbol(row)
    date = _decision_date(row)
    strategy = _strategy(row, aliases)
    key = (symbol, date, strategy)
    base_rule = base_rules.get(strategy)
    resolved_rule = resolved_rules.get(key)

    row_blockers: list[str] = []
    row_warnings: list[str] = []

    sizing_state = str(row.get("sizing_state") or "").strip().lower()
    if sizing_state and sizing_state != "sized":
        return {
            "execution_translation_id": f"execution_translation_{index:08d}",
            "decision_mode": mode,
            "translation_state": "skipped",
            "translation_blockers": [],
            "translation_warnings": [],
            "translation_skip_reasons": _as_list(row.get("sizing_skip_reasons")) or [
                "position_sizing_row_not_sized"
            ],
            "symbol": symbol or None,
            "decision_date": date or None,
            "strategy": strategy or None,
            "trade_key": row.get("trade_key"),
            "requires_manual_approval": True,
            "trade_authorization": "not_authorized_by_execution_translation",
        }

    if not symbol or not date or not strategy:
        row_blockers.append("invalid_execution_translation_key")

    if mode == CURRENT_DECISION_MODE:
        row_blockers.extend(_current_outcome_leakage(row))

    if base_rule is None:
        row_blockers.append(f"missing_base_strategy_rule:{strategy or 'unknown'}")
        base_rule = {}
    elif not bool(base_rule.get("enabled")):
        row_blockers.append("base_strategy_disabled")

    if resolved_rule is None:
        row_blockers.append("missing_resolved_execution_rule")
        resolved_rule = {}

    resolved_state, resolved_blockers, resolved_warnings = _resolved_state(resolved_rule, mode)
    row_blockers.extend(resolved_blockers)
    row_warnings.extend(resolved_warnings)

    legs = _selected_legs(row)
    leg_blockers, leg_warnings = _validate_selected_legs(
        strategy=strategy,
        legs=legs,
        base_rule=base_rule,
        resolved_rule=resolved_rule,
        mode=mode,
    )
    row_blockers.extend(leg_blockers)
    row_warnings.extend(leg_warnings)

    net_mid_debit = _net_mid_debit(row, legs)
    natural_debit = _net_natural_debit(legs)
    width = _strategy_width(strategy, legs)
    midpoint_max_loss_per_contract, midpoint_max_loss_method = _max_loss_per_contract(
        strategy,
        net_mid_debit,
        width,
    )
    if midpoint_max_loss_per_contract is None:
        row_blockers.append(midpoint_max_loss_method)

    price_instruction = _price_instruction(
        strategy,
        base_rule,
        resolved_rule,
        net_mid_debit,
        natural_debit,
        width,
    )
    max_loss_per_contract, max_loss_method = entry_max_loss_per_contract(
        price_kind=price_instruction.get("price_kind"),
        initial_limit_price=_as_float(price_instruction.get("initial_limit_price")),
        defined_risk_width=width,
    )
    if max_loss_per_contract is None:
        row_blockers.append(max_loss_method)

    entry_rules = dict(base_rule.get("entry") or {})
    max_debit_pct_of_width = _as_float(
        entry_rules.get("max_debit_pct_of_width")
    )

    if (
        strategy in DEBIT_STRATEGIES
        and max_debit_pct_of_width is not None
    ):
        if width is None or width <= 0:
            row_blockers.append(
                "missing_defined_risk_width_for_max_debit"
            )
        else:
            maximum_debit_price = (
                width * max_debit_pct_of_width
            )

            if (
                net_mid_debit is not None
                and net_mid_debit > maximum_debit_price + 1e-9
            ):
                row_blockers.append(
                    "entry_mid_debit_above_max_pct_of_width"
                )

    target_risk = _as_float(
        _find_in_sources(
            row,
            ("target_max_loss_dollars", "position_risk_dollars", "risk_budget_dollars"),
        )
    )
    account_equity = _as_float(_find_in_sources(row, ("current_account_equity", "account_equity")))
    risk_rule = dict(base_rule.get("risk") or {})
    multiplier = _as_float(risk_rule.get("position_size_multiplier"))
    if multiplier is None:
        multiplier = 1.0

    adjusted_budget = target_risk * multiplier if target_risk is not None else None
    max_risk_pct = _as_float(risk_rule.get("max_risk_per_trade_pct"))
    if adjusted_budget is not None and account_equity is not None and max_risk_pct is not None:
        adjusted_budget = min(adjusted_budget, account_equity * max_risk_pct * multiplier)

    base_contract_quantity: int | None = None
    quantity_state = "deferred"
    if mode == CURRENT_DECISION_MODE:
        if target_risk is None or target_risk <= 0:
            row_blockers.append("invalid_or_missing_target_max_loss_dollars")
        elif max_loss_per_contract is not None and max_loss_per_contract > 0 and adjusted_budget is not None:
            base_contract_quantity = math.floor(adjusted_budget / max_loss_per_contract)
            if base_contract_quantity < 1:
                row_blockers.append("risk_budget_below_one_contract")
                base_contract_quantity = 0
                quantity_state = "insufficient_risk_budget"
            else:
                quantity_state = "calculated_from_forward_risk_budget_at_initial_limit"
    else:
        existing_quantity = _as_int(
            _find_in_sources(row, ("contract_quantity", "contract_count", "fallback_contract_count"))
        )
        if existing_quantity is not None and existing_quantity > 0:
            base_contract_quantity = existing_quantity
            quantity_state = "preserved_from_historical_input"
        elif max_loss_per_contract is not None and adjusted_budget is not None and adjusted_budget > 0:
            calculated = math.floor(adjusted_budget / max_loss_per_contract)
            if calculated > 0:
                base_contract_quantity = calculated
                quantity_state = "derived_from_historical_risk_budget_at_initial_limit"
            else:
                base_contract_quantity = 0
                row_blockers.append("risk_budget_below_one_contract")
                quantity_state = "historical_quantity_not_available"
        else:
            base_contract_quantity = 0
            quantity_state = "historical_quantity_not_available"

    observed_blockers = sorted(set(str(reason) for reason in row_blockers if reason))
    capacity_evaluation = apply_execution_capacity_policy(
        base_contract_quantity=base_contract_quantity,
        legs=legs,
        blockers=observed_blockers,
        policy=execution_capacity_policy,
    )
    contract_quantity = int(capacity_evaluation["final_contract_quantity"])
    row_blockers = list(capacity_evaluation["effective_translation_blockers"])
    row_warnings = sorted(set(str(reason) for reason in row_warnings if reason))
    system_blockers = [reason for reason in row_blockers if _is_system_blocker(reason)]

    estimated_max_loss = (
        contract_quantity * max_loss_per_contract
        if contract_quantity > 0 and max_loss_per_contract is not None
        else None
    )

    if system_blockers:
        state = "blocked"
    elif row_blockers:
        state = "valid_no_trade"
    elif resolved_state == "manual_review":
        state = "paper_review_required"
    elif mode == CURRENT_DECISION_MODE:
        state = "current_execution_translation_ready"
    else:
        state = "historical_execution_translation_ready"

    exit_instruction = _exit_instruction(strategy, base_rule, net_mid_debit, width)

    return {
        "execution_translation_id": f"execution_translation_{index:08d}",
        "adapter_type": "portfolio_execution_translation_rulebook_builder",
        "artifact_type": "signalforge_portfolio_execution_translation_row",
        "contract": "portfolio_execution_translation_row",
        "schema_version": "signalforge_execution_translation_row.v1",
        "decision_mode": mode,
        "translation_state": state,
        "translation_blocker_count": len(row_blockers),
        "translation_blockers": row_blockers,
        "observed_execution_blocker_count": len(
            capacity_evaluation["observed_execution_blockers"]
        ),
        "observed_execution_blockers": capacity_evaluation[
            "observed_execution_blockers"
        ],
        "recoverable_execution_blockers": capacity_evaluation[
            "recoverable_execution_blockers"
        ],
        "hard_execution_blockers": capacity_evaluation[
            "hard_execution_blockers"
        ],
        "execution_capacity_policy": capacity_evaluation["policy"],
        "execution_policy_state": capacity_evaluation["execution_policy_state"],
        "execution_capacity_recovery_applied": capacity_evaluation["recovery_applied"],
        "execution_capacity_diagnostics": {
            "base_contract_quantity": capacity_evaluation["base_contract_quantity"],
            "final_contract_quantity": capacity_evaluation["final_contract_quantity"],
            "minimum_leg_volume": capacity_evaluation["minimum_leg_volume"],
            "minimum_leg_open_interest": capacity_evaluation[
                "minimum_leg_open_interest"
            ],
            "capacity_caps": capacity_evaluation["capacity_caps"],
            "limiting_capacity_sources": capacity_evaluation[
                "limiting_capacity_sources"
            ],
        },
        "system_blocker_count": len(system_blockers),
        "system_blockers": system_blockers,
        "translation_warning_count": len(row_warnings),
        "translation_warnings": row_warnings,
        "symbol": symbol or None,
        "decision_date": date or None,
        "strategy": strategy or None,
        "trade_key": row.get("trade_key"),
        "sequence_id": row.get("sequence_id"),
        "position_sizing_id": row.get("position_sizing_id"),
        "resolved_execution_state": resolved_state,
        "resolved_execution_rule_found": bool(resolved_rule),
        "entry_rules": entry_rules,
        "liquidity_rules": dict(base_rule.get("liquidity") or {}),
        "greek_rules": dict(base_rule.get("greeks") or {}),
        "risk_rules": risk_rule,
        "price_instruction": price_instruction,
        "selected_legs": legs,
        "selected_leg_count": len(legs),
        "entry_net_mid_debit": round(net_mid_debit, 6) if net_mid_debit is not None else None,
        "entry_net_mid_credit": (
            round(-net_mid_debit, 6) if net_mid_debit is not None and net_mid_debit < 0 else None
        ),
        "defined_risk_width": round(width, 6) if width is not None else None,
        "midpoint_max_loss_per_contract_dollars": (
            round(midpoint_max_loss_per_contract, 2)
            if midpoint_max_loss_per_contract is not None
            else None
        ),
        "midpoint_max_loss_calculation_method": midpoint_max_loss_method,
        "max_loss_per_contract_dollars": (
            round(max_loss_per_contract, 2) if max_loss_per_contract is not None else None
        ),
        "max_loss_calculation_method": max_loss_method,
        "entry_risk_price_basis": "configured_initial_limit",
        "source_target_max_loss_dollars": target_risk,
        "strategy_position_size_multiplier": multiplier,
        "strategy_adjusted_risk_budget_dollars": (
            round(adjusted_budget, 2) if adjusted_budget is not None else None
        ),
        "contract_quantity_before_capacity": base_contract_quantity,
        "contract_quantity": contract_quantity,
        "contract_quantity_state": (
            "capacity_limited_recovered_trade"
            if capacity_evaluation["recovery_applied"]
            else quantity_state
        ),
        "estimated_total_max_loss_dollars": (
            round(estimated_max_loss, 2) if estimated_max_loss is not None else None
        ),
        "close_instruction": exit_instruction,
        "defense_instruction": {
            "defense_rules": dict(base_rule.get("defense") or {}),
            "automatic_defense_allowed": False,
        },
        "skip_conditions": list(base_rule.get("skip_conditions") or []),
        "paper_trade_supported": state in {
            "current_execution_translation_ready",
            "paper_review_required",
        },
        "live_trade_supported": False,
        "requires_manual_approval": True,
        "order_submission_allowed": False,
        "trade_authorization": "not_authorized_by_execution_translation",
        "explicit_exclusions": [
            "automatic_order_submission",
            "broker_order_id_creation",
            "automatic_close_submission",
            "automatic_defense_submission",
            "fill_assumption",
        ],
    }


def build_portfolio_execution_translation_rulebook(
    *,
    position_sizing_rows: Sequence[Mapping[str, Any]],
    position_sizing_summary: Mapping[str, Any],
    resolved_execution_rule_rows: Sequence[Mapping[str, Any]],
    base_strategy_map: Mapping[str, Any],
    output_dir: str | Path,
    mode: str = HISTORICAL_REPLAY_MODE,
    execution_capacity_policy: str | Mapping[str, Any] | None = None,
) -> ExecutionTranslationResult:
    """Translate sized rows into execution instructions using one core rulebook."""

    mode = _normalize_mode(mode)
    normalized_capacity_policy = normalize_execution_capacity_policy(
        execution_capacity_policy
    )
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)

    rulebook = build_execution_translation_rulebook(base_strategy_map)
    base_rules, aliases = _strategy_index(base_strategy_map)

    system_blockers: list[str] = list(rulebook.get("blockers") or [])
    warnings: list[str] = list(rulebook.get("warnings") or [])

    summary_ready = bool(position_sizing_summary.get("is_ready", True))
    if not summary_ready:
        system_blockers.append("position_sizing_summary_not_ready")

    summary_mode = str(position_sizing_summary.get("decision_mode") or "").strip().lower()
    if summary_mode and summary_mode != mode:
        system_blockers.append(f"position_sizing_mode_mismatch:{summary_mode}:{mode}")

    resolved_by_key: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    duplicate_keys: list[tuple[str, str, str]] = []
    for resolved in resolved_execution_rule_rows:
        key = _resolved_rule_key(resolved, aliases)
        if key in resolved_by_key:
            duplicate_keys.append(key)
        resolved_by_key[key] = resolved
    if duplicate_keys:
        system_blockers.append("duplicate_resolved_execution_rule_keys")

    no_trade_input = not position_sizing_rows and str(
        position_sizing_summary.get("decision_state") or ""
    ).strip().lower() == "valid_no_trade"

    rows = [
        _translate_row(
            row=row,
            mode=mode,
            base_rules=base_rules,
            aliases=aliases,
            resolved_rules=resolved_by_key,
            index=index,
            execution_capacity_policy=normalized_capacity_policy,
        )
        for index, row in enumerate(position_sizing_rows, start=1)
    ]

    state_counts = Counter(str(row.get("translation_state") or "unknown") for row in rows)
    row_system_blockers = sorted(
        {
            reason
            for row in rows
            for reason in _as_list(row.get("system_blockers"))
        }
    )
    system_blockers.extend(row_system_blockers)
    system_blockers = sorted(set(system_blockers))

    translated_states = {
        "current_execution_translation_ready",
        "historical_execution_translation_ready",
    }
    translated_count = sum(state_counts[state] for state in translated_states)
    manual_review_count = state_counts["paper_review_required"]
    valid_no_trade_count = state_counts["valid_no_trade"]

    if system_blockers:
        decision_state = "blocked"
    elif translated_count:
        decision_state = (
            "current_execution_translation_ready"
            if mode == CURRENT_DECISION_MODE
            else "historical_execution_translation_ready"
        )
    elif manual_review_count:
        decision_state = "paper_review_required"
    elif no_trade_input or valid_no_trade_count or not rows:
        decision_state = "valid_no_trade"
    else:
        decision_state = "valid_no_trade"

    rows_path = target / "signalforge_portfolio_execution_translation_rows.jsonl"
    summary_path = target / "signalforge_portfolio_execution_translation_summary.json"
    rulebook_path = target / "signalforge_portfolio_execution_translation_rulebook.json"

    summary = {
        "adapter_type": "portfolio_execution_translation_rulebook_builder",
        "artifact_type": "signalforge_portfolio_execution_translation",
        "contract": "portfolio_execution_translation",
        "schema_version": "signalforge_execution_translation.v1",
        "decision_mode": mode,
        "decision_state": decision_state,
        "is_ready": not system_blockers,
        "blocker_count": len(system_blockers),
        "blockers": system_blockers,
        "warning_count": len(set(warnings)),
        "warnings": sorted(set(warnings)),
        "input_position_sizing_row_count": len(position_sizing_rows),
        "resolved_execution_rule_row_count": len(resolved_execution_rule_rows),
        "translated_row_count": translated_count,
        "paper_review_row_count": manual_review_count,
        "valid_no_trade_row_count": valid_no_trade_count,
        "blocked_row_count": state_counts["blocked"],
        "skipped_row_count": state_counts["skipped"],
        "execution_capacity_policy": normalized_capacity_policy,
        "execution_capacity_recovered_row_count": sum(
            1 for row in rows if row.get("execution_capacity_recovery_applied") is True
        ),
        "execution_policy_state_counts": dict(
            sorted(
                Counter(
                    str(row.get("execution_policy_state") or "unknown")
                    for row in rows
                ).items()
            )
        ),
        "translation_state_counts": dict(sorted(state_counts.items())),
        "rulebook_strategy_count": rulebook.get("strategy_count", 0),
        "close_rule_mapped_strategy_count": rulebook.get(
            "close_rule_mapped_strategy_count", 0
        ),
        "defense_rule_mapped_strategy_count": rulebook.get(
            "defense_rule_mapped_strategy_count", 0
        ),
        "execution_gap_resolution": rulebook.get("execution_gap_resolution", {}),
        "paper_trade_supported": bool(rulebook.get("paper_trade_supported")),
        "live_trade_supported": False,
        "requires_manual_approval": True,
        "order_submission_allowed": False,
        "outcome_fields_used_for_translation": [],
        "paths": {
            "rows_path": str(rows_path),
            "summary_path": str(summary_path),
            "rulebook_path": str(rulebook_path),
        },
        "explicit_exclusions": [
            "realized_outcome_dependent_translation",
            "automatic_order_submission",
            "live_broker_routing",
            "automatic_close_submission",
            "automatic_defense_submission",
        ],
    }

    write_jsonl(rows_path, rows)
    write_json(summary_path, summary)
    write_json(rulebook_path, rulebook)
    return ExecutionTranslationResult(rows=rows, summary=summary, rulebook=rulebook)


# Compatibility name used by the Stage 26 discovery/audit surface.
build_rulebook = build_execution_translation_rulebook
