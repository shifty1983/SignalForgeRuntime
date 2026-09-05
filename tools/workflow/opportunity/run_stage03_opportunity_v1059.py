from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from signalforge.decision_architecture.contracts import (
    DecisionContext,
    ForecastBundle,
    MarketState,
)
from signalforge.engines.opportunity.forecast_native import (
    ENGINE_ID,
    ENGINE_VERSION,
    ForecastNativeOpportunityEngine,
)

VERSION = "1.0.59"
DECISION_DATE = "2026-08-27"

EXPECTED_FORECAST_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)

REL_01D_ROWS = Path(
    "artifacts/current_run/01_state/unified_feature_history/"
    "signalforge_historical_regime_asset_options_alignment_rows.jsonl"
)
REL_01D_SUMMARY = Path(
    "artifacts/current_run/01_state/unified_feature_history/refresh_summary.json"
)
REL_02_SUMMARY = Path(
    "artifacts/current_run/02_forecast/forecast_stage_summary.json"
)
REL_02_FORECAST = Path(
    "artifacts/current_run/02_forecast/02C_frozen_v148/"
    "signalforge_calibrated_forecast_replay_v148.jsonl"
)
REL_OUTPUT_ROOT = Path("artifacts/current_run/03_opportunity")
OUTPUT_NAME = "signalforge_forecast_native_opportunity_v1519.jsonl"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return value


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8-sig") as fh:
        for line_no, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    f"malformed JSONL {path}:{line_no}: {exc}"
                ) from exc
            if not isinstance(row, dict):
                raise RuntimeError(f"non-object JSONL row {path}:{line_no}")
            yield row


def atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp, path)


def finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def load_current_state(
    path: Path,
    decision_date: str,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    state: dict[str, dict[str, Any]] = {}
    scanned = 0
    matched = 0
    duplicates = 0

    for row in iter_jsonl(path):
        scanned += 1
        row_date = str(
            row.get("quote_date")
            or row.get("as_of_date")
            or row.get("decision_date")
            or ""
        )[:10]
        if row_date != decision_date:
            continue

        symbol = str(
            row.get("symbol")
            or row.get("underlying_symbol")
            or ""
        ).strip().upper()
        if not symbol:
            raise RuntimeError(
                f"01D row on {decision_date} missing symbol: {row}"
            )
        if symbol in state:
            duplicates += 1
        state[symbol] = row
        matched += 1

    return state, {
        "scanned_row_count": scanned,
        "matched_row_count": matched,
        "symbol_count": len(state),
        "duplicate_symbol_count": duplicates,
    }


def load_forecasts(
    path: Path,
    decision_date: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    symbols: set[str] = set()
    horizons: set[int] = set()
    keys: set[tuple[str, int]] = set()
    duplicates = 0
    wrong_dates = 0

    for row in iter_jsonl(path):
        row_date = str(row.get("decision_date") or "")[:10]
        if row_date != decision_date:
            wrong_dates += 1
            continue

        symbol = str(row.get("symbol") or "").strip().upper()
        try:
            horizon = int(row.get("horizon_days"))
        except Exception as exc:
            raise RuntimeError(
                f"invalid Forecast horizon for {symbol}: "
                f"{row.get('horizon_days')!r}"
            ) from exc

        key = (symbol, horizon)
        if key in keys:
            duplicates += 1
        keys.add(key)

        rows.append(row)
        symbols.add(symbol)
        horizons.add(horizon)

    rows.sort(key=lambda r: (str(r["symbol"]), int(r["horizon_days"])))

    return rows, {
        "row_count": len(rows),
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "duplicate_symbol_horizon_count": duplicates,
        "wrong_decision_date_row_count": wrong_dates,
    }


def build_forecast_bundle(
    row: Mapping[str, Any],
    as_of: datetime,
) -> ForecastBundle:
    forecast = row.get("forecast")
    if not isinstance(forecast, Mapping):
        raise RuntimeError(
            f"Forecast row missing forecast mapping: "
            f"{row.get('symbol')} {row.get('horizon_days')}"
        )

    horizon = int(row["horizon_days"])
    expected_return = finite(forecast.get("expected_return"))
    downside_tail = finite(forecast.get("downside_tail"))
    upside_tail = finite(forecast.get("upside_tail"))

    # calibrated_replay v1.4.8 writes forecast scalars, auxiliary, and
    # provenance, but not the ForecastBundle timing/distribution mappings.
    # Reconstruct those exact mappings from the frozen engine contract.
    timing = {
        "horizon_days": horizon,
        "forecast_basis": "calibrated_target_specific_empirical",
    }
    distribution = {
        "mean": expected_return,
        "p05": downside_tail,
        "p95": upside_tail,
    }

    return ForecastBundle(
        as_of=as_of,
        symbol=str(row["symbol"]).strip().upper(),
        expected_return=expected_return,
        probability_up=finite(forecast.get("probability_up")),
        expected_absolute_move=finite(
            forecast.get("expected_absolute_move")
        ),
        realized_volatility=finite(
            forecast.get("realized_volatility")
        ),
        implied_volatility_change=finite(
            forecast.get("implied_volatility_change")
        ),
        iv_realized_spread=finite(
            forecast.get("iv_realized_spread")
        ),
        skew_forecast=finite(forecast.get("skew_forecast")),
        term_structure_forecast=finite(
            forecast.get("term_structure_forecast")
        ),
        downside_tail=downside_tail,
        upside_tail=upside_tail,
        drawdown_before_upside=finite(
            forecast.get("drawdown_before_upside")
        ),
        timing=timing,
        distribution=distribution,
        auxiliary=(
            dict(row.get("auxiliary"))
            if isinstance(row.get("auxiliary"), Mapping)
            else {}
        ),
        provenance=(
            dict(row.get("provenance"))
            if isinstance(row.get("provenance"), Mapping)
            else {}
        ),
    )


def opportunity_payload(
    opportunity: Any,
    *,
    decision_date: str,
    horizon: int,
    regime: Any,
) -> dict[str, Any]:
    return {
        "decision_date": decision_date,
        "symbol": str(opportunity.symbol).strip().upper(),
        "horizon_days": horizon,
        "regime": regime,
        "opportunity": {
            "score": opportunity.score,
            "directionality": opportunity.directionality,
            "magnitude": opportunity.magnitude,
            "convexity_preference": opportunity.convexity_preference,
            "volatility_edge": opportunity.volatility_edge,
            "timing_urgency": opportunity.timing_urgency,
            "tail_asymmetry": opportunity.tail_asymmetry,
        },
        "features": opportunity.features,
        "provenance": opportunity.provenance,
    }


def close_enough(a: Any, b: Any, tol: float = 1e-12) -> bool:
    aa = finite(a)
    bb = finite(b)
    if aa is None or bb is None:
        return aa is bb
    return abs(aa - bb) <= tol


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    args = ap.parse_args()

    repo = args.repo.resolve()

    paths = {
        "01D_rows": repo / REL_01D_ROWS,
        "01D_summary": repo / REL_01D_SUMMARY,
        "02_summary": repo / REL_02_SUMMARY,
        "02_forecast": repo / REL_02_FORECAST,
    }
    for label, path in paths.items():
        if not path.is_file():
            raise RuntimeError(f"required {label} missing: {path}")

    s01 = read_json(paths["01D_summary"])
    s02 = read_json(paths["02_summary"])

    blockers: list[str] = []
    if (
        s01.get("is_ready") is not True
        or s01.get("decision") != "UNIFIED_STATE_FEATURE_HISTORY_READY"
    ):
        blockers.append("01D_not_ready")
    if (
        s02.get("is_ready") is not True
        or s02.get("decision") != "FORECAST_FROZEN_V148_READY"
    ):
        blockers.append("02_not_ready")
    if s02.get("decision_date") != DECISION_DATE:
        blockers.append(
            f"02_decision_date:{s02.get('decision_date')!r}!={DECISION_DATE!r}"
        )

    expected_forecast_sha = (
        ((s02.get("02C") or {}).get("output_sha256"))
        if isinstance(s02.get("02C"), Mapping)
        else None
    )
    actual_forecast_sha = sha256_file(paths["02_forecast"])
    if not expected_forecast_sha or expected_forecast_sha != actual_forecast_sha:
        blockers.append("02C_forecast_sha256_mismatch")

    if ENGINE_VERSION != "1.5.19":
        blockers.append(f"Opportunity_engine_version:{ENGINE_VERSION}")

    if blockers:
        raise RuntimeError(
            "Stage 03 preflight blocked:\n  " + "\n  ".join(blockers)
        )

    print("\n--- run current Opportunity stage 03 v1.0.59 ---")
    print(f"repository root:     {repo}")
    print(f"decision date:       {DECISION_DATE}")
    print(f"Opportunity engine:  {ENGINE_ID}")
    print(f"engine version:      {ENGINE_VERSION}")
    print(f"Forecast input:      {paths['02_forecast']}")
    print(f"State input:         {paths['01D_rows']}")
    print("workers:             1")
    print("reason:              965 deterministic characterizations")
    print("selection logic:     none")
    print("strategy-family:     none")
    print("expectancy filter:   none")
    print("tracker mutation:    none")

    state_by_symbol, state_stats = load_current_state(
        paths["01D_rows"], DECISION_DATE
    )
    forecasts, forecast_stats = load_forecasts(
        paths["02_forecast"], DECISION_DATE
    )

    preflight = []
    checks = [
        ("state_symbol_count", state_stats["symbol_count"], EXPECTED_SYMBOLS),
        (
            "state_duplicate_symbol_count",
            state_stats["duplicate_symbol_count"],
            0,
        ),
        ("forecast_row_count", forecast_stats["row_count"], EXPECTED_FORECAST_ROWS),
        (
            "forecast_symbol_count",
            forecast_stats["symbol_count"],
            EXPECTED_SYMBOLS,
        ),
        (
            "forecast_horizons",
            forecast_stats["horizons"],
            list(EXPECTED_HORIZONS),
        ),
        (
            "forecast_duplicate_symbol_horizon_count",
            forecast_stats["duplicate_symbol_horizon_count"],
            0,
        ),
        (
            "forecast_wrong_decision_date_row_count",
            forecast_stats["wrong_decision_date_row_count"],
            0,
        ),
    ]
    for label, actual, expected in checks:
        if actual != expected:
            preflight.append(f"{label}:{actual!r}!={expected!r}")

    forecast_symbols = {str(r["symbol"]).strip().upper() for r in forecasts}
    missing_state_symbols = sorted(forecast_symbols - set(state_by_symbol))
    if missing_state_symbols:
        preflight.append(
            "missing_current_state_symbols:"
            + ",".join(missing_state_symbols[:50])
        )

    if preflight:
        raise RuntimeError(
            "Stage 03 current State/Forecast gate failed:\n  "
            + "\n  ".join(preflight)
        )

    engine = ForecastNativeOpportunityEngine()
    decision_day = date.fromisoformat(DECISION_DATE)
    as_of = datetime(
        decision_day.year,
        decision_day.month,
        decision_day.day,
        23,
        59,
        59,
        tzinfo=timezone.utc,
    )

    output_root = repo / REL_OUTPUT_ROOT
    output_root.mkdir(parents=True, exist_ok=True)
    output_path = output_root / OUTPUT_NAME
    tmp = output_path.with_suffix(output_path.suffix + ".tmp")

    output_count = 0
    symbols: set[str] = set()
    horizons: set[int] = set()
    keys: set[tuple[str, int]] = set()
    duplicate_keys = 0
    formula_failures = 0
    invariant_failures = Counter()
    null_counts = Counter()

    with tmp.open("w", encoding="utf-8", newline="\n") as out:
        for row in forecasts:
            symbol = str(row["symbol"]).strip().upper()
            horizon = int(row["horizon_days"])
            state_row = state_by_symbol[symbol]
            regime = row.get("regime")

            context = DecisionContext(
                as_of=as_of,
                symbol=symbol,
                decision_id=(
                    f"opportunity-v1519-{DECISION_DATE}-"
                    f"{symbol}-{horizon}"
                ),
                metadata={
                    "forecast_horizon_days": horizon,
                    "upstream_forecast_version": "1.4.8",
                    "opportunity_version": "1.5.19",
                },
            )

            state = MarketState(
                as_of=as_of,
                symbol=symbol,
                regime=regime,
                features=dict(state_row),
                provenance={
                    "authority": "current_01D_unified_state_feature_history",
                    "source": str(paths["01D_rows"]),
                    "decision_date": DECISION_DATE,
                },
            )

            bundle = build_forecast_bundle(row, as_of)
            opportunity = engine.characterize(context, state, bundle)
            payload = opportunity_payload(
                opportunity,
                decision_date=DECISION_DATE,
                horizon=horizon,
                regime=regime,
            )

            key = (symbol, horizon)
            if key in keys:
                duplicate_keys += 1
            keys.add(key)
            output_count += 1
            symbols.add(symbol)
            horizons.add(horizon)

            opp = payload["opportunity"]
            fc = row["forecast"]

            # Exact v1.5.19 semantic parity checks.
            expected_directionality = (
                2.0 * float(fc["probability_up"]) - 1.0
            )
            expected_magnitude = float(fc["expected_absolute_move"])
            expected_vol_edge = -float(fc["iv_realized_spread"])

            if not close_enough(
                opp["directionality"], expected_directionality
            ):
                formula_failures += 1
            if not close_enough(opp["magnitude"], expected_magnitude):
                formula_failures += 1
            if not close_enough(
                opp["volatility_edge"], expected_vol_edge
            ):
                formula_failures += 1

            for field in (
                "score",
                "convexity_preference",
                "timing_urgency",
                "tail_asymmetry",
            ):
                if opp[field] is not None:
                    invariant_failures[f"{field}_must_be_unset"] += 1
                else:
                    null_counts[field] += 1

            provenance = payload.get("provenance") or {}
            expected_provenance = {
                "selection_logic": "none",
                "strategy_family_logic": "none",
                "historical_expectancy_filter": "none",
                "threshold_policy": "none",
            }
            for field, expected in expected_provenance.items():
                if provenance.get(field) != expected:
                    invariant_failures[
                        f"provenance_{field}_mismatch"
                    ] += 1

            out.write(
                json.dumps(
                    payload,
                    separators=(",", ":"),
                    sort_keys=True,
                    ensure_ascii=True,
                )
            )
            out.write("\n")

    os.replace(tmp, output_path)

    physical_blockers: list[str] = []
    final_checks = [
        ("output_count", output_count, EXPECTED_FORECAST_ROWS),
        ("symbol_count", len(symbols), EXPECTED_SYMBOLS),
        ("horizons", sorted(horizons), list(EXPECTED_HORIZONS)),
        ("duplicate_symbol_horizon_count", duplicate_keys, 0),
        ("formula_failure_count", formula_failures, 0),
        (
            "invariant_failure_count",
            sum(invariant_failures.values()),
            0,
        ),
    ]
    for label, actual, expected in final_checks:
        if actual != expected:
            physical_blockers.append(
                f"{label}:{actual!r}!={expected!r}"
            )

    summary = {
        "artifact_type": "signalforge_forecast_native_opportunity_current",
        "runtime_version": VERSION,
        "engine_id": ENGINE_ID,
        "engine_version": ENGINE_VERSION,
        "is_ready": not physical_blockers,
        "decision": (
            "OPPORTUNITY_V1519_READY"
            if not physical_blockers
            else "OPPORTUNITY_V1519_BLOCKED"
        ),
        "decision_date": DECISION_DATE,
        "input_state": {
            "path": str(paths["01D_rows"]),
            "sha256": sha256_file(paths["01D_rows"]),
            "stats": state_stats,
        },
        "input_forecast": {
            "path": str(paths["02_forecast"]),
            "sha256": actual_forecast_sha,
            "stats": forecast_stats,
        },
        "output": {
            "path": str(output_path),
            "sha256": sha256_file(output_path),
            "row_count": output_count,
            "symbol_count": len(symbols),
            "horizon_count": len(horizons),
            "horizons": sorted(horizons),
            "duplicate_symbol_horizon_count": duplicate_keys,
        },
        "semantic_contract": {
            "directionality": "2 * probability_up - 1",
            "magnitude": "expected_absolute_move",
            "volatility_edge": "-iv_realized_spread",
            "score": "unset",
            "convexity_preference": "unset",
            "timing_urgency": "unset",
            "tail_asymmetry": "unset",
            "selection_logic": "none",
            "strategy_family_logic": "none",
            "historical_expectancy_filter": "none",
            "threshold_policy": "none",
        },
        "formula_failure_count": formula_failures,
        "invariant_failure_counts": dict(
            sorted(invariant_failures.items())
        ),
        "unset_field_counts": dict(sorted(null_counts.items())),
        "strategy_selection_used": False,
        "strategy_family_logic_used": False,
        "historical_expectancy_filter_used": False,
        "hard_thresholds_used": False,
        "tracker_mutated": False,
        "blockers": physical_blockers,
        "next_gate": (
            "ACCEPT_03_OPPORTUNITY_THEN_RUN_04_STRATEGY_FAMILY_ELIGIBILITY"
        ),
        "created_utc": utc_now(),
    }
    atomic_json(output_root / "opportunity_stage_summary.json", summary)

    if physical_blockers:
        raise RuntimeError(
            "Stage 03 Opportunity physical gate failed:\n  "
            + "\n  ".join(physical_blockers)
        )

    print("\n--- Stage 03 Opportunity compact ---")
    print("is_ready:                 True")
    print("decision:                 OPPORTUNITY_V1519_READY")
    print(f"decision date:            {DECISION_DATE}")
    print(f"output rows:              {output_count:,}")
    print(f"symbols:                  {len(symbols)}")
    print(f"horizons:                 {len(horizons)}")
    print(f"horizon set:              {sorted(horizons)}")
    print(f"duplicate symbol/horizon: {duplicate_keys}")
    print(f"formula failures:         {formula_failures}")
    print(
        f"invariant failures:       "
        f"{sum(invariant_failures.values())}"
    )
    print(f"score set count:          {output_count - null_counts['score']}")
    print(
        f"strategy-family logic:    "
        f"{summary['strategy_family_logic_used']}"
    )
    print(
        f"expectancy filter:        "
        f"{summary['historical_expectancy_filter_used']}"
    )
    print(f"hard thresholds:          {summary['hard_thresholds_used']}")
    print(f"output:                   {output_path}")
    print(
        "next gate:                "
        "ACCEPT_03_OPPORTUNITY_THEN_RUN_04_STRATEGY_FAMILY_ELIGIBILITY"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
