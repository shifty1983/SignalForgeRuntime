"""Run a bounded Stage 06 -> next-index-date EOD quote observation replay.

This command is research-only and intentionally caps work at two dates and a
small per-family sample. It does not create realized outcomes or select a
horizon. Full-history materialization is not enabled by this command.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import ctypes
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

import zstandard

from signalforge.runtime.historical_replay.eod_outcome_observation_v101 import (
    EODObservationError,
    build_eod_observation_record,
    inspect_candidate_archive,
    iter_jsonl,
    load_daily_quote_lookup,
    physical_sha256,
)
from tools.workflow.historical_replay.stage06_decision_time_entry_basis_adapter_v100 import quote_identity


SCHEMA_VERSION = "signalforge-bounded-eod-outcome-observation-replay/1.1.0"


def _current_rss_bytes() -> int | None:
    """Read this process's working set using the Windows API (no extra package)."""
    if sys.platform != "win32":
        return None
    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
    counters = PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(counters)
    psapi = ctypes.WinDLL("Psapi.dll")
    kernel32 = ctypes.WinDLL("Kernel32.dll")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), ctypes.c_ulong]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return int(counters.WorkingSetSize)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    if temp.exists() or path.exists():
        raise EODObservationError("result_path_exists_refusing_overwrite:" + str(path))
    raw = (json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    with temp.open("xb") as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    os.replace(temp, path)


def _load_index(path: Path, expected_sha: str) -> tuple[list[dict[str, Any]], str]:
    actual = physical_sha256(path)
    if actual != expected_sha.lower():
        raise EODObservationError("full_history_date_index_hash_mismatch")
    rows = list(iter_jsonl(path, compressed=False))
    dates = [str(row.get("date") or "") for row in rows]
    primary = [row for row in rows if row.get("primary_history_member") is True]
    isolated = [row for row in rows if row.get("provenance_class") == "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED"]
    if (len(rows) != 1238 or len(primary) != 1231 or len(isolated) != 7
            or len(dates) != len(set(dates)) or dates != sorted(dates)
            or sum(int(row.get("candidate_count", 0)) for row in primary) != 119_832_184
            or sum(int(row.get("candidate_count", 0)) for row in isolated) != 677_376):
        raise EODObservationError("full_history_date_index_count_or_order_invalid")
    return rows, actual


def _read_marker(chain_root: Path, date_text: str) -> tuple[dict[str, Any], Path, str]:
    checkpoint = chain_root / date_text
    marker_path = checkpoint / "02_HISTORICAL_OPTION_CHAIN.COMPLETE.json"
    chain_path = checkpoint / "historical_option_chain.jsonl.zst"
    if not marker_path.is_file() or not chain_path.is_file():
        raise EODObservationError("daily_chain_or_completion_marker_missing:" + date_text)
    marker = json.loads(marker_path.read_text(encoding="utf-8-sig"))
    if str(marker.get("decision_date")) != date_text or not marker.get("output_sha256"):
        raise EODObservationError("daily_chain_marker_identity_invalid:" + date_text)
    if str(marker.get("output_path", "")).replace("\\", "/").endswith("historical_option_chain.jsonl") is False:
        raise EODObservationError("daily_chain_marker_output_binding_invalid:" + date_text)
    return marker, chain_path, physical_sha256(marker_path)


def _decision_chain_binding_scope(
    expected_sha256: str, physical_sha256_value: str, decoded_sha256: str,
) -> str:
    """Match candidate provenance to one explicit identity of the same chain."""
    expected = str(expected_sha256).lower()
    if expected == str(physical_sha256_value).lower():
        return "PHYSICAL_COMPRESSED_ARCHIVE"
    if expected == str(decoded_sha256).lower():
        return "DECODED_LOGICAL_STREAM"
    return "UNMATCHED"


def _select_first_per_family(path: Path, *, expected_date: str,
                             sample_per_family: int) -> tuple[list[dict[str, Any]], int]:
    counts: Counter[str] = Counter(); selected=[]; total=0
    for row in iter_jsonl(path, compressed=True):
        total += 1
        family = str(row.get("operator_id") or "UNKNOWN")
        if counts[family] < sample_per_family:
            if str(row.get("decision_date", ""))[:10] != expected_date:
                raise EODObservationError("candidate_sample_date_mismatch")
            counts[family] += 1
            selected.append(row)
    if not selected or len(counts) != 16 or any(value != sample_per_family for value in counts.values()):
        raise EODObservationError("bounded_family_sample_incomplete")
    return selected, total


def _write_observation_archive(path: Path, rows: list[dict[str, Any]], bindings: dict[str, Any]) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    checkpoint = path.with_suffix(path.suffix + ".checkpoint.json")
    if path.exists() or checkpoint.exists() or temp.exists():
        raise EODObservationError("date_output_exists_refusing_overwrite:" + str(path))
    decoded = hashlib.sha256()
    with temp.open("xb") as raw:
        with zstandard.ZstdCompressor(level=3, write_checksum=True).stream_writer(raw, closefd=False) as writer:
            for row in rows:
                line = (json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
                writer.write(line); decoded.update(line)
        raw.flush(); os.fsync(raw.fileno())
    stored_sha = physical_sha256(temp)
    stored_bytes = temp.stat().st_size
    os.replace(temp, path)
    checkpoint_payload = {
        "artifact_type":"signalforge_eod_observation_date_checkpoint_v100",
        "schema_version":SCHEMA_VERSION,"bindings":bindings,"row_count":len(rows),
        "decoded_sha256":decoded.hexdigest(),"stored_sha256":stored_sha,
        "stored_bytes":stored_bytes,"output_path":str(path),
    }
    _atomic_json(checkpoint, checkpoint_payload)
    return checkpoint_payload


def run(args: argparse.Namespace) -> dict[str, Any]:
    started = time.perf_counter(); rss_start = _current_rss_bytes()
    index_path = Path(args.date_index)
    date_index, index_sha = _load_index(index_path, args.date_index_sha256)
    primary_index = [row for row in date_index if row.get("primary_history_member") is True]
    index_position = {row["date"]: i for i,row in enumerate(primary_index)}
    if len(args.decision_date) != 2 or len(set(args.decision_date)) != 2:
        raise EODObservationError("bounded_replay_requires_exactly_two_distinct_decision_dates")
    output_root=Path(args.output_dir)
    if output_root.exists() and any(output_root.iterdir()):
        raise EODObservationError("output_root_not_empty_refusing_overwrite")
    output_root.mkdir(parents=True,exist_ok=True)
    date_results=[]; totals=Counter(); all_family_counts={}; peak_rss=rss_start
    chain_root=Path(args.chain_checkpoints_root)
    as_of_by_date=dict(args.observation_as_of)
    decision_as_of_by_date=dict(args.decision_as_of)
    for decision_date in args.decision_date:
        date_started=time.perf_counter()
        if decision_date not in index_position or index_position[decision_date] + 1 >= len(primary_index):
            raise EODObservationError("decision_date_or_next_source_date_missing_from_index")
        d_row=primary_index[index_position[decision_date]]
        o_row=primary_index[index_position[decision_date]+1]
        observation_date=str(o_row["date"])
        if decision_date not in as_of_by_date:
            raise EODObservationError("explicit_observation_as_of_required_for_each_date")
        if decision_date not in decision_as_of_by_date:
            raise EODObservationError("explicit_decision_as_of_required_for_each_date")
        observation_as_of=as_of_by_date[decision_date]
        decision_as_of=decision_as_of_by_date[decision_date]
        candidate_path=Path(d_row["construction_archive_path"])
        archive=inspect_candidate_archive(candidate_path,expected_date=decision_date,
            expected_count=int(d_row["candidate_count"]),
            expected_stored_sha256=str(d_row["construction_archive_stored_sha256"]),
            expected_decoded_sha256=str(d_row["construction_archive_decoded_sha256"]))
        candidates,scan_count=_select_first_per_family(candidate_path,expected_date=decision_date,
            sample_per_family=args.sample_per_family)
        needed=set()
        for candidate in candidates: needed.update(quote_identity(leg) for leg in candidate["legs"])
        d_marker,d_chain,d_marker_sha=_read_marker(chain_root,decision_date)
        o_marker,o_chain,o_marker_sha=_read_marker(chain_root,observation_date)
        # The retained candidate provenance uses two established hash scopes:
        # older rows bind the compressed file, while newer rows can bind the
        # decoded logical stream. Accept only an exact match to one of these
        # independently verified identities of this same chain. The marker's
        # decoded hash is always checked by the quote loader below.
        d_decoded_hash=str(d_marker["output_sha256"]).lower()
        d_chain_physical=physical_sha256(d_chain)
        d_expected_hash=archive["decision_quote_source_sha256"]
        d_binding_scope=_decision_chain_binding_scope(
            d_expected_hash,d_chain_physical,d_decoded_hash)
        d_quote_map=None
        if d_binding_scope != "UNMATCHED":
            d_lookup=load_daily_quote_lookup(d_chain,observation_date=decision_date,
                expected_decoded_sha256=d_decoded_hash,required_contracts=needed)
            d_quote_map=d_lookup["quotes"]
        o_lookup=load_daily_quote_lookup(o_chain,observation_date=observation_date,
            expected_decoded_sha256=str(o_marker["output_sha256"]),required_contracts=needed)
        per_date=[]; statuses=Counter(); entry_statuses=Counter()
        for candidate in candidates:
            record=build_eod_observation_record(candidate,
                candidate_archive_sha256=archive["stored_sha256"],
                observation_date=observation_date,decision_timestamp=decision_as_of,observation_timestamp=observation_as_of,
                observation_availability_status="OBSERVATION_DATE_KNOWN_AVAILABILITY_TIMESTAMP_ASSUMED_AFTER_SESSION_CLOSE",
                decision_quote_source_path=str(d_chain),decision_quote_source_sha256=d_expected_hash,
                decision_quote_source_expected_sha256=archive["decision_quote_source_sha256"],
                decision_quotes=d_quote_map,
                observation_quotes=o_lookup["quotes"],observation_quote_source_path=str(o_chain),
                observation_quote_source_sha256=o_lookup["stored_sha256"],
                duplicate_observation_keys=o_lookup["duplicate_contract_keys"],
                exact_contract_specifications=None,
                max_quote_age_seconds=args.max_quote_age_seconds,
                max_leg_sync_seconds=args.max_leg_sync_seconds,
                source_complete_through=args.source_complete_through,
            )
            record["provenance"]["decision_chain_marker_sha256"]=d_marker_sha
            record["provenance"]["decision_chain_archive_sha256"]=d_chain_physical
            record["provenance"]["decision_chain_decoded_sha256"]=d_decoded_hash
            record["provenance"]["decision_quote_source_hash_scope"]=d_binding_scope
            record["provenance"]["decision_quote_source_expected_sha256"]=archive["decision_quote_source_sha256"]
            record["provenance"]["observation_chain_marker_sha256"]=o_marker_sha
            record["provenance"]["observation_chain_decoded_sha256"]=o_lookup["decoded_sha256"]
            record["provenance"]["observation_chain_rows"]=o_lookup["row_count"]
            per_date.append(record)
            statuses.update(record["quality"]["candidate_status_codes"])
            entry_statuses[str(record.get("entry_basis_status") or ENTRY_BINDING_MISMATCH)]+=1
        bindings={"full_history_index_sha256":index_sha,
            "candidate_archive_stored_sha256":archive["stored_sha256"],
            "candidate_archive_decoded_sha256":archive["decoded_sha256"],
            "decision_chain_marker_sha256":d_marker_sha,"decision_chain_stored_sha256":d_chain_physical,
            "decision_chain_decoded_sha256":d_decoded_hash,
            "observation_chain_marker_sha256":o_marker_sha,"observation_chain_stored_sha256":o_lookup["stored_sha256"],
            "observation_chain_decoded_sha256":o_lookup["decoded_sha256"],
            "observation_date":observation_date,"sample_per_family":args.sample_per_family,
            "decision_as_of_timestamp":decision_as_of,"observation_as_of_timestamp":observation_as_of,
            "quote_age_seconds_diagnostic":args.max_quote_age_seconds,
            "leg_sync_seconds_diagnostic":args.max_leg_sync_seconds}
        out_path=output_root/decision_date/f"eod_observations_{observation_date}.jsonl.zst"
        checkpoint=_write_observation_archive(out_path,per_date,bindings)
        elapsed=time.perf_counter()-started
        rss_now = _current_rss_bytes()
        if rss_now is not None:
            peak_rss = max(peak_rss or 0, rss_now)
        date_results.append({"decision_date":decision_date,"observation_date":observation_date,
            "decision_as_of_timestamp":decision_as_of,"observation_as_of_timestamp":observation_as_of,
            "candidate_archive_path":str(candidate_path),"candidate_archive_stored_sha256":archive["stored_sha256"],
            "candidate_archive_decoded_sha256":archive["decoded_sha256"],"candidate_count_verified":archive["row_count"],
            "candidate_archive_rows_verified":archive["row_count"],
            "candidate_archive_rows_scanned_for_bounded_selection":scan_count,
            "candidate_archive_logical_rows_decoded_total":archive["row_count"]+scan_count,
            "unique_contracts_in_full_date":archive["unique_contract_count"],
            "bounded_candidate_rows_emitted":len(per_date),"family_counts":dict(Counter(x["identity"]["strategy_family"] for x in per_date)),
            "decision_quote_source_expected_sha256":archive["decision_quote_source_sha256"],
            "decision_quote_source_actual_sha256":d_expected_hash if d_binding_scope!="UNMATCHED" else d_chain_physical,
            "decision_quote_source_hash_scope":d_binding_scope,
            "decision_quote_source_physical_sha256":d_chain_physical,
            "decision_quote_source_decoded_sha256":d_decoded_hash,
            "decision_entry_source_binding_matches":d_binding_scope!="UNMATCHED",
            "observation_chain_path":str(o_chain),"observation_chain_stored_sha256":o_lookup["stored_sha256"],
            "observation_chain_decoded_sha256":o_lookup["decoded_sha256"],"observation_chain_row_count":o_lookup["row_count"],
            "candidate_status_counts":dict(statuses),"entry_basis_status_counts":dict(entry_statuses),
            "output_path":str(out_path),"output_stored_sha256":checkpoint["stored_sha256"],
            "output_decoded_sha256":checkpoint["decoded_sha256"],"output_bytes":checkpoint["stored_bytes"],
            "checkpoint_path":str(out_path.with_suffix(out_path.suffix+".checkpoint.json")),
            "date_elapsed_seconds":time.perf_counter()-date_started})
        totals.update(statuses)
    elapsed=time.perf_counter()-started
    output_bytes=sum(x["output_bytes"] for x in date_results)
    return {"artifact_type":"signalforge_bounded_eod_outcome_observation_replay_v101",
        "schema_version":SCHEMA_VERSION,"decision":"BOUNDED_EOD_OBSERVATION_REPLAY_COMPLETE",
        "is_ready":True,"blocker_count":0,"research_only":True,
        "full_universe_materialized":False,"stage02_13_rerun":False,
        "full_history_index":{"path":str(index_path),"sha256":index_sha,"date_count":len(date_index),
            "primary_decision_date_count":len(primary_index),
            "primary_structure_count":sum(int(x["candidate_count"]) for x in primary_index),
            "separate_isolated_date_count":sum(1 for x in date_index if x.get("provenance_class")=="COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED"),
            "separate_isolated_structure_count":sum(int(x["candidate_count"]) for x in date_index if x.get("provenance_class")=="COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED")},
        "policy":{"outcome_policy_id":None,"horizon_days":None,"status":"NOT_SELECTED_UNAPPROVED",
            "lifecycle_policy_id":None,"fill_model_used":False,"actual_transactions_claimed":False,
            "quote_age_threshold_is_diagnostic":True,"leg_sync_threshold_is_diagnostic":True,
            "availability_timestamp":"Assumed after observation session close; exact data-availability timestamps were not supplied."},
        "date_results":date_results,
        "resource_measurement":{"wall_seconds":elapsed,"candidate_rows_emitted":sum(x["bounded_candidate_rows_emitted"] for x in date_results),
            "source_candidate_archive_rows_verified":sum(x["candidate_archive_rows_verified"] for x in date_results),
            "candidate_rows_scanned_for_bounded_selection":sum(x["candidate_archive_rows_scanned_for_bounded_selection"] for x in date_results),
            "candidate_archive_logical_rows_decoded_total":sum(x["candidate_archive_logical_rows_decoded_total"] for x in date_results),
            "rows_per_second":sum(x["bounded_candidate_rows_emitted"] for x in date_results)/elapsed if elapsed else None,
            "output_stored_bytes":output_bytes,"peak_process_rss_bytes":peak_rss,
            "memory_scope":"One date at a time; quote maps restricted to sampled exact contracts; no full candidate universe in memory."},
        "preservation":{"stage06_candidate_archives_unchanged":True,"primary_candidate_population_mutated":False,
            "bounded_sample_policy":f"first {args.sample_per_family} candidates in each Stage06 operator_id group; 16 families per date; nonrandom diagnostic sample",
            "bounded_sample_rows_emitted":sum(x["bounded_candidate_rows_emitted"] for x in date_results),
            "primary_universe_rows_not_materialized":119_832_184-sum(x["bounded_candidate_rows_emitted"] for x in date_results),
            "all_candidates_in_bounded_sample_retained_even_without_observations":True,
            "observations_do_not_claim_fills":True,"dollar_valuation_only_from_exact_contract_authority":True},
        "next_gate":"APPROVE_OUTCOME_AND_LIFECYCLE_POLICIES_AND_RECONCILE_EXACT_CONTRACT_AUTHORITY_BEFORE_FULL_MATERIALIZATION"}


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-index",required=True)
    parser.add_argument("--date-index-sha256",required=True)
    parser.add_argument("--decision-date",action="append",required=True)
    parser.add_argument("--decision-as-of",action="append",required=True,metavar="DECISION_DATE=TIMESTAMP")
    parser.add_argument("--observation-as-of",action="append",required=True,metavar="DECISION_DATE=TIMESTAMP")
    parser.add_argument("--chain-checkpoints-root",required=True)
    parser.add_argument("--output-dir",required=True)
    parser.add_argument("--sample-per-family",type=int,default=3)
    parser.add_argument("--max-quote-age-seconds",type=int,default=900)
    parser.add_argument("--max-leg-sync-seconds",type=float,default=0.0)
    parser.add_argument("--source-complete-through")
    args=parser.parse_args()
    if args.sample_per_family<1 or args.sample_per_family>10:
        parser.error("--sample-per-family must be in 1..10 for this bounded CLI")
    if args.max_quote_age_seconds<0 or args.max_leg_sync_seconds<0:
        parser.error("quote quality diagnostics must be nonnegative")
    raw_observation_as_of = args.observation_as_of
    raw_decision_as_of = args.decision_as_of
    args.observation_as_of=[]
    for item in raw_observation_as_of:
        date_text,sep,timestamp=item.partition("=")
        if not sep or not date_text or not timestamp:
            parser.error("--observation-as-of must be DECISION_DATE=ZONED_TIMESTAMP")
        args.observation_as_of.append((date_text,timestamp))
    args.decision_as_of=[]
    for item in raw_decision_as_of:
        date_text,sep,timestamp=item.partition("=")
        if not sep or not date_text or not timestamp:
            parser.error("--decision-as-of must be DECISION_DATE=ZONED_TIMESTAMP")
        args.decision_as_of.append((date_text,timestamp))
    try:
        result=run(args)
        output=Path(args.output_dir)/"result_v101.json"
        _atomic_json(output,result)
        result["result_path"]=str(output);result["result_sha256"]=physical_sha256(output)
        print(json.dumps(result,indent=2,sort_keys=True))
        return 0
    except (EODObservationError, OSError, ValueError) as exc:
        print(json.dumps({"is_ready":False,"decision":"BOUNDED_EOD_OBSERVATION_REPLAY_BLOCKED",
                          "blocker_count":1,"error_type":type(exc).__name__,"error":str(exc)},indent=2))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
