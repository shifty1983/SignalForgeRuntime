from __future__ import annotations

import argparse
import bisect
import hashlib
import importlib
import json
import math
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


NUMERIC_FEATURES = {
    "regime.anfci": ("anfci", "ANFCI"),
    "regime.bamlh0a0hym2": ("bamlh0a0hym2", "BAMLH0A0HYM2"),
    "regime.cpiaucsl": ("cpiaucsl", "CPIAUCSL"),
    "regime.cpilfesl": ("cpilfesl", "CPILFESL"),
    "regime.credit_metric": ("credit_metric",),
    "regime.credit_spread_level": ("credit_spread_level",),
    "regime.dgs10": ("dgs10", "DGS10"),
    "regime.dgs2": ("dgs2", "DGS2"),
    "regime.fedfunds": ("fedfunds", "FEDFUNDS"),
    "regime.gdpc1": ("gdpc1", "GDPC1"),
    "regime.growth_metric": ("growth_metric",),
    "regime.indpro": ("indpro", "INDPRO"),
    "regime.inflation_metric": ("inflation_metric",),
    "regime.liquidity_metric": ("liquidity_metric",),
    "regime.m2sl": ("m2sl", "M2SL"),
    "regime.nfci": ("nfci", "NFCI"),
    "regime.payems": ("payems", "PAYEMS"),
    "regime.pcepi": ("pcepi", "PCEPI"),
    "regime.pcepilfe": ("pcepilfe", "PCEPILFE"),
    "regime.rates_metric": ("rates_metric",),
    "regime.recession_indicator": ("recession_indicator",),
    "regime.regime_score": ("regime_score", "macro_regime_score"),
    "regime.resbalns": ("resbalns", "RESBALNS"),
    "regime.risk_metric": ("risk_metric",),
    "regime.t10y2y": ("t10y2y", "T10Y2Y"),
    "regime.usrec": ("usrec", "USREC"),
    "regime.vixcls": ("vixcls", "VIXCLS"),
    "regime.volatility_metric": ("volatility_metric",),
    "regime.w875rx1": ("w875rx1", "W875RX1"),
    "regime.walcl": ("walcl", "WALCL"),
    "regime.yield_curve_spread": ("yield_curve_spread",),
}

CATEGORICAL_LABELS = {
    "regime.label.credit_regime": ("credit_regime",),
    "regime.label.credit_stress_level": ("credit_stress_level",),
    "regime.label.growth_regime": ("growth_regime",),
    "regime.label.inflation_regime": ("inflation_regime",),
    "regime.label.liquidity_regime": ("liquidity_regime",),
    "regime.label.macro_regime": ("macro_regime",),
    "regime.label.rates_regime": ("rates_regime",),
    "regime.label.regime_label": ("regime_label",),
    "regime.label.regime_risk_bias": ("regime_risk_bias",),
    "regime.label.risk_environment": ("risk_environment",),
    "regime.label.volatility_regime": ("volatility_regime",),
    "regime.label.yield_curve_direction": ("yield_curve_direction",),
    "regime.label.yield_curve_regime": ("yield_curve_regime",),
}

DATE_KEYS = ("date", "feature_date", "quote_date", "timestamp", "observation_date")
SYMBOL_KEYS = ("symbol", "ticker", "underlying_symbol", "market_symbol")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--repo", default=r"C:\Users\02011715\Documents\SignalForgeRuntime")
    p.add_argument("--target-date", default="2026-08-24")
    p.add_argument("--baseline-dir", default="")
    p.add_argument("--fred-source", default="")
    p.add_argument("--market-price", default="")
    p.add_argument("--output-dir", default="")
    p.add_argument("--max-macro-lookback-months", type=int, default=18)
    p.add_argument("--periods", type=int, default=1)
    p.add_argument("--weekly-lookback-days", type=int, default=7)
    return p.parse_args()


def _date_str(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if not s:
        return None
    try:
        if "T" in s:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).date().isoformat()
        return date.fromisoformat(s[:10]).isoformat()
    except Exception:
        return None


def _row_date(row: Mapping[str, Any]) -> str | None:
    for key in DATE_KEYS:
        if key in row:
            d = _date_str(row.get(key))
            if d:
                return d
    return None


def _row_symbol(row: Mapping[str, Any]) -> str | None:
    for key in SYMBOL_KEYS:
        if key in row and row.get(key) not in (None, ""):
            return str(row.get(key))
    return None


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise TypeError(f"{path}:{n}: JSONL row is not an object")
            out.append(value)
    return out


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, indent=2, sort_keys=True)
        f.write("\n")


def write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(dict(row), sort_keys=True, separators=(",", ":"), allow_nan=False))
            f.write("\n")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def candidate_row_lists(obj: Any, path: str = "$") -> Iterable[tuple[str, list[dict[str, Any]]]]:
    if isinstance(obj, list):
        dict_rows = [x for x in obj if isinstance(x, dict)]
        if dict_rows and len(dict_rows) == len(obj):
            yield path, dict_rows
        for i, value in enumerate(obj[:20]):
            yield from candidate_row_lists(value, f"{path}[{i}]")
    elif isinstance(obj, dict):
        for key, value in obj.items():
            yield from candidate_row_lists(value, f"{path}.{key}")


def resolve_fred_rows(builder_module: Any, source: Mapping[str, Any]) -> tuple[list[dict[str, Any]], str]:
    # Prefer a repo-owned extractor if the historical builder exposes one.
    for name in (
        "_extract_regime_rows",
        "_extract_source_rows",
        "_source_rows",
        "_regime_rows",
        "_extract_rows",
    ):
        fn = getattr(builder_module, name, None)
        if callable(fn):
            try:
                value = fn(source)
                if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
                    rows = [dict(x) for x in value if isinstance(x, Mapping)]
                    if len(rows) >= 2 and any(_row_date(x) for x in rows):
                        return rows, f"builder_function:{name}"
            except Exception:
                pass

    scored: list[tuple[float, str, list[dict[str, Any]]]] = []
    for path, rows in candidate_row_lists(source):
        dated = sum(1 for r in rows if _row_date(r))
        if not dated:
            continue
        fredish = 0
        for r in rows[:100]:
            keys = {str(k).upper() for k in r}
            fredish += len(keys & {
                "ANFCI","BAMLH0A0HYM2","CPIAUCSL","CPILFESL","DGS10","DGS2",
                "FEDFUNDS","GDPC1","INDPRO","M2SL","NFCI","PAYEMS","PCEPI",
                "PCEPILFE","RESBALNS","T10Y2Y","USREC","VIXCLS","W875RX1","WALCL",
                "SERIES_ID","VALUE"
            })
        score = dated + fredish * 5
        scored.append((score, path, rows))
    if not scored:
        raise RuntimeError("Could not resolve dated FRED source rows from canonical FRED JSON.")
    scored.sort(key=lambda x: (x[0], len(x[2])), reverse=True)
    _, path, rows = scored[0]
    return rows, f"recursive:{path}"


def resolve_market_dates(payload: Any, start: str, target: str) -> tuple[list[str], str]:
    scored: list[tuple[float, str, list[str]]] = []
    for path, rows in candidate_row_lists(payload):
        dates = []
        symbol_rows = 0
        for r in rows:
            d = _row_date(r)
            if d:
                dates.append(d)
            if _row_symbol(r):
                symbol_rows += 1
        if not dates:
            continue
        unique = sorted(set(d for d in dates if start <= d <= target))
        if not unique:
            continue
        # Prefer a large symbol/date rowset over metadata lists.
        score = len(unique) * 100 + symbol_rows
        scored.append((score, path, unique))
    if not scored:
        raise RuntimeError("Could not resolve market-session dates from canonical market-price JSON.")
    scored.sort(key=lambda x: x[0], reverse=True)
    _, path, dates = scored[0]
    return dates, f"recursive:{path}"


def recursive_leaf_values(obj: Any) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {}

    def walk(v: Any) -> None:
        if isinstance(v, Mapping):
            for k, child in v.items():
                key = str(k).lower()
                if not isinstance(child, (Mapping, list, tuple)):
                    out.setdefault(key, []).append(child)
                walk(child)
        elif isinstance(v, (list, tuple)):
            for child in v:
                walk(child)

    walk(obj)
    return out


def first_present(leaves: Mapping[str, list[Any]], aliases: Sequence[str]) -> Any:
    for alias in aliases:
        vals = leaves.get(alias.lower())
        if vals:
            # Prefer the last non-null occurrence; downstream summaries are commonly last/current.
            for value in reversed(vals):
                if value is not None and value != "":
                    return value
    return None


def numeric_or_none(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except Exception:
        return None
    return x if math.isfinite(x) else None


def build_feature_row(feature_date: str, weekly_context: Mapping[str, Any]) -> dict[str, Any]:
    # v1.5.11 contract: materialize from the point-in-time weekly overlay row.
    # Do not recursively flatten the full weekly engine response because that
    # response also contains macro/base/source summaries with overlapping keys.
    overlay = weekly_context.get("latest_weekly_overlay_row")
    if not isinstance(overlay, Mapping):
        raise RuntimeError(
            f"{feature_date}: weekly context missing latest_weekly_overlay_row"
        )

    series_values = overlay.get("source_series_values")
    if not isinstance(series_values, Mapping):
        series_values = {}

    def overlay_value(aliases: Sequence[str]) -> Any:
        for alias in aliases:
            if alias in overlay and overlay.get(alias) not in (None, ""):
                return overlay.get(alias)
            lower = alias.lower()
            if lower in overlay and overlay.get(lower) not in (None, ""):
                return overlay.get(lower)
            upper = alias.upper()
            if upper in series_values and series_values.get(upper) not in (None, ""):
                return series_values.get(upper)
            if alias in series_values and series_values.get(alias) not in (None, ""):
                return series_values.get(alias)
        return None

    numeric: dict[str, float] = {}
    for feature_id, aliases in NUMERIC_FEATURES.items():
        value = numeric_or_none(overlay_value(aliases))
        if value is not None:
            numeric[feature_id] = value

    categorical: dict[str, str] = {}
    for feature_id, aliases in CATEGORICAL_LABELS.items():
        value = overlay_value(aliases)
        if value is not None:
            text = str(value).strip()
            if text:
                categorical[feature_id] = text

    overlay_date = _date_str(overlay.get("date"))
    if not overlay_date:
        raise RuntimeError(
            f"{feature_date}: latest_weekly_overlay_row has no usable date"
        )

    return {
        "feature_date": feature_date,
        "weekly_overlay_date": overlay_date,
        "numeric_features": numeric,
        "categorical_labels": categorical,
    }

def normalized(row: Mapping[str, Any]) -> dict[str, Any]:
    # Dict ordering is irrelevant; keep numerical types intact.
    return {
        "feature_date": row.get("feature_date"),
        "weekly_overlay_date": row.get("weekly_overlay_date"),
        "numeric_features": dict(row.get("numeric_features") or {}),
        "categorical_labels": dict(row.get("categorical_labels") or {}),
    }


def diff_rows(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> dict[str, Any]:
    e = normalized(expected)
    a = normalized(actual)
    diff: dict[str, Any] = {}
    for k in ("feature_date", "weekly_overlay_date"):
        if e[k] != a[k]:
            diff[k] = {"expected": e[k], "actual": a[k]}
    for domain in ("numeric_features", "categorical_labels"):
        keys = sorted(set(e[domain]) | set(a[domain]))
        domain_diff = {}
        for k in keys:
            if e[domain].get(k) != a[domain].get(k):
                domain_diff[k] = {"expected": e[domain].get(k), "actual": a[domain].get(k)}
        if domain_diff:
            diff[domain] = domain_diff
    return diff


def main() -> int:
    args = parse_args()
    repo = Path(args.repo)
    sys.path.insert(0, str(repo))
    sys.path.insert(0, str(repo / "src"))

    baseline_dir = Path(args.baseline_dir) if args.baseline_dir else (
        repo / "artifacts" / "current_run" / "01_state" / "fred_weekly"
    )
    baseline_path = baseline_dir / "signalforge_weekly_regime_feature_history_v1511.jsonl"
    fred_path = Path(args.fred_source) if args.fred_source else (
        repo / "artifacts" / "current_run" / "00_sources" / "fred"
        / "signalforge_fred_regime_pipeline.json"
    )
    market_path = Path(args.market_price) if args.market_price else (
        repo / "artifacts" / "current_run" / "00_sources" / "market_price"
        / "signalforge_qc_replay_market_price_behavior_input.json"
    )

    out_dir = Path(args.output_dir) if args.output_dir else (
        repo / "artifacts" / "current_run" / "01_state" / "fred_weekly"
    )
    candidate_path = out_dir / "signalforge_weekly_regime_feature_history_v1511.candidate.jsonl"
    final_path = out_dir / "signalforge_weekly_regime_feature_history_v1511.jsonl"
    summary_path = out_dir / "refresh_summary.json"

    for p in (baseline_path, fred_path, market_path, repo / "scripts" / "build_historical_regime_date_map.py"):
        if not p.exists():
            raise FileNotFoundError(p)

    baseline_rows = read_jsonl(baseline_path)
    baseline_by_date = {str(r["feature_date"]): r for r in baseline_rows}
    baseline_dates = sorted(baseline_by_date)
    if not baseline_dates:
        raise RuntimeError("Baseline v1.5.11 regime history is empty.")

    target = _date_str(args.target_date)
    if not target:
        raise ValueError(f"Invalid target date: {args.target_date}")

    fred_source = read_json(fred_path)
    market_source = read_json(market_path)
    if not isinstance(fred_source, Mapping):
        raise TypeError("Canonical FRED source must be a JSON object.")

    builder = importlib.import_module("scripts.build_historical_regime_date_map")
    build_asof = getattr(builder, "_build_weekly_context_asof")

    source_rows, source_resolution = resolve_fred_rows(builder, fred_source)
    source_rows = [dict(r) for r in source_rows if _row_date(r)]
    source_rows.sort(key=lambda r: _row_date(r) or "")
    source_dates = [_row_date(r) for r in source_rows]
    source_dates_nonnull = [d for d in source_dates if d is not None]
    if len(source_dates_nonnull) != len(source_rows):
        raise RuntimeError("Some resolved FRED rows do not have usable dates.")

    market_dates, market_resolution = resolve_market_dates(
        market_source,
        baseline_dates[0],
        target,
    )
    if not market_dates:
        raise RuntimeError("No target market dates resolved.")
    if market_dates[-1] != target:
        raise RuntimeError(
            f"Canonical market-price calendar is not current to target: "
            f"resolved max={market_dates[-1]} target={target}"
        )

    # Require all historical baseline dates to still be represented by the market calendar.
    missing_baseline_dates = sorted(set(baseline_dates) - set(market_dates))
    if missing_baseline_dates:
        raise RuntimeError(
            f"Market calendar is missing {len(missing_baseline_dates)} baseline dates; "
            f"sample={missing_baseline_dates[:10]}"
        )

    built_rows: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    for idx, d in enumerate(market_dates, 1):
        qd = date.fromisoformat(d)
        pos = bisect.bisect_right(source_dates_nonnull, d) - 1
        if pos < 0:
            failures.append({"feature_date": d, "reason": "no_fred_row_on_or_before_date"})
            continue
        matched = source_rows[pos]

        weekly_context, weekly_failure = build_asof(
            source_regime=fred_source,
            source_rows=source_rows[: pos + 1],
            quote_date=qd,
            matched_row=matched,
            max_macro_lookback_months=args.max_macro_lookback_months,
            periods=args.periods,
            weekly_lookback_days=args.weekly_lookback_days,
        )
        if weekly_failure:
            failures.append({
                "feature_date": d,
                "reason": "weekly_context_failure",
                "detail": weekly_failure,
            })
            continue
        if not isinstance(weekly_context, Mapping):
            failures.append({"feature_date": d, "reason": "weekly_context_not_mapping"})
            continue

        try:
            built_rows.append(build_feature_row(d, weekly_context))
        except Exception as exc:
            failures.append({"feature_date": d, "reason": "feature_row_build_failed", "detail": str(exc)})

        if idx % 100 == 0 or idx == len(market_dates):
            print(f"built {idx:,}/{len(market_dates):,} target dates")

    built_by_date = {str(r["feature_date"]): r for r in built_rows}

    parity_mismatches: list[dict[str, Any]] = []
    for d in baseline_dates:
        actual = built_by_date.get(d)
        if actual is None:
            parity_mismatches.append({"feature_date": d, "reason": "missing_rebuilt_row"})
            continue
        diff = diff_rows(baseline_by_date[d], actual)
        if diff:
            parity_mismatches.append({"feature_date": d, "diff": diff})

    chronological_violations = [
        {
            "feature_date": r["feature_date"],
            "weekly_overlay_date": r["weekly_overlay_date"],
        }
        for r in built_rows
        if r.get("weekly_overlay_date") and r["weekly_overlay_date"] > r["feature_date"]
    ]

    expected_count = len(market_dates)
    ready = (
        not failures
        and not chronological_violations
        and len(built_rows) == expected_count
        and built_rows
        and built_rows[-1]["feature_date"] == target
    )

    summary = {
        "artifact_type": "signalforge_forecast_weekly_regime_history_refresh",
        "version": "1.5.11",
        "refresh_runner_version": "1.0.4",
        "target_date": target,
        "is_ready": bool(ready),
        "refresh_policy": "full_current_vintage_rebaseline",
        "historical_parity_role": "diagnostic_only_not_acceptance_gate",
        "rebaseline_reason": (
            "Current workflow is intentionally rebuilding historical State from refreshed "
            "canonical authorities. Existing options history is also changing, so preserving "
            "the prior v1.5.11 FRED vintage would create a mixed historical basis."
        ),
        "source": str(fred_path),
        "market_price_calendar_source": str(market_path),
        "historical_builder": str(repo / "scripts" / "build_historical_regime_date_map.py"),
        "baseline": str(baseline_path),
        "candidate": str(candidate_path),
        "parameters": {
            "max_macro_lookback_months": args.max_macro_lookback_months,
            "periods": args.periods,
            "weekly_lookback_days": args.weekly_lookback_days,
        },
        "source_row_resolution": source_resolution,
        "market_date_resolution": market_resolution,
        "baseline_date_count": len(baseline_dates),
        "target_market_date_count": expected_count,
        "rebuilt_date_count": len(built_rows),
        "new_date_count": len(set(market_dates) - set(baseline_dates)),
        "date_range": [market_dates[0], market_dates[-1]],
        "failure_count": len(failures),
        "failure_sample": failures[:20],
        "parity_mismatch_count": len(parity_mismatches),
        "parity_mismatch_sample": parity_mismatches[:20],
        "chronology_violation_count": len(chronological_violations),
        "chronology_violation_sample": chronological_violations[:20],
        "baseline_sha256": sha256(baseline_path),
        "fred_source_sha256": sha256(fred_path),
        "market_price_sha256": sha256(market_path),
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    if ready:
        write_jsonl(candidate_path, built_rows)
        summary["candidate_sha256"] = sha256(candidate_path)
        summary["baseline_replaced"] = False
    else:
        summary["candidate_written"] = False
        summary["baseline_replaced"] = False

    write_json(summary_path, summary)

    print("\n--- weekly regime full rebaseline compact ---")
    print(f"is_ready:                  {ready}")
    print(f"baseline dates:            {len(baseline_dates):,}")
    print(f"target market dates:       {expected_count:,}")
    print(f"rebuilt dates:             {len(built_rows):,}")
    print(f"new dates:                 {summary['new_date_count']:,}")
    print(f"historical rows changed:   {len(parity_mismatches):,}  (diagnostic)")
    print(f"chronology violations:     {len(chronological_violations):,}")
    print(f"build failures:            {len(failures):,}")
    print(f"date range:                {market_dates[0]} .. {market_dates[-1]}")
    print(f"summary:                   {summary_path}")

    if not ready:
        if candidate_path.exists():
            candidate_path.unlink()
        print("\nSTATUS: BLOCKED — baseline preserved; no replacement performed.")
        return 2

    # Candidate passed every gate. Atomically replace the baseline/current-run file.
    candidate_hash = summary["candidate_sha256"]
    candidate_path.replace(final_path)
    final_hash = sha256(final_path)
    if final_hash != candidate_hash:
        raise RuntimeError("Post-replacement SHA256 mismatch.")

    summary["final_path"] = str(final_path)
    summary["final_sha256"] = final_hash
    summary["baseline_replaced"] = True
    write_json(summary_path, summary)

    print(f"final:                     {final_path}")
    print(f"final sha256:              {final_hash}")
    print("\nSTATUS: READY_FOR_DOWNSTREAM_USE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
