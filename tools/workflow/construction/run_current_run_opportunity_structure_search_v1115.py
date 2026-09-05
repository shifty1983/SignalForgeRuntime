from __future__ import annotations

import argparse
import json
import hashlib
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.115"
DECISION_DATE = "2026-08-27"
EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}

OPP_DIR_REL = Path("artifacts/current_run/03_opportunity")
OPP_ROWS_REL = OPP_DIR_REL / "signalforge_forecast_native_opportunity_v1519.jsonl"
OPP_SUMMARY_REL = OPP_DIR_REL / "opportunity_stage_summary.json"

OUT_DIR_REL = Path("artifacts/current_run/04_construction_search_request_shadow")

FORBIDDEN_OUTPUT_KEY_TERMS = (
    "strategy_family",
    "strategy_eligib",
    "family_eligib",
)

SOURCE_PATHS = {
    "probability_up": (
        "forecast.probability_up",
        "opportunity.features.forecast.probability_up",
    ),
    "expected_return": (
        "forecast.expected_return",
        "opportunity.features.forecast.expected_return",
    ),
    "expected_absolute_move": (
        "forecast.expected_absolute_move",
        "opportunity.features.forecast.expected_absolute_move",
    ),
    "realized_volatility": (
        "forecast.realized_volatility",
        "opportunity.features.forecast.realized_volatility",
    ),
    "implied_volatility_change": (
        "forecast.implied_volatility_change",
        "opportunity.features.forecast.implied_volatility_change",
    ),
    "iv_realized_spread": (
        "forecast.iv_realized_spread",
        "opportunity.features.forecast.iv_realized_spread",
    ),
    "skew_forecast": (
        "forecast.skew_forecast",
        "opportunity.features.forecast.skew_forecast",
    ),
    "term_structure_forecast": (
        "forecast.term_structure_forecast",
        "opportunity.features.forecast.term_structure_forecast",
    ),
    "upside_tail": (
        "forecast.upside_tail",
        "opportunity.features.forecast.upside_tail",
    ),
    "downside_tail": (
        "forecast.downside_tail",
        "opportunity.features.forecast.downside_tail",
    ),
    "drawdown_before_upside": (
        "forecast.drawdown_before_upside",
        "opportunity.features.forecast.drawdown_before_upside",
    ),
}

IDENTITY_PATHS = {
    "symbol": (
        "symbol",
        "opportunity.symbol",
    ),
    "decision_date": (
        "decision_date",
        "as_of",
        "opportunity.as_of",
    ),
    "horizon_days": (
        "horizon_days",
        "forecast.timing.horizon_days",
        "opportunity.features.forecast.timing.horizon_days",
    ),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"Expected JSON object: {path}")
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


def get_path(row: dict[str, Any], dotted: str) -> Any:
    cur: Any = row
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def first_present(row: dict[str, Any], paths: tuple[str, ...]) -> tuple[Any, str | None]:
    for p in paths:
        v = get_path(row, p)
        if v is not None:
            return v, p
    return None, None


def identity(row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str | None]]:
    vals = {}
    src = {}
    for name, paths in IDENTITY_PATHS.items():
        v, p = first_present(row, paths)
        vals[name] = v
        src[name] = p
    if vals["horizon_days"] is not None:
        vals["horizon_days"] = int(vals["horizon_days"])
    if vals["decision_date"] is not None:
        vals["decision_date"] = str(vals["decision_date"])[:10]
    return vals, src


def normalized_forecast(row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str | None]]:
    vals = {}
    src = {}
    for name, paths in SOURCE_PATHS.items():
        v, p = first_present(row, paths)
        vals[name] = v
        src[name] = p
    return vals, src


def evidence_projection(row: dict[str, Any]) -> dict[str, Any]:
    # Preserve upstream State/Forecast/Opportunity evidence, excluding strategy/family
    # provenance because it is not part of this architecture.
    opp = row.get("opportunity")
    forecast = row.get("forecast")
    state = None

    if isinstance(opp, dict):
        features = opp.get("features")
        if isinstance(features, dict):
            if forecast is None and isinstance(features.get("forecast"), dict):
                forecast = features.get("forecast")
            if isinstance(features.get("state"), dict):
                state = features.get("state")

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

    opp_metrics = {}
    if isinstance(opp, dict):
        for k, v in opp.items():
            low = k.lower()
            if low in {"symbol", "as_of", "decision_date", "features", "provenance"}:
                continue
            if "strategy" in low or "family" in low or "eligib" in low:
                continue
            if isinstance(v, (str, int, float, bool)) or v is None:
                opp_metrics[k] = v

    return {
        "forecast": scrub(forecast) if isinstance(forecast, dict) else None,
        "state": scrub(state) if isinstance(state, dict) else None,
        "opportunity_metrics": opp_metrics,
    }


def build_request(row: dict[str, Any]) -> dict[str, Any]:
    ident, ident_src = identity(row)
    fcst, fcst_src = normalized_forecast(row)

    request_id = f"{ident['symbol']}|{ident['decision_date']}|{ident['horizon_days']}"

    return {
        "artifact_type": "signalforge_structure_search_request_row",
        "schema_version": "structure_search_request.v1",
        "request_id": request_id,
        "symbol": ident["symbol"],
        "decision_date": ident["decision_date"],
        "horizon_days": ident["horizon_days"],
        "forecast": fcst,
        "evidence": evidence_projection(row),
        "source_mapping": {
            "identity": ident_src,
            "forecast": fcst_src,
        },
        "search_policy": {
            "structure_choice_deferred_to_construction_search": True,
            "execution_feasibility_deferred": True,
            "portfolio_allocation_deferred": True,
            "historical_expectancy_filter_applied": False,
        },
    }


def forbidden_paths(obj: Any, prefix: str = "") -> list[str]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            kp = f"{prefix}.{k}" if prefix else str(k)
            if any(t in k.lower() for t in FORBIDDEN_OUTPUT_KEY_TERMS):
                out.append(kp)
            out.extend(forbidden_paths(v, kp))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(forbidden_paths(v, f"{prefix}[{i}]"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    rows_path = repo / OPP_ROWS_REL
    summary_path = repo / OPP_SUMMARY_REL

    if not rows_path.is_file():
        raise RuntimeError(f"Current Opportunity rows missing: {rows_path}")
    if not summary_path.is_file():
        raise RuntimeError(f"Current Opportunity summary missing: {summary_path}")

    summary = read_json(summary_path)
    rows = read_jsonl(rows_path)

    if summary.get("is_ready") is not True:
        raise RuntimeError("Current Opportunity stage is not ready")
    if summary.get("decision") != "OPPORTUNITY_V1519_READY":
        raise RuntimeError(f"Unexpected Opportunity decision: {summary.get('decision')}")
    if str(summary.get("decision_date"))[:10] != DECISION_DATE:
        raise RuntimeError(
            f"Current Opportunity summary decision_date {summary.get('decision_date')} "
            f"!= {DECISION_DATE}"
        )

    current_rows = [
        r for r in rows
        if str(r.get("decision_date") or "")[:10] == DECISION_DATE
    ]

    symbols = sorted({
        str(r.get("symbol") or "").strip().upper()
        for r in current_rows
        if str(r.get("symbol") or "").strip()
    })
    horizons = sorted({
        int(r["horizon_days"])
        for r in current_rows
        if r.get("horizon_days") is not None
    })

    if len(current_rows) != EXPECTED_ROWS:
        raise RuntimeError(f"Current Opportunity row count {len(current_rows)} != {EXPECTED_ROWS}")
    if len(symbols) != EXPECTED_SYMBOLS:
        raise RuntimeError(f"Current Opportunity symbol count {len(symbols)} != {EXPECTED_SYMBOLS}")
    if set(horizons) != EXPECTED_HORIZONS:
        raise RuntimeError(f"Current Opportunity horizons {horizons} != {sorted(EXPECTED_HORIZONS)}")

    requests = [build_request(r) for r in current_rows]

    request_ids = Counter(r["request_id"] for r in requests)
    duplicates = sum(v - 1 for v in request_ids.values() if v > 1)
    bad_dates = sum(1 for r in requests if r["decision_date"] != DECISION_DATE)

    forbidden = []
    for i, r in enumerate(requests):
        for p in forbidden_paths(r):
            forbidden.append({"row_index": i, "path": p})

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_rows = out_dir / "signalforge_structure_search_request_rows_v1115.jsonl"
    with out_rows.open("w", encoding="utf-8", newline="\n") as f:
        for r in requests:
            f.write(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n")

    blockers = []
    if len(requests) != EXPECTED_ROWS:
        blockers.append("output_row_count_mismatch")
    if duplicates:
        blockers.append("duplicate_request_ids")
    if bad_dates:
        blockers.append("wrong_decision_date_rows")
    if forbidden:
        blockers.append("strategy_family_or_eligibility_fields_present")

    summary_out = {
        "artifact_type": "signalforge_current_run_structure_search_request_shadow",
        "runtime_version": VERSION,
        "is_ready": not blockers,
        "decision": (
            "CURRENT_RUN_STRUCTURE_SEARCH_REQUEST_READY"
            if not blockers
            else "CURRENT_RUN_STRUCTURE_SEARCH_REQUEST_BLOCKED"
        ),
        "decision_date": DECISION_DATE,
        "source_opportunity_rows": str(rows_path),
        "source_opportunity_rows_sha256": sha256_file(rows_path),
        "source_opportunity_summary": str(summary_path),
        "source_opportunity_summary_sha256": sha256_file(summary_path),
        "source_opportunity_decision": summary.get("decision"),
        "source_opportunity_row_count": len(current_rows),
        "source_opportunity_symbol_count": len(symbols),
        "source_opportunity_horizons": horizons,
        "output_request_rows": str(out_rows),
        "output_request_rows_sha256": sha256_file(out_rows),
        "output_request_row_count": len(requests),
        "duplicate_request_id_count": duplicates,
        "wrong_decision_date_row_count": bad_dates,
        "forbidden_strategy_family_or_eligibility_key_count": len(forbidden),
        "strategy_family_eligibility_layer_introduced": False,
        "policy": {
            "source_basis": "artifacts/current_run/03_opportunity",
            "strategy_family_eligibility_used": False,
            "historical_expectancy_filter_used": False,
            "execution_feasibility_applied": False,
            "portfolio_allocation_applied": False,
            "shadow_only": True,
        },
        "blockers": blockers,
        "blocker_count": len(blockers),
        "next_gate": "BIND_DIRECTLY_TO_CONSTRUCTION_SEARCH_SHADOW",
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }

    out_summary = out_dir / "structure_search_request_stage_summary_v1115.json"
    out_summary.write_text(
        json.dumps(summary_out, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("--- current-run Opportunity -> Structure Search Request v1.0.115 ---")
    print(f"source Opportunity:          {rows_path}")
    print(f"source summary:              {summary_path}")
    print(f"decision date:               {DECISION_DATE}")
    print(f"Opportunity rows:            {len(current_rows)}")
    print(f"symbols:                     {len(symbols)}")
    print(f"horizons:                    {horizons}")
    print(f"output requests:             {len(requests)}")
    print(f"duplicate request IDs:       {duplicates}")
    print(f"wrong-date requests:         {bad_dates}")
    print(f"strategy/family keys:        {len(forbidden)}")
    print("strategy family eligibility: NOT USED")
    print("shadow only:                 True")
    print()
    print("--- compact result ---")
    print(f"is_ready:                    {summary_out['is_ready']}")
    print(f"decision:                    {summary_out['decision']}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"rows:                         {out_rows}")
    print(f"summary:                      {out_summary}")

    if blockers:
        raise RuntimeError("Current-run Structure Search Request blocked: " + ",".join(blockers))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
