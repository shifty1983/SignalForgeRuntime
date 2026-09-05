from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.124"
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
    "artifacts/current_run/04_current_calibrated_forecast_snapshot_recovery"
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

DATE_LEAVES = {
    "decision_date", "as_of", "as_of_date", "forecast_date",
    "observation_date", "quote_date", "date",
}
SYMBOL_LEAVES = {"symbol", "underlying_symbol"}
HORIZON_LEAVES = {"horizon_days", "forecast_horizon_days", "horizon"}

HISTORY_TERMS = (
    "history", "historical", "training", "label", "target_history",
)
GOOD_TERMS = (
    "calibrated", "current", "forecast", "replay", "v148",
)

MAX_FULL_SCAN_BYTES = 300_000_000
MAX_METADATA_BYTES = 30_000_000


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def safe_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_METADATA_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                out.update(flatten(v, p))
            elif isinstance(v, list):
                out[p] = v
            else:
                out[p] = v
    return out


def leaf(path: str) -> str:
    return path.rsplit(".", 1)[-1].lower()


def identity_from_flat(flat: dict[str, Any]) -> tuple[str | None, int | None, str | None, dict[str, str | None]]:
    sym_candidates = [(p, v) for p, v in flat.items() if leaf(p) in SYMBOL_LEAVES and v not in (None, "")]
    hor_candidates = [(p, v) for p, v in flat.items() if leaf(p) in HORIZON_LEAVES and v is not None]
    date_candidates = [(p, v) for p, v in flat.items() if leaf(p) in DATE_LEAVES and v not in (None, "")]

    sym_candidates.sort(key=lambda x: (len(x[0]), x[0]))
    hor_candidates.sort(key=lambda x: (len(x[0]), x[0]))
    date_candidates.sort(key=lambda x: (
        0 if "decision_date" in x[0].lower() else 1,
        0 if "as_of" in x[0].lower() else 1,
        len(x[0]), x[0]
    ))

    sym = str(sym_candidates[0][1]).strip().upper() if sym_candidates else None

    horizon = None
    if hor_candidates:
        try:
            horizon = int(float(hor_candidates[0][1]))
        except (TypeError, ValueError):
            pass

    dat = str(date_candidates[0][1])[:10] if date_candidates else None

    return sym, horizon, dat, {
        "symbol_path": sym_candidates[0][0] if sym_candidates else None,
        "horizon_path": hor_candidates[0][0] if hor_candidates else None,
        "date_path": date_candidates[0][0] if date_candidates else None,
    }


def opportunity_keys(path: Path) -> set[tuple[str, int]]:
    keys = set()
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                continue
            sym = str(row.get("symbol") or "").strip().upper()
            h = row.get("horizon_days")
            d = str(row.get("decision_date") or "")[:10]
            if d == DAY and sym and h is not None:
                keys.add((sym, int(h)))
    return keys


def file_role_score(path: Path) -> int:
    s = str(path).lower().replace("\\", "/")
    score = 0
    for t in GOOD_TERMS:
        if t in s:
            score += 20
    for t in HISTORY_TERMS:
        if t in s:
            score -= 120
    if "02b_forecast_history" in s:
        score -= 300
    if "current" in path.name.lower():
        score += 30
    if "v148" in s:
        score += 40
    if "calibrated" in s:
        score += 50
    return score


def extract_refs(obj: Any, prefix: str = "") -> list[dict[str, str]]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            out.extend(extract_refs(v, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(extract_refs(v, f"{prefix}[{i}]"))
    elif isinstance(obj, str):
        low = obj.lower()
        if any(ext in low for ext in (".jsonl", ".ndjson", ".json", ".csv", ".parquet")):
            out.append({"json_path": prefix, "value": obj})
    return out


def metadata_inventory(root: Path) -> list[dict[str, Any]]:
    out = []
    for p in root.rglob("*.json"):
        if not p.is_file() or p.stat().st_size > MAX_METADATA_BYTES:
            continue
        try:
            obj = read_json(p)
        except Exception:
            continue

        refs = extract_refs(obj)
        scalars = {}
        def walk(v: Any, prefix=""):
            if isinstance(v, dict):
                for k, vv in v.items():
                    pp = f"{prefix}.{k}" if prefix else str(k)
                    if not isinstance(vv, (dict, list)):
                        low = pp.lower()
                        if any(t in low for t in (
                            "decision", "date", "row_count", "forecast_count",
                            "symbol_count", "horizon", "version", "ready",
                            "model_map", "input", "output"
                        )):
                            scalars[pp] = vv
                    walk(vv, pp)
            elif isinstance(v, list):
                for i, vv in enumerate(v):
                    walk(vv, f"{prefix}[{i}]")
        walk(obj)

        out.append({
            "path": str(p),
            "relative": p.relative_to(root).as_posix(),
            "size": p.stat().st_size,
            "role_score": file_role_score(p),
            "refs": refs[:500],
            "scalars": scalars,
        })
    return sorted(out, key=lambda r: (-r["role_score"], r["relative"]))


def row_product_candidates(root: Path, metadata: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ref_values = set()
    for m in metadata:
        for r in m["refs"]:
            ref_values.add(r["value"].replace("\\", "/").lower())

    rows = []
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in {".jsonl", ".ndjson", ".json"}:
            continue
        if p.suffix.lower() == ".json" and ("summary" in p.name.lower() or "manifest" in p.name.lower()):
            continue

        score = file_role_score(p)
        ps = str(p).replace("\\", "/").lower()
        if any(p.name.lower() in rv or ps.endswith(rv) for rv in ref_values):
            score += 40

        rows.append({
            "path": str(p),
            "relative": p.relative_to(root).as_posix(),
            "size": p.stat().st_size,
            "role_score": score,
            "history_like": any(t in ps for t in HISTORY_TERMS) or "02b_forecast_history" in ps,
            "full_scan_eligible": (
                p.stat().st_size <= MAX_FULL_SCAN_BYTES
                and not any(t in ps for t in HISTORY_TERMS)
                and "02b_forecast_history" not in ps
            ),
        })

    return sorted(rows, key=lambda r: (-r["role_score"], r["size"], r["relative"]))


def probe_rows(path: Path, n: int = 4) -> dict[str, Any]:
    head = []
    tail = []
    if path.suffix.lower() not in {".jsonl", ".ndjson"}:
        try:
            obj = read_json(path)
        except Exception:
            return {"head": [], "tail": []}
        if isinstance(obj, list):
            vals = [x for x in obj if isinstance(x, dict)]
        elif isinstance(obj, dict):
            vals = []
            for k in ("rows", "forecasts", "items", "data"):
                if isinstance(obj.get(k), list):
                    vals = [x for x in obj[k] if isinstance(x, dict)]
                    break
        else:
            vals = []
        return {"head": vals[:n], "tail": vals[-n:]}

    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for _ in range(n):
            line = f.readline()
            if not line:
                break
            try:
                x = json.loads(line)
            except Exception:
                continue
            if isinstance(x, dict):
                head.append(x)

    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            f.seek(max(0, size - 2_000_000))
            blob = f.read().decode("utf-8", errors="ignore")
        for line in blob.splitlines()[-30:]:
            try:
                x = json.loads(line)
            except Exception:
                continue
            if isinstance(x, dict):
                tail.append(x)
        tail = tail[-n:]
    except OSError:
        pass

    return {"head": head, "tail": tail}


def target_path_score(path: str, target: str) -> int:
    low = path.lower()
    l = leaf(path)
    score = 0
    if l == target:
        score += 120
    elif target in l:
        score += 90
    elif target in low:
        score += 60
    if "forecast" in low:
        score += 25
    if "calibrated" in low:
        score += 15
    if "auxiliary" in low and "diagnostic" in low:
        score -= 60
    if "diagnostic" in low:
        score -= 40
    if "provenance" in low:
        score -= 60
    if l.startswith("forward_"):
        score -= 1000
    return score


def scan_candidate(path: Path, opp_keys: set[tuple[str, int]]) -> dict[str, Any]:
    if path.suffix.lower() in {".jsonl", ".ndjson"}:
        iterator = None
        f = path.open("r", encoding="utf-8-sig", errors="ignore")
        def rows():
            try:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        yield obj
            finally:
                f.close()
        iterator = rows()
    else:
        obj = read_json(path)
        vals = None
        if isinstance(obj, list):
            vals = [x for x in obj if isinstance(x, dict)]
        elif isinstance(obj, dict):
            for k in ("rows", "forecasts", "items", "data"):
                if isinstance(obj.get(k), list):
                    vals = [x for x in obj[k] if isinstance(x, dict)]
                    break
        if vals is None:
            vals = []
        iterator = iter(vals)

    total = 0
    current_rows = 0
    key_counts = Counter()
    current_key_counts = Counter()
    id_paths = Counter()
    target_counts = {t: Counter() for t in TARGETS}
    target_numeric_keys = {t: set() for t in TARGETS}
    forward_label_paths = Counter()

    for row in iterator:
        total += 1
        flat = flatten(row)
        sym, hor, dat, paths = identity_from_flat(flat)

        for _, p in paths.items():
            if p:
                id_paths[p] += 1

        for p, v in flat.items():
            if leaf(p).startswith("forward_") and finite(v) is not None:
                forward_label_paths[p] += 1

        if sym is None or hor is None:
            continue

        key = (sym, hor)
        key_counts[key] += 1

        is_current = dat == DAY
        # Exact 965-row snapshot products sometimes omit date because the
        # containing artifact itself is current-date scoped. Do not infer this
        # for large/multirow files; the classifier handles it after the scan.
        if is_current:
            current_rows += 1
            current_key_counts[key] += 1

        if key not in opp_keys:
            continue

        if not is_current and dat is not None:
            continue

        nums = {p: finite(v) for p, v in flat.items()}
        nums = {p: v for p, v in nums.items() if v is not None}

        for target in TARGETS:
            ranked = [
                (target_path_score(p, target), p)
                for p in nums
                if target_path_score(p, target) > 0
            ]
            ranked.sort(key=lambda x: (-x[0], len(x[1]), x[1]))
            if ranked:
                _, p = ranked[0]
                target_counts[target][p] += 1
                target_numeric_keys[target].add(key)

    unique_keys = len(key_counts)
    duplicates = sum(v - 1 for v in key_counts.values() if v > 1)
    current_unique = len(current_key_counts)
    current_duplicates = sum(v - 1 for v in current_key_counts.values() if v > 1)

    implicit_snapshot = (
        total == EXPECTED_ROWS
        and unique_keys == EXPECTED_ROWS
        and duplicates == 0
        and all(k in opp_keys for k in key_counts)
    )

    if current_rows > 0:
        matched_current_keys = {k for k in current_key_counts if k in opp_keys}
        matched = len(matched_current_keys)
        duplicate_scope = current_duplicates
        snapshot_mode = "explicit_2026_08_27"
    elif implicit_snapshot:
        matched = EXPECTED_ROWS
        duplicate_scope = 0
        snapshot_mode = "implicit_exact_965_snapshot"
    else:
        matched = 0
        duplicate_scope = duplicates
        snapshot_mode = "not_current_snapshot"

    selected_paths = {
        t: (target_counts[t].most_common(1)[0][0] if target_counts[t] else None)
        for t in TARGETS
    }
    selected_coverage = {
        t: len(target_numeric_keys[t]) if snapshot_mode != "not_current_snapshot" else 0
        for t in TARGETS
    }

    full_targets = sum(v == EXPECTED_ROWS for v in selected_coverage.values())

    return {
        "path": str(path),
        "total_rows": total,
        "unique_symbol_horizon_keys": unique_keys,
        "duplicate_symbol_horizon_key_count": duplicates,
        "current_date_rows": current_rows,
        "current_unique_keys": current_unique,
        "current_duplicate_key_count": current_duplicates,
        "snapshot_mode": snapshot_mode,
        "matched_opportunity_keys": matched,
        "selected_target_paths": selected_paths,
        "selected_target_coverage": selected_coverage,
        "full_coverage_target_count": full_targets,
        "forward_label_paths": dict(forward_label_paths.most_common(50)),
        "identity_path_counts": dict(id_paths.most_common(30)),
        "is_exact_current_population": (
            matched == EXPECTED_ROWS and duplicate_scope == 0
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    root = repo / FORECAST_ROOT_REL
    opp_rows = repo / OPP_ROWS_REL
    opp_summary = repo / OPP_SUMMARY_REL

    if not root.is_dir():
        raise RuntimeError(f"Forecast root missing: {root}")
    if not opp_rows.is_file():
        raise RuntimeError(f"Opportunity rows missing: {opp_rows}")
    if not opp_summary.is_file():
        raise RuntimeError(f"Opportunity summary missing: {opp_summary}")

    opp_keys = opportunity_keys(opp_rows)
    if len(opp_keys) != EXPECTED_ROWS:
        raise RuntimeError(f"Opportunity keys {len(opp_keys)} != {EXPECTED_ROWS}")

    print("--- current calibrated Forecast snapshot recovery v1.0.124 ---", flush=True)
    print(f"forecast root:               {root}", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"Opportunity keys:            {len(opp_keys)}", flush=True)
    print("historical training labels:  NOT AUTHORIZED AS FORECASTS", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("Construction enumeration:    NOT RUN", flush=True)
    print(flush=True)

    metadata = metadata_inventory(root)
    candidates = row_product_candidates(root, metadata)

    print("--- Stage 02 file inventory ---", flush=True)
    for rec in candidates:
        print(
            f"score={rec['role_score']:>4} "
            f"size={rec['size']:>12} "
            f"scan={str(rec['full_scan_eligible']):<5} "
            f"{rec['relative']}",
            flush=True,
        )
    print()

    print("--- Stage 02 summaries / manifests ---", flush=True)
    for rec in metadata:
        print(f"[{rec['relative']}] score={rec['role_score']}", flush=True)
        for k, v in list(rec["scalars"].items())[:80]:
            print(f"  {k}: {v}", flush=True)
        for r in rec["refs"][:60]:
            print(f"  REF {r['json_path']}: {r['value']}", flush=True)
    print()

    probes = []
    scans = []

    for rec in candidates:
        p = Path(rec["path"])
        probe = probe_rows(p)
        flat_head = flatten(probe["head"][0]) if probe["head"] else {}
        flat_tail = flatten(probe["tail"][-1]) if probe["tail"] else {}
        probes.append({
            "path": str(p),
            "relative": rec["relative"],
            "head_identity": identity_from_flat(flat_head)[:3] if flat_head else None,
            "tail_identity": identity_from_flat(flat_tail)[:3] if flat_tail else None,
            "head_fields": sorted(flat_head)[:250],
            "tail_fields": sorted(flat_tail)[:250],
        })

        print(f"[PROBE] {rec['relative']}", flush=True)
        if probes[-1]["head_identity"]:
            print(f"  head identity={probes[-1]['head_identity']}", flush=True)
        if probes[-1]["tail_identity"]:
            print(f"  tail identity={probes[-1]['tail_identity']}", flush=True)

        if not rec["full_scan_eligible"]:
            print("  full scan: SKIPPED (historical/large product)", flush=True)
            continue

        print("  full scan: begin", flush=True)
        scan = scan_candidate(p, opp_keys)
        scan["relative"] = rec["relative"]
        scan["role_score"] = rec["role_score"]
        scans.append(scan)
        print(
            f"  snapshot={scan['snapshot_mode']} "
            f"match={scan['matched_opportunity_keys']}/{EXPECTED_ROWS} "
            f"dups={scan['duplicate_symbol_horizon_key_count']} "
            f"full_targets={scan['full_coverage_target_count']}",
            flush=True,
        )

    exact = [
        s for s in scans
        if s["is_exact_current_population"]
    ]
    exact.sort(
        key=lambda s: (
            -s["full_coverage_target_count"],
            -s["role_score"],
            s["path"],
        )
    )

    selected = exact[0] if exact else None

    blockers = []
    if selected is None:
        blockers.append("no_exact_965_row_current_calibrated_forecast_snapshot_found")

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

    if selected is not None:
        for target in essential:
            if selected["selected_target_coverage"].get(target, 0) != EXPECTED_ROWS:
                blockers.append(f"selected_snapshot_missing_target:{target}")

        if selected["forward_label_paths"]:
            # A legitimate current snapshot may carry diagnostics, but should not
            # use forward_* labels as selected forecast fields.
            bad_selected = [
                p for p in selected["selected_target_paths"].values()
                if p and leaf(p).startswith("forward_")
            ]
            if bad_selected:
                blockers.append("selected_forecast_paths_use_forward_outcome_labels")

    is_ready = not blockers

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    report = {
        "artifact_type": "signalforge_current_calibrated_forecast_snapshot_recovery",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "mutation": "none",
        "forecast_root": str(root),
        "metadata_inventory": metadata,
        "row_product_candidates": candidates,
        "probes": probes,
        "full_scans": scans,
        "selected_current_forecast_snapshot": selected,
        "is_ready": is_ready,
        "decision": (
            "CURRENT_CALIBRATED_FORECAST_SNAPSHOT_RECOVERED"
            if is_ready
            else "CURRENT_CALIBRATED_FORECAST_SNAPSHOT_NOT_YET_PROVEN"
        ),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "historical_forward_labels_authorized_as_forecasts": False,
            "history_training_product_authorized_for_current_join": False,
            "strategy_family_eligibility_used": False,
            "construction_enumeration_run": False,
        },
        "next_gate": (
            "REBUILD_SEARCH_REQUEST_FROM_CURRENT_FORECAST_PLUS_OPPORTUNITY"
            if is_ready
            else "FOLLOW_STAGE02_SUMMARY_TO_EXACT_CURRENT_FORECAST_OUTPUT"
        ),
    }

    out_path = out_dir / "current_calibrated_forecast_snapshot_recovery_summary_v1124.json"
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- selected current Forecast snapshot ---", flush=True)
    if selected is None:
        print("NONE", flush=True)
    else:
        print(f"path:                         {selected['path']}", flush=True)
        print(f"snapshot mode:                {selected['snapshot_mode']}", flush=True)
        print(f"matching Opportunity keys:    {selected['matched_opportunity_keys']}/{EXPECTED_ROWS}", flush=True)
        print(f"duplicate keys:               {selected['duplicate_symbol_horizon_key_count']}", flush=True)
        print("--- selected quantitative fields ---", flush=True)
        for target in TARGETS:
            print(
                f"{target:<28} "
                f"{selected['selected_target_coverage'].get(target, 0):>3}/{EXPECTED_ROWS} "
                f"path={selected['selected_target_paths'].get(target)}",
                flush=True,
            )

    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {is_ready}", flush=True)
    print(f"decision:                     {report['decision']}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"next_gate:                     {report['next_gate']}", flush=True)
    print(f"summary:                       {out_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Current calibrated Forecast snapshot recovery blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
