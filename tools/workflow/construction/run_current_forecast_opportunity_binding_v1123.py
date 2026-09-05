from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.123"
DAY = "2026-08-27"
EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}

FORECAST_ROOT_REL = Path("artifacts/current_run/02_forecast")
OPP_ROWS_REL = Path(
    "artifacts/current_run/03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)
OPP_SUMMARY_REL = Path(
    "artifacts/current_run/03_opportunity/opportunity_stage_summary.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_forecast_opportunity_binding_reconciliation"
)

TARGETS = (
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

IDENTITY_SYMBOL_PATHS = (
    "symbol",
    "underlying_symbol",
    "forecast.symbol",
    "identity.symbol",
)
IDENTITY_HORIZON_PATHS = (
    "horizon_days",
    "forecast_horizon_days",
    "horizon",
    "timing.horizon_days",
    "forecast.timing.horizon_days",
)
IDENTITY_DATE_PATHS = (
    "decision_date",
    "as_of",
    "as_of_date",
    "date",
    "forecast_date",
    "provenance.decision_date",
    "timing.decision_date",
)

TEXT_LIMIT = 20_000_000


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def get_path(row: dict[str, Any], dotted: str) -> Any:
    cur: Any = row
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def first_present(row: dict[str, Any], paths: tuple[str, ...]) -> Any:
    for p in paths:
        v = get_path(row, p)
        if v is not None:
            return v
    return None


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def flatten_numeric(obj: Any, prefix: str = "") -> dict[str, float]:
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                out.update(flatten_numeric(v, p))
            elif isinstance(v, list):
                continue
            else:
                x = finite(v)
                if x is not None:
                    out[p] = x
    return out


def row_identity(row: dict[str, Any]) -> tuple[str | None, int | None, str | None]:
    sym = first_present(row, IDENTITY_SYMBOL_PATHS)
    hor = first_present(row, IDENTITY_HORIZON_PATHS)
    dat = first_present(row, IDENTITY_DATE_PATHS)

    symbol = str(sym).strip().upper() if sym not in (None, "") else None

    horizon = None
    if hor is not None:
        try:
            horizon = int(float(hor))
        except (TypeError, ValueError):
            horizon = None

    d = str(dat)[:10] if dat not in (None, "") else None
    return symbol, horizon, d


def opportunity_keys(path: Path) -> tuple[set[tuple[str, int]], dict[str, Any]]:
    keys = set()
    symbols = Counter()
    horizons = Counter()
    rows = 0

    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            rows += 1
            sym = obj.get("symbol")
            hor = obj.get("horizon_days")
            if sym is None or hor is None:
                continue
            s = str(sym).upper()
            h = int(hor)
            keys.add((s, h))
            symbols[s] += 1
            horizons[h] += 1

    return keys, {
        "row_count": rows,
        "symbol_count": len(symbols),
        "horizon_counts": dict(sorted(horizons.items())),
        "key_count": len(keys),
    }


def candidate_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    out = []
    # Current-run forecast tree is expected to be small; recurse only here.
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in {".jsonl", ".ndjson", ".json"}:
            continue
        low = p.name.lower()
        if any(t in low for t in ("summary", "manifest", "contract", "lock")):
            # JSON summaries remain useful but not as row-product candidates.
            if p.suffix.lower() == ".json":
                continue
        out.append(p)
    return sorted(out)


def target_matches(path: str, target: str) -> int:
    low = path.lower()
    parts = low.split(".")
    score = 0
    if parts[-1] == target:
        score += 100
    if target in parts:
        score += 80
    if target in low:
        score += 50
    if "diagnostic" in low:
        score -= 60
    if "provenance" in low:
        score -= 50
    if low.endswith(".n") or low.endswith(".k"):
        score -= 100
    return score


def scan_jsonl(path: Path, opp_keys: set[tuple[str, int]]) -> dict[str, Any]:
    total = 0
    date_rows = 0
    keyed_rows = 0
    matching_keys = set()
    duplicate_keys = 0
    seen_keys = set()
    target_path_counts = {
        t: Counter() for t in TARGETS
    }
    target_numeric_rows = Counter()
    identity_fail = 0
    examples = defaultdict(list)

    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if not isinstance(row, dict):
                continue
            total += 1

            sym, hor, dat = row_identity(row)

            # Prefer explicit target date; if product has no date field at all,
            # keep rows and let key overlap decide.
            if dat is not None and dat != DAY:
                continue

            date_rows += 1
            if sym is None or hor is None:
                identity_fail += 1
                continue

            keyed_rows += 1
            key = (sym, hor)
            if key in seen_keys:
                duplicate_keys += 1
            else:
                seen_keys.add(key)

            if key not in opp_keys:
                continue

            matching_keys.add(key)
            nums = flatten_numeric(row)

            for target in TARGETS:
                ranked = [
                    (target_matches(p, target), p, v)
                    for p, v in nums.items()
                    if target_matches(p, target) > 0
                ]
                ranked.sort(key=lambda x: (-x[0], len(x[1]), x[1]))
                if ranked:
                    score, p, v = ranked[0]
                    target_numeric_rows[target] += 1
                    target_path_counts[target][p] += 1
                    if len(examples[target]) < 4:
                        examples[target].append({
                            "key": f"{sym}|{hor}",
                            "path": p,
                            "value": v,
                        })

    chosen_paths = {}
    for target, counts in target_path_counts.items():
        chosen_paths[target] = counts.most_common(10)

    full_targets = sum(
        1 for t in TARGETS
        if target_numeric_rows[t] == len(opp_keys)
    )

    return {
        "path": str(path),
        "size": path.stat().st_size,
        "total_rows": total,
        "candidate_date_rows": date_rows,
        "keyed_rows": keyed_rows,
        "matching_key_count": len(matching_keys),
        "matching_key_fraction": len(matching_keys) / len(opp_keys) if opp_keys else 0.0,
        "duplicate_identity_key_count": duplicate_keys,
        "identity_fail_count": identity_fail,
        "target_numeric_rows": dict(target_numeric_rows),
        "target_path_counts": chosen_paths,
        "target_examples": dict(examples),
        "full_coverage_target_count": full_targets,
        "score": (
            len(matching_keys) * 1000
            + full_targets * 100
            + sum(target_numeric_rows.values())
        ),
    }


def scan_json_container(path: Path, opp_keys: set[tuple[str, int]]) -> dict[str, Any] | None:
    try:
        obj = read_json(path)
    except Exception:
        return None

    rows = None
    if isinstance(obj, list):
        rows = [x for x in obj if isinstance(x, dict)]
    elif isinstance(obj, dict):
        for key in ("rows", "forecasts", "items", "data"):
            v = obj.get(key)
            if isinstance(v, list):
                rows = [x for x in v if isinstance(x, dict)]
                break

    if rows is None:
        return None

    tmp = path.with_suffix(path.suffix + ".scan_tmp_not_written")
    # Inline equivalent of JSONL scan.
    total = len(rows)
    matching_keys = set()
    seen_keys = set()
    duplicate_keys = 0
    target_path_counts = {t: Counter() for t in TARGETS}
    target_numeric_rows = Counter()
    date_rows = 0
    identity_fail = 0
    examples = defaultdict(list)

    for row in rows:
        sym, hor, dat = row_identity(row)
        if dat is not None and dat != DAY:
            continue
        date_rows += 1
        if sym is None or hor is None:
            identity_fail += 1
            continue
        key = (sym, hor)
        if key in seen_keys:
            duplicate_keys += 1
        else:
            seen_keys.add(key)
        if key not in opp_keys:
            continue
        matching_keys.add(key)
        nums = flatten_numeric(row)
        for target in TARGETS:
            ranked = [
                (target_matches(p, target), p, v)
                for p, v in nums.items()
                if target_matches(p, target) > 0
            ]
            ranked.sort(key=lambda x: (-x[0], len(x[1]), x[1]))
            if ranked:
                _, p, v = ranked[0]
                target_numeric_rows[target] += 1
                target_path_counts[target][p] += 1
                if len(examples[target]) < 4:
                    examples[target].append({
                        "key": f"{sym}|{hor}",
                        "path": p,
                        "value": v,
                    })

    full_targets = sum(
        1 for t in TARGETS
        if target_numeric_rows[t] == len(opp_keys)
    )

    return {
        "path": str(path),
        "size": path.stat().st_size,
        "total_rows": total,
        "candidate_date_rows": date_rows,
        "keyed_rows": len(seen_keys),
        "matching_key_count": len(matching_keys),
        "matching_key_fraction": len(matching_keys) / len(opp_keys) if opp_keys else 0.0,
        "duplicate_identity_key_count": duplicate_keys,
        "identity_fail_count": identity_fail,
        "target_numeric_rows": dict(target_numeric_rows),
        "target_path_counts": {
            t: c.most_common(10) for t, c in target_path_counts.items()
        },
        "target_examples": dict(examples),
        "full_coverage_target_count": full_targets,
        "score": (
            len(matching_keys) * 1000
            + full_targets * 100
            + sum(target_numeric_rows.values())
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    forecast_root = repo / FORECAST_ROOT_REL
    opp_rows = repo / OPP_ROWS_REL
    opp_summary = repo / OPP_SUMMARY_REL

    for p in (forecast_root, opp_rows, opp_summary):
        if not p.exists():
            raise RuntimeError(f"missing required input: {p}")

    opp_keys, opp_compact = opportunity_keys(opp_rows)
    if opp_compact["row_count"] != EXPECTED_ROWS:
        raise RuntimeError(f"Opportunity rows {opp_compact['row_count']} != {EXPECTED_ROWS}")
    if opp_compact["symbol_count"] != EXPECTED_SYMBOLS:
        raise RuntimeError(f"Opportunity symbols {opp_compact['symbol_count']} != {EXPECTED_SYMBOLS}")
    if set(opp_compact["horizon_counts"]) != EXPECTED_HORIZONS:
        raise RuntimeError("Opportunity horizon set mismatch")
    if len(opp_keys) != EXPECTED_ROWS:
        raise RuntimeError(f"Opportunity identity keys {len(opp_keys)} != {EXPECTED_ROWS}")

    files = candidate_files(forecast_root)
    if not files:
        raise RuntimeError(f"no forecast row candidates under {forecast_root}")

    print("--- current Forecast -> Opportunity binding reconciliation v1.0.123 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"Opportunity keys:            {len(opp_keys)}", flush=True)
    print(f"Forecast candidate files:    {len(files)}", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("Construction enumeration:    NOT RUN", flush=True)
    print(flush=True)

    scans = []
    for idx, path in enumerate(files, 1):
        print(
            f"[FORECAST {idx:2}/{len(files)}] inspect {path.relative_to(repo)}",
            flush=True,
        )
        if path.suffix.lower() in {".jsonl", ".ndjson"}:
            rec = scan_jsonl(path, opp_keys)
        else:
            rec = scan_json_container(path, opp_keys)
            if rec is None:
                continue
        scans.append(rec)
        print(
            f"  match={rec['matching_key_count']}/{len(opp_keys)} "
            f"full_targets={rec['full_coverage_target_count']} "
            f"rows={rec['total_rows']}",
            flush=True,
        )

    if not scans:
        raise RuntimeError("no readable forecast row products")

    scans.sort(key=lambda r: (-r["score"], -r["matching_key_count"], r["path"]))
    best = scans[0]

    selected_mapping = {}
    selected_coverage = {}
    for target in TARGETS:
        counts = best["target_path_counts"].get(target) or []
        selected_mapping[target] = counts[0][0] if counts else None
        selected_coverage[target] = best["target_numeric_rows"].get(target, 0)

    blockers = []
    if best["matching_key_count"] != EXPECTED_ROWS:
        blockers.append("forecast_product_does_not_cover_all_965_opportunity_keys")

    # These are essential to the first bounded search design.
    essential = (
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
    for target in essential:
        if selected_coverage.get(target, 0) != EXPECTED_ROWS:
            blockers.append(f"forecast_target_not_full_coverage:{target}")

    is_ready = not blockers

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    contract = {
        "artifact_type": "signalforge_current_forecast_opportunity_binding_candidate",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "forecast_product": best["path"],
        "forecast_key": ["symbol", "horizon_days"],
        "opportunity_product": str(opp_rows),
        "join_cardinality": "one_forecast_row_per_opportunity_symbol_horizon",
        "selected_forecast_mapping": selected_mapping,
        "selected_forecast_coverage_rows": selected_coverage,
        "strategy_family_eligibility_used": False,
        "construction_input_design": {
            "opportunity_supplies": "opportunity characterization and state context",
            "forecast_supplies": "quantitative forecast distribution inputs",
            "structure_search_request_consumes": "Opportunity + Forecast joined on symbol/horizon for decision date",
        },
    }
    contract_path = out_dir / "forecast_opportunity_binding_candidate_v1123.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_current_forecast_opportunity_binding_reconciliation",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "mutation": "none",
        "opportunity_compact": opp_compact,
        "forecast_candidate_count": len(scans),
        "forecast_candidates": scans,
        "selected_forecast_product": best,
        "selected_mapping": selected_mapping,
        "selected_coverage": selected_coverage,
        "is_ready": is_ready,
        "decision": (
            "CURRENT_FORECAST_OPPORTUNITY_JOIN_PROVEN"
            if is_ready
            else "CURRENT_FORECAST_OPPORTUNITY_JOIN_HAS_GAPS"
        ),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "opportunity_mutation_required": False,
            "strategy_family_eligibility_used": False,
            "construction_enumeration_run": False,
            "next_change_is_structure_search_request_adapter_only": is_ready,
        },
        "next_gate": (
            "REBUILD_SEARCH_REQUEST_FROM_OPPORTUNITY_PLUS_FORECAST"
            if is_ready
            else "RESOLVE_CURRENT_FORECAST_PRODUCT_GAPS"
        ),
        "contract_candidate": str(contract_path),
    }
    summary_path = out_dir / "forecast_opportunity_binding_summary_v1123.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- selected Forecast product ---", flush=True)
    print(f"path:                         {best['path']}", flush=True)
    print(f"matching Opportunity keys:    {best['matching_key_count']}/{EXPECTED_ROWS}", flush=True)
    print(f"duplicate identity keys:      {best['duplicate_identity_key_count']}", flush=True)
    print()
    print("--- quantitative forecast coverage ---", flush=True)
    for target in TARGETS:
        print(
            f"{target:<28} "
            f"{selected_coverage.get(target, 0):>3}/{EXPECTED_ROWS} "
            f"path={selected_mapping.get(target)}",
            flush=True,
        )

    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {is_ready}", flush=True)
    print(f"decision:                     {summary['decision']}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"next_gate:                     {summary['next_gate']}", flush=True)
    print(f"contract:                      {contract_path}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Current Forecast -> Opportunity binding reconciliation blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
