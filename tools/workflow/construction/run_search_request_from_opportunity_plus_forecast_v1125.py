from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.125"
DAY = "2026-08-27"
EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}

OPP_ROWS_REL = Path(
    "artifacts/current_run/03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)
OPP_SUMMARY_REL = Path(
    "artifacts/current_run/03_opportunity/opportunity_stage_summary.json"
)

FCST_ROWS_REL = Path(
    "artifacts/current_run/02_forecast/02C_frozen_v148/"
    "signalforge_calibrated_forecast_replay_v148.jsonl"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125"
)

FORECAST_FIELDS = (
    "probability_up",
    "expected_return",
    "expected_absolute_move",
    "realized_volatility",
    "implied_volatility_change",
    "iv_realized_spread",
    "skew_forecast",
    "term_structure_forecast",
    "upside_tail",
    "downside_tail",
    "drawdown_before_upside",
)

FORBIDDEN_KEY_TERMS = (
    "strategy_family",
    "strategy_eligib",
    "family_eligib",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: row is not object")
            rows.append(obj)
    return rows


def key_from_row(row: dict[str, Any]) -> tuple[str, int, str]:
    symbol = str(row.get("symbol") or "").strip().upper()
    horizon = int(row["horizon_days"])
    decision_date = str(
        row.get("decision_date")
        or row.get("as_of")
        or (
            row.get("opportunity", {}).get("as_of")
            if isinstance(row.get("opportunity"), dict)
            else ""
        )
    )[:10]
    return symbol, horizon, decision_date


def forecast_key(row: dict[str, Any]) -> tuple[str, int, str]:
    symbol = str(row.get("symbol") or "").strip().upper()
    horizon = int(row["horizon_days"])
    decision_date = str(
        row.get("decision_date")
        or row.get("as_of")
        or row.get("forecast_date")
        or ""
    )[:10]
    return symbol, horizon, decision_date


def scrub(obj: Any) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            low = str(k).lower()
            if "strategy" in low or "family" in low or "eligib" in low:
                continue
            out[k] = scrub(v)
        return out
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


def forbidden_paths(obj: Any, prefix: str = "") -> list[str]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            low = k.lower()
            if any(term in low for term in FORBIDDEN_KEY_TERMS):
                out.append(p)
            out.extend(forbidden_paths(v, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(forbidden_paths(v, f"{prefix}[{i}]"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    opp_rows_path = repo / OPP_ROWS_REL
    opp_summary_path = repo / OPP_SUMMARY_REL
    fcst_rows_path = repo / FCST_ROWS_REL

    for p in (opp_rows_path, opp_summary_path, fcst_rows_path):
        if not p.is_file():
            raise RuntimeError(f"missing required input: {p}")

    opp_summary = read_json(opp_summary_path)
    opp_rows = read_jsonl(opp_rows_path)
    fcst_rows = read_jsonl(fcst_rows_path)

    opp_current = [
        r for r in opp_rows
        if key_from_row(r)[2] == DAY
    ]
    fcst_current = [
        r for r in fcst_rows
        if forecast_key(r)[2] == DAY
    ]

    if len(opp_current) != EXPECTED_ROWS:
        raise RuntimeError(f"Opportunity rows {len(opp_current)} != {EXPECTED_ROWS}")
    if len(fcst_current) != EXPECTED_ROWS:
        raise RuntimeError(f"Forecast rows {len(fcst_current)} != {EXPECTED_ROWS}")

    opp_map = {}
    opp_dups = 0
    for r in opp_current:
        k = key_from_row(r)
        if k in opp_map:
            opp_dups += 1
        opp_map[k] = r

    fcst_map = {}
    fcst_dups = 0
    for r in fcst_current:
        k = forecast_key(r)
        if k in fcst_map:
            fcst_dups += 1
        fcst_map[k] = r

    opp_keys = set(opp_map)
    fcst_keys = set(fcst_map)

    if opp_dups:
        raise RuntimeError(f"Opportunity duplicate keys: {opp_dups}")
    if fcst_dups:
        raise RuntimeError(f"Forecast duplicate keys: {fcst_dups}")
    if opp_keys != fcst_keys:
        raise RuntimeError(
            f"Opportunity/Forecast key mismatch: "
            f"opp_only={len(opp_keys - fcst_keys)} "
            f"forecast_only={len(fcst_keys - opp_keys)}"
        )

    symbols = sorted({k[0] for k in opp_keys})
    horizons = sorted({k[1] for k in opp_keys})

    if len(symbols) != EXPECTED_SYMBOLS:
        raise RuntimeError(f"symbol count {len(symbols)} != {EXPECTED_SYMBOLS}")
    if set(horizons) != EXPECTED_HORIZONS:
        raise RuntimeError(f"horizons {horizons} != {sorted(EXPECTED_HORIZONS)}")

    output = []
    coverage = Counter()
    forbidden = []

    for symbol, horizon, decision_date in sorted(
        opp_keys, key=lambda x: (x[0], x[1])
    ):
        opp = opp_map[(symbol, horizon, decision_date)]
        fcst = fcst_map[(symbol, horizon, decision_date)]

        forecast_obj = fcst.get("forecast")
        if not isinstance(forecast_obj, dict):
            raise RuntimeError(
                f"{symbol}|{horizon}: frozen v1.4.8 row has no forecast object"
            )

        normalized = {}
        for field in FORECAST_FIELDS:
            value = forecast_obj.get(field)
            normalized[field] = value
            if value is not None:
                coverage[field] += 1

        request_id = f"{symbol}|{decision_date}|{horizon}"

        request = {
            "artifact_type": "signalforge_structure_search_request_row",
            "schema_version": "structure_search_request.v2",
            "request_id": request_id,
            "symbol": symbol,
            "decision_date": decision_date,
            "horizon_days": horizon,
            "forecast": normalized,
            "opportunity": scrub(opp),
            "forecast_source": {
                "artifact": str(fcst_rows_path),
                "forecast_runtime": "frozen_v1.4.8",
                "join_key": {
                    "symbol": symbol,
                    "horizon_days": horizon,
                    "decision_date": decision_date,
                },
            },
            "search_policy": {
                "structure_choice_deferred_to_construction_search": True,
                "execution_feasibility_deferred": True,
                "portfolio_allocation_deferred": True,
                "historical_expectancy_filter_applied": False,
                "forecast_conditioning_authorized": True,
            },
        }

        for hit in forbidden_paths(request):
            forbidden.append({
                "request_id": request_id,
                "path": hit,
            })

        output.append(request)

    duplicate_request_ids = sum(
        v - 1
        for v in Counter(r["request_id"] for r in output).values()
        if v > 1
    )

    blockers = []

    if len(output) != EXPECTED_ROWS:
        blockers.append("output_row_count_mismatch")
    if duplicate_request_ids:
        blockers.append("duplicate_request_ids")
    if forbidden:
        blockers.append("strategy_family_or_eligibility_fields_present")

    for field in FORECAST_FIELDS:
        if coverage[field] != EXPECTED_ROWS:
            blockers.append(
                f"forecast_field_not_full_coverage:{field}:{coverage[field]}"
            )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_rows = out_dir / "signalforge_structure_search_request_rows_v1125.jsonl"
    with out_rows.open("w", encoding="utf-8", newline="\n") as f:
        for row in output:
            f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")

    summary = {
        "artifact_type": "signalforge_structure_search_request_from_opportunity_plus_forecast",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "is_ready": not blockers,
        "decision": (
            "CURRENT_STRUCTURE_SEARCH_REQUEST_V2_READY"
            if not blockers
            else "CURRENT_STRUCTURE_SEARCH_REQUEST_V2_BLOCKED"
        ),
        "source_opportunity_rows": str(opp_rows_path),
        "source_opportunity_rows_sha256": sha256_file(opp_rows_path),
        "source_opportunity_decision": opp_summary.get("decision"),
        "source_forecast_rows": str(fcst_rows_path),
        "source_forecast_rows_sha256": sha256_file(fcst_rows_path),
        "join_key": ["symbol", "horizon_days", "decision_date"],
        "opportunity_row_count": len(opp_current),
        "forecast_row_count": len(fcst_current),
        "joined_request_row_count": len(output),
        "symbol_count": len(symbols),
        "horizons": horizons,
        "duplicate_opportunity_key_count": opp_dups,
        "duplicate_forecast_key_count": fcst_dups,
        "duplicate_request_id_count": duplicate_request_ids,
        "forecast_field_coverage": {
            field: coverage[field] for field in FORECAST_FIELDS
        },
        "forbidden_strategy_family_or_eligibility_key_count": len(forbidden),
        "strategy_family_eligibility_used": False,
        "output_rows": str(out_rows),
        "output_rows_sha256": sha256_file(out_rows),
        "policy": {
            "opportunity_mutated": False,
            "forecast_snapshot_mutated": False,
            "strategy_family_eligibility_used": False,
            "construction_enumeration_run": False,
            "execution_filter_applied": False,
            "historical_expectancy_filter_applied": False,
            "quantitative_forecast_source": "frozen calibrated v1.4.8 current snapshot",
            "opportunity_role": "characterization/context",
            "forecast_role": "quantitative distribution inputs",
        },
        "blockers": blockers,
        "blocker_count": len(blockers),
        "next_gate": (
            "RERUN_FORECAST_CONDITIONED_SEARCH_ENVELOPE"
            if not blockers
            else "RESOLVE_STRUCTURE_SEARCH_REQUEST_V2_BLOCKERS"
        ),
    }

    out_summary = out_dir / "structure_search_request_stage_summary_v1125.json"
    out_summary.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("--- Opportunity + calibrated Forecast -> Structure Search Request v1.0.125 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"Opportunity rows:            {len(opp_current)}", flush=True)
    print(f"Forecast rows:               {len(fcst_current)}", flush=True)
    print(f"joined requests:             {len(output)}", flush=True)
    print(f"symbols:                     {len(symbols)}", flush=True)
    print(f"horizons:                    {horizons}", flush=True)
    print(f"Opportunity duplicate keys:  {opp_dups}", flush=True)
    print(f"Forecast duplicate keys:     {fcst_dups}", flush=True)
    print(f"request duplicate IDs:       {duplicate_request_ids}", flush=True)
    print(f"strategy/family keys:        {len(forbidden)}", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("Construction enumeration:    NOT RUN", flush=True)
    print(flush=True)

    print("--- quantitative Forecast coverage ---", flush=True)
    for field in FORECAST_FIELDS:
        print(
            f"{field:<28} {coverage[field]:>3}/{EXPECTED_ROWS}",
            flush=True,
        )

    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                    {not blockers}", flush=True)
    print(f"decision:                    {summary['decision']}", flush=True)
    print(f"blocker_count:                {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"next_gate:                    {summary['next_gate']}", flush=True)
    print(f"rows:                         {out_rows}", flush=True)
    print(f"summary:                      {out_summary}", flush=True)

    if blockers:
        raise RuntimeError(
            "Opportunity + Forecast search-request materialization blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
