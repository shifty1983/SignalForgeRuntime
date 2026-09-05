#!/usr/bin/env python3
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import statistics
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

DATE_KEYS = (
    "date", "quote_date", "decision_date", "regime_date",
    "source_date", "as_of_date", "asof_date",
)
REGIME_KEYS = (
    "regime_state", "market_regime", "macro_regime",
    "regime", "state", "label",
)
SYMBOL_KEYS = ("symbol", "ticker", "underlying_symbol", "underlying")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def flatten(node: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(node, dict):
        for key, value in node.items():
            name = str(key)
            full = f"{prefix}.{name}" if prefix else name
            out[name] = value
            out[full] = value
            if isinstance(value, dict):
                out.update(flatten(value, full))
    return out


def first_value(mapping: dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return None


def parse_date(value: Any) -> Optional[date]:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if len(text) >= 10:
        text = text[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def normalize_symbol(value: Any) -> Optional[str]:
    if value in (None, ""):
        return None
    text = str(value).strip().upper()
    return text or None


def records_from_json(obj: Any) -> list[dict[str, Any]]:
    if isinstance(obj, list) and all(isinstance(item, dict) for item in obj):
        return obj
    if isinstance(obj, dict):
        for key in (
            "rows", "records", "data", "items", "dates",
            "regime_dates", "date_map", "market_price_rows", "prices",
        ):
            value = obj.get(key)
            if isinstance(value, list) and all(isinstance(item, dict) for item in value):
                return value
        candidates = [
            value for value in obj.values()
            if isinstance(value, list) and value and all(isinstance(item, dict) for item in value)
        ]
        if candidates:
            return max(candidates, key=len)
    return []


def read_json_rows(path: Path) -> Iterator[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix in {".jsonl", ".ndjson"}:
        with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
            for line_number, line in enumerate(handle, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    value = json.loads(line)
                except Exception as exc:
                    raise RuntimeError(f"invalid_jsonl:{path}:line_{line_number}") from exc
                if isinstance(value, dict):
                    yield value
        return

    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        rows = records_from_json(data)
        if rows:
            yield from rows
            return

        if isinstance(data, dict):
            for key, value in data.items():
                key_date = parse_date(key)
                if key_date:
                    if isinstance(value, dict):
                        yield {"date": key, **value}
                    else:
                        yield {"date": key, "regime_state": value}
            return

    raise RuntimeError(f"unsupported_json_source:{path}")


def extract_market_dates(path: Path, start: date, end: date) -> tuple[set[date], int, set[str]]:
    dates: set[date] = set()
    symbols: set[str] = set()
    row_count = 0

    for row in read_json_rows(path):
        row_count += 1
        flat = flatten(row)
        current_date = parse_date(first_value(flat, DATE_KEYS))
        if not current_date or current_date < start or current_date > end:
            continue
        dates.add(current_date)
        symbol = normalize_symbol(first_value(flat, SYMBOL_KEYS))
        if symbol:
            symbols.add(symbol)

    return dates, row_count, symbols


def extract_regime_rows(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    duplicate_dates: Counter[str] = Counter()
    seen_dates: Counter[date] = Counter()

    for raw in read_json_rows(path):
        flat = flatten(raw)
        current_date = parse_date(first_value(flat, DATE_KEYS))
        if not current_date:
            continue

        state = first_value(flat, REGIME_KEYS)
        if state in (None, ""):
            # Preserve row for diagnostics; missing state is a hard blocker later.
            state = None

        seen_dates[current_date] += 1
        rows.append({
            "source_date": current_date,
            "regime_state": state,
            "source_row": raw,
        })

    for key, count in seen_dates.items():
        if count > 1:
            duplicate_dates[key.isoformat()] = count

    rows.sort(key=lambda item: item["source_date"])

    diagnostics = {
        "input_row_count": len(rows),
        "unique_source_date_count": len(seen_dates),
        "duplicate_source_date_count": len(duplicate_dates),
        "duplicate_source_dates": dict(duplicate_dates),
        "missing_regime_state_count": sum(
            1 for item in rows if item["regime_state"] in (None, "")
        ),
    }
    return rows, diagnostics


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--market-data", required=True)
    parser.add_argument("--sparse-regime-map", required=True)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    market_path = Path(args.market_data).resolve()
    regime_path = Path(args.sparse_regime_map).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    start = parse_date(args.start_date)
    end = parse_date(args.end_date)
    if not start or not end or end < start:
        raise RuntimeError("invalid_date_range")

    blockers: list[str] = []
    warnings: list[str] = []

    try:
        market_dates, market_input_rows, market_symbols = extract_market_dates(
            market_path, start, end
        )
        regime_rows, regime_diagnostics = extract_regime_rows(regime_path)

        if not market_dates:
            blockers.append("canonical_market_date_set_empty")
        if not regime_rows:
            blockers.append("sparse_regime_map_empty")
        if regime_diagnostics["missing_regime_state_count"] > 0:
            blockers.append(
                f"sparse_regime_rows_missing_state:"
                f"{regime_diagnostics['missing_regime_state_count']}"
            )
        if regime_diagnostics["duplicate_source_date_count"] > 0:
            blockers.append(
                f"sparse_regime_duplicate_source_dates:"
                f"{regime_diagnostics['duplicate_source_date_count']}"
            )

        sorted_market_dates = sorted(market_dates)
        source_dates = [item["source_date"] for item in regime_rows]

        first_market = sorted_market_dates[0] if sorted_market_dates else None
        last_market = sorted_market_dates[-1] if sorted_market_dates else None
        first_source = source_dates[0] if source_dates else None
        last_source = source_dates[-1] if source_dates else None

        if first_market and first_source and first_source > first_market:
            blockers.append(
                f"no_point_in_time_regime_available_for_initial_market_dates:"
                f"first_market={first_market}:first_regime={first_source}"
            )

        output_rows: list[dict[str, Any]] = []
        lag_rows: list[dict[str, Any]] = []
        state_counts: Counter[str] = Counter()
        exact_source_date_count = 0
        carried_forward_count = 0
        uncovered_market_dates: list[date] = []
        negative_lag_count = 0

        for decision_date in sorted_market_dates:
            index = bisect.bisect_right(source_dates, decision_date) - 1
            if index < 0:
                uncovered_market_dates.append(decision_date)
                continue

            source = regime_rows[index]
            source_date = source["source_date"]
            lag_days = (decision_date - source_date).days

            if lag_days < 0:
                negative_lag_count += 1
                continue

            state = source["regime_state"]
            state_counts[str(state)] += 1
            exact = decision_date == source_date
            exact_source_date_count += int(exact)
            carried_forward_count += int(not exact)

            row = {
                "artifact_type": "signalforge_full_daily_regime_calendar_shadow_item",
                "schema_version": "signalforge_full_daily_regime_calendar_shadow_item.v1",
                "decision_date": decision_date.isoformat(),
                "date": decision_date.isoformat(),
                "regime_state": state,
                "regime_source_date": source_date.isoformat(),
                "regime_lag_calendar_days": lag_days,
                "regime_binding_state": (
                    "exact_source_date" if exact else "point_in_time_carry_forward"
                ),
                "uses_future_regime_state": False,
                "calendar_contract_id": "canonical_market_session_daily_decision_calendar_v1",
                "source_sparse_regime_map": str(regime_path),
            }
            output_rows.append(row)
            lag_rows.append({
                "decision_date": decision_date.isoformat(),
                "regime_source_date": source_date.isoformat(),
                "regime_state": state,
                "lag_calendar_days": lag_days,
                "binding_state": row["regime_binding_state"],
            })

        if uncovered_market_dates:
            blockers.append(
                f"market_dates_without_prior_regime_state:{len(uncovered_market_dates)}"
            )
        if negative_lag_count:
            blockers.append(f"future_regime_binding_detected:{negative_lag_count}")
        if len(output_rows) != len(market_dates):
            blockers.append(
                f"daily_regime_row_count_mismatch:"
                f"{len(output_rows)}:expected_{len(market_dates)}"
            )

        lags = [row["lag_calendar_days"] for row in lag_rows]
        p95_lag = None
        if lags:
            ordered = sorted(lags)
            index = int(round((len(ordered) - 1) * 0.95))
            p95_lag = ordered[index]

        very_stale_count = sum(1 for value in lags if value > 31)
        stale_fraction = very_stale_count / len(lags) if lags else None

        if stale_fraction is not None and stale_fraction > 0.10:
            warnings.append(
                f"regime_state_lag_over_31_days_fraction:{stale_fraction}"
            )

        contract = {
            "artifact_type": "signalforge_decision_calendar_contract_lock",
            "contract_id": "canonical_market_session_daily_decision_calendar_v1",
            "contract_version": "1.0.0",
            "decision_calendar_source": str(market_path),
            "decision_calendar_source_sha256": sha256(market_path),
            "decision_date_policy": "every_unique_canonical_market_session_date",
            "regime_binding_policy": (
                "latest_sparse_regime_observation_with_source_date_less_than_or_equal_to_decision_date"
            ),
            "lookahead_policy": "strictly_prohibited",
            "missing_prior_state_policy": "hard_block",
            "duplicate_source_date_policy": "hard_block",
            "canonical_source_mutation": "prohibited",
            "downstream_rerun": "prohibited_by_this_contract",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "market_date_count": len(market_dates),
        }

        contract_path = output_dir / "signalforge_daily_decision_calendar_contract_lock.json"
        contract_path.write_text(
            json.dumps(contract, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        rows_path = output_dir / "signalforge_full_daily_regime_calendar_shadow_rows.jsonl"
        with rows_path.open("w", encoding="utf-8") as handle:
            for row in output_rows:
                handle.write(json.dumps(row, sort_keys=True) + "\n")

        map_path = output_dir / "signalforge_full_daily_regime_calendar_shadow.json"
        map_payload = {
            "artifact_type": "signalforge_full_daily_regime_calendar_shadow",
            "schema_version": "signalforge_full_daily_regime_calendar_shadow.v1",
            "status": "ready" if not blockers else "blocked",
            "is_ready": not blockers,
            "calendar_contract": contract,
            "source_sparse_regime_map": str(regime_path),
            "source_sparse_regime_map_sha256": sha256(regime_path),
            "rows": output_rows,
        }
        map_path.write_text(
            json.dumps(map_payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        lag_csv = output_dir / "signalforge_full_daily_regime_lag_diagnostics.csv"
        write_csv(
            lag_csv,
            lag_rows,
            [
                "decision_date", "regime_source_date", "regime_state",
                "lag_calendar_days", "binding_state",
            ],
        )

        calendar_coverage = {
            "canonical_market_input_row_count": market_input_rows,
            "canonical_market_unique_date_count": len(market_dates),
            "canonical_market_unique_symbol_count": len(market_symbols),
            "first_market_date": first_market.isoformat() if first_market else None,
            "last_market_date": last_market.isoformat() if last_market else None,
            "sparse_regime_source_date_count": len(source_dates),
            "first_sparse_regime_date": first_source.isoformat() if first_source else None,
            "last_sparse_regime_date": last_source.isoformat() if last_source else None,
            "output_daily_regime_row_count": len(output_rows),
            "market_dates_without_prior_regime_state": len(uncovered_market_dates),
        }

        regime_binding = {
            "exact_source_date_count": exact_source_date_count,
            "point_in_time_carry_forward_count": carried_forward_count,
            "future_regime_binding_count": negative_lag_count,
            "regime_state_counts": dict(sorted(state_counts.items())),
            "binding_policy": contract["regime_binding_policy"],
        }

        lag_diagnostics = {
            "minimum_lag_calendar_days": min(lags) if lags else None,
            "median_lag_calendar_days": statistics.median(lags) if lags else None,
            "p95_lag_calendar_days": p95_lag,
            "maximum_lag_calendar_days": max(lags) if lags else None,
            "lag_over_7_days_count": sum(1 for value in lags if value > 7),
            "lag_over_14_days_count": sum(1 for value in lags if value > 14),
            "lag_over_31_days_count": very_stale_count,
            "lag_over_31_days_fraction": stale_fraction,
        }

        report_path = output_dir / "signalforge_full_daily_regime_calendar_shadow_rebuild.md"
        lines = [
            "# SignalForge Full Daily Regime Calendar Shadow Rebuild",
            "",
            f"- Ready: `{not blockers}`",
            f"- Blockers: `{len(blockers)}`",
            f"- Canonical market dates: `{len(market_dates)}`",
            f"- Sparse regime source dates: `{len(source_dates)}`",
            f"- Daily regime rows: `{len(output_rows)}`",
            "",
            "## Binding",
            "",
            f"- Exact source dates: `{exact_source_date_count}`",
            f"- Point-in-time carry-forward dates: `{carried_forward_count}`",
            f"- Future-state bindings: `{negative_lag_count}`",
            "",
            "## Lag",
            "",
            f"- Median lag days: `{lag_diagnostics['median_lag_calendar_days']}`",
            f"- 95th percentile lag days: `{lag_diagnostics['p95_lag_calendar_days']}`",
            f"- Maximum lag days: `{lag_diagnostics['maximum_lag_calendar_days']}`",
            "",
            "## Boundaries",
            "",
            "- Shadow artifact only.",
            "- Canonical market and sparse regime sources are unchanged.",
            "- No behavior, candidate, expectancy, selection, sizing, or portfolio replay.",
            "- No paper/deployment change.",
        ]
        if blockers:
            lines += ["", "## Blockers", ""] + [f"- `{item}`" for item in blockers]
        if warnings:
            lines += ["", "## Warnings", ""] + [f"- `{item}`" for item in warnings]
        report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        summary = {
            "artifact_type": "signalforge_full_daily_regime_calendar_shadow_rebuild_summary",
            "is_ready": not blockers,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": len(warnings),
            "warnings": warnings,
            "calendar_coverage": calendar_coverage,
            "regime_binding": regime_binding,
            "lag_diagnostics": lag_diagnostics,
            "calendar_contract": contract,
            "paths": {
                "daily_regime_map_json": str(map_path),
                "daily_regime_rows_jsonl": str(rows_path),
                "regime_lag_diagnostics_csv": str(lag_csv),
                "calendar_contract_lock_json": str(contract_path),
                "report_markdown": str(report_path),
            },
            "canonical_source_mutated": False,
            "daily_regime_shadow_rebuild_authorized": not blockers,
            "daily_regime_promotion_authorized": False,
            "daily_behavior_rebuild_authorized": False,
            "strategy_rerun_authorized": False,
            "paper_candidate_change_authorized": False,
            "recommended_next_action": (
                "Interpret point-in-time lag diagnostics. If stale-state exposure is acceptable under "
                "the documented macro regime update cadence, freeze the shadow map as the input to an "
                "isolated full-daily asset/option behavior rebuild. Otherwise reconstruct the regime "
                "state directly from its underlying macro inputs before proceeding."
            ),
        }

        (output_dir / "signalforge_full_daily_regime_calendar_shadow_rebuild_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        if blockers:
            sys.exit(1)

    except Exception as exc:
        summary = {
            "artifact_type": "signalforge_full_daily_regime_calendar_shadow_rebuild_summary",
            "is_ready": False,
            "blocker_count": 1,
            "blockers": [f"{type(exc).__name__}:{exc}"],
            "canonical_source_mutated": False,
            "daily_regime_shadow_rebuild_authorized": False,
            "daily_regime_promotion_authorized": False,
            "daily_behavior_rebuild_authorized": False,
            "strategy_rerun_authorized": False,
            "paper_candidate_change_authorized": False,
        }
        (output_dir / "signalforge_full_daily_regime_calendar_shadow_rebuild_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print("--- full daily regime-calendar shadow compact ---")
        print("is_ready: False")
        print("blocker_count: 1")
        print("--- blockers ---")
        print(summary["blockers"][0])
        raise


if __name__ == "__main__":
    main()
