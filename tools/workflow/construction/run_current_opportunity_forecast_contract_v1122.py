from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.122"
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

REQ_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow/"
    "signalforge_structure_search_request_rows_v1115.jsonl"
)
REQ_SUMMARY_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow/"
    "structure_search_request_stage_summary_v1115.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_opportunity_forecast_contract_reconciliation"
)

TARGET_LEAVES = {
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
}

STRATEGY_TERMS = ("strategy", "family", "eligib")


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
                raise RuntimeError(f"{path}:{line_no}: row is not an object")
            rows.append(obj)
    return rows


def flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                out.update(flatten(v, p))
            elif isinstance(v, list):
                # Lists are recorded at container level only; no recursive explosion.
                out[p] = v
            else:
                out[p] = v
    else:
        out[prefix] = obj
    return out


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def leaf(path: str) -> str:
    return path.rsplit(".", 1)[-1]


def path_score(path: str) -> int:
    """
    Prefer actual forecast value paths over diagnostics/provenance/formulas.
    """
    low = path.lower()
    score = 0
    if ".forecast." in f".{low}.":
        score += 100
    if low.startswith("forecast."):
        score += 40
    if "features.forecast" in low:
        score += 30
    if "opportunity.features.forecast" in low:
        score += 25
    if "diagnostic" in low:
        score -= 80
    if "provenance" in low:
        score -= 70
    if "formula" in low:
        score -= 60
    if low.endswith(".n") or low.endswith(".k"):
        score -= 100
    if any(t in low for t in STRATEGY_TERMS):
        score -= 1000
    return score


def coverage_inventory(rows: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    present = Counter()
    nonnull = Counter()
    numeric = Counter()
    types = defaultdict(Counter)
    examples = defaultdict(list)

    for row in rows:
        flat = flatten(row)
        for path, value in flat.items():
            present[path] += 1
            types[path][type(value).__name__] += 1
            if value is not None:
                nonnull[path] += 1
            if finite(value) is not None:
                numeric[path] += 1
            if len(examples[path]) < 3 and value is not None:
                if value not in examples[path]:
                    examples[path].append(value)

    all_paths = {}
    for path in sorted(present):
        all_paths[path] = {
            "present_rows": present[path],
            "nonnull_rows": nonnull[path],
            "numeric_rows": numeric[path],
            "coverage_fraction": nonnull[path] / len(rows) if rows else 0.0,
            "numeric_coverage_fraction": numeric[path] / len(rows) if rows else 0.0,
            "types": dict(types[path]),
            "examples": examples[path],
            "leaf": leaf(path),
            "path_score": path_score(path),
        }

    target_paths = {}
    for target in sorted(TARGET_LEAVES):
        candidates = [
            (path, rec)
            for path, rec in all_paths.items()
            if rec["leaf"] == target
            and not any(t in path.lower() for t in STRATEGY_TERMS)
        ]
        candidates.sort(
            key=lambda x: (
                -x[1]["numeric_coverage_fraction"],
                -x[1]["coverage_fraction"],
                -x[1]["path_score"],
                len(x[0]),
                x[0],
            )
        )
        target_paths[target] = [
            {"path": p, **r}
            for p, r in candidates[:20]
        ]

    return all_paths, target_paths


def choose_mapping(target_paths: dict[str, Any]) -> dict[str, Any]:
    mapping = {}
    for target, candidates in target_paths.items():
        numeric_full = [
            c for c in candidates
            if c["numeric_coverage_fraction"] == 1.0
        ]
        if numeric_full:
            mapping[target] = {
                "status": "full_coverage_numeric",
                "selected_path": numeric_full[0]["path"],
                "candidate_count": len(candidates),
                "top_candidates": candidates[:5],
            }
            continue

        numeric_any = [
            c for c in candidates
            if c["numeric_coverage_fraction"] > 0
        ]
        if numeric_any:
            mapping[target] = {
                "status": "partial_numeric_coverage",
                "selected_path": numeric_any[0]["path"],
                "candidate_count": len(candidates),
                "top_candidates": candidates[:5],
            }
            continue

        nonnull_any = [
            c for c in candidates
            if c["coverage_fraction"] > 0
        ]
        if nonnull_any:
            mapping[target] = {
                "status": "non_numeric_or_partial",
                "selected_path": nonnull_any[0]["path"],
                "candidate_count": len(candidates),
                "top_candidates": candidates[:5],
            }
        else:
            mapping[target] = {
                "status": "not_found",
                "selected_path": None,
                "candidate_count": len(candidates),
                "top_candidates": candidates[:5],
            }
    return mapping


def get_path(row: dict[str, Any], dotted: str | None) -> Any:
    if not dotted:
        return None
    cur: Any = row
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def mapping_coverage(rows: list[dict[str, Any]], mapping: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for target, rec in mapping.items():
        p = rec["selected_path"]
        vals = [get_path(r, p) for r in rows] if p else []
        nonnull = sum(v is not None for v in vals)
        numeric = sum(finite(v) is not None for v in vals)
        nums = [finite(v) for v in vals]
        nums = [v for v in nums if v is not None]
        out[target] = {
            "selected_path": p,
            "nonnull_rows": nonnull,
            "numeric_rows": numeric,
            "coverage_fraction": nonnull / len(rows) if rows else 0.0,
            "numeric_coverage_fraction": numeric / len(rows) if rows else 0.0,
            "min": min(nums) if nums else None,
            "max": max(nums) if nums else None,
            "mean": (sum(nums) / len(nums)) if nums else None,
        }
    return out


def request_forecast_coverage(req_rows: list[dict[str, Any]]) -> dict[str, Any]:
    out = {}
    for target in sorted(TARGET_LEAVES):
        vals = []
        for r in req_rows:
            fc = r.get("forecast")
            vals.append(fc.get(target) if isinstance(fc, dict) else None)
        nonnull = sum(v is not None for v in vals)
        numeric = sum(finite(v) is not None for v in vals)
        out[target] = {
            "nonnull_rows": nonnull,
            "numeric_rows": numeric,
            "coverage_fraction": nonnull / len(req_rows) if req_rows else 0.0,
            "numeric_coverage_fraction": numeric / len(req_rows) if req_rows else 0.0,
        }
    return out


def identity_compact(rows: list[dict[str, Any]]) -> dict[str, Any]:
    symbols = Counter()
    horizons = Counter()
    dates = Counter()

    for r in rows:
        sym = r.get("symbol")
        if sym:
            symbols[str(sym).upper()] += 1
        h = r.get("horizon_days")
        if h is not None:
            horizons[int(h)] += 1

        d = (
            r.get("decision_date")
            or r.get("as_of")
            or (
                r.get("opportunity", {}).get("as_of")
                if isinstance(r.get("opportunity"), dict)
                else None
            )
        )
        if d:
            dates[str(d)[:10]] += 1

    return {
        "row_count": len(rows),
        "symbol_count": len(symbols),
        "horizon_counts": dict(sorted(horizons.items())),
        "date_counts": dict(sorted(dates.items())),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    opp_rows_path = repo / OPP_ROWS_REL
    opp_summary_path = repo / OPP_SUMMARY_REL
    req_rows_path = repo / REQ_ROWS_REL
    req_summary_path = repo / REQ_SUMMARY_REL

    for p in (
        opp_rows_path,
        opp_summary_path,
        req_rows_path,
        req_summary_path,
    ):
        if not p.is_file():
            raise RuntimeError(f"missing required input: {p}")

    opp_summary = read_json(opp_summary_path)
    req_summary = read_json(req_summary_path)
    opp_rows = read_jsonl(opp_rows_path)
    req_rows = read_jsonl(req_rows_path)

    opp_id = identity_compact(opp_rows)
    req_id = identity_compact(req_rows)

    if len(opp_rows) != EXPECTED_ROWS:
        raise RuntimeError(f"Opportunity row count {len(opp_rows)} != {EXPECTED_ROWS}")
    if opp_id["symbol_count"] != EXPECTED_SYMBOLS:
        raise RuntimeError(
            f"Opportunity symbol count {opp_id['symbol_count']} != {EXPECTED_SYMBOLS}"
        )
    if set(opp_id["horizon_counts"]) != EXPECTED_HORIZONS:
        raise RuntimeError(
            f"Opportunity horizon set {sorted(opp_id['horizon_counts'])} "
            f"!= {sorted(EXPECTED_HORIZONS)}"
        )

    print("--- current Opportunity forecast-contract reconciliation v1.0.122 ---", flush=True)
    print(f"Opportunity rows:            {len(opp_rows)}", flush=True)
    print(f"Opportunity symbols:         {opp_id['symbol_count']}", flush=True)
    print(f"Opportunity horizons:        {opp_id['horizon_counts']}", flush=True)
    print(f"v1.0.115 request rows:       {len(req_rows)}", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("Construction enumeration:    NOT RUN", flush=True)
    print(flush=True)

    print("inventory physical Opportunity paths...", flush=True)
    all_paths, target_paths = coverage_inventory(opp_rows)
    mapping = choose_mapping(target_paths)
    source_cov = mapping_coverage(opp_rows, mapping)
    req_cov = request_forecast_coverage(req_rows)

    print()
    print("--- target field reconciliation ---", flush=True)
    for target in sorted(TARGET_LEAVES):
        src = source_cov[target]
        rq = req_cov[target]
        print(
            f"{target:<28} "
            f"source={src['numeric_rows']:>3}/{len(opp_rows)} "
            f"request={rq['numeric_rows']:>3}/{len(req_rows)} "
            f"path={src['selected_path']}",
            flush=True,
        )

    required = (
        "expected_return",
        "expected_absolute_move",
        "realized_volatility",
        "implied_volatility_change",
        "skew_forecast",
        "term_structure_forecast",
        "upside_tail",
        "downside_tail",
        "drawdown_before_upside",
    )

    blockers = []
    source_required_full = True
    for target in required:
        if source_cov[target]["numeric_coverage_fraction"] != 1.0:
            source_required_full = False
            blockers.append(f"source_required_field_not_full_numeric:{target}")

    adapter_loss_fields = []
    for target in TARGET_LEAVES:
        if (
            source_cov[target]["numeric_rows"] > 0
            and req_cov[target]["numeric_rows"] == 0
        ):
            adapter_loss_fields.append(target)

    if not adapter_loss_fields:
        blockers.append("no_adapter_field_loss_detected_despite_v1121_failure")

    mapping_candidate = {
        target: rec["selected_path"]
        for target, rec in mapping.items()
        if rec["selected_path"] is not None
    }

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    mapping_path = out_dir / "current_opportunity_forecast_mapping_candidate_v1122.json"
    mapping_path.write_text(
        json.dumps({
            "artifact_type": "signalforge_current_opportunity_forecast_mapping_candidate",
            "runtime_version": VERSION,
            "decision_date": DAY,
            "mapping": mapping_candidate,
            "mapping_detail": mapping,
            "source_mapping_coverage": source_cov,
            "v1115_request_coverage": req_cov,
            "adapter_loss_fields": sorted(adapter_loss_fields),
            "strategy_family_eligibility_used": False,
        }, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    path_inventory = out_dir / "current_opportunity_field_inventory_v1122.json"
    path_inventory.write_text(
        json.dumps({
            "row_count": len(opp_rows),
            "all_paths": all_paths,
            "target_candidates": target_paths,
        }, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    is_ready = source_required_full and bool(adapter_loss_fields)

    summary = {
        "artifact_type": "signalforge_current_opportunity_forecast_contract_reconciliation",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "mutation": "none",
        "opportunity_identity": opp_id,
        "request_identity": req_id,
        "opportunity_summary_decision": opp_summary.get("decision"),
        "request_summary_decision": req_summary.get("decision"),
        "source_mapping_coverage": source_cov,
        "v1115_request_forecast_coverage": req_cov,
        "adapter_loss_fields": sorted(adapter_loss_fields),
        "mapping_candidate": mapping_candidate,
        "source_required_full_numeric": source_required_full,
        "is_ready": is_ready,
        "decision": (
            "V1115_FORECAST_MAPPING_BUG_PROVEN"
            if is_ready
            else "CURRENT_OPPORTUNITY_FORECAST_CONTRACT_HAS_GAPS"
        ),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "strategy_family_eligibility_used": False,
            "construction_enumeration_run": False,
            "source_or_core_mutation": False,
            "next_fix_is_adapter_only": is_ready,
        },
        "next_gate": (
            "REBUILD_STRUCTURE_SEARCH_REQUEST_ADAPTER_WITH_PHYSICAL_MAPPING"
            if is_ready
            else "RESOLVE_OPPORTUNITY_FORECAST_CONTRACT_GAPS"
        ),
        "mapping_candidate_path": str(mapping_path),
        "field_inventory_path": str(path_inventory),
    }

    summary_path = out_dir / "current_opportunity_forecast_contract_summary_v1122.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- adapter loss compact ---", flush=True)
    print(f"fields present upstream but absent in v1.0.115: {sorted(adapter_loss_fields)}", flush=True)
    print(f"required source full numeric: {source_required_full}", flush=True)
    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {is_ready}", flush=True)
    print(f"decision:                     {summary['decision']}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  NOTE/BLOCKER: {b}", flush=True)
    print(f"next_gate:                     {summary['next_gate']}", flush=True)
    print(f"mapping:                       {mapping_path}", flush=True)
    print(f"inventory:                     {path_inventory}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)

    if not is_ready:
        raise RuntimeError(
            "Opportunity forecast-contract reconciliation not ready: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
