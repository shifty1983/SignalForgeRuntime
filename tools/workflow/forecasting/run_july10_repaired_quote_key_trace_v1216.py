
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.216"

V1215_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_quote_offset_drift_reconciliation_v1215/"
    "historical_quote_offset_drift_reconciliation_evidence_v1215.json"
)
V1215_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_quote_offset_drift_reconciliation_v1215/"
    "historical_quote_offset_drift_reconciliation_summary_v1215.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_july10_repaired_quote_key_trace_v1216"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

# Explicitly named by v1.0.213 provenance. No discovery is allowed.
CANDIDATE_REL_PATHS = [
    Path(
        "artifacts/post_r5_recovered_quote_spread_repair_v121_20260820T174823Z/"
        "01_quote_enriched_impacted_recovered_option_rows.jsonl"
    ),
    Path(
        "artifacts/canonical_option_quote_repair_backup_20260714/"
        "signalforge_option_contract_execution_features_v21.pre_quote_repair.jsonl"
    ),
    Path(
        "artifacts/qc_replay_5y_behavior_inputs/"
        "signalforge_qc_replay_option_behavior_input.jsonl"
    ),
]

ALIASES = {
    "quote_date": [
        "quote_date", "date", "as_of", "decision_date",
        "observation_date", "trade_date",
    ],
    "symbol": [
        "symbol", "ticker", "underlying_symbol", "underlying_ticker",
    ],
    "expiration": [
        "expiration", "expiry", "expiration_date", "expiry_date",
    ],
    "option_type": [
        "option_type", "right", "put_call", "call_put", "type",
    ],
    "strike": [
        "strike", "strike_price",
    ],
    "bid": [
        "bid", "bid_price",
    ],
    "ask": [
        "ask", "ask_price",
    ],
    "delta": [
        "delta", "option_delta",
    ],
    "iv": [
        "implied_volatility", "implied_vol", "iv",
        "mark_iv", "mid_iv",
    ],
    "underlying": [
        "underlying_price", "underlying", "spot",
        "underlying_last", "stock_price",
    ],
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(v: Any) -> str:
    return re.sub(
        r"[^a-z0-9]+",
        "_",
        str(v).strip().lower(),
    ).strip("_")


def finite(v: Any) -> float | None:
    try:
        x = float(v)
    except Exception:
        return None
    return x if math.isfinite(x) else None


def normalize_type(v: Any) -> str | None:
    s = str(v).strip().lower() if v is not None else ""
    if s in {"c", "call", "calls"}:
        return "call"
    if s in {"p", "put", "puts"}:
        return "put"
    return None


def roughly_equal(a: Any, b: Any, tol: float = 1e-8) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    fa = finite(a)
    fb = finite(b)
    if fa is None or fb is None:
        return str(a).strip() == str(b).strip()
    return abs(fa - fb) <= tol


def bind_fields(obj: dict[str, Any]) -> dict[str, str | None]:
    by_norm = {}
    for key in obj:
        by_norm.setdefault(nk(key), key)

    out = {}
    for field, aliases in ALIASES.items():
        found = None
        for alias in aliases:
            hit = by_norm.get(nk(alias))
            if hit is not None:
                found = hit
                break
        out[field] = found
    return out


def get_bound(
    obj: dict[str, Any],
    bindings: dict[str, str | None],
    field: str,
) -> Any:
    key = bindings.get(field)
    return obj.get(key) if key else None


def exact_key(idx: dict[str, Any]) -> tuple[str, str, str, str, float]:
    return (
        str(idx["quote_date"])[:10],
        str(idx["symbol"]).upper().strip(),
        str(idx["expiration"])[:10],
        normalize_type(idx["option_type"]) or "",
        float(idx["strike"]),
    )


def object_key(
    obj: dict[str, Any],
    bindings: dict[str, str | None],
) -> tuple[str, str, str, str, float | None]:
    strike = finite(get_bound(obj, bindings, "strike"))
    return (
        str(get_bound(obj, bindings, "quote_date"))[:10],
        str(get_bound(obj, bindings, "symbol")).upper().strip(),
        str(get_bound(obj, bindings, "expiration"))[:10],
        normalize_type(get_bound(obj, bindings, "option_type")) or "",
        strike,
    )


def key_matches(
    wanted: tuple[str, str, str, str, float],
    got: tuple[str, str, str, str, float | None],
) -> bool:
    if got[4] is None:
        return False
    return (
        wanted[:4] == got[:4]
        and abs(wanted[4] - got[4]) <= 1e-8
    )


def failed_keys(ev1215: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []

    for rec in ev1215.get("reconciliations") or []:
        if rec.get("is_reconciled"):
            continue
        idx = rec.get("index_row")
        if not isinstance(idx, dict):
            continue
        rows.append(idx)

    return rows


def scan_named_file(
    path: Path,
    pending: dict[
        tuple[str, str, str, str, float],
        dict[str, Any]
    ],
) -> dict[str, Any]:
    result = {
        "path": str(path),
        "exists": path.is_file(),
        "size_bytes": path.stat().st_size if path.is_file() else None,
        "rows_scanned": 0,
        "json_rows": 0,
        "july10_rows": 0,
        "matched_key_count": 0,
        "matched_keys": [],
        "parse_errors": 0,
        "stopped_early": False,
    }

    if not path.is_file() or not pending:
        return result

    with path.open("rb") as fh:
        while pending:
            raw = fh.readline()
            if not raw:
                break

            result["rows_scanned"] += 1

            try:
                obj = json.loads(raw.decode("utf-8"))
            except Exception:
                result["parse_errors"] += 1
                continue

            if not isinstance(obj, dict):
                continue

            result["json_rows"] += 1
            bindings = bind_fields(obj)

            date_value = str(
                get_bound(obj, bindings, "quote_date")
            )[:10]
            if date_value != "2026-07-10":
                # The six unresolved keys are all July 10. Avoid any
                # expensive contract-key work for other dates.
                continue

            result["july10_rows"] += 1

            got = object_key(obj, bindings)

            matched_wanted = None
            for wanted in list(pending):
                if key_matches(wanted, got):
                    matched_wanted = wanted
                    break

            if matched_wanted is None:
                continue

            idx = pending[matched_wanted]
            bid = finite(get_bound(obj, bindings, "bid"))
            ask = finite(get_bound(obj, bindings, "ask"))
            delta = finite(get_bound(obj, bindings, "delta"))
            iv = finite(get_bound(obj, bindings, "iv"))
            underlying = finite(
                get_bound(obj, bindings, "underlying")
            )

            match = {
                "key": {
                    "quote_date": matched_wanted[0],
                    "symbol": matched_wanted[1],
                    "expiration": matched_wanted[2],
                    "option_type": matched_wanted[3],
                    "strike": matched_wanted[4],
                },
                "index_bid": idx.get("bid"),
                "index_ask": idx.get("ask"),
                "source_bid": bid,
                "source_ask": ask,
                "bid_exact": roughly_equal(
                    bid,
                    idx.get("bid"),
                ),
                "ask_exact": roughly_equal(
                    ask,
                    idx.get("ask"),
                ),
                "delta": delta,
                "iv": iv,
                "underlying": underlying,
                "surface_fields_present": (
                    delta is not None
                    and iv is not None
                ),
                "bindings": bindings,
                "source_keys": sorted(obj.keys()),
            }

            result["matched_keys"].append(match)
            result["matched_key_count"] += 1

            # The row is authoritative for the exact contract even if the
            # repaired quote changed bid/ask relative to the stale index.
            # Remove only when delta+IV are physically present.
            if match["surface_fields_present"]:
                del pending[matched_wanted]

            if result["rows_scanned"] % 500000 == 0:
                print(
                    f"  {path.name}: rows={result['rows_scanned']:,} "
                    f"july10={result['july10_rows']:,} "
                    f"matched={result['matched_key_count']} "
                    f"remaining={len(pending)}",
                    flush=True,
                )

        if not pending:
            result["stopped_early"] = True

    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1215_evidence": repo / V1215_EVIDENCE_REL,
        "v1215_summary": repo / V1215_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(required["workflow"])
    if (
        wf.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free / (1024**3)
    )
    if (
        free_gib - DISK_RESERVE_GIB
        < DISK_FLOOR_GIB
    ):
        raise RuntimeError("disk safety floor failed")

    s1215 = read_json(required["v1215_summary"])
    if (
        s1215.get("decision")
        != "HISTORICAL_QUOTE_OFFSET_DRIFT_RECONCILIATION_BLOCKED"
    ):
        raise RuntimeError(
            "v1.0.215 is not in expected blocked state"
        )

    if s1215.get("unreconciled_count") != 6:
        raise RuntimeError(
            "v1.0.215 unresolved count changed from 6"
        )

    ev1215 = read_json(required["v1215_evidence"])
    failed = failed_keys(ev1215)

    if len(failed) != 6:
        raise RuntimeError(
            f"expected 6 exact unresolved keys; got {len(failed)}"
        )

    if any(
        str(x["quote_date"])[:10] != "2026-07-10"
        for x in failed
    ):
        raise RuntimeError(
            "v1.0.215 unresolved keys are no longer all 2026-07-10"
        )

    pending = {
        exact_key(row): row
        for row in failed
    }

    print("--- July 10 repaired quote key trace v1.0.216 ---")
    print(f"unresolved exact keys:        {len(pending)}")
    print("all unresolved date:          2026-07-10")
    print("repository search:            NO")
    print("candidate discovery:          NO")
    print("named candidate files only:")
    for rel in CANDIDATE_REL_PATHS:
        p = repo / rel
        print(
            f"  {rel} "
            f"exists={p.is_file()} "
            f"bytes={p.stat().st_size if p.is_file() else None}"
        )
    print()

    print("--- unresolved keys ---")
    for key in pending:
        print(
            f"  {key[0]} {key[1]} "
            f"{key[2]} {key[3]} K={key[4]}"
        )
    print()

    file_results = []
    recovered = {}

    for rel in CANDIDATE_REL_PATHS:
        if not pending:
            break

        path = repo / rel
        print(
            f"--- scan named source: {rel} ---",
            flush=True,
        )

        before = set(pending)
        result = scan_named_file(
            path,
            pending,
        )
        file_results.append(result)

        for match in result.get("matched_keys") or []:
            key_obj = match["key"]
            key = (
                key_obj["quote_date"],
                key_obj["symbol"],
                key_obj["expiration"],
                key_obj["option_type"],
                float(key_obj["strike"]),
            )
            if match["surface_fields_present"]:
                recovered[key] = {
                    "source_path": str(path),
                    **match,
                }

        newly = len(before) - len(pending)
        print(
            f"rows_scanned={result['rows_scanned']:,} "
            f"july10_rows={result['july10_rows']:,} "
            f"matched={result['matched_key_count']} "
            f"newly_recovered={newly} "
            f"remaining={len(pending)}",
            flush=True,
        )
        print()

    recovered_count = len(recovered)
    unresolved_count = len(pending)

    source_counts = {}
    quote_change_count = 0

    for rec in recovered.values():
        source = rec["source_path"]
        source_counts[source] = (
            source_counts.get(source, 0) + 1
        )
        if (
            not rec["bid_exact"]
            or not rec["ask_exact"]
        ):
            quote_change_count += 1

    blockers = []
    warnings = []

    if unresolved_count:
        blockers.append(
            f"july10_repaired_quote_keys_not_all_recovered:"
            f"{recovered_count}/6"
        )

    if recovered_count and quote_change_count:
        warnings.append(
            "repaired_source_quote_differs_from_stale_sqlite_for_"
            f"{quote_change_count}_recovered_keys"
        )

    ready = not blockers

    if ready:
        decision = (
            "JULY10_REPAIRED_QUOTE_GREEK_IV_KEYS_PROVEN"
        )
        next_gate = (
            "BUILD_HISTORICAL_SURFACE_PANEL_USING_OFFSET_PRIMARY_"
            "AND_REPAIRED_KEY_OVERRIDE"
        )
    else:
        decision = (
            "JULY10_REPAIRED_QUOTE_KEY_TRACE_BLOCKED"
        )
        next_gate = (
            "TRACE_ONLY_REMAINING_JULY10_KEYS_TO_R5_RECOVERED_320_SOURCE"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    override_rows = []
    for key in sorted(recovered):
        rec = recovered[key]
        override_rows.append({
            "quote_date": key[0],
            "symbol": key[1],
            "expiration": key[2],
            "option_type": key[3],
            "strike": key[4],
            "source_path": rec["source_path"],
            "delta": rec["delta"],
            "iv": rec["iv"],
            "underlying": rec["underlying"],
            "source_bid": rec["source_bid"],
            "source_ask": rec["source_ask"],
            "index_bid": rec["index_bid"],
            "index_ask": rec["index_ask"],
            "bid_exact": rec["bid_exact"],
            "ask_exact": rec["ask_exact"],
        })

    override_path = (
        out_dir
        / "july10_repaired_quote_surface_overrides_v1216.json"
    )
    write_json(
        override_path,
        {
            "runtime_version": VERSION,
            "override_count": len(override_rows),
            "rows": override_rows,
        },
    )

    evidence = {
        "artifact_type": (
            "signalforge_july10_repaired_quote_key_trace_evidence"
        ),
        "runtime_version": VERSION,
        "input_unresolved_keys": failed,
        "candidate_files": [
            {
                "relative_path": str(rel),
                "resolved_path": str(repo / rel),
                "exists": (repo / rel).is_file(),
                "size_bytes": (
                    (repo / rel).stat().st_size
                    if (repo / rel).is_file()
                    else None
                ),
            }
            for rel in CANDIDATE_REL_PATHS
        ],
        "file_results": file_results,
        "recovered_count": recovered_count,
        "unresolved_count": unresolved_count,
        "unresolved_keys": [
            {
                "quote_date": key[0],
                "symbol": key[1],
                "expiration": key[2],
                "option_type": key[3],
                "strike": key[4],
            }
            for key in sorted(pending)
        ],
        "source_counts": source_counts,
        "quote_change_count": quote_change_count,
        "override_artifact": str(override_path),
        "repository_search_used": False,
        "candidate_discovery_used": False,
    }
    evidence_path = (
        out_dir
        / "july10_repaired_quote_key_trace_evidence_v1216.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_july10_repaired_quote_key_trace_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "input_key_count": 6,
        "recovered_count": recovered_count,
        "unresolved_count": unresolved_count,
        "source_counts": source_counts,
        "quote_change_count": quote_change_count,
        "override_count": len(override_rows),
        "override_artifact": str(override_path),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir
        / "july10_repaired_quote_key_trace_summary_v1216.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"input_key_count:              6")
    print(f"recovered_count:              {recovered_count}")
    print(f"unresolved_count:             {unresolved_count}")
    print(f"source_counts:                {source_counts}")
    print(f"quote_change_count:           {quote_change_count}")
    print(f"override_count:               {len(override_rows)}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"override:                     {override_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
