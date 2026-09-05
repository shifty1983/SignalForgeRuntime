#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import importlib.util
import inspect
import io
import json
import math
import time
from pathlib import Path
from typing import Any

import zstandard as zstd

VERSION = "1.5.74b"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--residual-case-count", type=int, default=5)
    p.add_argument("--control-case-count", type=int, default=2)
    p.add_argument("--max-attempts-per-expiration", type=int, default=3)
    return p.parse_args()


def load_v1573c(repo: Path):
    src = (
        repo / "tools" / "workflow" / "options"
        / "prefill_thetadata_quote_greeks_fastpath_repair_v1573c.py"
    )
    if not src.exists():
        raise RuntimeError(f"Required v1.5.73c implementation missing: {src}")

    spec = importlib.util.spec_from_file_location("sf_v1573c", src)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import {src}")

    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, src


def normalize(v: Any):
    if isinstance(v, dict):
        return {str(k): normalize(v[k]) for k in sorted(v, key=lambda x: str(x))}
    if isinstance(v, (list, tuple)):
        return [normalize(x) for x in v]
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, float):
        if math.isnan(v):
            return "__NaN__"
        if math.isinf(v):
            return "__INF__" if v > 0 else "__-INF__"
        return float(format(v, ".15g"))

    item = getattr(v, "item", None)
    if callable(item):
        try:
            return normalize(item())
        except Exception:
            pass

    iso = getattr(v, "isoformat", None)
    if callable(iso):
        try:
            return iso()
        except Exception:
            pass

    return v


def rows_digest(rows):
    encoded = sorted(
        json.dumps(
            normalize(row),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            default=str,
        )
        for row in rows
    )
    h = hashlib.sha256()
    for line in encoded:
        h.update(line.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def dataframe_rows(mod, obj):
    helper = getattr(mod, "dataframe_rows", None)
    if callable(helper):
        return helper(obj)

    to_dict = getattr(obj, "to_dict", None)
    if callable(to_dict):
        try:
            return obj.to_dict(orient="records")
        except TypeError:
            pass

    to_dicts = getattr(obj, "to_dicts", None)
    if callable(to_dicts):
        return obj.to_dicts()

    if isinstance(obj, list):
        return obj

    raise RuntimeError(f"Cannot convert response object to rows: {type(obj)!r}")


def read_zstd_json_rows(path: Path):
    if not path.exists():
        raise RuntimeError(f"Required local Greeks temp file missing: {path}")

    dctx = zstd.ZstdDecompressor()
    rows = []

    with path.open("rb") as raw:
        with dctx.stream_reader(raw) as reader:
            text = io.TextIOWrapper(reader, encoding="utf-8")
            for line in text:
                line = line.strip()
                if not line:
                    continue
                payload = json.loads(line)
                if isinstance(payload, list):
                    rows.extend(payload)
                else:
                    rows.append(payload)

    return rows


def expiration_value(row):
    for key in ("expiration", "expiration_date", "expiry", "expiry_date"):
        if key in row and row[key] not in (None, ""):
            value = row[key]
            if isinstance(value, dt.datetime):
                return value.date()
            if isinstance(value, dt.date):
                return value

            s = str(value).strip()
            if "T" in s:
                s = s.split("T", 1)[0]
            s = s.replace("/", "-")
            if len(s) == 8 and s.isdigit():
                return dt.datetime.strptime(s, "%Y%m%d").date()
            return dt.date.fromisoformat(s[:10])

    raise RuntimeError(f"Cannot locate expiration field in row keys: {sorted(row)}")


def contract_key(row):
    exp = expiration_value(row).isoformat()

    strike = None
    for key in ("strike", "strike_price"):
        if key in row and row[key] not in (None, ""):
            strike = float(row[key])
            break
    if strike is None:
        raise RuntimeError(f"Cannot locate strike field in row keys: {sorted(row)}")

    right = None
    for key in ("right", "option_right", "type"):
        if key in row and row[key] not in (None, ""):
            right = str(row[key]).strip().lower()
            break
    if right is None:
        raise RuntimeError(f"Cannot locate right field in row keys: {sorted(row)}")

    if right in ("c", "call"):
        right = "call"
    elif right in ("p", "put"):
        right = "put"

    return (exp, round(strike, 8), right)


def dedupe_rows(rows):
    out = {}
    duplicate_count = 0
    conflicting_duplicate_count = 0

    for row in rows:
        key = contract_key(row)
        if key in out:
            duplicate_count += 1
            if rows_digest([out[key]]) != rows_digest([row]):
                conflicting_duplicate_count += 1
        else:
            out[key] = row

    return list(out.values()), duplicate_count, conflicting_duplicate_count


def specific_quote_kwargs(method, symbol, quote_date, expiration, observation_time):
    sig = inspect.signature(method)
    names = set(sig.parameters)

    kwargs = {
        "symbol": symbol,
        "expiration": expiration,
        "strike": "*",
        "right": "both",
        "start_date": quote_date,
        "end_date": quote_date,
    }

    if "time_of_day" in names:
        kwargs["time_of_day"] = observation_time
    elif "time" in names:
        kwargs["time"] = observation_time
    else:
        raise RuntimeError(
            "option_at_time_quote signature has neither time_of_day nor time: "
            f"{sig}"
        )

    return kwargs


async def request_specific_expiration(
    mod,
    client,
    *,
    symbol,
    quote_date,
    expiration,
    observation_time,
    max_attempts,
):
    method = client.option_at_time_quote
    kwargs = specific_quote_kwargs(
        method,
        symbol,
        quote_date,
        expiration,
        observation_time,
    )

    last = None
    started = time.perf_counter()

    for attempt in range(1, max_attempts + 1):
        try:
            response = await asyncio.to_thread(method, **kwargs)
            rows = dataframe_rows(mod, response)
            return {
                "status": "complete",
                "rows": rows,
                "attempts": attempt,
                "elapsed_seconds": time.perf_counter() - started,
                "error": None,
            }
        except Exception as exc:
            last = exc

            if mod.provider_no_data_exception(exc):
                return {
                    "status": "provider_no_data",
                    "rows": [],
                    "attempts": attempt,
                    "elapsed_seconds": time.perf_counter() - started,
                    "error": f"{type(exc).__name__}: {exc}",
                }

            if mod.fatal_direct_exception(exc):
                raise

            if attempt >= max_attempts:
                break

            if mod.transient_backend_exception(exc):
                await asyncio.sleep(min(30, 5 * attempt))
            else:
                await asyncio.sleep(min(15, 2 ** attempt))

    return {
        "status": "failed",
        "rows": [],
        "attempts": max_attempts,
        "elapsed_seconds": time.perf_counter() - started,
        "error": f"{type(last).__name__}: {last}" if last else "unknown",
    }


async def decompose_quote(
    mod,
    client,
    *,
    symbol,
    quote_date,
    observation_time,
    expirations,
    max_attempts,
):
    union_rows = []
    results = []

    for idx, expiration in enumerate(expirations, 1):
        r = await request_specific_expiration(
            mod,
            client,
            symbol=symbol,
            quote_date=quote_date,
            expiration=expiration,
            observation_time=observation_time,
            max_attempts=max_attempts,
        )
        union_rows.extend(r["rows"])
        results.append({
            "expiration": expiration.isoformat(),
            "status": r["status"],
            "row_count": len(r["rows"]),
            "attempts": r["attempts"],
            "elapsed_seconds": round(r["elapsed_seconds"], 3),
            "error": r["error"],
        })

        print(
            f"    expiration {idx:>2}/{len(expirations):<2} "
            f"{expiration.isoformat()} "
            f"status={r['status']} rows={len(r['rows']):,} "
            f"attempts={r['attempts']}",
            flush=True,
        )

    deduped, duplicate_count, conflicting_duplicates = dedupe_rows(union_rows)

    return {
        "rows": deduped,
        "expiration_results": results,
        "failed_expiration_count": sum(
            1 for x in results if x["status"] == "failed"
        ),
        "provider_no_data_expiration_count": sum(
            1 for x in results if x["status"] == "provider_no_data"
        ),
        "duplicate_contract_key_count": duplicate_count,
        "conflicting_duplicate_contract_key_count": conflicting_duplicates,
    }


def select_controls(proof, count):
    cases = list(proof.get("cases") or [])
    cases.sort(key=lambda x: int(x.get("baseline_quote_row_count") or 0))
    return cases[:count]


async def main_async():
    a = parse_args()

    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    if not 1 <= a.residual_case_count <= 10:
        raise RuntimeError("residual-case-count must be 1..10")
    if not 1 <= a.control_case_count <= 3:
        raise RuntimeError("control-case-count must be 1..3")

    c, c_source = load_v1573c(repo)
    mod, runner = c.load_runner(repo)
    sessions, calendar_by_date, calendar_path = c.load_calendar(authority)
    shards, shard_manifest_path = c.load_shards(authority)

    db_path = authority / "state" / "acquisition_state_v1571.sqlite"
    conn = mod.init_db(db_path)

    quote_jobs, quote_stats = c.build_jobs(
        mod, authority, conn, "at_time_quote", shards, sessions
    )
    greeks_jobs, _ = c.build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    if greeks_jobs:
        raise RuntimeError(
            f"Expected zero Greeks residuals before this canary; found {len(greeks_jobs)}"
        )
    if not quote_jobs:
        raise RuntimeError("No quote residuals remain; canary is unnecessary.")

    proof_path = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_quote_greeks_concurrency_canary_v1573a_summary.json"
    )
    if not proof_path.exists():
        raise RuntimeError(f"Required v1.5.73a proof missing: {proof_path}")
    proof = json.loads(proof_path.read_text(encoding="utf-8"))

    residual_cases = quote_jobs[: a.residual_case_count]
    controls = select_controls(proof, a.control_case_count)

    clients = mod.bootstrap_direct_clients(repo, 1)
    client = clients[0]

    print("\n--- ThetaData quote expiration-decomposition canary v1.5.74b ---")
    print(f"authority:                    {authority}")
    print(f"remaining quote residuals:    {len(quote_jobs):,}")
    print(f"residual canary cases:         {len(residual_cases)}")
    print(f"healthy control cases:         {len(controls)}")
    print("request shape:                 one expiration at a time")
    print("strike:                        *")
    print("right:                         both")
    print("quote time:                    unchanged from v1.5.71 calendar")
    print("authority mutation:            NONE")
    print("state DB mutation:             NONE")

    control_results = []

    print("\n=== healthy control parity ===")
    for idx, case in enumerate(controls, 1):
        symbol = str(case["symbol"]).upper()
        quote_date_s = str(case["date"])
        session = calendar_by_date[quote_date_s]
        quote_date = dt.date.fromisoformat(quote_date_s)

        print(f"\n[CONTROL {idx}/{len(controls)}] {symbol} {quote_date_s}")

        greeks_rows = await asyncio.to_thread(
            mod.direct_request_sync,
            client,
            "greeks_eod",
            symbol,
            session,
        )
        expirations = sorted({expiration_value(row) for row in greeks_rows})

        wildcard_rows = await asyncio.to_thread(
            mod.direct_request_sync,
            client,
            "at_time_quote",
            symbol,
            session,
        )

        decomposed = await decompose_quote(
            mod,
            client,
            symbol=symbol,
            quote_date=quote_date,
            observation_time=session["observation_time_et"],
            expirations=expirations,
            max_attempts=a.max_attempts_per_expiration,
        )

        exact = (
            decomposed["failed_expiration_count"] == 0
            and decomposed["conflicting_duplicate_contract_key_count"] == 0
            and len(wildcard_rows) == len(decomposed["rows"])
            and rows_digest(wildcard_rows) == rows_digest(decomposed["rows"])
        )

        print(
            f"  wildcard_rows={len(wildcard_rows):,} "
            f"decomposed_rows={len(decomposed['rows']):,} "
            f"expirations={len(expirations)} "
            f"parity={'EXACT' if exact else 'MISMATCH'}"
        )

        control_results.append({
            "symbol": symbol,
            "quote_date": quote_date_s,
            "expiration_count": len(expirations),
            "wildcard_row_count": len(wildcard_rows),
            "decomposed_row_count": len(decomposed["rows"]),
            "wildcard_digest": rows_digest(wildcard_rows),
            "decomposed_digest": rows_digest(decomposed["rows"]),
            "exact_parity": exact,
            "failed_expiration_count": decomposed["failed_expiration_count"],
            "provider_no_data_expiration_count": decomposed[
                "provider_no_data_expiration_count"
            ],
            "duplicate_contract_key_count": decomposed[
                "duplicate_contract_key_count"
            ],
            "conflicting_duplicate_contract_key_count": decomposed[
                "conflicting_duplicate_contract_key_count"
            ],
        })

    controls_exact = all(x["exact_parity"] for x in control_results)

    residual_results = []

    print("\n=== failed wildcard residual recovery ===")
    for idx, (symbol, quote_date_s, shard_id) in enumerate(residual_cases, 1):
        session = calendar_by_date[quote_date_s]
        quote_date = dt.date.fromisoformat(quote_date_s)

        greek_path = mod.temp_data_path(
            authority,
            "greeks_eod",
            symbol,
            quote_date_s,
        )
        greek_rows = read_zstd_json_rows(greek_path)
        expirations = sorted({expiration_value(row) for row in greek_rows})
        greek_keys = {contract_key(row) for row in greek_rows}

        print(
            f"\n[RESIDUAL {idx}/{len(residual_cases)}] "
            f"{symbol} {quote_date_s} "
            f"Greek_rows={len(greek_rows):,} expirations={len(expirations)}"
        )

        decomposed = await decompose_quote(
            mod,
            client,
            symbol=symbol,
            quote_date=quote_date,
            observation_time=session["observation_time_et"],
            expirations=expirations,
            max_attempts=a.max_attempts_per_expiration,
        )

        quote_keys = {contract_key(row) for row in decomposed["rows"]}
        shared = quote_keys & greek_keys

        recovery_success = (
            decomposed["failed_expiration_count"] == 0
            and decomposed["conflicting_duplicate_contract_key_count"] == 0
            and len(decomposed["rows"]) > 0
        )

        print(
            f"  recovered_rows={len(decomposed['rows']):,} "
            f"quote_contracts={len(quote_keys):,} "
            f"greeks_contracts={len(greek_keys):,} "
            f"shared={len(shared):,} "
            f"quote_vs_greeks={len(quote_keys)/len(greek_keys):.4f} "
            f"status={'RECOVERED' if recovery_success else 'FAILED'}"
        )

        residual_results.append({
            "symbol": symbol,
            "quote_date": quote_date_s,
            "shard_id": shard_id,
            "greeks_row_count": len(greek_rows),
            "expiration_count": len(expirations),
            "recovered_quote_row_count": len(decomposed["rows"]),
            "quote_contract_key_count": len(quote_keys),
            "greeks_contract_key_count": len(greek_keys),
            "shared_contract_key_count": len(shared),
            "quote_vs_greeks_contract_fraction": (
                len(quote_keys) / len(greek_keys) if greek_keys else None
            ),
            "recovery_success": recovery_success,
            "failed_expiration_count": decomposed["failed_expiration_count"],
            "provider_no_data_expiration_count": decomposed[
                "provider_no_data_expiration_count"
            ],
            "duplicate_contract_key_count": decomposed[
                "duplicate_contract_key_count"
            ],
            "conflicting_duplicate_contract_key_count": decomposed[
                "conflicting_duplicate_contract_key_count"
            ],
            "expiration_results": decomposed["expiration_results"],
        })

    recovered_count = sum(1 for x in residual_results if x["recovery_success"])

    decision = (
        "EXPIRATION_DECOMPOSITION_PARITY_AND_RECOVERY_PROVEN"
        if controls_exact and recovered_count == len(residual_results)
        else "EXPIRATION_DECOMPOSITION_NOT_YET_PROVEN"
    )

    next_gate = (
        "BUILD_FULL_RESIDUAL_EXPIRATION_DECOMPOSITION_REPAIR_V1574C"
        if decision == "EXPIRATION_DECOMPOSITION_PARITY_AND_RECOVERY_PROVEN"
        else "INSPECT_CANARY_FAILURES_BEFORE_MUTATION"
    )

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = (
        out_dir
        / "thetadata_quote_expiration_decomposition_canary_v1574b_summary.json"
    )

    payload = {
        "artifact_type": "signalforge_thetadata_quote_expiration_decomposition_canary",
        "version": VERSION,
        "decision": decision,
        "next_gate": next_gate,
        "authority_root": str(authority),
        "state_db": str(db_path),
        "calendar_manifest": str(calendar_path),
        "shard_manifest": str(shard_manifest_path),
        "v1573c_imported": str(c_source),
        "v1571_runner_imported": str(runner),
        "remaining_quote_residual_count": len(quote_jobs),
        "quote_residual_stats": dict(quote_stats),
        "control_results": control_results,
        "residual_results": residual_results,
        "control_exact_count": sum(1 for x in control_results if x["exact_parity"]),
        "control_count": len(control_results),
        "residual_recovered_count": recovered_count,
        "residual_case_count": len(residual_results),
        "mutation_contract": {
            "authority": "none",
            "state_db": "none",
            "temp_files": "none",
            "summary_only": str(summary_path),
        },
    }

    summary_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- v1.5.74b compact ---")
    print(
        f"healthy controls exact:       "
        f"{payload['control_exact_count']}/{payload['control_count']}"
    )
    print(
        f"failed residuals recovered:   "
        f"{recovered_count}/{len(residual_results)}"
    )
    print(f"decision:                     {decision}")
    print(f"summary:                      {summary_path}")
    print(f"next gate:                    {next_gate}")

    conn.close()


def main():
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
