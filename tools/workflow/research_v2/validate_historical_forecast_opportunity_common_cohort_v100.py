from __future__ import annotations

"""Bounded common-cohort validation for accepted historical decision engines."""

import hashlib
import io
import json
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import zstandard

from signalforge.decision_architecture.contracts import DecisionContext, ForecastBundle, MarketState
from signalforge.decision_architecture.shared_daily_opportunity_evaluation_v100 import (
    ActualExecutionState,
    ActualOrderState,
    AvailabilityBasis,
    CapitalConstraintContext,
    DecisionEvaluationRequest,
    EconomicAmount,
    EvidenceBinding,
    EvidenceStatus,
    ExecutionFeasibility,
    ExistingPositionInput,
    MarketObservationEvidence,
    NewStructureInput,
    OpportunityAlternative,
    StructureLeg,
    canonical_payload,
    evaluate,
)
from signalforge.runtime.historical_replay.historical_option_portfolio_state_adapter_v100 import (
    apply_event,
    empty_state,
    make_event,
    simulated_snapshot,
)
from signalforge.runtime.historical_replay.package_limit_modeled_fill_research_v100 import (
    classify,
    package_quote,
    scenario_limit,
)


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/581_historical_forecast_opportunity_common_cohort_v100"
RUNS = ROOT / "artifacts/current_run/operator_historical_runs/standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
DATES = ("2026-08-24", "2026-08-25", "2026-08-26")
SYMBOL = "AAXJ"
HORIZON = 5
EVENT_TIME = datetime(2026, 8, 26, 23, 59, 59, tzinfo=timezone.utc)
ET = ZoneInfo("America/New_York")


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str).encode()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def receipt_file(day: str, logical: str) -> tuple[Path, dict]:
    run = RUNS / f"run_{day}"
    receipt = read_json(run / "zstd_retention_receipt_v101.json")
    row = next((x for x in receipt["files"] if x["logical_relative_path"] == logical), None)
    if row is None or row["status"] != "ARCHIVED_VERIFIED":
        raise RuntimeError(f"RETENTION_RECEIPT_BINDING_MISSING:{day}:{logical}")
    path = run / row["archive_relative_path"]
    if sha_file(path) != row["stored_sha256"]:
        raise RuntimeError(f"ARCHIVE_PHYSICAL_HASH_MISMATCH:{day}:{logical}")
    return path, row


def iter_jsonl(path: Path, compressed: bool):
    raw = path.open("rb")
    stream = zstandard.ZstdDecompressor().stream_reader(raw) if compressed else raw
    try:
        for line in io.TextIOWrapper(stream, encoding="utf-8"):
            if line.strip():
                yield json.loads(line), line.encode("utf-8")
    finally:
        stream.close()


def archive_rows(day: str, logical: str, predicate):
    path, manifest = receipt_file(day, logical)
    rows = [(r, b) for r, b in iter_jsonl(path, True) if predicate(r)]
    return path, manifest, rows


def by_role(role: str, *, source_id: str, path: Path | str, source_sha: str,
            record_id: str, effective_date: str | None, event_at: datetime,
            observed_at: datetime | None = None, status=EvidenceStatus.AVAILABLE,
            basis=AvailabilityBasis.COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED,
            disposition: str | None = None) -> EvidenceBinding:
    if status is not EvidenceStatus.AVAILABLE:
        return EvidenceBinding(role, None, None, None, None, None, None, None,
                               status, AvailabilityBasis.MISSING, disposition)
    return EvidenceBinding(role, source_id, str(path), source_sha, record_id,
                           observed_at, effective_date, event_at, status, basis)


def quote_leg(row: dict, source_row_sha: str) -> dict:
    ts = datetime.fromisoformat(row["quote_timestamp"])
    if ts.tzinfo is None or ts.astimezone(ET).date().isoformat() != row["decision_date"]:
        raise RuntimeError("QUOTE_TIMESTAMP_SESSION_INVALID")
    cutoff = datetime.combine(date.fromisoformat(row["decision_date"]), time(15, 45), ET)
    bid, ask = float(row["bid"]), float(row["ask"])
    mid = float(row.get("mid_price", (bid + ask) / 2))
    if ts.astimezone(ET) > cutoff:
        raise RuntimeError("QUOTE_AFTER_COMMON_1545_ET_CUTOFF")
    if bid < 0 or ask < bid or not bid <= mid <= ask:
        raise RuntimeError("OPTION_QUOTE_MARKET_INVALID")
    return {"contract_id": row["contract_id"], "bid": bid, "ask": ask,
            "midpoint": mid, "quote_timestamp": row["quote_timestamp"],
            "source_row_sha256": source_row_sha,
            "source_checkpoint_physical_sha256": row["_archive_sha256"]}


def get_contract_rows(day: str, contract_ids: set[str]):
    path, manifest, rows = archive_rows(day, "engine/historical_option_chain.jsonl",
                                       lambda r: r.get("contract_id") in contract_ids)
    if len(rows) != len(contract_ids) or {r["contract_id"] for r, _ in rows} != contract_ids:
        raise RuntimeError(f"OPTION_CONTRACT_COVERAGE_MISMATCH:{day}")
    source_sha = manifest["stored_sha256"]
    result = {}
    for row, raw in rows:
        row["_archive_sha256"] = source_sha
        result[row["contract_id"]] = quote_leg(row, sha_bytes(raw.rstrip(b"\r\n")))
    return path, manifest, result


def package_input(candidate: dict, quotes: dict[str, dict]) -> list[dict]:
    return [{"action": "BUY" if leg["side"].upper() == "LONG" else "SELL",
             "quantity_contracts": leg["quantity"],
             "bid": quotes[leg["contract_id"]]["bid"],
             "ask": quotes[leg["contract_id"]]["ask"]}
            for leg in candidate["legs"]]


def structure_legs(candidate: dict) -> tuple[StructureLeg, ...]:
    return tuple(StructureLeg(leg["contract_id"], leg["expiration"], leg["side"].upper(),
                              float(leg["quantity"]), leg["right"].lower(), float(leg["strike"]))
                 for leg in candidate["legs"])


def find_candidate(day: str, family: str | None = None,
                   exclude_key: str | None = None) -> tuple[Path, dict, dict]:
    path, manifest, rows = archive_rows(day, "engine/construction.jsonl",
        lambda r: r.get("symbol") == SYMBOL
        and (family is None or r.get("operator_id") == family)
        and r.get("candidate_key") != exclude_key)
    if not rows:
        raise RuntimeError(f"STAGE06_CANDIDATE_MISSING:{day}:{family}")
    # Source order is fixed by the accepted Stage 06 archive; do not inspect outcomes to choose.
    return path, manifest, rows[0][0]


def row_for(path: Path, *, date_key: str, symbol_key: str, symbol_value: str,
            day: str, horizon: int | None = None) -> tuple[dict, bytes]:
    found = []
    with path.open("rb") as stream:
        for raw in stream:
            if symbol_value.encode() not in raw or day.encode() not in raw:
                continue
            row = json.loads(raw)
            if row.get(date_key) != day or row.get(symbol_key) != symbol_value:
                continue
            if horizon is not None and row.get("horizon_days") != horizon:
                continue
            found.append((row, raw))
    if len(found) != 1:
        raise RuntimeError(f"DAILY_EVIDENCE_CARDINALITY:{path.name}:{day}:{len(found)}")
    return found[0]


def all_date_output_coverage(day: str) -> dict:
    run = RUNS / f"run_{day}"
    marker_path = run / "engine/05_OPPORTUNITY.COMPLETE.json"
    marker = read_json(marker_path)
    receipt_path = run / "zstd_retention_receipt_v101.json"
    receipt = read_json(receipt_path)
    fc_path, fc_rec = receipt_file(day, "engine/forecast.jsonl")
    op_path, op_rec = receipt_file(day, "engine/opportunity.jsonl")
    if marker["decision"] != "SINGLE_DATE_HISTORICAL_OPPORTUNITY_CANARY_ACCEPTED" or not marker["is_ready"]:
        raise RuntimeError(f"FORECAST_OPPORTUNITY_CANARY_MARKER_NOT_ACCEPTED:{day}")
    if marker["forecast_input"]["sha256"] != fc_rec["decoded_sha256"] or marker["output"]["sha256"] != op_rec["decoded_sha256"]:
        raise RuntimeError(f"FORECAST_OPPORTUNITY_RECEIPT_HASH_DISAGREEMENT:{day}")
    if marker["forecast_input"]["row_count"] != 965 or marker["output"]["row_count"] != 965:
        raise RuntimeError(f"FORECAST_OPPORTUNITY_GRAIN_INVALID:{day}")
    return {"decision": marker["decision"], "forecast_rows": 965, "opportunity_rows": 965,
            "symbol_count": 193, "horizons": [5, 10, 20, 40, 60],
            "forecast_decoded_sha256": fc_rec["decoded_sha256"],
            "forecast_archive_sha256": fc_rec["stored_sha256"],
            "opportunity_decoded_sha256": op_rec["decoded_sha256"],
            "opportunity_archive_sha256": op_rec["stored_sha256"],
            "forecast_source_path": str(fc_path), "opportunity_source_path": str(op_path),
            "retention_receipt_created_utc": receipt["created_utc"],
            "retention_receipt_sha256": sha_file(receipt_path),
            "opportunity_marker_sha256": sha_file(marker_path)}


def build_pass() -> dict:
    # Verify the three Stage 06 archive records against the complete indexed inventory.
    index_path = ROOT / "artifacts/current_run/504_unified_full_history_stage02_13_structure_inventory_v100/full_history_structure_date_index_v100.jsonl"
    idx_sha = sha_file(index_path)
    index_rows = [json.loads(x) for x in index_path.read_text(encoding="utf-8").splitlines()]
    primary_rows = [r for r in index_rows if r.get("primary_history_member") is True]
    index = {r["date"]: r for r in primary_rows}
    if (len(index) != 1231 or sum(int(r["candidate_count"]) for r in primary_rows) != 119832184
            or any(d not in index for d in DATES)
            or any(len(r["operator_counts"]) != 16 for r in primary_rows)):
        raise RuntimeError("STAGE06_COMPLETE_DATE_INDEX_INVALID")
    positions = [next(i for i, r in enumerate(primary_rows) if r["date"] == d) for d in DATES]
    if positions != list(range(positions[0], positions[0] + len(DATES))):
        raise RuntimeError("COHORT_DATES_NOT_CONSECUTIVE_SOURCE_CALENDAR_SESSIONS")
    date_cover = {}
    for day in DATES:
        row = index[day]
        if row["candidate_count"] != 98816 or len(row["operator_counts"]) != 16 or row["duplicate_candidate_key_count"] != 0:
            raise RuntimeError(f"STAGE06_DATE_COVERAGE_INVALID:{day}")
        c_path, c_manifest = receipt_file(day, "engine/construction.jsonl")
        if c_manifest["decoded_sha256"] != row["construction_archive_decoded_sha256"]:
            raise RuntimeError(f"STAGE06_INDEX_RECEIPT_HASH_MISMATCH:{day}")
        date_cover[day] = {"candidate_count": row["candidate_count"], "family_count": len(row["operator_counts"]),
                           "family_candidate_counts": row["operator_counts"],
                           "physical_archive_sha256": c_manifest["stored_sha256"],
                           "decoded_sha256": c_manifest["decoded_sha256"], "path": str(c_path)}
    forecast_cov = {d: all_date_output_coverage(d) for d in DATES}

    entry_path, entry_receipt, entry_candidate = find_candidate("2026-08-24")
    new_path, new_receipt, new_candidate = find_candidate("2026-08-26", exclude_key=entry_candidate["candidate_key"])
    if entry_candidate["candidate_key"] == new_candidate["candidate_key"]:
        raise RuntimeError("CANDIDATE_IDENTITY_COLLISION")
    entry_contracts = {x["contract_id"] for x in entry_candidate["legs"]}
    entry_d_path, entry_d_rec, entry_d_quotes = get_contract_rows("2026-08-24", entry_contracts)
    entry_d1_path, entry_d1_rec, entry_d1_quotes = get_contract_rows("2026-08-25", entry_contracts)
    if (entry_candidate["decision_date"] != "2026-08-24"
            or entry_candidate["provenance"]["option_chain_source_sha256"] != entry_d_rec["decoded_sha256"]
            or entry_candidate["provenance"]["opportunity_source_sha256"] != forecast_cov["2026-08-24"]["opportunity_decoded_sha256"]):
        raise RuntimeError("ENTRY_CANDIDATE_SOURCE_PROVENANCE_MISMATCH")
    d_quote = package_quote(package_input(entry_candidate, entry_d_quotes))
    d1_quote = package_quote(package_input(entry_candidate, entry_d1_quotes))
    limit = scenario_limit(d_quote, 0.0)
    classification = classify(d1_quote, limit, expired=False)
    if classification not in {"MODELED_MARKETABLE_AT_D1_SNAPSHOT", "MODELED_INSIDE_SPREAD_FILL_ASSUMED"}:
        raise RuntimeError(f"PRECOMMITTED_MARKETABLE_SCENARIO_NOT_SUPPORTED:{classification}")

    new_contracts = {x["contract_id"] for x in new_candidate["legs"]}
    new_q_path, new_q_rec, new_quotes = get_contract_rows("2026-08-26", new_contracts)
    if (new_candidate["decision_date"] != "2026-08-26"
            or new_candidate["provenance"]["option_chain_source_sha256"] != new_q_rec["decoded_sha256"]
            or new_candidate["provenance"]["opportunity_source_sha256"] != forecast_cov["2026-08-26"]["opportunity_decoded_sha256"]):
        raise RuntimeError("NEW_CANDIDATE_SOURCE_PROVENANCE_MISMATCH")
    incumbent_contracts = entry_contracts
    mark_path, mark_rec, mark_quotes = get_contract_rows("2026-08-26", incumbent_contracts)

    position_id = f"simulated|{entry_candidate['candidate_key']}|MARKETABLE"
    order_id = f"entry|{entry_candidate['candidate_key']}|MARKETABLE"
    event_source_calendar = "SignalForge Stage06 supported source-calendar date index v100"
    intent = make_event("ORDER_INTENT", "2026-08-24", event_source_calendar,
        "STAGE06_CANDIDATE_AND_DAILY_EOD_LIMIT", entry_receipt["stored_sha256"], entry_candidate["candidate_key"],
        {"order_id": order_id, "action": "OPEN", "decision_date": "2026-08-24",
         "eligible_session": "2026-08-25", "candidate_key": entry_candidate["candidate_key"],
         "strategy_family": entry_candidate["operator_id"], "scenario_id": "MARKETABLE",
         "legs": [{"contract_id": l["contract_id"], "side": l["side"].upper(), "quantity": l["quantity"]}
                  for l in entry_candidate["legs"]]})
    fill = make_event("MODELED_ENTRY_FILL", "2026-08-25", event_source_calendar,
        "D1_PACKAGE_LIMIT_MARKETABLE_QUOTE_CLASSIFICATION", entry_d1_rec["stored_sha256"],
        entry_candidate["candidate_key"],
        {"order_id": order_id, "position_id": position_id, "candidate_key": entry_candidate["candidate_key"],
         "scenario_id": "MARKETABLE", "actual_execution": False,
         "entry_reference_premium_units": limit,
         "legs": [{"contract_id": l["contract_id"], "side": l["side"].upper(), "quantity": l["quantity"]}
                  for l in entry_candidate["legs"]],
         "quote_evidence": [{"contract_id": k, **v} for k, v in sorted(entry_d1_quotes.items())]})

    state = empty_state(as_of="2026-08-24")
    state = apply_event(state, intent)
    state = apply_event(state, fill)
    # Mark only on the later August 26 event; the position enters on August 25.
    entry_leg_rows = []
    signed_mid = 0.0
    for leg in entry_candidate["legs"]:
        q = mark_quotes[leg["contract_id"]]
        signed_mid += (1 if leg["side"] == "long" else -1) * float(leg["quantity"]) * q["midpoint"]
        entry_leg_rows.append({"contract_identifier": leg["contract_id"],
            "observation_session": "2026-08-26", "quote_timestamp": q["quote_timestamp"],
            "bid": q["bid"], "ask": q["ask"], "midpoint": q["midpoint"],
            "source_row_sha256": q["source_row_sha256"],
            "source_checkpoint_physical_sha256": mark_rec["stored_sha256"]})
    mark_event = make_event("EOD_MARK", "2026-08-26", event_source_calendar,
        "D1_EOD_QUOTE_SIDE_MARK_V1_1_ASOF", mark_rec["stored_sha256"], position_id,
        {"position_id": position_id, "session_date": "2026-08-26",
         "mark_status": "COMPLETE_PACKAGE_MARK", "contract_ids": [l["contract_id"] for l in entry_candidate["legs"]],
         "midpoint_mark_premium_units": signed_mid, "leg_observations": entry_leg_rows})
    state = apply_event(state, mark_event)
    snapshot = simulated_snapshot(state, snapshot_id="snapshot|2026-08-26|AAXJ",
                                  as_of_timestamp=EVENT_TIME.isoformat().replace("+00:00", "Z"))
    OUT.mkdir(parents=True, exist_ok=True)
    snapshot_path = OUT / "simulated_incumbent_snapshot_v100.json"
    snapshot_bytes = canonical(snapshot) + b"\n"
    snapshot_path.write_bytes(snapshot_bytes)
    snapshot_sha = sha_bytes(snapshot_bytes)
    ledger_path = OUT / "simulated_position_event_ledger_v100.json"
    ledger_obj = {"events": [intent, fill, mark_event], "state": state,
                  "event_ledger_sha256": sha_bytes(canonical([intent, fill, mark_event]))}
    ledger_bytes = canonical(ledger_obj) + b"\n"
    ledger_path.write_bytes(ledger_bytes)
    ledger_sha = sha_bytes(ledger_bytes)

    fc_path, fc_rec, fc_rows = archive_rows("2026-08-26", "engine/forecast.jsonl",
        lambda r: r.get("symbol") == SYMBOL and r.get("horizon_days") == HORIZON)
    op_path, op_rec, op_rows = archive_rows("2026-08-26", "engine/opportunity.jsonl",
        lambda r: r.get("symbol") == SYMBOL and r.get("horizon_days") == HORIZON)
    if len(fc_rows) != 1 or len(op_rows) != 1:
        raise RuntimeError("AAXJ_FORECAST_OPPORTUNITY_JOIN_INVALID")
    fc, fc_raw = fc_rows[0]
    op, op_raw = op_rows[0]
    if fc["decision_date"] != DATES[-1] or op["decision_date"] != DATES[-1]:
        raise RuntimeError("FORECAST_OPPORTUNITY_WRONG_DECISION_DATE")

    def current_row(file: str, date_key: str, symbol_key: str, day: str):
        path = ROOT / file
        row, raw = row_for(path, date_key=date_key, symbol_key=symbol_key, symbol_value=SYMBOL, day=day)
        return path, row, raw, sha_file(path)

    market_path = ROOT / "artifacts/current_run/01_state/fred_weekly/signalforge_weekly_regime_feature_history_v1511.jsonl"
    market_rows = []
    for raw in market_path.open("rb"):
        r = json.loads(raw)
        if r.get("feature_date") == "2026-08-24": market_rows.append((r, raw))
    if len(market_rows) != 1: raise RuntimeError("MARKET_BEHAVIOR_ROW_MISSING_OR_DUPLICATED")
    market, market_raw = market_rows[0]
    layers_by_date = {}
    for day in DATES:
        _, a, _, _ = current_row("artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl", "date", "symbol", day)
        _, o, _, _ = current_row("artifacts/current_run/01_state/option_behavior/signalforge_historical_option_behavior_state.jsonl", "date", "symbol", day)
        _, s, _, _ = current_row("artifacts/current_run/02_forecast/02A_numeric_daily_state/signalforge_daily_option_market_state_v143_current.jsonl", "quote_date", "underlying_symbol", day)
        layers_by_date[day] = {"asset": a, "options": o, "state": s}
    asset_path, asset, asset_raw, asset_sha = current_row("artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl", "date", "symbol", "2026-08-26")
    option_path, option, option_raw, option_sha = current_row("artifacts/current_run/01_state/option_behavior/signalforge_historical_option_behavior_state.jsonl", "date", "symbol", "2026-08-26")
    state_path, daily_state, state_raw, state_sha = current_row("artifacts/current_run/02_forecast/02A_numeric_daily_state/signalforge_daily_option_market_state_v143_current.jsonl", "quote_date", "underlying_symbol", "2026-08-26")

    # Every individual quote observation is retained and checked at the exact common cutoff.
    all_quotes = {**mark_quotes, **new_quotes}
    observations = []
    for cid, q in sorted(all_quotes.items()):
        source_row = new_quotes.get(cid) or mark_quotes[cid]
        source_rec = new_q_rec if cid in new_quotes else mark_rec
        observed_at = datetime.fromisoformat(q["quote_timestamp"])
        observations.append(MarketObservationEvidence(
            "DAILY_OPTION_QUOTE",
            by_role("OPTION_QUOTE_OBSERVATION", source_id="THETADATA_HISTORICAL_OPTION_CHAIN",
                path=new_q_path if cid in new_quotes else mark_path,
                source_sha=source_rec["stored_sha256"], record_id=q["source_row_sha256"],
                effective_date="2026-08-26", event_at=EVENT_TIME, observed_at=observed_at,
                basis=AvailabilityBasis.OBSERVED_TIMESTAMP),
            cid, "2026-08-26", q["bid"], q["ask"], q["midpoint"]))

    def b(role, source_id, path, sha, rid, eff):
        return by_role(role, source_id=source_id, path=path, source_sha=sha,
                       record_id=rid, effective_date=eff, event_at=EVENT_TIME)

    # Recompute opportunity with the exact existing State + Forecast inputs and compare it
    # to the date-owned archived Opportunity row before invoking the shared request.
    forecast = ForecastBundle(as_of=EVENT_TIME, symbol=SYMBOL,
        **fc["forecast"], timing={"forecast_basis": "calibrated_target_specific_empirical", "horizon_days": HORIZON},
        distribution={"mean": fc["forecast"]["expected_return"], "p05": fc["forecast"]["downside_tail"], "p95": fc["forecast"]["upside_tail"]},
        auxiliary=fc["auxiliary"], provenance=fc["provenance"])
    state_features = {k: v for k, v in asset.items()}
    market_state = MarketState(as_of=EVENT_TIME, symbol=SYMBOL, regime=fc["regime"],
        features=state_features, provenance={"authority": str(asset_path), "authority_sha256": asset_sha,
                                             "daily_state_path": str(state_path), "daily_state_sha256": state_sha})
    context = DecisionContext(as_of=EVENT_TIME, symbol=SYMBOL,
        decision_id="historical-event|2026-08-26|AAXJ|3-session-common-cohort",
        feature_snapshot={"market_behavior": market, "asset_behavior": asset,
                          "options_behavior": option, "daily_option_state": daily_state},
        metadata={"availability_convention": "COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED",
                  "forecast_horizon_days": HORIZON, "option_quote_cutoff": "15:45 America/New_York"})
    # Both items carry the same context, State and Forecast; no outcome distribution is fabricated.
    unavailable = EconomicAmount(None, "UNAVAILABLE", False)
    valuation_binding = by_role("VALUATION", source_id="NO_SUPPORTED_CONDITIONAL_OPTION_OUTCOME",
        path="unavailable", source_sha="0"*64, record_id="unavailable", effective_date=None,
        event_at=EVENT_TIME, status=EvidenceStatus.MISSING,
        disposition="NO_AUTHORITATIVE_CONDITIONAL_OPTION_VALUE_DISTRIBUTION")
    execution_binding = by_role("EXECUTION", source_id="NO_EXECUTION_PROBABILITY_OR_FILL_EVIDENCE",
        path="unavailable", source_sha="0"*64, record_id="unavailable", effective_date=None,
        event_at=EVENT_TIME, status=EvidenceStatus.MISSING,
        disposition="NO_EMPIRICAL_EXECUTION_OR_CALIBRATED_FILL_PROBABILITY")
    def alt(action: str):
        return OpportunityAlternative(action, None,
            ExecutionFeasibility("NOT_ASSESSED", execution_binding, "NO_CALIBRATED_EXECUTION_MODEL"),
            unavailable, uncertainty={"conditional_outcome": "unavailable", "economic_unit": "UNAVAILABLE"})

    construction_bind = b("RULE_COMPLIANT_CONSTRUCTION", "STAGE06_DATE_ARCHIVE", new_path,
                          new_receipt["stored_sha256"], new_candidate["candidate_key"], "2026-08-26")
    new_input = NewStructureInput(new_candidate["candidate_key"], new_candidate["operator_id"],
        structure_legs(new_candidate), True, construction_bind, (alt("OPEN"), alt("DO_NOTHING")))
    incumbent_position = state["open_positions"][position_id]
    incumbent_legs = tuple(StructureLeg(l["contract_id"], l["contract_id"].split("|")[1], l["side"],
        float(l["quantity"]), l["contract_id"].split("|")[2], float(l["contract_id"].split("|")[3]))
        for l in incumbent_position["legs"])
    snapshot_evidence = b("PORTFOLIO_POSITION_SNAPSHOT", "SIMULATED_HISTORICAL_PORTFOLIO_STATE", snapshot_path,
                          snapshot_sha, snapshot["snapshot_id"], "2026-08-26")
    order_evidence = b("ACTUAL_ORDER_STATE", "SIMULATED_ORDER_EVENT_STATE", ledger_path,
                       ledger_sha, intent["event_id"], "2026-08-24")
    execution_evidence = b("ACTUAL_EXECUTION_STATE", "SIMULATED_MODELED_ENTRY_EVENT", ledger_path,
                           ledger_sha, fill["event_id"], "2026-08-25")
    position = ExistingPositionInput(position_id, snapshot, snapshot_evidence, order_evidence,
        execution_evidence,
        (ActualOrderState(order_id, "MODELED_FILLED", order_evidence, actual=False),),
        (ActualExecutionState(fill["event_id"], 1.0, float(limit), execution_evidence, actual=False),),
        incumbent_legs, (alt("HOLD"), alt("CLOSE"), alt("DO_NOTHING")))
    feature_bindings = (
        b("MARKET_BEHAVIOR", "WEEKLY_REGIME_FEATURE_HISTORY_V1511", market_path, sha_file(market_path),
          sha_bytes(market_raw.rstrip(b"\r\n")), "2026-08-24"),
        b("ASSET_BEHAVIOR", "HISTORICAL_ASSET_BEHAVIOR_ROWS", asset_path, asset_sha,
          sha_bytes(asset_raw.rstrip(b"\r\n")), "2026-08-26"),
        b("OPTIONS_BEHAVIOR", "HISTORICAL_OPTION_BEHAVIOR_STATE", option_path, option_sha,
          sha_bytes(option_raw.rstrip(b"\r\n")), "2026-08-26"),
        b("STATE", "DAILY_OPTION_MARKET_STATE_V143", state_path, state_sha,
          sha_bytes(state_raw.rstrip(b"\r\n")), "2026-08-26"),
        b("FORECAST", "CALIBRATED_MULTI_TARGET_FORECAST_V148", fc_path,
          fc_rec["stored_sha256"], sha_bytes(fc_raw.rstrip(b"\r\n")), "2026-08-26"),
        b("OPPORTUNITY", "DERIVED_BY_FORECAST_NATIVE_OPPORTUNITY_ENGINE", op_path,
          op_rec["stored_sha256"], sha_bytes(op_raw.rstrip(b"\r\n")), "2026-08-26"),
        valuation_binding, execution_binding,
        b("PORTFOLIO", "SIMULATED_HISTORICAL_PORTFOLIO_STATE", snapshot_path, snapshot_sha,
          snapshot["snapshot_id"], "2026-08-26"),
    )
    request = DecisionEvaluationRequest(context.decision_id, context, market_state, forecast,
        feature_bindings,
        CapitalConstraintContext("UNAVAILABLE", feature_bindings[-1], None, None, None,
                                 "NO_HISTORICAL_ACCOUNT_CAPITAL_AUTHORITY"),
        (new_input,), (position,), tuple(observations))
    result = evaluate(request)
    # Compare the shared characterization to archived Stage 05 descriptors.
    item = result.items[0]
    arch_op = op["opportunity"]
    descriptor_match = (
        abs((item.shared_opportunity.directionality or 0) - float(arch_op["directionality"])) < 1e-12
        and abs((item.shared_opportunity.magnitude or 0) - float(arch_op["magnitude"])) < 1e-12
        and abs((item.shared_opportunity.volatility_edge or 0) - float(arch_op["volatility_edge"])) < 1e-12
    )
    if not descriptor_match:
        raise RuntimeError("OPPORTUNITY_REPLAY_DOES_NOT_MATCH_ARCHIVED_OUTPUT")
    negative_controls = {}
    future_quote = replace(observations[0], binding=replace(observations[0].binding,
        observed_at=EVENT_TIME + timedelta(seconds=1)))
    try:
        evaluate(replace(request, market_observations=(future_quote, *observations[1:])))
    except Exception as exc:
        negative_controls["future_quote_timestamp"] = "REJECTED:" + str(exc)
    else:
        raise RuntimeError("NEGATIVE_CONTROL_FUTURE_QUOTE_ACCEPTED")
    wrong_session = replace(observations[0], binding=replace(observations[0].binding,
        effective_date="2026-08-25"))
    try:
        evaluate(replace(request, market_observations=(wrong_session, *observations[1:])))
    except Exception as exc:
        negative_controls["wrong_session_binding"] = "REJECTED:" + str(exc)
    else:
        raise RuntimeError("NEGATIVE_CONTROL_WRONG_SESSION_ACCEPTED")
    actual_fill = make_event("MODELED_ENTRY_FILL", "2026-08-25", event_source_calendar,
        "D1_PACKAGE_LIMIT_MARKETABLE_QUOTE_CLASSIFICATION", entry_d1_rec["stored_sha256"],
        entry_candidate["candidate_key"], {**fill["payload"], "actual_execution": True})
    try:
        apply_event(apply_event(empty_state(as_of="2026-08-24"), intent), actual_fill)
    except Exception as exc:
        negative_controls["actual_fill_substitution"] = "REJECTED:" + str(exc)
    else:
        raise RuntimeError("NEGATIVE_CONTROL_ACTUAL_FILL_ACCEPTED")
    bad_quote = {"quote_timestamp": "2026-08-26T15:46:00-04:00", "decision_date": "2026-08-26",
                 "contract_id": next(iter(new_contracts)), "bid": 1.0, "ask": 2.0, "mid_price": 1.5,
                 "_archive_sha256": new_q_rec["stored_sha256"]}
    try:
        quote_leg(bad_quote, "0" * 64)
    except Exception as exc:
        negative_controls["post_cutoff_quote"] = "REJECTED:" + str(exc)
    else:
        raise RuntimeError("NEGATIVE_CONTROL_POST_CUTOFF_QUOTE_ACCEPTED")
    if len(negative_controls) != 4:
        raise RuntimeError("NEGATIVE_CONTROL_COUNT_INVALID")
    payload = canonical_payload(result)
    return {
        "canonical_result": json.loads(payload), "canonical_sha256": sha_bytes(payload),
        "source_date_coverage": date_cover, "forecast_opportunity_coverage": forecast_cov,
        "entry": {"candidate_key": entry_candidate["candidate_key"], "family": entry_candidate["operator_id"],
            "decision_date": "2026-08-24", "entry_session": "2026-08-25", "scenario": "MARKETABLE",
            "D_quote": d_quote, "D1_quote": d1_quote, "limit_premium_points": limit,
            "classification": classification, "position_id": position_id,
            "entry_candidate_archive_sha256": entry_receipt["stored_sha256"],
            "D_chain_archive_sha256": entry_d_rec["stored_sha256"],
            "D1_chain_archive_sha256": entry_d1_rec["stored_sha256"]},
        "new_candidate": {"candidate_key": new_candidate["candidate_key"],
            "family": new_candidate["operator_id"], "decision_date": "2026-08-26",
            "legs": new_candidate["legs"], "stage06_archive_sha256": new_receipt["stored_sha256"]},
        "incumbent": {"position_id": position_id, "family": entry_candidate["operator_id"],
            "entry_session": "2026-08-25", "mark_session": "2026-08-26",
            "mark_status": "COMPLETE_PACKAGE_MARK", "midpoint_premium_points": signed_mid,
            "actual_execution": False, "snapshot_sha256": snapshot_sha, "event_ledger_sha256": ledger_sha},
        "point_in_time": {"event_time": EVENT_TIME.isoformat(),
            "availability_basis": "COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED; no historical arrival timestamp claimed",
            "forecast_model_map_version": fc["auxiliary"]["model_map_version"],
            "forecast_engine_version": fc["provenance"]["engine_version"],
            "forecast_chronology_rule": fc["provenance"]["chronology_rule"],
            "forecast_effective_date": fc["decision_date"], "future_rows_used": 0,
            "observed_quote_count": len(observations), "quote_cutoff": "15:45 America/New_York",
            "all_quotes_at_or_before_cutoff": True, "all_quote_sessions_match": True},
        "layer_coverage": {"market_behavior": "1 effective row 2026-08-24 available by as-of rule for all 3 sessions",
            "asset_behavior": "3/3 AAXJ session rows", "options_behavior": "3/3 AAXJ session rows",
            "state": "3/3 AAXJ session rows", "forecast": "965/965 rows per date, 193 symbols x 5 horizons",
            "opportunity": "965/965 rows per date, 193 symbols x 5 horizons",
            "selected_symbol_daily_rows": layers_by_date},
        "opportunity_archived_descriptor_match": descriptor_match,
        "negative_controls": negative_controls,
        "per_item_same_opportunity": len(result.items) == 2 and result.items[0].shared_opportunity == result.items[1].shared_opportunity,
        "outcome_values": "UNAVAILABLE; no authoritative conditional option outcome distribution",
        "dollar_values": "UNAVAILABLE; no verified contract multiplier/economic authority",
        "full_stage06_universe": 119832184, "stage06_date_index_sha256": idx_sha,
        "source_hashes": {
            "forecast_model_map": sha_file(ROOT / "artifacts/target_specific_forecast_refinement_v147_20260822T104703Z/target_specific_forecast_model_map_v147.json"),
            "forecast_model_selection_summary": sha_file(ROOT / "artifacts/target_specific_forecast_refinement_v147_20260822T104703Z/target_specific_forecast_refinement_summary.json"),
            "forecast_history": sha_file(ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"),
            "forecast_regime_input": sha_file(ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_support/fred_regime/fred_regime_pipeline/signalforge_fred_regime_pipeline.json"),
            "market_behavior": sha_file(market_path), "asset_behavior": asset_sha,
            "options_behavior": option_sha, "daily_state": state_sha,
            "forecast_engine": sha_file(ROOT / "src/signalforge/engines/forecasting/calibrated_multi_target.py"),
            "forecast_adapter": sha_file(ROOT / "src/signalforge/engines/forecasting/historical_native_horizon_ramp_adapter_v100.py"),
            "opportunity_engine": sha_file(ROOT / "src/signalforge/engines/opportunity/forecast_native.py"),
            "shared_interface": sha_file(ROOT / "src/signalforge/decision_architecture/shared_daily_opportunity_evaluation_v100.py"),
            "portfolio_state_adapter": sha_file(ROOT / "src/signalforge/runtime/historical_replay/historical_option_portfolio_state_adapter_v100.py"),
            "package_limit_model": sha_file(ROOT / "src/signalforge/runtime/historical_replay/package_limit_modeled_fill_research_v100.py")},
        "model_authority": {"map_version": "1.4.7", "development_window": {"start": "2023-01-01", "end": "2024-12-31"},
            "selection_holdout_window": {"start": "2025-01-01", "end": "2026-04-30"},
            "selected_before_cohort": True, "forecast_history_rule": "target_end_strictly_before_decision_as_of"},
        "market_regime_semantics": {"forecast_context_regime": fc["regime"],
            "weekly_market_behavior_risk_environment": market["categorical_labels"].get("regime.label.risk_environment"),
            "weekly_market_behavior_credit_regime": market["categorical_labels"].get("regime.label.credit_regime"),
            "distinct_source_semantics_preserved": True},
        "package576_source_qualification": "NOT_SOURCE_QUALIFIED; bounded research interface exercise only",
        "protected_state": {"accepted_artifacts_changed": False, "owner_decisions_changed": False,
            "historical_construction_changed": False, "canonical_workflow_pointers_changed": False,
            "full_universe_run": False, "full_stage06_universe_structures": 119832184,
            "expectancy_training": False, "ranking": False, "portfolio_optimization": False,
            "paper_orders": False, "trading": False},
        "order_emission": False, "ranking": False, "portfolio_optimization": False, "trading": False,
    }


def main() -> None:
    first = build_pass()
    second = build_pass()
    if first["canonical_sha256"] != second["canonical_sha256"] or canonical(first) != canonical(second):
        raise RuntimeError("DETERMINISTIC_REPLAY_MISMATCH")
    result = {**first, "deterministic_replay": "BYTE_IDENTICAL_TWO_PASS", "pass_count": 2,
              "is_ready": True, "decision": "HISTORICAL_FORECAST_OPPORTUNITY_COMMON_COHORT_READY",
              "blocker_count": 0,
              "next_action": "Prepare the narrowly scoped owner/source qualification for package 576 before extending this interface beyond bounded research; keep portfolio action comparison separate."}
    out_path = OUT / "result_v100.json"
    out_path.write_bytes(canonical(result) + b"\n")
    print(json.dumps({"is_ready": True, "decision": result["decision"], "blocker_count": 0,
        "dates": list(DATES), "candidate_count_per_date": 98816, "family_count_per_date": 16,
        "forecast_and_opportunity_rows_per_date": 965, "simulated_incumbents": 1,
        "new_candidates_at_common_event": 1, "same_event_shared_opportunity": result["per_item_same_opportunity"],
        "deterministic": "BYTE_IDENTICAL_TWO_PASS", "result": str(out_path)}, sort_keys=True))


if __name__ == "__main__":
    main()
