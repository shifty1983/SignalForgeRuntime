"""Bounded direct Stage 06 date-stratified D1 package-limit research replay."""
from __future__ import annotations

import collections
import ctypes
import datetime as dt
import hashlib
import io
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time
import tracemalloc
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path.cwd() / "src"))
import zstandard as zstd

from signalforge.runtime.historical_replay.package_limit_modeled_fill_research_v100 import (
    SCENARIOS, classify, package_quote, scenario_limit,
)
from tools.workflow.owner_authorization import d1_package_limit_owner_acceptance_session_v100 as package_owner
from tools.workflow.owner_authorization import d1_eod_asof_owner_acceptance_session_v101 as d1_owner
from tools.workflow.owner_authorization import execution_unit_source_qualification_v100 as unit_owner

ROOT = Path.cwd()
INDEX_REL = Path("artifacts/current_run/504_unified_full_history_stage02_13_structure_inventory_v100/full_history_structure_date_index_v100.jsonl")
INDEX_SHA256 = "f331ca6b48a1f46730922543fd08913169acfebea2b10bed4a2e7a33f514c62a"
INDEX_RESULT_REL = Path("artifacts/current_run/504_unified_full_history_stage02_13_structure_inventory_v100/result_v100.json")
CHECKPOINTS = Path("artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints")
OUT = Path("artifacts/current_run/561_date_stratified_d1_package_limit_research_v100")
FAMILIES = (
    "bear_call_credit_spread", "bear_put_debit_spread", "bull_call_debit_spread", "bull_put_credit_spread",
    "call_calendar", "call_diagonal", "iron_butterfly", "iron_condor", "long_call", "long_call_butterfly",
    "long_put", "long_put_butterfly", "long_straddle", "long_strangle", "put_calendar", "put_diagonal",
)
ACCEPTED = "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY"
CAMPAIGN = "COMPLETE_VERIFIED_ISOLATED_HISTORICAL_CAMPAIGN"
SEED = "SF_D1_STAGE06_STRATIFIED_V1"
NY = ZoneInfo("America/New_York")
LIMITS = {"MARKETABLE": 0.0, "MIDPOINT": 0.5, "INSIDE_25": 0.25, "INSIDE_50": 0.5, "INSIDE_75": 0.75}


class ResearchBlocked(RuntimeError):
    pass


def sha_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ResearchBlocked("SOURCE_MISSING_OR_LINK:" + str(path))
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise ResearchBlocked("SOURCE_JSON_INVALID:" + str(path)) from exc
    if not isinstance(value, dict):
        raise ResearchBlocked("SOURCE_JSON_INVALID:" + str(path))
    return value


def process_memory() -> dict:
    result = {"python_tracemalloc_peak_bytes": None, "process_peak_working_set_bytes": None}
    try:
        class Counters(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                        ("PrivateUsage", ctypes.c_size_t)]
        c = Counters(); c.cb = ctypes.sizeof(c)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = (ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong)
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(c), c.cb):
            result["process_peak_working_set_bytes"] = int(c.PeakWorkingSetSize)
    except Exception:
        pass
    return result


def verified_owner_preconditions() -> dict:
    package_decisions = package_owner.verify_decisions()
    d1_decisions = d1_owner.verify_decisions(ROOT)
    if any(x.get("decision") != "APPROVE" for x in package_decisions.values()):
        raise ResearchBlocked("PACKAGE_LIMIT_POLICY_AND_SOURCE_MUST_APPROVE")
    if any(x.get("decision") != "APPROVE" for x in d1_decisions.values()):
        raise ResearchBlocked("D1_EOD_POLICY_AND_SOURCE_MUST_APPROVE")
    unit = unit_owner._verify_evidence(ROOT)
    decision_path = ROOT / "artifacts/current_run/514_stage15_stage16_execution_cost_unit_boundary_v101/owner_source_qualification_decision_v100.json"
    unit_record = unit_owner._read_json(decision_path, "EXECUTION_UNIT_DECISION_INVALID")
    unit_owner._validate_record(unit_record, unit, fixture=False)
    if unit_record.get("decision") != "APPROVE":
        raise ResearchBlocked("EXECUTION_UNIT_SOURCE_QUALIFICATION_NOT_APPROVED")
    return {"package_limit_policy": package_decisions["policy"],
            "package_limit_source": package_decisions["source"],
            "d1_eod_policy": d1_decisions["policy"], "d1_eod_source": d1_decisions["source"],
            "execution_unit_source": {"decision_id": unit_record["decision_id"],
                                      "record_sha256": unit_record["record_sha256"],
                                      "physical_sha256": sha_file(decision_path)}}


def load_date_index() -> tuple[list[dict], str]:
    path = ROOT / INDEX_REL
    actual = sha_file(path)
    if actual != INDEX_SHA256:
        raise ResearchBlocked("STAGE06_DATE_INDEX_HASH_MISMATCH")
    index_result = read_json(ROOT / INDEX_RESULT_REL)
    if index_result.get("primary_candidate_structure_count") != 119_832_184 or index_result.get("primary_unique_date_count") != 1231:
        raise ResearchBlocked("STAGE06_PARENT_UNIVERSE_IDENTITY_MISMATCH")
    with path.open("r", encoding="utf-8-sig") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    return rows, actual


def choose_dates(rows: list[dict]) -> list[dict]:
    selected = []
    for era in (ACCEPTED, CAMPAIGN):
        group = sorted((r for r in rows if r.get("provenance_class") == era), key=lambda r: r["date"])
        if len(group) != (443 if era == ACCEPTED else 788):
            raise ResearchBlocked("STAGE06_DATE_STRATUM_COUNT_MISMATCH:" + era)
        positions = [round(i * (len(group) - 1) / 5) for i in range(6)]
        selected.extend(group[i] for i in positions)
    if len({r["date"] for r in selected}) != 12:
        raise ResearchBlocked("DATE_SAMPLE_DUPLICATE")
    return selected


def supported_sessions() -> list[str]:
    sessions = []
    for p in CHECKPOINTS.iterdir():
        if p.is_dir() and (p / "historical_option_chain.jsonl.zst").is_file():
            try:
                dt.date.fromisoformat(p.name)
                sessions.append(p.name)
            except ValueError:
                continue
    return sorted(sessions)


def next_session(date_text: str, sessions: list[str]) -> str:
    following = next((d for d in sessions if d > date_text), None)
    if following is None:
        raise ResearchBlocked("NO_NEXT_SUPPORTED_SOURCE_SESSION:" + date_text)
    return following


def cutoff(day: str) -> dt.datetime:
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(15, 45), NY)


def parse_timestamp(value: object) -> dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def read_zstd_jsonl(path: Path):
    """Yield (parsed object, exact uncompressed line bytes) and decoded SHA-256."""
    h = hashlib.sha256()
    with path.open("rb") as compressed:
        with zstd.ZstdDecompressor().stream_reader(compressed) as reader:
            pending = b""
            while True:
                chunk = reader.read(1024 * 1024)
                if not chunk:
                    break
                pending += chunk
                lines = pending.split(b"\n")
                pending = lines.pop()
                for part in lines:
                    line = part + b"\n"
                    h.update(line)
                    if line.strip():
                        yield json.loads(line), line
            if pending:
                h.update(pending)
                yield json.loads(pending), pending
    return h.hexdigest()


def consume_zstd_jsonl(path: Path, callback):
    h = hashlib.sha256(); count = 0
    with path.open("rb") as compressed:
        with zstd.ZstdDecompressor().stream_reader(compressed) as reader:
            pending = b""
            while True:
                chunk = reader.read(1024 * 1024)
                if not chunk:
                    break
                pending += chunk
                lines = pending.split(b"\n")
                pending = lines.pop()
                for part in lines:
                    line = part + b"\n"
                    if line.strip():
                        h.update(line); count += 1
                        callback(json.loads(line), line)
            if pending.strip():
                h.update(pending); count += 1
                callback(json.loads(pending), pending)
    return count, h.hexdigest()


def verified_archive_authority(index_row: dict, date: str) -> dict:
    archive = Path(index_row["construction_archive_path"])
    if not archive.is_file():
        raise ResearchBlocked("STAGE06_ARCHIVE_MISSING:" + date)
    physical = sha_file(archive)
    expected_physical = index_row.get("construction_archive_stored_sha256")
    expected_decoded = index_row.get("construction_archive_decoded_sha256")
    if not expected_physical or physical != expected_physical:
        raise ResearchBlocked("STAGE06_ARCHIVE_PHYSICAL_HASH_MISMATCH:" + date)
    result = {"path": str(archive), "physical_sha256": physical, "expected_decoded_sha256": expected_decoded,
              "stored_bytes": archive.stat().st_size, "provenance_class": index_row["provenance_class"]}
    if index_row["provenance_class"] == ACCEPTED:
        receipt_path = Path(index_row["acceptance_receipt_path"])
        if sha_file(receipt_path) != index_row.get("acceptance_receipt_sha256"):
            raise ResearchBlocked("ACCEPTED_STAGE06_RECEIPT_HASH_MISMATCH:" + date)
        receipt = read_json(receipt_path)
        artifact = receipt.get("artifacts", {}).get("construction.jsonl", {})
        if artifact.get("stored_sha256") != physical or artifact.get("raw_sha256") != expected_decoded:
            raise ResearchBlocked("ACCEPTED_STAGE06_RECEIPT_ARCHIVE_BINDING_MISMATCH:" + date)
        result.update({"receipt_path": str(receipt_path), "receipt_sha256": index_row["acceptance_receipt_sha256"],
                       "receipt_archive_sha256": artifact.get("stored_sha256")})
    else:
        marker_path = Path(index_row["construction_result_marker_path"])
        marker_hash = sha_file(marker_path)
        if marker_hash != index_row.get("construction_result_marker_sha256"):
            raise ResearchBlocked("CAMPAIGN_CONSTRUCTION_MARKER_HASH_MISMATCH:" + date)
        marker = read_json(marker_path)
        if marker.get("decision_date") != date or marker.get("output_sha256") != expected_decoded:
            raise ResearchBlocked("CAMPAIGN_CONSTRUCTION_MARKER_ARCHIVE_BINDING_MISMATCH:" + date)
        result.update({"completion_marker_path": str(marker_path), "completion_marker_sha256": marker_hash,
                       "marker_output_sha256": marker.get("output_sha256")})
    return result


def verify_chain_snapshot(day: str) -> tuple[dict[str, dict], dict]:
    folder = ROOT / CHECKPOINTS / day
    archive = folder / "historical_option_chain.jsonl.zst"
    marker_path = folder / "02_HISTORICAL_OPTION_CHAIN.COMPLETE.json"
    if not archive.is_file() or not marker_path.is_file():
        raise ResearchBlocked("OPTION_CHAIN_CHECKPOINT_MISSING:" + day)
    marker_hash = sha_file(marker_path); marker = read_json(marker_path)
    physical = sha_file(archive)
    if marker.get("decision_date") != day:
        raise ResearchBlocked("OPTION_CHAIN_MARKER_SESSION_MISMATCH:" + day)
    chain: dict[str, dict] = {}; duplicates = set(); rows = 0; decoded = hashlib.sha256()
    with archive.open("rb") as compressed:
        with zstd.ZstdDecompressor().stream_reader(compressed) as reader:
            pending = b""
            while True:
                chunk = reader.read(1024 * 1024)
                if not chunk:
                    break
                pending += chunk
                lines = pending.split(b"\n")
                pending = lines.pop()
                for part in lines:
                    line = part + b"\n"
                    if not line.strip():
                        continue
                    decoded.update(line); rows += 1
                    item = json.loads(line)
                    key = item.get("contract_id")
                    if not key:
                        continue
                    if key in chain:
                        duplicates.add(key); chain.pop(key, None)
                    elif key not in duplicates:
                        item["_row_sha256"] = hashlib.sha256(line).hexdigest()
                        chain[key] = item
            if pending.strip():
                decoded.update(pending); rows += 1
                item = json.loads(pending)
                key = item.get("contract_id")
                if key:
                    if key in chain:
                        duplicates.add(key); chain.pop(key, None)
                    elif key not in duplicates:
                        item["_row_sha256"] = hashlib.sha256(pending).hexdigest()
                        chain[key] = item
    decoded_sha = decoded.hexdigest()
    if decoded_sha != marker.get("output_sha256"):
        raise ResearchBlocked("OPTION_CHAIN_DECODED_HASH_MISMATCH:" + day)
    if duplicates or int(marker.get("duplicate_identities", 0)) != 0:
        raise ResearchBlocked("OPTION_CHAIN_DUPLICATE_CONTRACT_ID:" + day)
    meta = {"date": day, "archive_path": str(archive), "archive_physical_sha256": physical,
            "decoded_sha256": decoded_sha, "completion_marker_path": str(marker_path),
            "completion_marker_sha256": marker_hash, "marker_row_count": marker.get("canonical_chain_rows"),
            "decoded_row_count": rows, "unique_contract_count": len(chain),
            "duplicate_contract_count": len(duplicates), "compressed_bytes": archive.stat().st_size}
    if marker.get("canonical_chain_rows") != rows:
        raise ResearchBlocked("OPTION_CHAIN_ROW_COUNT_MISMATCH:" + day)
    return chain, meta


def exact_leg_observation(parent_leg: dict, chain: dict[str, dict], session: str) -> dict:
    contract = parent_leg.get("contract_id")
    source = chain.get(contract)
    if source is None:
        return {"status": "MISSING_EXACT_CONTRACT", "contract_identifier": contract,
                "action": "BUY" if parent_leg.get("side") == "long" else "SELL",
                "quantity_contracts": parent_leg.get("quantity")}
    source_row = {k: v for k, v in source.items() if not k.startswith("_")}
    source_evidence = {"source_row_sha256": source.get("_row_sha256"),
                       "source_streams": source.get("source_streams"),
                       "source_chain_record": source_row}
    expected = (str(parent_leg.get("symbol")), str(parent_leg.get("expiration")), str(parent_leg.get("right")).lower(), float(parent_leg.get("strike")))
    actual = (str(source.get("symbol")), str(source.get("expiration") or source.get("expiration_date")),
              str(source.get("right") or source.get("option_right") or source.get("option_type")).lower(), float(source.get("strike")))
    if expected != actual:
        return {"status": "WRONG_CONTRACT_IDENTITY", "contract_identifier": contract,
                "expected_identity": expected, "observed_identity": actual, **source_evidence}
    if source.get("decision_date") != session or source.get("observation_date") != session or source.get("quote_date") != session:
        return {"status": "WRONG_SESSION", "contract_identifier": contract, **source_evidence}
    ts = parse_timestamp(source.get("quote_timestamp")); limit = cutoff(session)
    if ts is None:
        return {"status": "INVALID_TIMESTAMP", "contract_identifier": contract,
                "quote_timestamp": source.get("quote_timestamp"), **source_evidence}
    if ts > limit:
        return {"status": "POST_CUTOFF_QUOTE", "contract_identifier": contract, "quote_timestamp": source.get("quote_timestamp"),
                **source_evidence}
    try:
        bid = float(source.get("bid")); ask = float(source.get("ask")); midpoint = float(source.get("mid_price"))
    except (TypeError, ValueError):
        return {"status": "INVALID_BID_ASK_OR_MIDPOINT", "contract_identifier": contract,
                "quote_timestamp": source.get("quote_timestamp"), **source_evidence}
    if not all(math.isfinite(x) for x in (bid, ask, midpoint)) or bid < 0 or ask < bid or abs(midpoint - (bid + ask) / 2) > 1e-6:
        return {"status": "INVALID_BID_ASK_OR_MIDPOINT", "contract_identifier": contract,
                "bid": source.get("bid"), "ask": source.get("ask"), "midpoint": source.get("mid_price"),
                "quote_timestamp": source.get("quote_timestamp"), **source_evidence}
    q = float(parent_leg.get("quantity", 0))
    action = "BUY" if parent_leg.get("side") == "long" else "SELL" if parent_leg.get("side") == "short" else "INVALID_SIDE"
    if q <= 0 or action == "INVALID_SIDE":
        return {"status": "INVALID_PARENT_LEG", "contract_identifier": contract, "source_row_sha256": source.get("_row_sha256")}
    age = (limit.astimezone(dt.timezone.utc) - ts.astimezone(dt.timezone.utc)).total_seconds()
    return {"status": "AVAILABLE", "contract_identifier": contract, "action": action,
            "quantity_contracts": q, "bid": bid, "ask": ask, "midpoint": midpoint,
            "quote_timestamp": source["quote_timestamp"], "quote_age_seconds": age,
            **source_evidence}


def d_quote_state(parent: dict, chain: dict[str, dict], session: str) -> tuple[str, list[dict], dict | None, float | None]:
    legs = [exact_leg_observation(leg, chain, session) for leg in parent.get("legs", [])]
    if not legs or any(x.get("status") != "AVAILABLE" for x in legs):
        return "D_QUOTE_UNAVAILABLE", legs, None, None
    try:
        quote = package_quote(legs)
    except (KeyError, ValueError, TypeError):
        return "D_QUOTE_UNAVAILABLE", legs, None, None
    gross_mid = sum(float(x["quantity_contracts"]) * float(x["midpoint"]) for x in legs)
    gross_spread = sum(float(x["quantity_contracts"]) * (float(x["ask"]) - float(x["bid"])) for x in legs)
    if gross_mid <= 0:
        return "D_LIQUIDITY_UNCLASSIFIABLE", legs, quote, None
    ratio = gross_spread / gross_mid
    tier = "TIGHT" if ratio <= 0.05 else "MODERATE" if ratio <= 0.20 else "WIDE"
    return tier, legs, quote, ratio


def tie_score(date: str, family: str, candidate_key: str) -> str:
    return hashlib.sha256(f"{SEED}|{date}|{family}|{candidate_key}".encode("utf-8")).hexdigest()


def select_from_archives(selected_dates: list[dict], sessions: list[str], index_sha: str) -> tuple[list[dict], dict, dict, dict]:
    chosen = []; date_audit = {}; d_chain_meta = {}; date_market = {}
    total_scanned = 0; total_raw_bytes = 0; edge_fields = collections.Counter()
    for idx_row in selected_dates:
        day = idx_row["date"]; era = idx_row["provenance_class"]
        authority = verified_archive_authority(idx_row, day)
        d1_day = next_session(day, sessions)
        d_chain, d_meta = verify_chain_snapshot(day)
        d_chain_meta[day] = d_meta
        spy_rows = [x for x in d_chain.values() if x.get("symbol") == "SPY" and x.get("underlying_price") is not None]
        date_market[day] = {"SPY_underlying_price_D": float(spy_rows[0]["underlying_price"]) if spy_rows else None,
                            "D_plus_1_session": d1_day}
        cells: dict[tuple[str, str], dict] = {}
        family_counts = collections.Counter(); candidates_seen = set(); bad_family = 0
        decoded_rows = hashlib.sha256(); archive = Path(authority["path"])
        def consume(parent: dict, raw_line: bytes):
            nonlocal total_scanned
            total_scanned += 1; key = parent.get("candidate_key"); family = parent.get("operator_id")
            if parent.get("decision_date") != day or not key or key in candidates_seen:
                raise ResearchBlocked("STAGE06_CANDIDATE_IDENTITY_OR_DUPLICATE_INVALID:" + day)
            candidates_seen.add(key)
            if family not in FAMILIES:
                raise ResearchBlocked("STAGE06_UNEXPECTED_FAMILY:" + str(family))
            family_counts[family] += 1
            for field in ("economic_score", "historical_expectancy_score", "execution_adjusted_score"):
                if parent.get(field) is not None:
                    edge_fields[field] += 1
            parent_source = (parent.get("provenance") or {}).get("option_chain_source_sha256")
            if parent_source != d_meta["archive_physical_sha256"]:
                tier, dlegs, dquote, ratio = ("D_QUOTE_UNAVAILABLE",
                    [{"status": "SOURCE_IDENTITY_MISMATCH", "contract_identifier": leg.get("contract_id"),
                      "action": "BUY" if leg.get("side") == "long" else "SELL" if leg.get("side") == "short" else "INVALID_SIDE",
                      "quantity_contracts": leg.get("quantity"),
                      "expected_identity": {k: leg.get(k) for k in ("symbol", "expiration", "right", "strike", "contract_id")},
                      "parent_option_chain_source": (parent.get("provenance") or {}).get("option_chain_source"),
                      "parent_option_chain_source_sha256": parent_source,
                      "observed_D_chain_archive_sha256": d_meta["archive_physical_sha256"]}
                     for leg in parent.get("legs", [])], None, None)
            else:
                tier, dlegs, dquote, ratio = d_quote_state(parent, d_chain, day)
            score = tie_score(day, family, key)
            cell = (family, tier)
            entry = {"parent": parent, "parent_row_sha256": hashlib.sha256(raw_line).hexdigest(),
                     "score": score, "family": family, "tier": tier, "cell_population": None,
                     "D_quote_legs": dlegs, "D_package_quote": dquote, "D_liquidity_ratio": ratio,
                     "index_row": idx_row, "archive_authority": authority, "date_era": era,
                     "intended_D_plus_1": d1_day}
            current = cells.get(cell)
            if current is None:
                cells[cell] = {"n": 1, "best": entry}
            else:
                current["n"] += 1
                if score < current["best"]["score"]:
                    current["best"] = entry
        # Hash decoded bytes independently while streaming the bounded date archive.
        with archive.open("rb") as compressed:
            with zstd.ZstdDecompressor().stream_reader(compressed) as reader:
                pending = b""
                while True:
                    chunk = reader.read(1024 * 1024)
                    if not chunk:
                        break
                    pending += chunk
                    lines = pending.split(b"\n")
                    pending = lines.pop()
                    for part in lines:
                        line = part + b"\n"
                        if line.strip():
                            decoded_rows.update(line)
                            consume(json.loads(line), line)
                if pending.strip():
                    decoded_rows.update(pending)
                    consume(json.loads(pending), pending)
        decoded_sha = decoded_rows.hexdigest()
        if decoded_sha != idx_row.get("construction_archive_decoded_sha256"):
            raise ResearchBlocked("STAGE06_ARCHIVE_DECODED_HASH_MISMATCH:" + day)
        if total_scanned < 0:
            raise ResearchBlocked("SCANNED_ROW_COUNTER_INVALID")
        if len(candidates_seen) != idx_row.get("candidate_count") or dict(family_counts) != idx_row.get("operator_counts"):
            raise ResearchBlocked("STAGE06_DATE_FAMILY_COUNTS_MISMATCH:" + day)
        if idx_row.get("duplicate_candidate_key_count") != 0:
            raise ResearchBlocked("STAGE06_INDEX_REPORTED_DUPLICATES:" + day)
        date_sample = []
        for (family, tier), cell in sorted(cells.items()):
            item = cell["best"]
            item["cell_population"] = cell["n"]
            item["conditional_inclusion_probability"] = 1.0 / cell["n"]
            item["selection_rule"] = "minimum SHA256(seed|date|family|D_liquidity_tier) over exact Stage06 candidate keys"
            item["selection_seed"] = SEED
            date_sample.append(item)
        chosen.extend(date_sample)
        total_raw_bytes += archive.stat().st_size
        date_audit[day] = {"era": era, "date_index_candidate_count": idx_row["candidate_count"],
                           "scanned_candidate_count": len(candidates_seen), "family_counts": dict(family_counts),
                           "selected_count": len(date_sample),
                           "selected_family_liquidity_cells": {f"{x['family']}|{x['tier']}":
                                                                  {"cell_population": x["cell_population"],
                                                                   "selected_candidate_key": x["parent"]["candidate_key"],
                                                                   "conditional_inclusion_probability": x["conditional_inclusion_probability"]}
                                                                  for x in date_sample},
                           "construction_archive": {**authority, "actual_decoded_sha256": decoded_sha},
                           "D_chain_source": d_meta, "D_plus_1_session": d1_day,
                           "D_spy_underlying_price": date_market[day]["SPY_underlying_price_D"]}
    return chosen, date_audit, d_chain_meta, {"scanned_candidates": total_scanned,
                                              "construction_archive_stored_bytes": total_raw_bytes,
                                              "prior_score_nonnull_counts_full_selected_dates": dict(edge_fields),
                                              "date_market": date_market}


def source_partition_hashes(candidates: list[dict], quote_key: str) -> dict[str, dict]:
    paths = set()
    for candidate in candidates:
        for leg in candidate[quote_key]:
            streams = leg.get("source_streams") or {}
            p = streams.get("at_time_quote")
            if p:
                paths.add(str(p))
    result = {}
    for text in sorted(paths):
        path = Path(text)
        try:
            result[text] = {"sha256": sha_file(path), "size_bytes": path.stat().st_size,
                            "status": "PHYSICAL_PARTITION_HASH_VERIFIED"}
        except (OSError, ResearchBlocked) as exc:
            result[text] = {"sha256": None, "size_bytes": None, "status": "SOURCE_PARTITION_UNAVAILABLE",
                            "error": str(exc)}
    return result


def enrich_samples(chosen: list[dict], sessions: list[str], d_chain_meta: dict, market: dict) -> tuple[list[dict], list[dict], dict, dict]:
    grouped: dict[str, list[dict]] = collections.defaultdict(list)
    for row in chosen:
        grouped[row["parent"]["decision_date"]].append(row)
    outputs = []; scenario_rows = []; d1_meta = {}; d1_market = {}
    for day, rows in grouped.items():
        d1_day = rows[0]["intended_D_plus_1"]
        chain, meta = verify_chain_snapshot(d1_day); d1_meta[d1_day] = meta
        spy_rows = [x for x in chain.values() if x.get("symbol") == "SPY" and x.get("underlying_price") is not None]
        spy_d1 = float(spy_rows[0]["underlying_price"]) if spy_rows else None
        spy_d = market["date_market"][day]["SPY_underlying_price_D"]
        spy_return = (spy_d1 / spy_d - 1.0) if spy_d and spy_d1 else None
        d1_market[day] = {"D1_session": d1_day, "SPY_underlying_price_D": spy_d,
                          "SPY_underlying_price_D1": spy_d1, "SPY_D_to_D1_return": spy_return,
                          "SPY_move_class": "UP_GE_1PCT" if spy_return is not None and spy_return >= .01 else
                                           "DOWN_LE_MINUS_1PCT" if spy_return is not None and spy_return <= -.01 else
                                           "WITHIN_PLUS_MINUS_1PCT" if spy_return is not None else "SPY_UNAVAILABLE"}
        for selected in rows:
            parent = selected["parent"]; legs = parent.get("legs", [])
            qlegs = [exact_leg_observation(leg, chain, d1_day) for leg in legs]
            dlegs = selected["D_quote_legs"]
            dquote = selected["D_package_quote"]
            d1_quote_valid = bool(qlegs) and all(x.get("status") == "AVAILABLE" for x in qlegs)
            try:
                qquote = package_quote(qlegs) if d1_quote_valid else None
            except (KeyError, ValueError, TypeError):
                qquote = None; d1_quote_valid = False
            expired = any(dt.date.fromisoformat(str(leg.get("expiration"))) <= dt.date.fromisoformat(d1_day) for leg in legs)
            all_source_streams = dlegs + qlegs
            authority = "CONTRACT_SPECIFICATION_UNRESOLVED"  # Stage06 parent schema carries no multiplier/deliverable authority.
            d1_ages = [x.get("quote_age_seconds") for x in qlegs if x.get("status") == "AVAILABLE"]
            d_ages = [x.get("quote_age_seconds") for x in dlegs if x.get("status") == "AVAILABLE"]
            d1_times = [parse_timestamp(x.get("quote_timestamp")) for x in qlegs if x.get("status") == "AVAILABLE"]
            d_times = [parse_timestamp(x.get("quote_timestamp")) for x in dlegs if x.get("status") == "AVAILABLE"]
            def skew(values):
                values = [x for x in values if x is not None]
                return (max(values) - min(values)).total_seconds() if len(values) > 1 else 0.0 if len(values) == 1 else None
            sample_id = {"candidate_key": parent["candidate_key"], "decision_date": day,
                         "D_plus_1_session": d1_day, "strategy_family": selected["family"],
                         "symbol": parent.get("symbol"), "era": selected["date_era"]}
            scenarios = []
            for name, improvement in LIMITS.items():
                limit = scenario_limit(dquote, improvement) if dquote is not None else None
                cls_inside = classify(qquote, limit, expired, True) if limit is not None else "EXPIRED_OR_LIFECYCLE_BLOCKED" if expired else "UNOBSERVABLE_OR_INVALID"
                cls_no_inside = classify(qquote, limit, expired, False) if limit is not None else "EXPIRED_OR_LIFECYCLE_BLOCKED" if expired else "UNOBSERVABLE_OR_INVALID"
                row = {"candidate_identity": sample_id, "scenario": name,
                       "fraction_of_full_package_spread_from_marketable": improvement,
                       "D_package_cashflow_limit_premium_units": limit,
                       "D_package_bid_premium_units": dquote.get("bid") if dquote else None,
                       "D_package_ask_premium_units": dquote.get("ask") if dquote else None,
                       "D_package_midpoint_premium_units": dquote.get("midpoint") if dquote else None,
                       "D_package_spread_premium_units": dquote.get("spread") if dquote else None,
                       "D1_package_bid_premium_units": qquote.get("bid") if qquote else None,
                       "D1_package_ask_premium_units": qquote.get("ask") if qquote else None,
                       "D1_package_midpoint_premium_units": qquote.get("midpoint") if qquote else None,
                       "D1_package_spread_premium_units": qquote.get("spread") if qquote else None,
                       "entry_limit_minus_midpoint_premium_units": limit - dquote["midpoint"] if limit is not None and dquote else None,
                       "classification_with_inside_spread_assumption": cls_inside,
                       "classification_without_inside_spread_assumption": cls_no_inside,
                       "assumed_fill_price_premium_units": limit if cls_inside == "MODELED_INSIDE_SPREAD_FILL_ASSUMED" else None,
                       "assumed_fill_rates_uncalibrated": [0, .25, .5, .75, 1.0],
                       "expected_attempt_value": None,
                       "expected_attempt_value_unavailable_reason": "no prior D-only expected-edge distribution in Stage06 source row",
                       "valuation_unit": "PREMIUM_POINTS_X_CONTRACTS",
                       "actual_fill_or_realized_pnl_claim": False}
                scenarios.append(row); scenario_rows.append(row)
            output = {"candidate_identity": sample_id, "selection": {"date_era": selected["date_era"],
                       "date_family_liquidity_cell_population": selected["cell_population"],
                       "conditional_inclusion_probability": selected["conditional_inclusion_probability"],
                       "deterministic_hash_score": selected["score"], "selection_seed": SEED,
                       "D_liquidity_tier": selected["tier"], "D_liquidity_ratio": selected["D_liquidity_ratio"]},
                       "parent_candidate": parent, "parent_archive_path": selected["archive_authority"]["path"],
                       "parent_archive_physical_sha256": selected["archive_authority"]["physical_sha256"],
                       "parent_decoded_row_sha256": selected["parent_row_sha256"],
                       "D_quote_legs": dlegs, "D_package_quote": dquote,
                       "D1_quote_legs": qlegs, "D1_package_quote": qquote,
                       "D_quote_age_seconds_by_leg": d_ages, "D1_quote_age_seconds_by_leg": d1_ages,
                       "D_cross_leg_timestamp_skew_seconds": skew(d_times),
                       "D1_cross_leg_timestamp_skew_seconds": skew(d1_times),
                       "D1_quote_availability": "AVAILABLE" if d1_quote_valid else "MISSING_OR_INVALID",
                       "contract_authority_status": authority,
                       "parent_edge_fields": {k: parent.get(k) for k in ("economic_score", "historical_expectancy_score", "execution_adjusted_score")},
                       "prior_expected_edge_available": any(parent.get(k) is not None for k in ("economic_score", "historical_expectancy_score", "execution_adjusted_score")),
                       "lifecycle_blocked": expired, "SPY_environment": d1_market[day],
                       "scenarios": scenarios}
            outputs.append(output)
        del chain
    d_partitions = source_partition_hashes(outputs, "D_quote_legs")
    d1_partitions = source_partition_hashes(outputs, "D1_quote_legs")
    # Attach physical partition hashes to each individual quote leg without changing raw source rows.
    for output in outputs:
        for key, partition_map in (("D_quote_legs", d_partitions), ("D1_quote_legs", d1_partitions)):
            for leg in output[key]:
                path = (leg.get("source_streams") or {}).get("at_time_quote")
                leg["source_partition_integrity"] = partition_map.get(str(path), {"status": "SOURCE_PARTITION_PATH_UNAVAILABLE"})
    # Scenario records carry identities and economics; quote source evidence remains in candidate rows.
    return outputs, scenario_rows, {"D_source_partitions": d_partitions, "D1_source_partitions": d1_partitions}, d1_meta | {"market": d1_market}


def aggregate(outputs: list[dict], scenarios: list[dict], date_audit: dict) -> dict:
    families = collections.Counter(x["candidate_identity"]["strategy_family"] for x in outputs)
    eras = collections.Counter(x["candidate_identity"]["era"] for x in outputs)
    liquidity = collections.Counter(x["selection"]["D_liquidity_tier"] for x in outputs)
    direction = collections.Counter(x["D_package_quote"]["direction"] if x["D_package_quote"] else "D_LIMIT_UNAVAILABLE" for x in outputs)
    authority = collections.Counter(x["contract_authority_status"] for x in outputs)
    d1avail = collections.Counter(x["D1_quote_availability"] for x in outputs)
    cls_inside = collections.Counter(x["classification_with_inside_spread_assumption"] for x in scenarios)
    cls_none = collections.Counter(x["classification_without_inside_spread_assumption"] for x in scenarios)
    by = collections.defaultdict(collections.Counter)
    for row in scenarios:
        ident = row["candidate_identity"]
        group = "|".join((ident["era"], ident["decision_date"], ident["strategy_family"]))
        by[group][row["classification_with_inside_spread_assumption"]] += 1
        by[group]["scenario_cases"] += 1
    # Relative quote entry-price ordering only; no expected-edge ranking is possible for these parents.
    order_sensitivity = []
    grouped = collections.defaultdict(list)
    for row in outputs:
        key = (row["candidate_identity"]["era"], row["candidate_identity"]["decision_date"],
               row["candidate_identity"]["strategy_family"],
               row["D_package_quote"]["direction"] if row["D_package_quote"] else "D_LIMIT_UNAVAILABLE")
        grouped[key].append(row)
    for key, group in grouped.items():
        if len(group) < 3:
            continue
        ranks = {}
        for sname in LIMITS:
            vals = []
            for item in group:
                sc = next(x for x in item["scenarios"] if x["scenario"] == sname)
                vals.append((item["candidate_identity"]["candidate_key"], sc["D_package_cashflow_limit_premium_units"]))
            valid = [(k, v) for k, v in vals if v is not None]
            ordered = sorted(valid, key=lambda x: (x[1], x[0]))
            ranks[sname] = {k: i for i, (k, _) in enumerate(ordered)}
        order_sensitivity.append({"group": key, "candidate_count": len(group), "price_order_rank_changes_vs_marketable":
                                  {s: sum(ranks["MARKETABLE"].get(k) != ranks[s].get(k) for k in ranks["MARKETABLE"])
                                   for s in LIMITS if s != "MARKETABLE"}})
    return {"candidate_count": len(outputs), "scenario_case_count": len(scenarios),
            "candidate_coverage_by_era": dict(eras), "candidate_coverage_by_family": dict(families),
            "candidate_coverage_by_D_quote_liquidity": dict(liquidity),
            "package_direction_counts": dict(direction), "contract_authority_counts": dict(authority),
            "D1_quote_availability": dict(d1avail),
            "scenario_classifications_inside_assumption": dict(cls_inside),
            "scenario_classifications_without_inside_assumption": dict(cls_none),
            "candidate_price_order_sensitivity": order_sensitivity,
            "prior_expected_edge_supported_candidates": sum(x["prior_expected_edge_available"] for x in outputs),
            "candidate_economic_attractiveness_ordering": "NOT_ESTIMABLE: no prior D-only expected-edge fields in sampled Stage06 records; quote-price order is not attractiveness or production ranking",
            "no_fill_or_fill_probability_status": "snapshot classifications only; assumed fill rates are uncalibrated and expected-attempt value unavailable without prior edge"}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    preconditions = verified_owner_preconditions()
    start = time.perf_counter(); tracemalloc.start()
    index_rows, index_sha = load_date_index()
    # The seven isolated dates are intentionally outside the accepted 1,231-date parent universe.
    primary = [r for r in index_rows if r.get("provenance_class") in (ACCEPTED, CAMPAIGN)]
    primary_total = sum(int(r["candidate_count"]) for r in primary)
    if len(primary) != 1231 or primary_total != 119_832_184:
        raise ResearchBlocked("FROZEN_STAGE06_PARENT_POPULATION_MISMATCH")
    dates = choose_dates(index_rows); sessions = supported_sessions()
    chosen, date_audit, d_meta, scan = select_from_archives(dates, sessions, index_sha)
    outputs, scenario_rows, partition_hashes, d1_meta = enrich_samples(chosen, sessions, d_meta, scan)
    summary = aggregate(outputs, scenario_rows, date_audit)
    if len(summary["candidate_coverage_by_family"]) != 16 or any(summary["candidate_coverage_by_family"].get(f, 0) == 0 for f in FAMILIES):
        raise ResearchBlocked("SAMPLED_FAMILY_COVERAGE_INCOMPLETE")
    # Deterministic outputs are canonical JSONL; the same input and sample seed always produce exact lines.
    candidate_path = OUT / "stratified_candidates_v100.jsonl"
    scenario_path = OUT / "modeled_scenarios_v100.jsonl"
    candidate_path.write_text("".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in outputs), encoding="utf-8")
    scenario_path.write_text("".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in scenario_rows), encoding="utf-8")
    selection = {"artifact_type": "stage06_direct_stratified_selection_v100", "date_index_sha256": index_sha,
                 "selection_seed": SEED, "date_selection_rule": "rounded endpoint-spaced indices across 443 accepted and 788 campaign dates; 6 each",
                 "liquidity_cell_selection": "one minimum deterministic hash per nonempty date x family x D-quote-liquidity cell",
                 "date_inclusion": "purposive, not probabilistic; results cannot be projected as design-unbiased full-population estimates",
                 "conditional_inclusion_probability": "1/cell_population conditional on sampled date/family/liquidity cell under uniform-hash assumption",
                 "parent_universe": 119_832_184, "parent_date_count": 1231,
                 "selected_dates": [{"date": x["date"], "era": x["provenance_class"],
                                     "D_plus_1_session": next_session(x["date"], sessions)} for x in dates],
                 "date_audit": date_audit}
    (OUT / "sample_design_and_selection_v100.json").write_text(json.dumps(selection, indent=2) + "\n", encoding="utf-8")
    (OUT / "coverage_and_sensitivity_v100.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    physical_source_hashes = {"date_index": index_sha,
                              "selected_stage06_archive_sha256s": {d: date_audit[d]["construction_archive"]["physical_sha256"] for d in date_audit},
                              "D_chain_physical_sha256s": {d: m["archive_physical_sha256"] for d, m in d_meta.items()},
                              "D1_chain_physical_sha256s": {d: m["archive_physical_sha256"] for d, m in d1_meta.items() if isinstance(m, dict) and "archive_physical_sha256" in m},
                              "source_partition_hash_count": {k: len(v) for k, v in partition_hashes.items()}}
    (OUT / "source_hashes_v100.json").write_text(json.dumps(physical_source_hashes, indent=2) + "\n", encoding="utf-8")
    elapsed = time.perf_counter() - start
    _, peak_py = tracemalloc.get_traced_memory(); tracemalloc.stop(); mem = process_memory()
    output_files = [candidate_path, scenario_path, OUT / "sample_design_and_selection_v100.json",
                    OUT / "coverage_and_sensitivity_v100.json", OUT / "source_hashes_v100.json"]
    output_bytes = sum(p.stat().st_size for p in output_files)
    input_bytes = scan["construction_archive_stored_bytes"] + sum(x["compressed_bytes"] for x in d_meta.values()) + sum(x["compressed_bytes"] for x in d1_meta.values() if isinstance(x, dict) and "compressed_bytes" in x)
    throughput = scan["scanned_candidates"] / elapsed if elapsed else None
    full_projection_seconds = 119_832_184 / throughput if throughput else None
    resource = {"elapsed_seconds": round(elapsed, 3), "scanned_stage06_candidate_rows": scan["scanned_candidates"],
                "candidate_scan_rows_per_second": round(throughput, 1) if throughput else None,
                "logical_compressed_source_bytes_processed": input_bytes,
                "selected_construction_archive_stored_bytes": scan["construction_archive_stored_bytes"],
                "output_bytes": output_bytes, "output_bytes_per_sampled_candidate": round(output_bytes / max(1, len(outputs)), 1),
                "measured_peak_python_tracemalloc_bytes": peak_py,
                "measured_process_memory": {**mem, "python_tracemalloc_peak_bytes": peak_py},
                "linear_full_population_candidate_scan_projection_seconds": round(full_projection_seconds, 1) if full_projection_seconds else None,
                "linear_full_population_output_storage_projection_bytes": round(output_bytes / max(1, len(outputs)) * 119_832_184),
                "projection_scope": "linear extrapolation from this bounded direct archive scan only; not a full-universe run or resource guarantee"}
    result = {"artifact_type": "date_stratified_d1_package_limit_research_v100",
              "decision": "STRATIFIED_D1_PACKAGE_LIMIT_RESEARCH_COMPLETE", "is_ready": True, "blocker_count": 0,
              "sample_design": {"accepted_dates": 6, "campaign_dates": 6, "selected_candidate_count": len(outputs),
                                "scenario_count": len(scenario_rows), "direct_stage06_candidate_rows_scanned": scan["scanned_candidates"],
                                "accepted_and_campaign_parent_count": primary_total, "date_count": len(primary),
                                "sampled_dates": [x["date"] for x in dates]},
              "summary": summary, "resource_measurement": resource, "precondition_decisions": preconditions,
              "prior_edge_support": scan["prior_score_nonnull_counts_full_selected_dates"],
              "verified_dollar_valuation_candidates": 0,
              "premium_unit_only_candidates": len(outputs),
              "dollar_reason": "Stage06 parent rows contain no exact effective-dated multiplier/deliverable authority; no dollar substitution performed",
              "source_hashes_artifact": "source_hashes_v100.json", "output_artifacts": [p.name for p in output_files],
              "stage06_archive_and_owner_evidence_mutated": False,
              "full_universe_materialized": False, "expectancy_training": False, "production_ranking": False,
              "portfolio_selection": False, "trading": False}
    result["resource_measurement"] = resource
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ResearchBlocked, OSError, ValueError, KeyError) as exc:
        print("STRATIFIED_D1_PACKAGE_LIMIT_RESEARCH_BLOCKED:" + str(exc), file=sys.stderr)
        raise SystemExit(2)
