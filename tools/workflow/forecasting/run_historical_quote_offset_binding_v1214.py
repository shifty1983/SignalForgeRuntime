
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

VERSION = "1.0.214"

INDEX_DB_REL = Path(
    "artifacts/expectancy_quote_history_index_v1534/"
    "signalforge_option_history_index_v1534.sqlite"
)

CANONICAL_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "options_data/signalforge_option_contract_execution_features_v21.jsonl"
)

V1213_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_quote_source_binding_trace_v1213/"
    "historical_quote_source_binding_trace_summary_v1213.json"
)

WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_quote_offset_binding_v1214"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

SAMPLE_DATES = [
    "2021-06-01",
    "2023-01-03",
    "2025-12-15",
    "2026-06-15",
    "2026-07-10",
]

ROWS_PER_DATE = 6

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


def sqlite_readonly(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def bind_json_fields(obj: dict[str, Any]) -> dict[str, str | None]:
    by_norm = {}
    for key in obj:
        by_norm.setdefault(nk(key), key)

    bindings = {}
    for field, aliases in ALIASES.items():
        found = None
        for alias in aliases:
            if nk(alias) in by_norm:
                found = by_norm[nk(alias)]
                break
        bindings[field] = found

    return bindings


def get_bound(
    obj: dict[str, Any],
    bindings: dict[str, str | None],
    field: str,
) -> Any:
    key = bindings.get(field)
    return obj.get(key) if key else None


def roughly_equal(a: Any, b: Any, tol: float = 1e-9) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    fa = finite(a)
    fb = finite(b)
    if fa is None or fb is None:
        return str(a).strip() == str(b).strip()
    return abs(fa - fb) <= tol


def compare_index_to_json(
    idx: dict[str, Any],
    obj: dict[str, Any],
    bindings: dict[str, str | None],
) -> dict[str, Any]:
    checks = {}

    checks["quote_date"] = (
        str(get_bound(obj, bindings, "quote_date"))[:10]
        == str(idx["quote_date"])[:10]
    )
    checks["symbol"] = (
        str(get_bound(obj, bindings, "symbol")).upper().strip()
        == str(idx["symbol"]).upper().strip()
    )
    checks["expiration"] = (
        str(get_bound(obj, bindings, "expiration"))[:10]
        == str(idx["expiration"])[:10]
    )
    checks["option_type"] = (
        normalize_type(get_bound(obj, bindings, "option_type"))
        == normalize_type(idx["option_type"])
    )
    checks["strike"] = roughly_equal(
        get_bound(obj, bindings, "strike"),
        idx["strike"],
        tol=1e-8,
    )
    checks["bid"] = roughly_equal(
        get_bound(obj, bindings, "bid"),
        idx["bid"],
        tol=1e-8,
    )
    checks["ask"] = roughly_equal(
        get_bound(obj, bindings, "ask"),
        idx["ask"],
        tol=1e-8,
    )

    return {
        "checks": checks,
        "match_count": sum(bool(v) for v in checks.values()),
        "check_count": len(checks),
        "all_match": all(checks.values()),
    }


def read_json_at_offset(
    fh,
    offset: int,
) -> dict[str, Any]:
    fh.seek(offset)
    raw = fh.readline()

    result = {
        "requested_offset": offset,
        "raw_byte_count": len(raw),
        "decode_ok": False,
        "json_ok": False,
        "object": None,
        "error": None,
    }

    try:
        text = raw.decode("utf-8")
        result["decode_ok"] = True
    except Exception as exc:
        result["error"] = f"decode:{exc}"
        return result

    try:
        obj = json.loads(text)
        result["json_ok"] = isinstance(obj, dict)
        result["object"] = obj if isinstance(obj, dict) else None
        if not isinstance(obj, dict):
            result["error"] = "json_not_object"
    except Exception as exc:
        result["error"] = f"json:{exc}"

    return result


def sample_index_rows(
    conn: sqlite3.Connection,
) -> list[dict[str, Any]]:
    rows = []

    for day in SAMPLE_DATES:
        sql = (
            'SELECT quote_date, symbol, expiration, option_type, strike, '
            'bid, ask, underlying, source_offset '
            'FROM quotes '
            'WHERE quote_date = ? '
            'ORDER BY symbol, expiration, strike, option_type '
            f'LIMIT {ROWS_PER_DATE}'
        )
        for r in conn.execute(sql, (day,)).fetchall():
            rows.append(dict(r))

    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "db": repo / INDEX_DB_REL,
        "canonical": repo / CANONICAL_REL,
        "v1213_summary": repo / V1213_SUMMARY_REL,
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

    s1213 = read_json(required["v1213_summary"])
    if s1213.get("decision") != "HISTORICAL_QUOTE_SOURCE_BINDING_TRACED":
        raise RuntimeError("v1.0.213 source binding is not proven")

    likely = s1213.get("likely_existing_quote_sources") or []
    canonical_text = str(required["canonical"]).lower()

    if not any(
        str(x.get("resolved", "")).lower() == canonical_text
        for x in likely
    ):
        raise RuntimeError(
            "v1.0.213 did not authorize the expected canonical source"
        )

    print("--- historical quote offset binding v1.0.214 ---")
    print(f"SQLite index:                 {required['db']}")
    print(f"canonical JSONL:              {required['canonical']}")
    print(f"canonical bytes:              {required['canonical'].stat().st_size}")
    print(f"sample dates:                 {SAMPLE_DATES}")
    print("access mode:                  RANDOM BYTE SEEK ONLY")
    print("full JSONL scan:              NO")
    print()

    conn = sqlite_readonly(required["db"])
    try:
        samples = sample_index_rows(conn)
    finally:
        conn.close()

    print(f"index sample rows:            {len(samples)}")
    print()

    results = []
    field_binding_counter = {}
    exact_match_count = 0
    json_ok_count = 0
    delta_present_count = 0
    iv_present_count = 0
    both_surface_fields_count = 0

    with required["canonical"].open("rb") as fh:
        for idx in samples:
            offset = int(idx["source_offset"])
            rec = read_json_at_offset(fh, offset)

            out = {
                "index_row": idx,
                "offset_read": {
                    k: v
                    for k, v in rec.items()
                    if k != "object"
                },
                "json_keys": None,
                "bindings": None,
                "comparison": None,
                "delta": None,
                "iv": None,
                "underlying": None,
            }

            if rec["json_ok"]:
                json_ok_count += 1
                obj = rec["object"]
                bindings = bind_json_fields(obj)

                out["json_keys"] = sorted(obj.keys())
                out["bindings"] = bindings

                sig = json.dumps(bindings, sort_keys=True)
                field_binding_counter[sig] = (
                    field_binding_counter.get(sig, 0) + 1
                )

                cmp = compare_index_to_json(
                    idx,
                    obj,
                    bindings,
                )
                out["comparison"] = cmp

                if cmp["all_match"]:
                    exact_match_count += 1

                delta = finite(
                    get_bound(obj, bindings, "delta")
                )
                iv = finite(
                    get_bound(obj, bindings, "iv")
                )
                underlying = finite(
                    get_bound(obj, bindings, "underlying")
                )

                out["delta"] = delta
                out["iv"] = iv
                out["underlying"] = underlying

                if delta is not None:
                    delta_present_count += 1
                if iv is not None:
                    iv_present_count += 1
                if delta is not None and iv is not None:
                    both_surface_fields_count += 1

            results.append(out)

            cmp_text = (
                out["comparison"]["all_match"]
                if out["comparison"] is not None
                else None
            )

            print(
                f"{idx['quote_date']} {idx['symbol']} "
                f"{idx['expiration']} {idx['option_type']} "
                f"{idx['strike']}: "
                f"json={rec['json_ok']} match={cmp_text} "
                f"delta={out['delta']} iv={out['iv']}",
                flush=True,
            )

    sample_count = len(samples)

    blockers = []
    warnings = []

    if sample_count == 0:
        blockers.append("zero_sqlite_offset_samples")

    if json_ok_count != sample_count:
        blockers.append(
            f"source_offset_json_decode_not_exact:{json_ok_count}/{sample_count}"
        )

    # Strong binding requirement. A source_offset bridge must reproduce the
    # indexed quote row exactly; otherwise it is unsafe for surface labels.
    if exact_match_count != sample_count:
        blockers.append(
            f"source_offset_index_row_parity_failed:{exact_match_count}/{sample_count}"
        )

    if both_surface_fields_count != sample_count:
        blockers.append(
            "delta_iv_not_present_on_all_offset_bound_rows:"
            f"{both_surface_fields_count}/{sample_count}"
        )

    ready = not blockers

    if ready:
        decision = "HISTORICAL_QUOTE_SOURCE_OFFSET_TO_DELTA_IV_PROVEN"
        next_gate = "BUILD_STREAMED_HISTORICAL_PHYSICAL_SURFACE_PANEL_VIA_SQLITE_OFFSETS"
    else:
        decision = "HISTORICAL_QUOTE_SOURCE_OFFSET_BINDING_BLOCKED"
        next_gate = "RECONCILE_ONLY_OFFSET_SOURCE_IDENTITY_OR_JSON_FIELD_BINDING"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_historical_quote_offset_binding_evidence",
        "runtime_version": VERSION,
        "sqlite_index": str(required["db"]),
        "canonical_jsonl": str(required["canonical"]),
        "canonical_bytes": required["canonical"].stat().st_size,
        "sample_dates": SAMPLE_DATES,
        "sample_count": sample_count,
        "json_ok_count": json_ok_count,
        "exact_index_row_match_count": exact_match_count,
        "delta_present_count": delta_present_count,
        "iv_present_count": iv_present_count,
        "both_surface_fields_count": both_surface_fields_count,
        "field_binding_signatures": field_binding_counter,
        "samples": results,
        "full_jsonl_scan_used": False,
        "random_offset_seek_only": True,
    }
    evidence_path = out_dir / "historical_quote_offset_binding_evidence_v1214.json"
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": "signalforge_historical_quote_offset_binding_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "sample_count": sample_count,
        "json_ok_count": json_ok_count,
        "exact_index_row_match_count": exact_match_count,
        "delta_present_count": delta_present_count,
        "iv_present_count": iv_present_count,
        "both_surface_fields_count": both_surface_fields_count,
        "unique_field_binding_signature_count": len(field_binding_counter),
        "field_binding_signatures": field_binding_counter,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = out_dir / "historical_quote_offset_binding_summary_v1214.json"
    write_json(summary_path, summary)

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"sample_count:                 {sample_count}")
    print(f"json_ok_count:                {json_ok_count}")
    print(f"exact_index_row_matches:      {exact_match_count}")
    print(f"delta_present_count:          {delta_present_count}")
    print(f"iv_present_count:             {iv_present_count}")
    print(f"both_surface_fields_count:    {both_surface_fields_count}")
    print(
        f"field_binding_signatures:     "
        f"{len(field_binding_counter)}"
    )
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
