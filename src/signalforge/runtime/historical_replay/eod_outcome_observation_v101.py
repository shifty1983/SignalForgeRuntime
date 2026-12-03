"""Streaming daily EOD quote observations for immutable Stage 06 parents.

This module emits market observations, not realized trades or returns. It never
chooses an outcome horizon, applies a default contract multiplier, or mutates a
Stage 06 candidate. Candidate archives are consumed one row at a time; quote
lookups are bounded to the exact contracts needed for one decision/observation
date pair.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping
from zoneinfo import ZoneInfo

import zstandard

from signalforge.runtime.historical_replay.counterfactual_outcome_parent_v100 import (
    build_candidate_parent,
)
from signalforge.runtime.historical_replay.research_outcome_valuation_v101 import (
    quote_mark_record,
    verified_economic_valuation,
)
from tools.workflow.historical_replay.stage06_decision_time_entry_basis_adapter_v100 import (
    derive_entry_basis,
    quote_identity,
)


SCHEMA_VERSION = "signalforge-eod-outcome-observation/1.1.0"
RECORD_TYPE = "EOD_QUOTE_MARK_OBSERVATION"
ENTRY_BINDING_MISMATCH = "DECISION_DATE_QUOTE_SOURCE_BINDING_MISMATCH"


class EODObservationError(ValueError):
    """Raised when a source, identity, or publication contract is violated."""


def physical_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_sha256(value: Mapping[str, Any]) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parse_zoned(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise EODObservationError(f"{field}_invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise EODObservationError(f"{field}_timezone_required")
    return parsed


def iter_jsonl(path: Path, *, compressed: bool | None = None) -> Iterator[dict[str, Any]]:
    """Stream UTF-8 JSONL or Zstandard JSONL without materializing the file."""
    path = Path(path)
    use_zstd = path.suffix == ".zst" if compressed is None else compressed
    with path.open("rb") as raw:
        decoded = zstandard.ZstdDecompressor().stream_reader(raw) if use_zstd else raw
        import io
        text = io.TextIOWrapper(decoded, encoding="utf-8-sig")
        try:
            for line_number, line in enumerate(text, 1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise EODObservationError(f"invalid_jsonl:{path}:{line_number}") from exc
                if not isinstance(value, dict):
                    raise EODObservationError(f"non_object_jsonl:{path}:{line_number}")
                yield value
        finally:
            text.close()


def candidate_contract_keys(candidate: Mapping[str, Any]) -> set[tuple[str, str, str, float]]:
    legs = candidate.get("legs")
    if not isinstance(legs, list) or not legs:
        raise EODObservationError("candidate_legs_missing")
    keys: set[tuple[str, str, str, float]] = set()
    for leg in legs:
        key = quote_identity(leg)
        if key is None:
            raise EODObservationError("candidate_leg_identity_invalid")
        keys.add(key)
    return keys


def inspect_candidate_archive(
    path: Path, *, expected_date: str, expected_count: int,
    expected_stored_sha256: str, expected_decoded_sha256: str,
) -> dict[str, Any]:
    """Verify one compressed Stage 06 archive and collect only leg identities.

    The returned key set is bounded by unique contracts in this date, not the
    candidate population. The archive is re-read later for output streaming.
    """
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        raise EODObservationError("candidate_archive_missing_or_linked")
    stored = physical_sha256(path)
    if stored != expected_stored_sha256:
        raise EODObservationError("candidate_archive_stored_hash_mismatch")
    decoded_hash = hashlib.sha256()
    row_count = 0
    keys: set[tuple[str, str, str, float]] = set()
    expected_entry_sources: set[str] = set()
    family_counts: Counter[str] = Counter()
    for candidate in iter_jsonl(path, compressed=True):
        row_count += 1
        if str(candidate.get("decision_date", ""))[:10] != expected_date:
            raise EODObservationError("candidate_archive_date_mismatch")
        if not candidate.get("candidate_key"):
            raise EODObservationError("candidate_key_missing")
        keys.update(candidate_contract_keys(candidate))
        provenance = candidate.get("provenance") or {}
        source_hash = str(provenance.get("option_chain_source_sha256") or "").lower()
        if len(source_hash) != 64:
            raise EODObservationError("candidate_decision_chain_hash_missing")
        expected_entry_sources.add(source_hash)
        family_counts[str(candidate.get("operator_id") or "UNKNOWN")] += 1
        # Hash decoded bytes in canonical archive representation. iter_jsonl
        # parses rows, so a separate streaming pass below preserves byte identity.
    with path.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as reader:
        while chunk := reader.read(1024 * 1024):
            decoded_hash.update(chunk)
    if row_count != expected_count:
        raise EODObservationError("candidate_archive_row_count_mismatch")
    if decoded_hash.hexdigest() != expected_decoded_sha256:
        raise EODObservationError("candidate_archive_decoded_hash_mismatch")
    if len(expected_entry_sources) != 1:
        raise EODObservationError("candidate_rows_bind_multiple_decision_quote_sources")
    return {
        "path": str(path), "stored_sha256": stored,
        "decoded_sha256": decoded_hash.hexdigest(), "row_count": row_count,
        "unique_contract_count": len(keys), "contract_keys": keys,
        "decision_quote_source_sha256": next(iter(expected_entry_sources)),
        "family_counts": dict(sorted(family_counts.items())),
    }


def load_daily_quote_lookup(
    path: Path, *, observation_date: str, expected_decoded_sha256: str,
    required_contracts: set[tuple[str, str, str, float]],
) -> dict[str, Any]:
    """Stream a daily chain and retain only exact required contracts.

    Duplicate exact identities are marked ambiguous and never last-write-wins.
    The marker's decoded output hash must match the physical archive contents.
    """
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        raise EODObservationError("daily_quote_archive_missing_or_linked")
    stored_sha = physical_sha256(path)
    decoded = hashlib.sha256()
    quote_map: dict[tuple[str, str, str, float], dict[str, Any]] = {}
    duplicates: set[tuple[str, str, str, float]] = set()
    row_count = 0
    with path.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as reader:
        import io
        buffered = io.BufferedReader(reader)
        for line_number, raw_line in enumerate(buffered, 1):
            decoded.update(raw_line)
            if not raw_line.strip():
                continue
            try:
                row = json.loads(raw_line)
            except json.JSONDecodeError as exc:
                raise EODObservationError(f"daily_quote_json_invalid:{line_number}") from exc
            row_count += 1
            key = quote_identity(row)
            if key not in required_contracts:
                continue
            for field in ("quote_date", "observation_date", "decision_date"):
                if row.get(field) not in (None, "") and str(row[field])[:10] != observation_date:
                    raise EODObservationError("daily_quote_date_mismatch")
            timestamp = row.get("quote_timestamp") or row.get("timestamp")
            if not timestamp:
                row = dict(row)
                row["_observation_invalid_reason"] = "QUOTE_TIMESTAMP_MISSING"
            else:
                row = dict(row)
                row["timestamp"] = str(timestamp)
            row["source_path"] = str(path)
            row["source_sha256"] = stored_sha
            if key in quote_map:
                duplicates.add(key)
            else:
                quote_map[key] = row
    if decoded.hexdigest() != expected_decoded_sha256:
        raise EODObservationError("daily_quote_archive_decoded_hash_mismatch")
    return {
        "path": str(path), "stored_sha256": stored_sha,
        "decoded_sha256": decoded.hexdigest(), "row_count": row_count,
        "matched_contract_count": len(quote_map), "duplicate_contract_keys": duplicates,
        "quotes": quote_map,
    }


def _quote_quality(
    candidate: Mapping[str, Any], observation_date: str,
    observation_timestamp: str, quotes: Mapping[tuple[str, str, str, float], Mapping[str, Any]],
    duplicate_keys: set[tuple[str, str, str, float]], *, max_quote_age_seconds: int,
    max_leg_sync_seconds: float, source_complete_through: str | None,
) -> tuple[list[dict[str, Any]], list[str], float | None]:
    as_of = _parse_zoned(observation_timestamp, "observation_timestamp")
    leg_rows=[]; candidate_statuses=set(); times=[]
    for index, leg in enumerate(candidate["legs"]):
        key=quote_identity(leg)
        contract=f"{key[0]}|{key[1]}|{key[2]}|{key[3]:.8f}"
        expiration=key[1]
        quote=quotes.get(key)
        statuses=[]
        if source_complete_through is not None and observation_date > source_complete_through:
            statuses.append("RIGHT_CENSORED_OBSERVATION")
        if expiration <= observation_date:
            statuses.append("EXPIRATION_OR_LIFECYCLE_BOUNDARY")
        if key in duplicate_keys:
            statuses.append("AMBIGUOUS_DUPLICATE_MARKET_OBSERVATION")
            quote=None
        if quote is None:
            statuses.append("MISSING_MARKET_OBSERVATION")
            leg_rows.append({"leg_index":index,"contract_identifier":contract,
                             "signed_quantity":float(leg["quantity"])*(1 if str(leg["side"]).lower()=="long" else -1),
                             "contract_specification_status":"CONTRACT_SPECIFICATION_UNRESOLVED",
                             "status_codes":statuses,"quote":None})
            candidate_statuses.update(statuses)
            continue
        quote_time=None; age=None
        try:
            quote_time=_parse_zoned(str(quote.get("timestamp") or quote.get("quote_timestamp")),"quote_timestamp")
            age=(as_of.astimezone(timezone.utc)-quote_time.astimezone(timezone.utc)).total_seconds()
            if age < 0:
                statuses.append("QUOTE_AFTER_OBSERVATION_CUTOFF")
            if quote_time.astimezone(ZoneInfo("America/New_York")).date().isoformat()!=observation_date:
                statuses.append("QUOTE_TIMESTAMP_DATE_MISMATCH")
            times.append(quote_time.astimezone(timezone.utc))
        except EODObservationError:
            statuses.append("QUOTE_TIMESTAMP_INVALID")
        try:
            bid=float(quote.get("bid")); ask=float(quote.get("ask"))
            if not math.isfinite(bid) or not math.isfinite(ask) or bid < 0 or ask < bid:
                statuses.append("INVALID_OR_CROSSED_QUOTE")
            mid=quote.get("mid_price",quote.get("mid"))
            mid=float(mid) if mid is not None else ((bid+ask)/2 if ask>=bid else None)
            spread=ask-bid if ask>=bid else None
            if mid is None or not math.isfinite(mid) or mid < bid or mid > ask:
                statuses.append("MIDPOINT_OUTSIDE_QUOTED_SPREAD")
        except (TypeError,ValueError,OverflowError):
            bid=ask=mid=spread=None;statuses.append("INVALID_OR_CROSSED_QUOTE")
        if not statuses:
            statuses.append("VALID_EOD_RESEARCH_OBSERVATION")
        quote_row={k:quote.get(k) for k in ("symbol","expiration","right","strike","bid","ask","mid_price","mid","quote_timestamp","timestamp","source_path","source_sha256","source_streams") if quote.get(k) is not None}
        quote_row.update({"midpoint":mid,"spread":spread,"quote_age_seconds":age,
                          "source_row_sha256":_canonical_sha256({k:v for k,v in quote.items() if not k.startswith("source_")})})
        leg_rows.append({"leg_index":index,"contract_identifier":contract,
                         "signed_quantity":float(leg["quantity"])*(1 if str(leg["side"]).lower()=="long" else -1),
                         "contract_specification_status":"CONTRACT_SPECIFICATION_UNRESOLVED",
                         "status_codes":statuses,"quote":quote_row})
        candidate_statuses.update(code for code in statuses if code != "VALID_EOD_RESEARCH_OBSERVATION")
    skew=(max(times)-min(times)).total_seconds() if len(times)>1 else 0.0 if times else None
    if source_complete_through is not None and observation_date > source_complete_through:
        candidate_statuses.add("RIGHT_CENSORED_OBSERVATION")
    if not candidate_statuses:
        candidate_statuses.add("VALID_EOD_RESEARCH_OBSERVATION")
    return leg_rows, sorted(candidate_statuses), skew


def build_eod_observation_record(
    candidate: Mapping[str, Any], *, observation_date: str,
    candidate_archive_sha256: str,
    decision_timestamp: str, observation_timestamp: str, observation_availability_status: str,
    decision_quote_source_path: str, decision_quote_source_sha256: str,
    decision_quote_source_expected_sha256: str,
    decision_quotes: Mapping[tuple[str, str, str, float], Mapping[str, Any]] | None,
    observation_quotes: Mapping[tuple[str, str, str, float], Mapping[str, Any]],
    observation_quote_source_path: str, observation_quote_source_sha256: str,
    duplicate_observation_keys: set[tuple[str, str, str, float]] | None = None,
    exact_contract_specifications: Mapping[int, Mapping[str, Any]] | None = None,
    max_quote_age_seconds: int = 900, max_leg_sync_seconds: float = 0.0,
    source_complete_through: str | None = None,
) -> dict[str, Any]:
    """Attach one daily snapshot date; no realized return or horizon is assigned."""
    if observation_availability_status not in {
        "OBSERVATION_DATE_KNOWN_AVAILABILITY_TIMESTAMP_ASSUMED_AFTER_SESSION_CLOSE",
        "OBSERVATION_AVAILABILITY_TIMESTAMP_VERIFIED",
    }:
        raise EODObservationError("observation_availability_status_invalid")
    try:
        date.fromisoformat(observation_date)
        decision_date=date.fromisoformat(str(candidate["decision_date"])[:10])
        decision_as_of=_parse_zoned(decision_timestamp,"decision_timestamp")
    except (KeyError,TypeError,ValueError) as exc:
        raise EODObservationError("candidate_or_observation_date_invalid") from exc
    if decision_as_of.date().isoformat()!=decision_date.isoformat():
        raise EODObservationError("decision_timestamp_date_mismatch")
    if observation_date <= decision_date.isoformat():
        raise EODObservationError("observation_must_follow_decision_date")
    if max_quote_age_seconds < 0 or max_leg_sync_seconds < 0:
        raise EODObservationError("quote_quality_limits_invalid")
    legs, statuses, skew = _quote_quality(
        candidate, observation_date, observation_timestamp, observation_quotes,
        duplicate_observation_keys or set(), max_quote_age_seconds=max_quote_age_seconds,
        max_leg_sync_seconds=max_leg_sync_seconds, source_complete_through=source_complete_through,
    )
    expected = str((candidate.get("provenance") or {}).get("option_chain_source_sha256") or "").lower()
    decision_basis=None; entry_reason=None; marks=None; economics=None
    if (expected != decision_quote_source_expected_sha256.lower()
            or expected != decision_quote_source_sha256.lower()):
        entry_reason=ENTRY_BINDING_MISMATCH
    elif decision_quotes is None:
        entry_reason="DECISION_DATE_QUOTE_OBSERVATION_UNAVAILABLE"
    else:
        try:
            decision_basis=derive_entry_basis(candidate,decision_quotes,
                quote_source_path=decision_quote_source_path,
                quote_source_sha256=decision_quote_source_sha256)
        except ValueError as exc:
            entry_reason=str(exc)
    if decision_basis is not None and decision_basis.get("entry_basis_status")=="MODELED_ENTRY_BASIS_AVAILABLE":
        exit_quotes={}
        leg_quality_by_index = {row["leg_index"]: row for row in legs}
        for i,leg in enumerate(candidate.get("legs",[])):
            key=quote_identity(leg)
            quality_row = leg_quality_by_index.get(i, {})
            leg_codes = set(quality_row.get("status_codes", []))
            quote_is_asof_eligible = (quality_row.get("quote") is not None and
                leg_codes <= {"VALID_EOD_RESEARCH_OBSERVATION", "RIGHT_CENSORED_OBSERVATION"})
            if quote_is_asof_eligible and key in observation_quotes and key not in (duplicate_observation_keys or set()):
                q=dict(observation_quotes[key])
                q["timestamp"] = str(q.get("timestamp") or q.get("quote_timestamp") or "")
                q["source_path"]=observation_quote_source_path;q["source_sha256"]=observation_quote_source_sha256
                exit_quotes[i]=q
        marks=quote_mark_record(candidate,decision_basis,exit_quotes,
            observation_timestamp=observation_timestamp,
            exit_quote_source_path=observation_quote_source_path,
            exit_quote_source_sha256=observation_quote_source_sha256,
            max_quote_age_seconds=max_quote_age_seconds,max_leg_sync_seconds=int(max_leg_sync_seconds))
        economics=verified_economic_valuation(marks,exact_contract_specifications or {},valuation_date=observation_date)
    if marks is None:
        marks={"category":"QUOTE_BASED_RESEARCH_MARK","status":"ENTRY_UNAVAILABLE",
               "reason_code":entry_reason or "ENTRY_BASIS_UNAVAILABLE","leg_marks":[],
               "valuation_scope":"PER_LEG_ONLY_NO_STRUCTURE_DOLLAR_OR_PERCENT_RETURN",
               "actual_transactions_claimed":False}
    if economics is None:
        economics={"category":"VERIFIED_ECONOMIC_VALUATION","status":"NOT_CALCULATED_ENTRY_UNAVAILABLE",
                   "reason_code":entry_reason or "ENTRY_BASIS_UNAVAILABLE","leg_values":[],
                   "structure_value":None,"structure_aggregation":"NOT_EMITTED_BY_THIS_PER_LEG_CONTRACT"}
    entry_price_tracks = []
    price_sensitivity_legs = []
    decision_quote_quality = []
    if decision_quotes is None:
        decision_quote_quality=[{"leg_index":i,"status_codes":[entry_reason or "DECISION_DATE_QUOTE_OBSERVATION_UNAVAILABLE"],
                                 "quote":None} for i,_ in enumerate(candidate.get("legs",[]))]
    else:
        for i,leg in enumerate(candidate.get("legs",[])):
            key=quote_identity(leg); quote=decision_quotes.get(key) if key is not None else None
            codes=[]; qtime=None; age=None
            if quote is None:
                codes.append("MISSING_DECISION_DATE_QUOTE")
            else:
                try:
                    qtime=_parse_zoned(str(quote.get("timestamp") or quote.get("quote_timestamp")),"decision_quote_timestamp")
                    age=(decision_as_of.astimezone(timezone.utc)-qtime.astimezone(timezone.utc)).total_seconds()
                    if age<0: codes.append("DECISION_QUOTE_AFTER_AS_OF")
                    if qtime.astimezone(ZoneInfo("America/New_York")).date().isoformat()!=decision_date.isoformat(): codes.append("DECISION_QUOTE_DATE_MISMATCH")
                except EODObservationError:
                    codes.append("DECISION_QUOTE_TIMESTAMP_INVALID")
                if not codes: codes.append("DECISION_QUOTE_VALID_ASOF")
            decision_quote_quality.append({"leg_index":i,"status_codes":codes,
                "quote_age_seconds":age,"quote_timestamp":None if qtime is None else qtime.isoformat(),
                "age_is_descriptive_only":True})
    if decision_basis is not None and decision_basis.get("entry_basis_status")=="MODELED_ENTRY_BASIS_AVAILABLE":
        details = decision_basis["consumer_row"]["execution_fill"]["marketable_quote_cost"]["leg_detail"]
        mark_by_index={int(x["leg_index"]):x for x in (marks or {}).get("leg_marks",[])}
        for detail in details:
            entry_price_tracks.append({
                "leg_index": detail["leg_index"],
                "contract_identity": {k: detail[k] for k in ("symbol", "expiration", "right", "strike")},
                "side": detail["side"],
                "signed_quantity": (1 if detail["side"] == "long" else -1) * detail["quantity"],
                "decision_bid": detail["observed_bid"],
                "decision_ask": detail["observed_ask"],
                "decision_midpoint": detail["observed_mid"],
                "modeled_marketable_entry_price": detail["marketable_price"],
                "entry_price_kind": "MODELED_MARKETABLE_SIDE_NOT_FILL",
                "price_unit": "option_premium_price_per_contract_unit",
                "multiplier_applied": False,
                "source_timestamp": detail["quote_timestamp"],
                "source_row_sha256": detail["quote_row_sha256"],
            })
            i=int(detail["leg_index"]); key=quote_identity(candidate["legs"][i])
            exit_quote=observation_quotes.get(key); exit_mark=mark_by_index.get(i,{})
            signed=(1 if detail["side"]=="long" else -1)*float(detail["quantity"])
            diagnostic_codes=[]
            dq=next((x for x in decision_quote_quality if x["leg_index"]==i),None)
            if dq and dq["status_codes"]!=["DECISION_QUOTE_WITHIN_DIAGNOSTIC_AGE"]:
                diagnostic_codes.extend(dq["status_codes"])
            if exit_mark.get("status")!="MARK_AVAILABLE":
                diagnostic_codes.append(str(exit_mark.get("status") or "EXIT_MARK_UNAVAILABLE"))
            exit_mid=exit_mark.get("exit_observed_midpoint") if exit_mark.get("status")=="MARK_AVAILABLE" else None
            exit_side=exit_mark.get("exit_executable_side_reference") if exit_mark.get("status")=="MARK_AVAILABLE" else None
            entry_mid=detail.get("mid")
            entry_marketable=detail.get("marketable_price")
            price_sensitivity_legs.append({
                "leg_index":i,"contract_identity":{k:detail[k] for k in ("symbol","expiration","right","strike")},
                "signed_quantity":signed,"status":"PER_LEG_QUOTE_SENSITIVITY_NOT_TRADE" if not diagnostic_codes else "PER_LEG_SENSITIVITY_WITH_DIAGNOSTIC_LIMITATIONS",
                "diagnostic_limitations":diagnostic_codes,
                "midpoint_entry_to_midpoint_exit_change_premium_points_weighted_by_quantity":None if exit_mid is None else signed*(float(exit_mid)-float(entry_mid)),
                "marketable_entry_to_midpoint_exit_change_premium_points_weighted_by_quantity":None if exit_mid is None else signed*(float(exit_mid)-float(entry_marketable)),
                "marketable_entry_to_quote_side_exit_change_premium_points_weighted_by_quantity":None if exit_side is None else signed*(float(exit_side)-float(entry_marketable)),
                "entry_marketable_concession_from_midpoint_premium_points_weighted_by_quantity":detail.get("total_cost"),
                "exit_quote_side_concession_from_midpoint_premium_points_weighted_by_quantity":None if exit_mid is None or exit_side is None else abs(float(exit_side)-float(exit_mid))*float(detail["quantity"]),
                "entry_quote_midpoint":entry_mid,"entry_quote_marketable_price":entry_marketable,
                "exit_quote_midpoint":exit_mid,"exit_quote_executable_side_reference":exit_side,
                "price_unit":"option_premium_price_points_times_contract_quantity",
                "contract_multiplier_applied":False,"actual_fill_or_position_claimed":False,
            })
    parent=build_candidate_parent(
        dict(candidate),decision_date=decision_date.isoformat(),
        source_archive_sha256=candidate_archive_sha256,
        entry_state="AVAILABLE_MODELED" if decision_basis and decision_basis.get("entry_basis_status")=="MODELED_ENTRY_BASIS_AVAILABLE" else "MISSING",
        contract_state="VERIFIED_STANDARD" if exact_contract_specifications and len(exact_contract_specifications)==len(candidate.get("legs",[])) else "UNRESOLVED",
        evidence={"modeled_entry_basis_status":None if decision_basis is None else decision_basis.get("entry_basis_status"),
                  "entry_basis_unavailable_reason":entry_reason},
    )
    return {
        "schema_version":SCHEMA_VERSION,"record_type":RECORD_TYPE,
        "identity":{"decision_date":decision_date.isoformat(),"candidate_key":str(candidate["candidate_key"]),
                    "strategy_family":str(candidate.get("operator_id") or candidate.get("strategy_family") or "UNKNOWN"),
                    "observation_date":observation_date},
        "parent":parent,
        "candidate_snapshot":dict(candidate),
        "provenance":{"candidate_archive_sha256":candidate_archive_sha256,
                      "decision_quote_source_expected_sha256":expected,
                      "decision_quote_source_actual_sha256":decision_quote_source_sha256,
                      "observation_quote_source_path":observation_quote_source_path,
                      "observation_quote_source_sha256":observation_quote_source_sha256},
        "observation_availability":{"date":observation_date,"timestamp":None,
            "timestamp_status":observation_availability_status,
            "assumption":"Available after the observation session close; source quote event timestamps are retained separately."},
        "evaluation_clock":{"decision_as_of_timestamp":decision_as_of.isoformat(),
            "decision_data_availability":"Assumed available at EOD decision; exact source availability timestamp not supplied.",
            "observation_as_of_timestamp":_parse_zoned(observation_timestamp,"observation_timestamp").isoformat(),
            "observation_data_availability":"Assumed available after observation session close.",
            "following_session_order_eligibility":"POTENTIAL_ONLY_NOT_ORDER_OR_FILL_EVIDENCE"},
        "quality":{"candidate_status_codes":statuses,"max_quote_age_seconds_diagnostic":max_quote_age_seconds,
                   "max_leg_sync_seconds_diagnostic":max_leg_sync_seconds,
                   "diagnostic_thresholds_are_not_accepted_outcome_policy":True,
                   "leg_timestamp_skew_seconds":skew,
                   "contract_specification_status":"CONTRACT_SPECIFICATION_UNRESOLVED" if not exact_contract_specifications else "PER_LEG_AUTHORITY_CHECKED"},
        "leg_observations":legs,
        "decision_quote_quality":decision_quote_quality,
        "entry_price_tracks":entry_price_tracks,
        "price_sensitivity_track":{"status":"PER_LEG_ONLY_NO_STRUCTURE_AGGREGATION",
                                   "actual_transactions_claimed":False,
                                   "legs":price_sensitivity_legs},
        "quote_mark_track":marks,
        "entry_basis_status":(decision_basis.get("entry_basis_status") if decision_basis is not None
                              else entry_reason or "ENTRY_BASIS_UNAVAILABLE"),
        "entry_basis_unavailable_reason":entry_reason,
        "entry_execution_cost_track":({"status":"UNAVAILABLE","reason_code":entry_reason or "ENTRY_BASIS_UNAVAILABLE",
                                        "price_unit":"option_premium_price_per_contract_unit",
                                        "actual_fill_claimed":False}
                                       if decision_basis is None else {
                                           **decision_basis.get("consumer_row",{}).get("execution_fill",{}).get("marketable_quote_cost",{}),
                                           "status":"MODELED_QUOTE_COST_NOT_FILL",
                                           "price_unit":"option_premium_price_per_contract_unit",
                                           "actual_fill_claimed":False}),
        "economic_value_track":economics,
        "outcome_policy":{"outcome_policy_id":None,"horizon_days":None,"status":"NOT_SELECTED_UNAPPROVED",
                           "realized_outcome":None,"actual_transaction_or_fill_claimed":False},
        "lifecycle_policy":{"policy_id":None,"status":"NOT_EVALUATED"},
    }

