from __future__ import annotations

# _RICH_OPTION_REPLAY_IV_ZERO_LOSS_DIAGNOSTIC_V1

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay-summary", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    summary = read_json(args.replay_summary.resolve())
    rows_path = Path(summary["paths"]["rows"]).resolve()
    exact_rows_path = Path(summary["paths"]["temporary_exact_rows"]).resolve()

    for path in (rows_path, exact_rows_path):
        if not path.is_file():
            raise FileNotFoundError(path)

    mismatch_sets = {
        "iv_level": set(),
        "iv_rank_percentile": set(),
        "iv_expansion_contraction": set(),
        "volatility_risk_premium": set(),
    }
    expansion_sample_limited = set()

    with rows_path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if not line.strip():
                continue

            row = json.loads(line)
            key = (row["symbol"], row["decision_date"])
            contract = row["capability_contract"]
            availability = row["availability"]
            features = row["features"]

            checks = {
                "iv_level": availability["average_implied_volatility"] == "available",
                "iv_rank_percentile": availability["iv_rank_percentile_20"] == "available",
                "iv_expansion_contraction": availability["iv_change_1"] == "available",
                "volatility_risk_premium": availability["implied_realized_spread"] == "available",
            }

            for capability, ready in checks.items():
                if bool(contract.get(capability)) and not ready:
                    mismatch_sets[capability].add(key)

            if (
                bool(contract.get("iv_expansion_contraction"))
                and features.get("iv_expansion_state") == "sample_limited"
                and availability.get("iv_expansion_state") == "constrained"
            ):
                expansion_sample_limited.add(key)

    zero_stats = defaultdict(lambda: Counter())
    target_keys = set(mismatch_sets["iv_level"])

    with exact_rows_path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if not line.strip():
                continue

            row = json.loads(line)
            key = (
                clean(row.get("underlying_symbol")).upper(),
                clean(row.get("quote_date"))[:10],
            )

            if key not in target_keys:
                continue

            value = row.get("implied_volatility")
            zero_stats[key]["contract_rows"] += 1

            if value is not None:
                zero_stats[key]["iv_present_rows"] += 1

                try:
                    number = float(value)
                except (TypeError, ValueError):
                    continue

                if number == 0.0:
                    zero_stats[key]["iv_zero_rows"] += 1
                else:
                    zero_stats[key]["iv_nonzero_rows"] += 1

    identical_22 = (
        len(mismatch_sets["iv_level"]) == 22
        and mismatch_sets["iv_level"]
        == mismatch_sets["iv_rank_percentile"]
        == mismatch_sets["volatility_risk_premium"]
    )
    all_22_exactly_zero = (
        len(zero_stats) == 22
        and all(
            stats["iv_present_rows"] > 0
            and stats["iv_nonzero_rows"] == 0
            and stats["iv_zero_rows"] == stats["iv_present_rows"]
            for stats in zero_stats.values()
        )
    )
    expansion_extra = (
        mismatch_sets["iv_expansion_contraction"]
        - mismatch_sets["iv_level"]
    )
    expansion_extra_sample_limited = (
        len(expansion_extra) == 17
        and expansion_extra.issubset(expansion_sample_limited)
    )

    blockers = []

    if not identical_22:
        blockers.append("iv_zero_mismatch_sets_not_identical_22")
    if not all_22_exactly_zero:
        blockers.append("iv_level_mismatch_rows_not_all_zero_iv")
    if not expansion_extra_sample_limited:
        blockers.append("expansion_extra_17_not_sample_limited")

    result = {
        "artifact_type": "signalforge_rich_option_replay_iv_zero_loss_diagnostic",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "mismatch_counts": {
            capability: len(keys)
            for capability, keys in mismatch_sets.items()
        },
        "identical_zero_iv_key_count": len(
            mismatch_sets["iv_level"]
        ),
        "all_zero_iv_contract_rows_confirmed": all_22_exactly_zero,
        "expansion_extra_sample_limited_key_count": len(expansion_extra),
        "diagnosis": (
            "Python truthiness fallback discarded implied_volatility=0.0; "
            "the additional 17 IV-expansion rows had valid capability inputs "
            "but an undefined percentage change and correctly produced a "
            "sample_limited state."
        ),
        "recommended_fix": (
            "preserve numeric zero with first-not-none semantics; validate "
            "IV expansion by present iv_expansion_state rather than requiring "
            "iv_change_1 to be numeric"
        ),
    }

    write_json(args.output.resolve(), result)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
