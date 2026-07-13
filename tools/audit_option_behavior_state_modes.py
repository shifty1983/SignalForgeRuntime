from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from signalforge.backtesting.historical_behavior_row_normalizer import (
    build_historical_option_behavior_rows_from_jsonl,
)
from signalforge.backtesting.historical_strategy_family_eligibility_enrichment import (
    _enriched_options_item,
)
from signalforge.engines.options_behavior.option_behavior_state import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_signalforge_option_behavior_state,
    normalize_option_behavior_policy_item,
)


OUTPUT_ROOT = Path("artifacts/option_behavior_state_mode_audit")


def rows() -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for index in range(10):
        output.append(
            {
                "underlying_symbol": "SPY",
                "quote_date": "2026-07-10",
                "implied_volatility": 0.20,
                "spread_pct": 0.10,
                "volume": 10 + index,
                "open_interest": 100 + index,
                "realized_pnl": 1000,
            }
        )
    for index in range(3):
        output.append(
            {
                "underlying_symbol": "QQQ",
                "quote_date": "2026-07-10",
                "implied_volatility": 0.35,
                "spread_pct": 0.20,
                "volume": index,
                "open_interest": 20,
            }
        )
    output.append(
        {
            "underlying_symbol": "IWM",
            "quote_date": "2026-07-09",
            "implied_volatility": 0.50,
            "spread_pct": 0.40,
            "volume": 1,
            "open_interest": 1,
        }
    )
    return output


def main() -> int:
    source_rows = rows()
    historical = build_signalforge_option_behavior_state(
        source_rows,
        mode=HISTORICAL_REPLAY_MODE,
    )
    current = build_signalforge_option_behavior_state(
        source_rows,
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-10",
    )
    missing_date = build_signalforge_option_behavior_state(
        source_rows,
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-11",
    )

    mutated_rows = []
    for row in source_rows:
        item = dict(row)
        item["realized_pnl"] = -999999
        item["realized_return"] = 25
        item["outcome_state"] = "mutated"
        mutated_rows.append(item)
    current_mutated = build_signalforge_option_behavior_state(
        mutated_rows,
        mode=CURRENT_DECISION_MODE,
        decision_date="2026-07-10",
    )

    hist_index = {
        (item["date"], item["symbol"]): item
        for item in historical["option_behavior_items"]
    }
    current_index = {
        (item["date"], item["symbol"]): item
        for item in current["option_behavior_items"]
    }
    same_date_parity = all(
        item["option_behavior_state"] == hist_index[key]["option_behavior_state"]
        and item["options_behavior_state"] == hist_index[key]["options_behavior_state"]
        and item["premium_bias"] == hist_index[key]["premium_bias"]
        for key, item in current_index.items()
    )

    with TemporaryDirectory() as temporary_directory:
        source_path = Path(temporary_directory) / "options.jsonl"
        source_path.write_text(
            "".join(json.dumps(row) + "\n" for row in source_rows),
            encoding="utf-8",
        )
        legacy_rows = build_historical_option_behavior_rows_from_jsonl(source_path)

    bridge_source = {"option_behavior_state": "iv_high_moderate_liquidity"}
    direct_bridge = normalize_option_behavior_policy_item(
        bridge_source,
        symbol="SPY",
        source_date="2026-07-10",
        fallback_state=bridge_source["option_behavior_state"],
    )
    historical_bridge = _enriched_options_item(
        bridge_source,
        row={"decision_date": "2026-07-10"},
        symbol="SPY",
    )

    checks = {
        "historical_current_same_date_classification_parity": same_date_parity,
        "current_exact_date_only": set(current_index) == {
            ("2026-07-10", "QQQ"),
            ("2026-07-10", "SPY"),
        },
        "current_missing_exact_date_blocks_without_carry_forward": (
            missing_date["is_ready"] is False
            and "no_option_contract_rows_for_decision_date" in missing_date["blockers"]
            and not missing_date["option_behavior_items"]
        ),
        "current_outcome_fields_are_ignored": (
            current["option_behavior_items"] == current_mutated["option_behavior_items"]
        ),
        "historical_adapter_preserves_legacy_shape": bool(legacy_rows)
        and all(
            set(row) == {
                "date",
                "symbol",
                "option_behavior_state",
                "behavior_state",
                "iv_level",
                "liquidity_state",
                "average_implied_volatility",
                "average_spread_pct",
                "average_volume",
                "average_open_interest",
                "option_row_count",
                "source_state",
            }
            for row in legacy_rows
        ),
        "historical_policy_bridge_uses_core_owner": historical_bridge == direct_bridge,
        "low_iv_maps_to_long_premium": any(
            item["options_behavior_state"] == "long_premium_candidate"
            and item["premium_bias"] == "long_premium_bias"
            for item in current["option_behavior_items"]
        ),
        "moderate_iv_maps_to_neutral_defined_risk": any(
            item["options_behavior_state"] == "neutral_defined_risk_candidate"
            and item["premium_bias"] == "balanced_premium_bias"
            for item in current["option_behavior_items"]
        ),
        "higher_order_states_remain_explicitly_unprovided": all(
            item["gamma_concentration_state"] == "gamma_not_provided"
            and item["theta_sensitivity_state"] == "theta_not_provided"
            and item["iv_expansion_state"] == "iv_expansion_not_provided"
            and item["volatility_risk_premium_state"] == "vrp_not_provided"
            for item in current["option_behavior_items"]
        ),
        "manual_approval_preserved": current["requires_manual_approval"] is True,
        "no_order_authorization": current["order_intent"] is None,
    }

    blockers = [name for name, passed in checks.items() if not passed]
    report = {
        "adapter_type": "option_behavior_state_mode_auditor",
        "artifact_type": "signalforge_option_behavior_state_mode_audit",
        "contract": "option_behavior_state_historical_current_mode_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "historical_decision_state": historical["decision_state"],
        "current_decision_state": current["decision_state"],
        "current_decision_date": current["decision_date"],
        "current_symbol_count": current["summary"]["symbol_count"],
        "output_root": str(OUTPUT_ROOT),
    }

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    (OUTPUT_ROOT / "signalforge_option_behavior_state_mode_audit.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
