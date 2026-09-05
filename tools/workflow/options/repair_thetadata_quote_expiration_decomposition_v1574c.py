#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import importlib.util
import inspect
import io
import json
import math
import time
from pathlib import Path
from typing import Any

import zstandard as zstd

VERSION = "1.5.74c"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--job-attempts", type=int, default=2)
    p.add_argument("--expiration-attempts", type=int, default=3)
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



def session_date_string(session):
    for key in (
        "date",
        "session_date",
        "quote_date",
        "trading_date",
        "observation_date",
    ):
        if key in session and session[key] not in (None, ""):
            value = session[key]
            if isinstance(value, dt.datetime):
                return value.date().isoformat()
            if isinstance(value, dt.date):
                return value.isoformat()
            s = str(value).strip()
            if "T" in s:
                s = s.split("T", 1)[0]
            s = s.replace("/", "-")
            if len(s) == 8 and s.isdigit():
                return dt.datetime.strptime(s, "%Y%m%d").date().isoformat()
            return dt.date.fromisoformat(s[:10]).isoformat()

    raise RuntimeError(
        "Cannot determine session date from calendar row keys: "
        f"{sorted(session)}"
    )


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
    for row in rows:
        key = contract_key(row)
        if key in out:
            duplicate_count += 1
        else:
            out[key] = row
    return list(out.values()), duplicate_count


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


def request_specific_expiration_sync(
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
        method, symbol, quote_date, expiration, observation_time
    )

    last = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = method(**kwargs)
            rows = dataframe_rows(mod, response)
            return rows, attempt
        except Exception as exc:
            last = exc

            # Because Greeks proves contracts exist for this expiration,
            # provider_no_data is NOT an acceptable terminal state here.
            if mod.fatal_direct_exception(exc):
                raise

            if attempt >= max_attempts:
                break

            if mod.transient_backend_exception(exc):
                time.sleep(min(30, 5 * attempt))
            else:
                time.sleep(min(15, 2 ** attempt))

    raise RuntimeError(
        f"expiration-specific quote failed "
        f"{symbol} {quote_date.isoformat()} {expiration.isoformat()} "
        f"after {max_attempts} attempts: {type(last).__name__}: {last}"
    )


def build_decomposed_request(mod, authority: Path, original_request, expiration_attempts):
    stats = {
        "jobs_called": 0,
        "expiration_calls": 0,
        "expiration_retry_cases": 0,
        "duplicate_contract_keys_removed": 0,
        "quote_rows_returned": 0,
        "greeks_contracts_seen": 0,
        "shared_contracts_seen": 0,
    }

    def decomposed_request(client, stream, symbol, session):
        if stream != "at_time_quote":
            return original_request(client, stream, symbol, session)

        quote_date_s = session_date_string(session)
        quote_date = dt.date.fromisoformat(quote_date_s)
        greek_path = mod.temp_data_path(
            authority, "greeks_eod", symbol, quote_date_s
        )
        greek_rows = read_zstd_json_rows(greek_path)
        expirations = sorted({expiration_value(row) for row in greek_rows})

        if not expirations:
            raise RuntimeError(
                f"No expirations recovered from local Greeks "
                f"{symbol} {quote_date_s}"
            )

        union_rows = []
        attempts_used = []

        for expiration in expirations:
            rows, attempts = request_specific_expiration_sync(
                mod,
                client,
                symbol=symbol,
                quote_date=quote_date,
                expiration=expiration,
                observation_time=session["observation_time_et"],
                max_attempts=expiration_attempts,
            )
            union_rows.extend(rows)
            attempts_used.append(attempts)

        deduped, duplicate_count = dedupe_rows(union_rows)
        if not deduped:
            raise RuntimeError(
                f"Expiration decomposition returned zero rows "
                f"{symbol} {quote_date_s}"
            )

        greek_keys = {contract_key(row) for row in greek_rows}
        quote_keys = {contract_key(row) for row in deduped}
        shared = quote_keys & greek_keys

        stats["jobs_called"] += 1
        stats["expiration_calls"] += len(expirations)
        stats["expiration_retry_cases"] += sum(
            1 for n in attempts_used if n > 1
        )
        stats["duplicate_contract_keys_removed"] += duplicate_count
        stats["quote_rows_returned"] += len(deduped)
        stats["greeks_contracts_seen"] += len(greek_keys)
        stats["shared_contracts_seen"] += len(shared)

        print(
            f"DECOMP {symbol} {quote_date_s} "
            f"expirations={len(expirations)} "
            f"quote_rows={len(deduped):,} "
            f"greeks_contracts={len(greek_keys):,} "
            f"shared={len(shared):,} "
            f"fraction={len(quote_keys)/len(greek_keys):.4f} "
            f"expiration_retries={sum(1 for n in attempts_used if n > 1)}",
            flush=True,
        )

        return deduped

    return decomposed_request, stats


async def main_async():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    if a.concurrency != 4:
        raise RuntimeError("v1.5.74c production repair is fixed at c4.")
    if a.job_attempts < 1 or a.job_attempts > 3:
        raise RuntimeError("job-attempts must be 1..3")
    if a.expiration_attempts < 1 or a.expiration_attempts > 5:
        raise RuntimeError("expiration-attempts must be 1..5")

    c, c_source = load_v1573c(repo)
    mod, runner = c.load_runner(repo)
    sessions, calendar_by_date, calendar_path = c.load_calendar(authority)
    shards, shard_manifest_path = c.load_shards(authority)

    proof_path = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_quote_expiration_decomposition_canary_v1574b_summary.json"
    )
    if not proof_path.exists():
        raise RuntimeError(f"Required v1.5.74b canary proof missing: {proof_path}")

    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    if proof.get("decision") != "EXPIRATION_DECOMPOSITION_PARITY_AND_RECOVERY_PROVEN":
        raise RuntimeError(
            "v1.5.74b proof is not accepted: "
            f"{proof.get('decision')}"
        )

    db_path = authority / "state" / "acquisition_state_v1571.sqlite"
    conn = mod.init_db(db_path)
    db_lock = asyncio.Lock()

    quote_jobs, quote_before = c.build_jobs(
        mod, authority, conn, "at_time_quote", shards, sessions
    )
    greeks_jobs, greeks_before = c.build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    print("\n--- ThetaData quote expiration-decomposition repair v1.5.74c ---")
    print(f"authority:                  {authority}")
    print(f"v1.5.74b decision:          {proof.get('decision')}")
    print(f"quote residual observations:{len(quote_jobs):,}")
    print(f"Greeks residual observations:{len(greeks_jobs):,}")
    print("job concurrency:            c4")
    print(f"job attempts:               {a.job_attempts}")
    print(f"expiration attempts:        {a.expiration_attempts}")
    print("request shape:              expiration-specific / strike=* / right=both")
    print("persistence:                existing v1.5.73c run_pass contract")

    if greeks_jobs:
        raise RuntimeError(
            f"Expected zero Greeks residuals before repair; found {len(greeks_jobs)}"
        )

    if not quote_jobs:
        print("No quote residuals remain. Nothing to repair.")
        conn.close()
        return

    original_request = mod.direct_request_sync
    decomposed_request, decomp_stats = build_decomposed_request(
        mod, authority, original_request, a.expiration_attempts
    )

    # Critical: only alter request retrieval. Existing v1.5.73c run_pass
    # retains the proven temp serialization, hashing, SQLite update, and
    # resume semantics.
    mod.direct_request_sync = decomposed_request

    print(
        f"\n--- full quote residual decomposition: "
        f"{len(quote_jobs):,} @ c4 ---"
    )

    run_result = await c.run_pass(
        repo=repo,
        mod=mod,
        authority=authority,
        conn=conn,
        db_lock=db_lock,
        calendar_by_date=calendar_by_date,
        stream="at_time_quote",
        jobs=quote_jobs,
        concurrency=a.concurrency,
        max_attempts=a.job_attempts,
        label="QUOTE-DECOMP",
    )

    # Restore for any later in-process use.
    mod.direct_request_sync = original_request

    quote_after_jobs, quote_after = c.build_jobs(
        mod, authority, conn, "at_time_quote", shards, sessions
    )
    greeks_after_jobs, greeks_after = c.build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = (
        out_dir
        / "thetadata_quote_expiration_decomposition_repair_v1574c_summary.json"
    )
    inventory_path = (
        out_dir
        / "thetadata_quote_expiration_decomposition_unresolved_v1574c.json"
    )

    unresolved = [
        {
            "stream": "at_time_quote",
            "symbol": symbol,
            "quote_date": quote_date,
            "shard_id": shard_id,
        }
        for symbol, quote_date, shard_id in quote_after_jobs
    ]
    inventory_path.write_text(
        json.dumps(unresolved, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    decision = (
        "QUOTE_EXPIRATION_DECOMPOSITION_REPAIR_COMPLETE"
        if not quote_after_jobs and not greeks_after_jobs
        else "QUOTE_EXPIRATION_DECOMPOSITION_RESIDUALS_REMAIN"
    )

    payload = {
        "artifact_type": "signalforge_thetadata_quote_expiration_decomposition_repair",
        "version": VERSION,
        "decision": decision,
        "authority_root": str(authority),
        "state_db": str(db_path),
        "calendar_manifest": str(calendar_path),
        "shard_manifest": str(shard_manifest_path),
        "v1574b_proof": str(proof_path),
        "v1574b_decision": proof.get("decision"),
        "v1573c_imported": str(c_source),
        "v1571_runner_imported": str(runner),
        "quote_before": dict(quote_before),
        "greeks_before": dict(greeks_before),
        "run_result": {
            k: v for k, v in run_result.items()
            if k != "deferred_jobs"
        },
        "decomposition_stats": dict(decomp_stats),
        "quote_after": dict(quote_after),
        "greeks_after": dict(greeks_after),
        "remaining_quote_jobs": len(quote_after_jobs),
        "remaining_greeks_jobs": len(greeks_after_jobs),
        "unresolved_inventory": str(inventory_path),
        "mutation_contract": {
            "request_retrieval": "expiration_decomposition_only",
            "serialization_hashing_sqlite_resume": "existing_v1573c_run_pass",
            "completed_existing_quote_observations": "not_rewritten",
            "greeks": "not_modified",
            "open_interest": "not_modified",
            "final_quarter_shards": "not_modified",
        },
        "next_gate": (
            "RESUME_OI_PREFILL"
            if decision == "QUOTE_EXPIRATION_DECOMPOSITION_REPAIR_COMPLETE"
            else "INSPECT_BOUNDED_REMAINING_QUOTE_RESIDUALS"
        ),
    }

    summary_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- v1.5.74c compact ---")
    print(f"quote before:               {len(quote_jobs):,}")
    print(f"remaining quote residuals:  {len(quote_after_jobs):,}")
    print(f"remaining Greeks residuals: {len(greeks_after_jobs):,}")
    print(f"decomposition jobs called:  {decomp_stats['jobs_called']:,}")
    print(f"expiration calls:           {decomp_stats['expiration_calls']:,}")
    print(f"expiration retry cases:     {decomp_stats['expiration_retry_cases']:,}")
    print(f"decision:                   {decision}")
    print(f"unresolved inventory:       {inventory_path}")
    print(f"summary:                    {summary_path}")
    print(
        "next gate:                  "
        + (
            "resume OI prefill"
            if decision == "QUOTE_EXPIRATION_DECOMPOSITION_REPAIR_COMPLETE"
            else "inspect bounded remaining quote residuals"
        )
    )

    conn.close()


def main():
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
