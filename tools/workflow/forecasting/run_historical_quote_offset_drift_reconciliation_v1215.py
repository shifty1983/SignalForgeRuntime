
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.215"

CANONICAL_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "options_data/signalforge_option_contract_execution_features_v21.jsonl"
)

V1214_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_quote_offset_binding_v1214/"
    "historical_quote_offset_binding_evidence_v1214.json"
)
V1214_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_quote_offset_binding_v1214/"
    "historical_quote_offset_binding_summary_v1214.json"
)

WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_quote_offset_drift_reconciliation_v1215"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

# Progressive local windows around only the failed offsets.
HALF_WINDOWS = [
    256 * 1024,
    1024 * 1024,
    4 * 1024 * 1024,
    16 * 1024 * 1024,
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


def contract_key_match(
    idx: dict[str, Any],
    obj: dict[str, Any],
) -> tuple[bool, dict[str, Any]]:
    bindings = bind_fields(obj)

    checks = {
        "quote_date": (
            str(get_bound(obj, bindings, "quote_date"))[:10]
            == str(idx["quote_date"])[:10]
        ),
        "symbol": (
            str(get_bound(obj, bindings, "symbol")).upper().strip()
            == str(idx["symbol"]).upper().strip()
        ),
        "expiration": (
            str(get_bound(obj, bindings, "expiration"))[:10]
            == str(idx["expiration"])[:10]
        ),
        "option_type": (
            normalize_type(get_bound(obj, bindings, "option_type"))
            == normalize_type(idx["option_type"])
        ),
        "strike": roughly_equal(
            get_bound(obj, bindings, "strike"),
            idx["strike"],
        ),
    }

    core_match = all(checks.values())

    quote_checks = {
        "bid": roughly_equal(
            get_bound(obj, bindings, "bid"),
            idx.get("bid"),
        ),
        "ask": roughly_equal(
            get_bound(obj, bindings, "ask"),
            idx.get("ask"),
        ),
    }

    delta = finite(get_bound(obj, bindings, "delta"))
    iv = finite(get_bound(obj, bindings, "iv"))

    return core_match, {
        "bindings": bindings,
        "core_checks": checks,
        "quote_checks": quote_checks,
        "quote_exact": all(quote_checks.values()),
        "delta": delta,
        "iv": iv,
        "surface_fields_present": delta is not None and iv is not None,
    }


def failed_samples(ev1214: dict[str, Any]) -> list[dict[str, Any]]:
    out = []

    for rec in ev1214.get("samples") or []:
        idx = rec.get("index_row") or {}
        offset_read = rec.get("offset_read") or {}
        comparison = rec.get("comparison")

        bad = (
            not offset_read.get("json_ok")
            or not comparison
            or not comparison.get("all_match")
            or rec.get("delta") is None
            or rec.get("iv") is None
        )

        if bad:
            out.append(rec)

    return out


def scan_window_for_key(
    fh,
    file_size: int,
    idx: dict[str, Any],
    requested_offset: int,
    half_window: int,
) -> dict[str, Any]:
    start = max(0, requested_offset - half_window)
    end = min(file_size, requested_offset + half_window)

    fh.seek(start)

    # If starting mid-line, discard partial first line.
    if start > 0:
        fh.readline()

    candidates = []
    lines_scanned = 0
    bytes_scanned = 0

    while fh.tell() < end:
        line_offset = fh.tell()
        raw = fh.readline()
        if not raw:
            break

        bytes_scanned += len(raw)
        lines_scanned += 1

        try:
            obj = json.loads(raw.decode("utf-8"))
        except Exception:
            continue

        if not isinstance(obj, dict):
            continue

        core_match, detail = contract_key_match(idx, obj)
        if not core_match:
            continue

        candidate = {
            "found_offset": line_offset,
            "offset_drift": line_offset - requested_offset,
            "quote_exact": detail["quote_exact"],
            "core_checks": detail["core_checks"],
            "quote_checks": detail["quote_checks"],
            "delta": detail["delta"],
            "iv": detail["iv"],
            "surface_fields_present": detail["surface_fields_present"],
            "bindings": detail["bindings"],
        }
        candidates.append(candidate)

        # Prefer exact quote parity + both surface fields.
        if (
            candidate["quote_exact"]
            and candidate["surface_fields_present"]
        ):
            break

    candidates.sort(
        key=lambda x: (
            not x["quote_exact"],
            not x["surface_fields_present"],
            abs(x["offset_drift"]),
        )
    )

    return {
        "half_window_bytes": half_window,
        "range_start": start,
        "range_end": end,
        "lines_scanned": lines_scanned,
        "bytes_scanned": bytes_scanned,
        "candidate_count": len(candidates),
        "best_candidate": candidates[0] if candidates else None,
        "candidates": candidates[:20],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "canonical": repo / CANONICAL_REL,
        "v1214_evidence": repo / V1214_EVIDENCE_REL,
        "v1214_summary": repo / V1214_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1214 = read_json(required["v1214_summary"])
    if s1214.get("decision") != "HISTORICAL_QUOTE_SOURCE_OFFSET_BINDING_BLOCKED":
        raise RuntimeError("v1.0.214 is not in expected blocked state")

    if s1214.get("exact_index_row_match_count") != 24:
        raise RuntimeError(
            "v1.0.214 exact match count changed from observed 24"
        )

    ev1214 = read_json(required["v1214_evidence"])
    failures = failed_samples(ev1214)

    if len(failures) != 6:
        raise RuntimeError(
            f"expected exactly 6 failed v1.0.214 samples; got {len(failures)}"
        )

    file_size = required["canonical"].stat().st_size

    print("--- historical quote offset drift reconciliation v1.0.215 ---")
    print(f"canonical JSONL:              {required['canonical']}")
    print(f"canonical bytes:              {file_size}")
    print(f"v1.0.214 failed samples:      {len(failures)}")
    print(f"progressive half-windows:     {HALF_WINDOWS}")
    print("full JSONL scan:              NO")
    print("failed offsets only:          YES")
    print()

    failure_inventory = []
    for rec in failures:
        idx = rec["index_row"]
        off = int(idx["source_offset"])
        failure_inventory.append({
            "quote_date": idx["quote_date"],
            "symbol": idx["symbol"],
            "expiration": idx["expiration"],
            "option_type": idx["option_type"],
            "strike": idx["strike"],
            "bid": idx["bid"],
            "ask": idx["ask"],
            "requested_offset": off,
            "offset_within_canonical": 0 <= off < file_size,
            "offset_read": rec.get("offset_read"),
        })

    print("--- failed sample inventory ---")
    for item in failure_inventory:
        print(
            f"{item['quote_date']} {item['symbol']} "
            f"{item['expiration']} {item['option_type']} "
            f"K={item['strike']} offset={item['requested_offset']} "
            f"within_file={item['offset_within_canonical']} "
            f"error={(item['offset_read'] or {}).get('error')}"
        )
    print()

    reconciled = []
    with required["canonical"].open("rb") as fh:
        for n, rec in enumerate(failures, 1):
            idx = rec["index_row"]
            requested_offset = int(idx["source_offset"])

            print(
                f"--- reconcile {n}/{len(failures)} "
                f"{idx['quote_date']} {idx['symbol']} "
                f"{idx['expiration']} {idx['option_type']} "
                f"K={idx['strike']} ---"
            )

            attempts = []
            best = None

            for half_window in HALF_WINDOWS:
                result = scan_window_for_key(
                    fh,
                    file_size,
                    idx,
                    requested_offset,
                    half_window,
                )
                attempts.append(result)

                candidate = result["best_candidate"]
                print(
                    f"window=±{half_window:,} "
                    f"lines={result['lines_scanned']:,} "
                    f"candidates={result['candidate_count']} "
                    f"best_drift="
                    f"{candidate['offset_drift'] if candidate else None} "
                    f"quote_exact="
                    f"{candidate['quote_exact'] if candidate else None} "
                    f"delta_iv="
                    f"{candidate['surface_fields_present'] if candidate else None}"
                )

                if (
                    candidate
                    and candidate["quote_exact"]
                    and candidate["surface_fields_present"]
                ):
                    best = candidate
                    break

            reconciled.append({
                "index_row": idx,
                "requested_offset": requested_offset,
                "attempts": attempts,
                "reconciled_candidate": best,
                "is_reconciled": best is not None,
            })
            print()

    recovered_count = sum(
        1 for x in reconciled if x["is_reconciled"]
    )

    drifts = [
        x["reconciled_candidate"]["offset_drift"]
        for x in reconciled
        if x["is_reconciled"]
    ]

    date_failure_counts = {}
    for item in failure_inventory:
        d = item["quote_date"]
        date_failure_counts[d] = date_failure_counts.get(d, 0) + 1

    blockers = []
    warnings = []

    if recovered_count != len(reconciled):
        blockers.append(
            f"failed_offset_rows_not_all_locally_recovered:"
            f"{recovered_count}/{len(reconciled)}"
        )

    if recovered_count == len(reconciled):
        # If all six are found nearby with exact quote parity and delta/IV,
        # the source identity is proven and the offsets are merely stale for
        # the repaired subset.
        decision = "HISTORICAL_QUOTE_OFFSET_DRIFT_LOCALLY_RECONCILED"
        next_gate = (
            "BUILD_STREAMED_HISTORICAL_SURFACE_PANEL_WITH_OFFSET_PARITY_"
            "AND_BOUNDED_REPAIR_FALLBACK"
        )
        ready = True
    else:
        decision = "HISTORICAL_QUOTE_OFFSET_DRIFT_RECONCILIATION_BLOCKED"
        next_gate = "TRACE_ONLY_UNRECOVERED_FAILED_KEYS_TO_REPAIRED_QUOTE_ARTIFACT"
        ready = False

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_historical_quote_offset_drift_reconciliation_evidence"
        ),
        "runtime_version": VERSION,
        "canonical_jsonl": str(required["canonical"]),
        "canonical_bytes": file_size,
        "failure_count": len(failures),
        "failure_inventory": failure_inventory,
        "failure_counts_by_date": date_failure_counts,
        "reconciled_count": recovered_count,
        "offset_drifts": drifts,
        "reconciliations": reconciled,
        "half_windows": HALF_WINDOWS,
        "full_jsonl_scan_used": False,
    }
    evidence_path = (
        out_dir / "historical_quote_offset_drift_reconciliation_evidence_v1215.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_historical_quote_offset_drift_reconciliation_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "failed_sample_count": len(failures),
        "failed_samples_by_date": date_failure_counts,
        "reconciled_count": recovered_count,
        "unreconciled_count": len(failures) - recovered_count,
        "offset_drifts": drifts,
        "min_offset_drift": min(drifts) if drifts else None,
        "max_offset_drift": max(drifts) if drifts else None,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir / "historical_quote_offset_drift_reconciliation_summary_v1215.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"failed_sample_count:          {len(failures)}")
    print(f"failed_samples_by_date:       {date_failure_counts}")
    print(f"reconciled_count:             {recovered_count}")
    print(f"unreconciled_count:           {len(failures) - recovered_count}")
    print(f"offset_drifts:                {drifts}")
    print(
        f"drift_range:                  "
        f"{summary['min_offset_drift']} .. {summary['max_offset_drift']}"
    )
    print(f"warning_count:                {len(warnings)}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
