from __future__ import annotations

# _HISTORICAL_RICH_OPTION_BEHAVIOR_REPLAY_V1

import argparse
import bisect
import csv
import hashlib
import json
import math
import sqlite3
import statistics
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Optional, Sequence

from signalforge.engines.options_behavior.option_behavior_state import (
    build_signalforge_option_behavior_state,
)
from signalforge.engines.options_behavior.rich_option_behavior import (
    FEATURE_CAPABILITY_MAP,
    RICH_OPTION_FEATURES,
    build_signalforge_rich_option_behavior,
)


CAPABILITIES = (
    "iv_level",
    "iv_rank_percentile",
    "iv_expansion_contraction",
    "skew_behavior",
    "term_structure_behavior",
    "liquidity_state",
    "spread_width",
    "open_interest_behavior",
    "volume_behavior",
    "gamma_concentration",
    "delta_availability",
    "theta_sensitivity",
    "vega_sensitivity",
    "volatility_risk_premium",
)

CAPABILITY_FEATURES: dict[str, tuple[str, ...]] = {
    capability: tuple(
        feature
        for feature, mapped in FEATURE_CAPABILITY_MAP.items()
        if mapped == capability
    )
    for capability in CAPABILITIES
}

BASIC_FEATURE_CAPABILITY: dict[str, str] = {
    "average_implied_volatility": "iv_level",
    "median_implied_volatility": "iv_level",
    "atm_implied_volatility": "iv_level",
    "iv_level_state": "iv_level",
    "average_spread_pct": "spread_width",
    "median_spread_pct": "spread_width",
    "p90_spread_pct": "spread_width",
    "tight_spread_contract_rate": "spread_width",
    "liquidity_state": "liquidity_state",
    "spread_state": "liquidity_state",
    "average_open_interest": "open_interest_behavior",
    "median_open_interest": "open_interest_behavior",
    "total_open_interest": "open_interest_behavior",
    "average_volume": "volume_behavior",
    "median_volume": "volume_behavior",
    "total_volume": "volume_behavior",
    "average_abs_delta": "delta_availability",
    "delta_balance": "delta_availability",
}

CAPABILITY_PRIMARY_VALIDATION: dict[str, tuple[str, str]] = {
    "iv_level": ("average_implied_volatility", "available"),
    "iv_rank_percentile": ("iv_rank_percentile_20", "available"),
    "iv_expansion_contraction": ("iv_expansion_state", "present"),
    "skew_behavior": ("skew_contract_count", "available"),
    "term_structure_behavior": ("term_expiration_count", "available"),
    "liquidity_state": ("liquidity_state", "available"),
    "spread_width": ("average_spread_pct", "available"),
    "open_interest_behavior": ("total_open_interest", "available"),
    "volume_behavior": ("total_volume", "available"),
    "gamma_concentration": ("gamma_oi_total", "available"),
    "delta_availability": ("average_abs_delta", "available"),
    "theta_sensitivity": ("theta_abs_oi_weighted", "available"),
    "vega_sensitivity": ("vega_abs_oi_weighted", "available"),
    "volatility_risk_premium": ("implied_realized_spread", "available"),
}


def build_capability_validation_rows(
    *,
    field_available: Mapping[str, int],
    field_constrained: Mapping[str, int],
    expected_counts: Mapping[str, int],
    contract_true_counts: Mapping[str, int],
    false_contract_present_violations: Mapping[str, int],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    for capability in CAPABILITIES:
        primary_feature, required_state = (
            CAPABILITY_PRIMARY_VALIDATION[capability]
        )
        expected = int(expected_counts.get(capability, 0))
        contract_true = int(contract_true_counts.get(capability, 0))
        available = int(field_available.get(primary_feature, 0))
        constrained = int(field_constrained.get(primary_feature, 0))
        primary_observed = (
            available + constrained
            if required_state == "present"
            else available
        )
        false_present = int(
            false_contract_present_violations.get(capability, 0)
        )

        rows.append(
            {
                "capability": capability,
                "primary_feature": primary_feature,
                "required_state": required_state,
                "expected_ready_rows": expected,
                "capability_contract_true_rows": contract_true,
                "primary_available_rows": available,
                "primary_constrained_rows": constrained,
                "primary_observed_rows": primary_observed,
                "false_contract_present_violation_rows": false_present,
                "contract_count_matches_expected": contract_true == expected,
                "primary_count_matches_expected": primary_observed == expected,
                "false_contract_violations_zero": false_present == 0,
                "is_valid": (
                    contract_true == expected
                    and primary_observed == expected
                    and false_present == 0
                ),
                "validation_policy": (
                    "exact_contract_count_primary_output_exact_"
                    "false_contract_outputs_missing"
                ),
            }
        )

    return rows


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def number(value: Any) -> Optional[float]:
    if value is None:
        return None

    try:
        result = float(value)
    except (TypeError, ValueError):
        return None

    return result if math.isfinite(result) else None


def bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value

    return clean(value).lower() in {"1", "true", "yes", "ready"}


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))

    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")

    return value


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
    ) as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue

            value = json.loads(line)

            if not isinstance(value, dict):
                raise ValueError(
                    f"Expected object at {path}:{line_number}"
                )

            yield value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
    fields: Sequence[str],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=list(fields),
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def decision_key(row: Mapping[str, Any]) -> tuple[str, str]:
    return (
        clean(row.get("symbol")).upper(),
        clean(row.get("decision_date"))[:10],
    )


def normalize_contract(raw: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "underlying_symbol": clean(
            raw.get("underlying_symbol")
            or raw.get("symbol")
        ).upper(),
        "quote_date": clean(
            raw.get("quote_date")
            or raw.get("date")
        )[:10],
        "expiration": clean(
            raw.get("expiration")
            or raw.get("expiration_date")
        )[:10],
        "strike": number(raw.get("strike")),
        "option_right": clean(
            raw.get("right")
            or raw.get("option_right")
        ).lower(),
        "bid": number(raw.get("bid")),
        "ask": number(raw.get("ask")),
        "implied_volatility": number(
            raw.get("implied_volatility")
        ),
        "delta": number(raw.get("delta")),
        "gamma": number(raw.get("gamma")),
        "theta": number(raw.get("theta")),
        "vega": number(raw.get("vega")),
        "open_interest": number(
            raw.get("open_interest")
        ),
        "volume": number(raw.get("volume")),
        "underlying_price": number(
            raw.get("underlying_price")
        ),
        "dte": number(raw.get("dte")),
        "moneyness": number(raw.get("moneyness")),
        "spread_pct": number(raw.get("spread_pct")),
        "mid_price": number(raw.get("mid_price")),
    }


def source_rows_with_hash(
    path: Path,
) -> Iterator[tuple[dict[str, Any], hashlib._Hash]]:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            digest.update(raw_line)

            if not raw_line.strip():
                continue

            value = json.loads(
                raw_line.decode("utf-8-sig")
            )

            if not isinstance(value, dict):
                raise ValueError(
                    f"Expected object at {path}:{line_number}"
                )

            yield value, digest


def daily_bucket() -> list[float]:
    # iv_sum, iv_count, atm_iv_sum, atm_iv_count,
    # spread_sum, spread_count, total_oi, total_volume,
    # theta_abs_oi_sum, theta_weight,
    # vega_abs_oi_sum, vega_weight
    return [0.0] * 12


def update_daily(
    bucket: list[float],
    row: Mapping[str, Any],
) -> None:
    iv = number(row.get("implied_volatility"))
    spread = number(row.get("spread_pct"))
    oi = max(number(row.get("open_interest")) or 0.0, 0.0)
    volume = max(number(row.get("volume")) or 0.0, 0.0)
    delta = number(row.get("delta"))
    moneyness = number(row.get("moneyness"))
    theta = number(row.get("theta"))
    vega = number(row.get("vega"))

    if iv is not None:
        bucket[0] += iv
        bucket[1] += 1.0

        is_atm = (
            (
                moneyness is not None
                and abs(moneyness - 1.0) <= 0.05
            )
            or (
                delta is not None
                and 0.35 <= abs(delta) <= 0.65
            )
        )

        if is_atm:
            bucket[2] += iv
            bucket[3] += 1.0

    if spread is not None:
        bucket[4] += spread
        bucket[5] += 1.0

    bucket[6] += oi
    bucket[7] += volume

    weight = oi + 1.0

    if theta is not None:
        bucket[8] += abs(theta) * weight
        bucket[9] += weight

    if vega is not None:
        bucket[10] += abs(vega) * weight
        bucket[11] += weight


def finalize_daily(
    date_value: str,
    bucket: Sequence[float],
) -> dict[str, Any]:
    reference_iv = (
        bucket[2] / bucket[3]
        if bucket[3] > 0
        else (
            bucket[0] / bucket[1]
            if bucket[1] > 0
            else None
        )
    )

    return {
        "date": date_value,
        "reference_iv": reference_iv,
        "average_spread_pct": (
            bucket[4] / bucket[5]
            if bucket[5] > 0
            else None
        ),
        "total_open_interest": bucket[6],
        "total_volume": bucket[7],
        "theta_abs_oi_weighted": (
            bucket[8] / bucket[9]
            if bucket[9] > 0
            else None
        ),
        "vega_abs_oi_weighted": (
            bucket[10] / bucket[11]
            if bucket[11] > 0
            else None
        ),
    }


def create_database(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path))
    connection.execute("PRAGMA journal_mode=OFF")
    connection.execute("PRAGMA synchronous=OFF")
    connection.execute("PRAGMA temp_store=MEMORY")
    connection.execute(
        """
        CREATE TABLE exact_contracts (
            symbol TEXT NOT NULL,
            quote_date TEXT NOT NULL,
            expiration TEXT,
            strike REAL,
            option_right TEXT,
            bid REAL,
            ask REAL,
            implied_volatility REAL,
            delta REAL,
            gamma REAL,
            theta REAL,
            vega REAL,
            open_interest REAL,
            volume REAL,
            underlying_price REAL,
            dte REAL,
            moneyness REAL,
            spread_pct REAL,
            mid_price REAL
        )
        """
    )
    return connection


def insert_tuple(
    row: Mapping[str, Any],
) -> tuple[Any, ...]:
    return (
        row["underlying_symbol"],
        row["quote_date"],
        row["expiration"],
        row["strike"],
        row["option_right"],
        row["bid"],
        row["ask"],
        row["implied_volatility"],
        row["delta"],
        row["gamma"],
        row["theta"],
        row["vega"],
        row["open_interest"],
        row["volume"],
        row["underlying_price"],
        row["dte"],
        row["moneyness"],
        row["spread_pct"],
        row["mid_price"],
    )


def row_from_sql(
    values: Sequence[Any],
) -> dict[str, Any]:
    fields = (
        "underlying_symbol",
        "quote_date",
        "expiration",
        "strike",
        "option_right",
        "bid",
        "ask",
        "implied_volatility",
        "delta",
        "gamma",
        "theta",
        "vega",
        "open_interest",
        "volume",
        "underlying_price",
        "dte",
        "moneyness",
        "spread_pct",
        "mid_price",
    )
    return dict(zip(fields, values))


def extract_core_items(
    artifact: Mapping[str, Any],
) -> list[dict[str, Any]]:
    for key in (
        "option_behavior_items",
        "options_behavior_items",
    ):
        value = artifact.get(key)

        if isinstance(value, list):
            return [
                item
                for item in value
                if isinstance(item, dict)
            ]

    return []


def core_item_key(
    row: Mapping[str, Any],
) -> tuple[str, str]:
    return (
        clean(row.get("symbol")).upper(),
        clean(
            row.get("decision_date")
            or row.get("date")
            or row.get("source_date")
            or row.get("as_of_date")
        )[:10],
    )


def missing_rich_record(
    symbol: str,
    decision_date: str,
) -> dict[str, Any]:
    return {
        "artifact_type": "signalforge_rich_option_behavior",
        "schema_version": "rich_option_behavior.v1",
        "is_ready": False,
        "status": "missing_exact_option_chain",
        "blocker_count": 0,
        "blockers": [],
        "symbol": symbol,
        "decision_date": decision_date,
        "features": {
            field: None for field in RICH_OPTION_FEATURES
        },
        "availability": {
            field: "missing" for field in RICH_OPTION_FEATURES
        },
        "availability_counts": {
            "available": 0,
            "constrained": 0,
            "missing": len(RICH_OPTION_FEATURES),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assembly-v2-summary", required=True, type=Path)
    parser.add_argument("--corrected-preflight-summary", required=True, type=Path)
    parser.add_argument("--option-data", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    assembly_summary_path = args.assembly_v2_summary.resolve()
    preflight_summary_path = args.corrected_preflight_summary.resolve()
    option_data_path = args.option_data.resolve()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    assembly_summary = read_json(assembly_summary_path)
    preflight_summary = read_json(preflight_summary_path)

    if not assembly_summary.get("is_ready"):
        raise ValueError("Feature-native assembly v2 is not ready.")

    if not preflight_summary.get("is_ready"):
        raise ValueError("Corrected rich-option preflight is not ready.")

    assembly_rows_path = Path(
        assembly_summary["paths"]["rows"]
    ).resolve()
    coverage_path = Path(
        preflight_summary["paths"]["decision_key_coverage"]
    ).resolve()

    decision_order: list[tuple[str, str]] = []
    realized_volatility: dict[tuple[str, str], Optional[float]] = {}

    for row in read_jsonl(assembly_rows_path):
        key = decision_key(row)
        decision_order.append(key)
        realized_volatility[key] = number(
            row.get("features", {})
            .get("asset", {})
            .get("short_realized_volatility")
        )

    decision_keys = set(decision_order)
    capability_contract: dict[
        tuple[str, str],
        dict[str, bool],
    ] = {}
    expected_exact_keys: set[tuple[str, str]] = set()

    with coverage_path.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as handle:
        for row in csv.DictReader(handle):
            key = (
                clean(row.get("symbol")).upper(),
                clean(row.get("decision_date"))[:10],
            )

            if row.get("source_state") == "exact_option_chain_available":
                expected_exact_keys.add(key)

            capability_contract[key] = {
                capability: bool_value(
                    row.get(f"{capability}_ready")
                )
                for capability in CAPABILITIES
            }

    database_path = output_dir / "rich_option_exact_contracts.sqlite"
    exact_rows_path = output_dir / "rich_option_exact_rows_for_core.jsonl"

    if database_path.exists():
        database_path.unlink()

    daily: dict[tuple[str, str], list[float]] = {}
    exact_source_row_count = 0
    source_row_count = 0
    source_digest = hashlib.sha256()
    insert_batch: list[tuple[Any, ...]] = []

    connection = create_database(database_path)

    with (
        option_data_path.open("rb") as source_handle,
        exact_rows_path.open("w", encoding="utf-8") as exact_handle,
    ):
        for line_number, raw_line in enumerate(source_handle, start=1):
            source_digest.update(raw_line)

            if not raw_line.strip():
                continue

            raw = json.loads(raw_line.decode("utf-8-sig"))

            if not isinstance(raw, dict):
                raise ValueError(
                    f"Expected object at {option_data_path}:{line_number}"
                )

            source_row_count += 1
            row = normalize_contract(raw)
            key = (
                row["underlying_symbol"],
                row["quote_date"],
            )

            bucket = daily.get(key)

            if bucket is None:
                bucket = daily_bucket()
                daily[key] = bucket

            update_daily(bucket, row)

            if key in decision_keys:
                exact_source_row_count += 1
                insert_batch.append(insert_tuple(row))
                exact_handle.write(
                    json.dumps(row, sort_keys=True, default=str) + "\n"
                )

                if len(insert_batch) >= 10000:
                    connection.executemany(
                        """
                        INSERT INTO exact_contracts VALUES (
                            ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
                        )
                        """,
                        insert_batch,
                    )
                    insert_batch.clear()

            if source_row_count % 500000 == 0:
                print(
                    json.dumps(
                        {
                            "progress_source_rows": source_row_count,
                            "exact_source_rows": exact_source_row_count,
                            "daily_symbol_date_count": len(daily),
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )

    if insert_batch:
        connection.executemany(
            """
            INSERT INTO exact_contracts VALUES (
                ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
            )
            """,
            insert_batch,
        )
        insert_batch.clear()

    connection.commit()
    connection.execute(
        "CREATE INDEX exact_contract_key_idx "
        "ON exact_contracts(symbol, quote_date)"
    )
    connection.commit()

    source_hash = source_digest.hexdigest()
    expected_source_hash = clean(
        preflight_summary.get("inputs", {}).get(
            "option_data_sha256"
        )
    ).lower()

    if source_hash.lower() != expected_source_hash:
        raise ValueError(
            "Option source hash differs from corrected preflight."
        )

    daily_history_by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for (symbol, date_value), bucket in daily.items():
        daily_history_by_symbol[symbol].append(
            finalize_daily(date_value, bucket)
        )

    daily_dates_by_symbol: dict[str, list[str]] = {}

    for symbol, rows in daily_history_by_symbol.items():
        rows.sort(key=lambda item: item["date"])
        daily_dates_by_symbol[symbol] = [
            item["date"] for item in rows
        ]

    print(
        json.dumps(
            {
                "phase": "core_coarse_state",
                "exact_source_rows": exact_source_row_count,
            },
            sort_keys=True,
        ),
        flush=True,
    )

    core_artifact = build_signalforge_option_behavior_state(
        read_jsonl(exact_rows_path),
        mode="historical_replay",
    )

    core_items = extract_core_items(core_artifact)
    core_index: dict[tuple[str, str], dict[str, Any]] = {}
    duplicate_core_key_count = 0

    for item in core_items:
        key = core_item_key(item)

        if key in core_index:
            duplicate_core_key_count += 1
        else:
            core_index[key] = item

    rich_index: dict[tuple[str, str], dict[str, Any]] = {}
    duplicate_rich_key_count = 0

    query = connection.execute(
        """
        SELECT
            symbol, quote_date, expiration, strike, option_right,
            bid, ask, implied_volatility, delta, gamma, theta,
            vega, open_interest, volume, underlying_price, dte,
            moneyness, spread_pct, mid_price
        FROM exact_contracts
        ORDER BY symbol, quote_date
        """
    )

    current_key: Optional[tuple[str, str]] = None
    current_rows: list[dict[str, Any]] = []

    def finalize_group(
        key: tuple[str, str],
        rows: list[dict[str, Any]],
    ) -> None:
        if key in rich_index:
            nonlocal duplicate_rich_key_count
            duplicate_rich_key_count += 1
            return

        symbol, decision_date = key
        history_rows = daily_history_by_symbol.get(symbol, [])
        history_dates = daily_dates_by_symbol.get(symbol, [])
        history_count = bisect.bisect_left(
            history_dates,
            decision_date,
        )
        prior_history = history_rows[max(0, history_count - 252):history_count]

        rich_index[key] = build_signalforge_rich_option_behavior(
            rows,
            prior_history=prior_history,
            asset_realized_volatility=realized_volatility.get(key),
            as_of_date=decision_date,
            capability_contract=capability_contract.get(key, {}),
            mode="historical_replay",
        )

    for values in query:
        row = row_from_sql(values)
        key = (
            row["underlying_symbol"],
            row["quote_date"],
        )

        if current_key is None:
            current_key = key

        if key != current_key:
            finalize_group(current_key, current_rows)
            current_key = key
            current_rows = []

        current_rows.append(row)

    if current_key is not None:
        finalize_group(current_key, current_rows)

    connection.close()

    rows_path = (
        output_dir
        / "signalforge_full_rich_option_behavior_historical_replay_rows.jsonl"
    )
    sample_path = (
        output_dir
        / "signalforge_full_rich_option_behavior_historical_replay_sample.jsonl"
    )
    coverage_output_path = (
        output_dir
        / "signalforge_full_rich_option_behavior_historical_replay_field_coverage.csv"
    )
    capability_output_path = (
        output_dir
        / "signalforge_full_rich_option_behavior_historical_replay_capability_validation.csv"
    )
    status_output_path = (
        output_dir
        / "signalforge_full_rich_option_behavior_historical_replay_status_summary.csv"
    )
    year_output_path = (
        output_dir
        / "signalforge_full_rich_option_behavior_historical_replay_year_summary.csv"
    )
    core_summary_path = (
        output_dir
        / "signalforge_full_rich_option_behavior_core_state_summary.json"
    )
    summary_path = (
        output_dir
        / "signalforge_full_rich_option_behavior_historical_replay_summary.json"
    )

    field_available: Counter[str] = Counter()
    field_constrained: Counter[str] = Counter()
    field_missing: Counter[str] = Counter()
    year_status: dict[str, Counter[str]] = defaultdict(Counter)
    status_counts: Counter[str] = Counter()
    output_keys: set[tuple[str, str]] = set()
    duplicate_output_key_count = 0
    future_quote_violation_count = 0
    feature_capability_available_counts: Counter[str] = Counter()
    capability_contract_true_counts: Counter[str] = Counter()
    false_contract_present_violations: Counter[str] = Counter()
    sample_rows: list[dict[str, Any]] = []

    with rows_path.open("w", encoding="utf-8") as output_handle:
        for output_index, key in enumerate(decision_order):
            symbol, decision_date = key
            rich = rich_index.get(key)

            if rich is None:
                rich = missing_rich_record(symbol, decision_date)

            if key in output_keys:
                duplicate_output_key_count += 1

            output_keys.add(key)
            core = core_index.get(key)

            row = {
                "artifact_type": (
                    "signalforge_full_rich_option_behavior_historical_replay_row"
                ),
                "schema_version": (
                    "full_rich_option_behavior_historical_replay.v1"
                ),
                "row_id": f"{symbol}|{decision_date}",
                "symbol": symbol,
                "decision_date": decision_date,
                "status": rich["status"],
                "is_ready": rich["is_ready"],
                "features": rich["features"],
                "availability": rich["availability"],
                "availability_counts": rich.get(
                    "availability_counts"
                ),
                "core_option_behavior_state": core,
                "capability_contract": capability_contract.get(
                    key,
                    {capability: False for capability in CAPABILITIES},
                ),
                "lineage": {
                    "option_source_sha256": source_hash,
                    "assembly_v2_row_id": f"{symbol}|{decision_date}",
                    "exact_chain_available": key in expected_exact_keys,
                },
            }

            for feature in RICH_OPTION_FEATURES:
                state = rich["availability"][feature]

                if state == "available":
                    field_available[feature] += 1
                elif state == "constrained":
                    field_constrained[feature] += 1
                else:
                    field_missing[feature] += 1

            row_contract = row["capability_contract"]

            for capability in CAPABILITIES:
                if bool(row_contract.get(capability)):
                    capability_contract_true_counts[capability] += 1

            for feature, capability in {
                **FEATURE_CAPABILITY_MAP,
                **BASIC_FEATURE_CAPABILITY,
            }.items():
                feature_state = rich["availability"].get(feature)

                if feature_state == "available":
                    feature_capability_available_counts[capability] += 1

                if (
                    not bool(row_contract.get(capability))
                    and feature_state in {"available", "constrained"}
                ):
                    false_contract_present_violations[capability] += 1

            status_counts[rich["status"]] += 1
            year_status[decision_date[:4]][rich["status"]] += 1

            if (
                core is not None
                and clean(
                    core.get("source_date")
                    or core.get("date")
                    or core.get("decision_date")
                )[:10] > decision_date
            ):
                future_quote_violation_count += 1

            output_handle.write(
                json.dumps(row, sort_keys=True, default=str) + "\n"
            )

            if (
                len(sample_rows) < 100
                or output_index >= len(decision_order) - 100
            ):
                sample_rows.append(row)

    sample_path.write_text(
        "".join(
            json.dumps(row, sort_keys=True, default=str) + "\n"
            for row in sample_rows
        ),
        encoding="utf-8",
    )

    field_rows = [
        {
            "feature": feature,
            "available_rows": field_available[feature],
            "constrained_rows": field_constrained[feature],
            "missing_rows": field_missing[feature],
            "present_rows": (
                field_available[feature]
                + field_constrained[feature]
            ),
            "available_rate": (
                field_available[feature] / len(decision_order)
            ),
            "present_rate": (
                (
                    field_available[feature]
                    + field_constrained[feature]
                )
                / len(decision_order)
            ),
            "capability": (
                FEATURE_CAPABILITY_MAP.get(feature)
                or BASIC_FEATURE_CAPABILITY.get(feature)
                or "structural_or_derived"
            ),
        }
        for feature in RICH_OPTION_FEATURES
    ]

    write_csv(
        coverage_output_path,
        field_rows,
        (
            "feature",
            "available_rows",
            "constrained_rows",
            "missing_rows",
            "present_rows",
            "available_rate",
            "present_rate",
            "capability",
        ),
    )

    expected_capability_counts = {
        capability: int(
            preflight_summary.get(
                "capability_ready_counts",
                {},
            ).get(capability, 0)
        )
        for capability in CAPABILITIES
    }

    capability_rows = build_capability_validation_rows(
        field_available=field_available,
        field_constrained=field_constrained,
        expected_counts=expected_capability_counts,
        contract_true_counts=capability_contract_true_counts,
        false_contract_present_violations=(
            false_contract_present_violations
        ),
    )

    write_csv(
        capability_output_path,
        capability_rows,
        (
            "capability",
            "primary_feature",
            "required_state",
            "expected_ready_rows",
            "capability_contract_true_rows",
            "primary_available_rows",
            "primary_constrained_rows",
            "primary_observed_rows",
            "false_contract_present_violation_rows",
            "contract_count_matches_expected",
            "primary_count_matches_expected",
            "false_contract_violations_zero",
            "is_valid",
            "validation_policy",
        ),
    )

    status_rows = [
        {
            "status": status,
            "row_count": count,
            "row_rate": count / len(decision_order),
        }
        for status, count in sorted(status_counts.items())
    ]
    write_csv(
        status_output_path,
        status_rows,
        ("status", "row_count", "row_rate"),
    )

    year_rows = []
    for year, counts in sorted(year_status.items()):
        total = sum(counts.values())
        year_rows.append(
            {
                "year": year,
                "row_count": total,
                "ready_rows": counts["ready"],
                "missing_exact_option_chain_rows": counts[
                    "missing_exact_option_chain"
                ],
                "ready_rate": (
                    counts["ready"] / total if total else 0.0
                ),
            }
        )

    write_csv(
        year_output_path,
        year_rows,
        (
            "year",
            "row_count",
            "ready_rows",
            "missing_exact_option_chain_rows",
            "ready_rate",
        ),
    )

    write_json(
        core_summary_path,
        {
            "artifact_type": (
                "signalforge_full_rich_option_behavior_core_state_summary"
            ),
            "is_ready": bool(core_artifact.get("is_ready")),
            "blocker_count": core_artifact.get("blocker_count"),
            "blockers": core_artifact.get("blockers"),
            "core_item_count": len(core_items),
            "unique_core_key_count": len(core_index),
            "duplicate_core_key_count": duplicate_core_key_count,
            "decision_state": core_artifact.get("decision_state"),
            "status": core_artifact.get("status"),
            "summary": core_artifact.get("summary"),
        },
    )

    capability_mismatch_count = sum(
        not row["is_valid"]
        for row in capability_rows
    )

    blockers: list[str] = []

    if source_row_count != 3940855:
        blockers.append("source_row_count_not_3940855")
    if len(decision_order) != 32980:
        blockers.append("decision_row_count_not_32980")
    if len(output_keys) != 32980:
        blockers.append("unique_output_key_count_not_32980")
    if duplicate_output_key_count != 0:
        blockers.append("duplicate_output_keys")
    if len(rich_index) != 15427:
        blockers.append("rich_ready_key_count_not_15427")
    if len(expected_exact_keys) != 15427:
        blockers.append("expected_exact_key_count_not_15427")
    if set(rich_index) != expected_exact_keys:
        blockers.append("rich_exact_key_set_mismatch")
    if status_counts["ready"] != 15427:
        blockers.append("ready_row_count_not_15427")
    if status_counts["missing_exact_option_chain"] != 17553:
        blockers.append("missing_exact_chain_count_not_17553")
    if duplicate_rich_key_count != 0:
        blockers.append("duplicate_rich_keys")
    if len(core_index) != 15427:
        blockers.append("core_state_key_count_not_15427")
    if duplicate_core_key_count != 0:
        blockers.append("duplicate_core_state_keys")
    if future_quote_violation_count != 0:
        blockers.append("future_quote_lookahead")
    if capability_mismatch_count != 0:
        blockers.append("capability_feature_coverage_mismatch")
    if len(RICH_OPTION_FEATURES) != 81:
        blockers.append("rich_option_feature_count_not_81")

    summary = {
        "artifact_type": (
            "signalforge_full_rich_option_behavior_historical_replay"
        ),
        "schema_version": (
            "full_rich_option_behavior_historical_replay.v1.0.5"
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "inputs": {
            "assembly_v2_summary": str(assembly_summary_path),
            "assembly_v2_rows": str(assembly_rows_path),
            "corrected_preflight_summary": str(
                preflight_summary_path
            ),
            "decision_key_coverage": str(coverage_path),
            "option_data": str(option_data_path),
            "option_data_sha256": source_hash,
        },
        "source_row_count": source_row_count,
        "exact_source_row_count": exact_source_row_count,
        "daily_symbol_date_count": len(daily),
        "decision_row_count": len(decision_order),
        "output_row_count": len(output_keys),
        "unique_symbol_date_count": len(output_keys),
        "duplicate_output_key_count": duplicate_output_key_count,
        "ready_row_count": status_counts["ready"],
        "missing_exact_option_chain_row_count": status_counts[
            "missing_exact_option_chain"
        ],
        "configured_rich_option_feature_count": len(
            RICH_OPTION_FEATURES
        ),
        "core_option_behavior_item_count": len(core_items),
        "unique_core_option_behavior_key_count": len(core_index),
        "duplicate_core_option_behavior_key_count": (
            duplicate_core_key_count
        ),
        "future_quote_lookahead_violation_count": (
            future_quote_violation_count
        ),
        "capability_validation_mismatch_count": (
            capability_mismatch_count
        ),
        "expected_capability_ready_counts": (
            expected_capability_counts
        ),
        "recommended_next_action": (
            "merge_rich_option_features_into_feature_native_assembly_v3"
            if not blockers
            else "resolve_full_rich_option_replay_blockers"
        ),
        "paths": {
            "rows": str(rows_path),
            "sample": str(sample_path),
            "field_coverage": str(coverage_output_path),
            "capability_validation": str(
                capability_output_path
            ),
            "status_summary": str(status_output_path),
            "year_summary": str(year_output_path),
            "core_state_summary": str(core_summary_path),
            "summary": str(summary_path),
            "temporary_exact_rows": str(exact_rows_path),
            "temporary_database": str(database_path),
        },
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
    }

    write_json(summary_path, summary)
    print(json.dumps(summary, indent=2, sort_keys=True), flush=True)
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
