from __future__ import annotations

"""Bounded OHLC range-touch comparison over packages 563/565/574."""
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import time
import tracemalloc
from collections import Counter, defaultdict
from typing import Any, Iterable

import zstandard

from signalforge.runtime.historical_replay.package_limit_modeled_fill_research_v100 import (
    SCENARIOS,
    package_quote,
    scenario_limit,
)
from signalforge.runtime.historical_replay.package_limit_ohlc_range_research_v100 import (
    STATUS_LIFECYCLE_BLOCKED,
    STATUS_MULTILEG_FEASIBLE,
    STATUS_NO_TOUCH,
    STATUS_RANGE_TOUCH,
    STATUS_UNAVAILABLE,
    evaluate_order_range,
)

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "artifacts/current_run/584_ohlc_modeled_fill_research_v100"
AUTHORITY = ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576"
INPUTS = {
    "package563_manifest": "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100/evidence_manifest_v100.json",
    "package564_manifest": "artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100/evidence_manifest_v100.json",
    "package565_manifest": "artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100/evidence_manifest_v100.json",
    "package565_result": "artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100/result_v100.json",
    "package565_bindings": "artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100/source_bindings_v100.json",
    "package574_manifest": "artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/evidence_manifest_v101.json",
    "package574_result": "artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/result_v101.json",
    "package574_validator": "artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/independent_validation_v101.json",
    "package574_tests": "artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/focused_test_result_v101.json",
}


class ReplayError(RuntimeError):
    pass


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ReplayError(f"JSON_OBJECT_REQUIRED:{path}")
    return value


def resolve_manifest_path(value: str, manifest_dir: Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    normalized = value.replace("\\", "/")
    root_scoped = normalized.startswith(("artifacts/", "src/", "tests/", "tools/", "workflow/"))
    return (ROOT / path) if root_scoped else (manifest_dir / path)


def verify_manifest(path: Path) -> dict[str, Any]:
    manifest = read_json(path)
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ReplayError(f"PREDECESSOR_FILE_MAP_MISSING:{path}")
    verified = {}
    for raw, entry in files.items():
        target = resolve_manifest_path(raw, path.parent)
        expected = entry.get("sha256") if isinstance(entry, dict) else entry
        if not target.is_file() or target.is_symlink():
            raise ReplayError(f"PREDECESSOR_FILE_MISSING:{raw}")
        actual = sha_file(target)
        if actual != expected:
            raise ReplayError(f"PREDECESSOR_HASH_MISMATCH:{raw}")
        if isinstance(entry, dict) and entry.get("bytes") is not None and target.stat().st_size != entry["bytes"]:
            raise ReplayError(f"PREDECESSOR_SIZE_MISMATCH:{raw}")
        verified[target.relative_to(ROOT).as_posix()] = {"sha256": actual, "bytes": target.stat().st_size}
    return {"path": path.relative_to(ROOT).as_posix(), "manifest_sha256": sha_file(path), "file_count": len(verified), "files": verified}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ReplayError(f"JSONL_OBJECT_REQUIRED:{path}:{number}")
            rows.append(row)
    return rows


def assert_unique(rows: Iterable[dict[str, Any]], key_fn, label: str) -> dict[Any, dict[str, Any]]:
    out = {}
    for row in rows:
        key = key_fn(row)
        if key in out:
            raise ReplayError(f"DUPLICATE_{label}:{key}")
        out[key] = row
    return out


def option_key(contract_id: str) -> tuple[str, str, str, float]:
    p = str(contract_id).split("|")
    if len(p) != 4:
        raise ReplayError("INVALID_CONTRACT_ID")
    return p[0].upper(), p[1], p[2].lower(), float(p[3])


def quarter(session: str) -> tuple[int, int, str]:
    day = session[:10]
    y, m, _ = map(int, day.split("-"))
    return y, ((m - 1) // 3) + 1, day


def order_legs_from_parent(candidate: dict[str, Any], *, closing: bool = False) -> list[dict[str, Any]]:
    legs = candidate["parent_candidate"]["legs"]
    out = []
    for leg in legs:
        side = str(leg["side"]).lower()
        if side not in {"long", "short"}:
            raise ReplayError("PARENT_LEG_SIDE_INVALID")
        action = "BUY" if side == "long" else "SELL"
        if closing:
            action = "SELL" if action == "BUY" else "BUY"
        out.append({"contract_id": str(leg["contract_id"]), "action": action,
                    "quantity_contracts": float(leg["quantity"])})
    return out


def validate_asof_quote_legs(rows: list[dict[str, Any]], session: str, expected_legs: list[dict[str, Any]], *, reverse: bool = False) -> list[dict[str, Any]] | None:
    if len(rows) != len(expected_legs):
        return None
    expected = {x["contract_id"]: x for x in expected_legs}
    seen = set()
    output = []
    for row in rows:
        cid = str(row.get("contract_identifier") or "")
        if cid not in expected or cid in seen:
            raise ReplayError("ASOF_QUOTE_CONTRACT_IDENTITY_MISMATCH_OR_DUPLICATE")
        seen.add(cid)
        if str(row.get("observation_date") or row.get("quote_timestamp", ""))[:10] != session:
            raise ReplayError("ASOF_QUOTE_WRONG_SESSION")
        timestamp = str(row.get("quote_timestamp") or "")
        if not timestamp:
            return None
        from datetime import datetime
        from zoneinfo import ZoneInfo
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ReplayError("ASOF_QUOTE_TIMEZONE_REQUIRED")
        ny = ZoneInfo("America/New_York")
        local = parsed.astimezone(ny)
        if local.date().isoformat() != session:
            raise ReplayError("ASOF_QUOTE_TIMESTAMP_SESSION_MISMATCH")
        cutoff = local.replace(hour=15, minute=45, second=0, microsecond=0)
        if local > cutoff:
            raise ReplayError("ASOF_QUOTE_AFTER_1545_CUTOFF")
        leg = expected[cid]
        qty = float(leg["quantity_contracts"])
        if abs(float(row.get("quantity_contracts")) - qty) > 1e-12:
            raise ReplayError("ASOF_QUOTE_QUANTITY_MISMATCH")
        action = str(row.get("action", "")).upper()
        if reverse:
            action = "SELL" if action == "BUY" else "BUY" if action == "SELL" else "INVALID"
        if action not in {"BUY", "SELL"}:
            raise ReplayError("ASOF_QUOTE_ACTION_INVALID")
        bid, ask = float(row["bid"]), float(row["ask"])
        if bid < 0 or ask < bid:
            return None
        output.append({"contract_id": cid, "action": action, "quantity_contracts": qty,
                       "bid": bid, "ask": ask, "quote_timestamp": timestamp})
    if seen != set(expected):
        raise ReplayError("ASOF_QUOTE_LEG_SET_MISMATCH")
    return output


def eod_partition_path(symbol: str, year: int, q: int) -> Path:
    return AUTHORITY / f"normalized/greeks_eod/symbol={symbol}/year={year}/q={q}.ndjson.zst"


def eod_receipt_path(symbol: str, year: int, q: int) -> Path:
    return AUTHORITY / f"receipts/greeks_eod/{symbol}_{year}Q{q}.json"


def collect_requested_pairs(
    candidates: dict[str, dict[str, Any]],
    exit_rows: dict[tuple[str, str, str], dict[str, Any]],
    entry_results: dict[tuple[str, str], dict[str, Any]],
) -> dict[tuple[str, int, int], set[tuple[str, str]]]:
    requests: dict[tuple[str, int, int], set[tuple[str, str]]] = defaultdict(set)
    for key, candidate in candidates.items():
        session = str(candidate["candidate_identity"]["D_plus_1_session"])
        for leg in order_legs_from_parent(candidate):
            symbol, _, _, _ = option_key(leg["contract_id"])
            year, q, _ = quarter(session)
            requests[(symbol, year, q)].add((leg["contract_id"], session))
    for (candidate_key, entry_scenario, exit_scenario), row in exit_rows.items():
        entry = entry_results[(candidate_key, entry_scenario)]
        if entry["classification"] not in {STATUS_RANGE_TOUCH, STATUS_MULTILEG_FEASIBLE}:
            continue
        signal = row.get("management_signal_session")
        execution = row.get("exit_order_eligible_session")
        if not signal or not execution or row.get("expired_or_due_contracts"):
            continue
        candidate = candidates[candidate_key]
        for leg in order_legs_from_parent(candidate):
            symbol, _, _, _ = option_key(leg["contract_id"])
            year, q, _ = quarter(execution)
            requests[(symbol, year, q)].add((leg["contract_id"], str(execution)))
    return requests


def read_eod_sources(requests: dict[tuple[str, int, int], set[tuple[str, str]]]) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[str, Any]]:
    result: dict[tuple[str, str], dict[str, Any]] = {}
    bindings: dict[str, Any] = {}
    for (symbol, year, q), requested in sorted(requests.items()):
        partition = eod_partition_path(symbol, year, q)
        receipt_path = eod_receipt_path(symbol, year, q)
        rel = partition.relative_to(ROOT).as_posix()
        if not partition.is_file() or not receipt_path.is_file():
            bindings[rel] = {"status": "PARTITION_OR_RECEIPT_MISSING", "requested_pairs": len(requested)}
            for contract_id, session in requested:
                result[(contract_id, session)] = {"status": "OHLC_UNAVAILABLE", "reason": "SOURCE_PARTITION_OR_RECEIPT_MISSING"}
            continue
        receipt = read_json(receipt_path)
        norm = receipt.get("outputs", {}).get("normalized", {})
        physical = sha_file(partition)
        receipt_hash = sha_file(receipt_path)
        if (receipt.get("status") != "complete" or receipt.get("stream") != "greeks_eod" or
                receipt.get("symbol", "").upper() != symbol.upper() or int(receipt.get("year")) != year or
                int(receipt.get("quarter")) != q or Path(norm.get("path", "")).resolve() != partition.resolve() or
                norm.get("compressed_sha256") != physical):
            raise ReplayError(f"EOD_RECEIPT_BINDING_INVALID:{rel}")
        bindings[rel] = {"status": "VERIFIED", "sha256": physical, "bytes": partition.stat().st_size,
                         "receipt_path": receipt_path.relative_to(ROOT).as_posix(),
                         "receipt_sha256": receipt_hash, "logical_row_count": norm.get("row_count"),
                         "requested_pairs": len(requested)}
        target = set(requested)
        found = set()
        decoded = hashlib.sha256()
        all_rows = 0
        with partition.open("rb") as source, zstandard.ZstdDecompressor().stream_reader(source) as reader:
            for raw in io.BufferedReader(reader):
                decoded.update(raw)
                if not raw.strip():
                    continue
                all_rows += 1
                row = json.loads(raw)
                try:
                    cid = f"{str(row['symbol']).upper()}|{str(row['expiration'])[:10]}|{str(row['right']).lower()}|{float(row['strike']):.8f}"
                    session = str(row["observation_date"])[:10]
                except (KeyError, TypeError, ValueError):
                    continue
                pair = (cid, session)
                if pair not in target:
                    continue
                if pair in found:
                    raise ReplayError(f"DUPLICATE_EXACT_EOD_IDENTITY:{cid}|{session}")
                found.add(pair)
                retained = dict(row)
                retained.update({"source_path": str(partition), "source_sha256": physical,
                                 "source_row_sha256": sha_bytes(raw.rstrip(b"\r\n"))})
                result[pair] = {"status": "AVAILABLE", "row": retained}
        if norm.get("row_count") is not None and int(norm["row_count"]) != all_rows:
            raise ReplayError(f"EOD_RECEIPT_ROW_COUNT_MISMATCH:{rel}")
        for contract_id, session in target - found:
            result[(contract_id, session)] = {"status": "OHLC_UNAVAILABLE", "reason": "EXACT_CONTRACT_SESSION_ROW_MISSING"}
        bindings[rel]["decoded_sha256"] = decoded.hexdigest()
        bindings[rel]["decoded_rows"] = all_rows
        bindings[rel]["matched_pairs"] = len(found)
    return result, bindings


def bar_identity_record(pair: tuple[str, str], item: dict[str, Any], bar_map: dict[str, Any]) -> str:
    if pair in bar_map:
        return bar_map[pair]["record_id"]
    payload = item.get("row") or {}
    record_id = sha_bytes(json_bytes({"pair": pair, "status": item["status"],
                                      "source_sha256": payload.get("source_sha256"),
                                      "source_row_sha256": payload.get("source_row_sha256"),
                                      "reason": item.get("reason")}))
    record = {"record_id": record_id, "contract_id": pair[0], "session": pair[1],
              "status": item["status"], "reason": item.get("reason")}
    if payload:
        record.update({k: payload.get(k) for k in ("timestamp", "open", "high", "low", "close", "volume", "count", "source_path", "source_sha256", "source_row_sha256")})
        record["source_availability_classification"] = "FINAL_SESSION_EOD_REPORT; source documentation says 17:15 ET generation; actual historical arrival timestamp not asserted"
    bar_map[pair] = record
    return record_id


def process_entry(candidate: dict[str, Any], scenario: dict[str, Any], eod: dict[tuple[str, str], dict[str, Any]], bar_records: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    identity = candidate["candidate_identity"]
    cid = str(identity["candidate_key"])
    scenario_name = str(scenario["scenario"])
    session = str(identity["D_plus_1_session"])
    limit = scenario.get("D_package_cashflow_limit_premium_units")
    parent_legs = order_legs_from_parent(candidate)
    quote_legs = candidate.get("D_quote_legs") or []
    if candidate.get("D_package_quote") and quote_legs:
        checked = validate_asof_quote_legs(quote_legs, str(identity["decision_date"]), parent_legs)
        if checked is None:
            limit = None
        else:
            quote = package_quote(checked)
            reported = candidate["D_package_quote"]
            for name in ("bid", "ask", "midpoint"):
                if abs(float(quote[name]) - float(reported[name])) > 1e-8:
                    raise ReplayError(f"D_QUOTE_PACKAGE_MATH_MISMATCH:{cid}:{name}")
            expected_limit = scenario_limit(quote, SCENARIOS[scenario_name])
            if limit is None or abs(float(limit) - expected_limit) > 1e-8:
                raise ReplayError(f"D_LIMIT_NOT_REPRODUCIBLE:{cid}:{scenario_name}")
    elif limit is not None:
        raise ReplayError(f"D_LIMIT_PRESENT_WITHOUT_D_QUOTE:{cid}:{scenario_name}")

    refs = []
    bars_by_contract = {}
    hashes = {}
    for leg in parent_legs:
        pair = (leg["contract_id"], session)
        item = eod.get(pair, {"status": "OHLC_UNAVAILABLE", "reason": "REQUEST_PAIR_NOT_BOUND"})
        rid = bar_identity_record(pair, item, bar_records)
        refs.append(rid)
        if item.get("row"):
            bars_by_contract[leg["contract_id"]] = item["row"]
            hashes[leg["contract_id"]] = item["row"]["source_sha256"]
    if limit is None:
        result = {"classification": STATUS_UNAVAILABLE, "reason": "NO_FIXED_D_LIMIT_REFERENCE", "limit_premium_units": None}
    else:
        result = evaluate_order_range(order_legs=parent_legs, bars_by_contract=bars_by_contract,
                                      limit_premium_units=float(limit), decision_session=str(identity["decision_date"]),
                                      execution_session=session, source_hash_by_contract=hashes)
    return {"candidate_key": cid, "decision_date": identity["decision_date"],
            "D_plus_1_session": session, "strategy_family": identity["strategy_family"],
            "scenario": scenario_name, "quote_based_classification": scenario.get("classification_with_inside_spread_assumption"),
            "limit_source_session": identity["decision_date"], "limit_premium_units": limit,
            "classification": result["classification"], "reason": result.get("reason"),
            "package_min_cashflow_premium_units": result.get("package_min_cashflow_premium_units"),
            "package_max_cashflow_premium_units": result.get("package_max_cashflow_premium_units"),
            "leg_bar_record_ids": refs, "actual_fill": False,
            "valuation_unit": "PREMIUM_POINTS_X_SIGNED_CONTRACT_QUANTITIES"}


def close_order_limit(candidate: dict[str, Any], signal_session: str, quote_observation: dict[str, Any], scenario_name: str) -> tuple[list[dict[str, Any]] | None, float | None]:
    closing_legs = order_legs_from_parent(candidate, closing=True)
    observed_legs = quote_observation.get("leg_observations") or []
    # The observation records original opening actions. Reverse their actions
    # to obtain the closing package quote, while validating exact parent legs.
    close_quotes = validate_asof_quote_legs(observed_legs, signal_session, closing_legs, reverse=True)
    if close_quotes is None:
        return None, None
    package = package_quote(close_quotes)
    limit = scenario_limit(package, SCENARIOS[scenario_name])
    return close_quotes, limit


def process_exit(row: dict[str, Any], candidate: dict[str, Any], entry: dict[str, Any],
                 quote_observation: dict[str, Any] | None,
                 eod: dict[tuple[str, str], dict[str, Any]],
                 bar_records: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    key = (row["candidate_key"], row["entry_scenario"])
    signal_session = row.get("management_signal_session")
    eligible_session = row.get("exit_order_eligible_session")
    lifecycle_status = row.get("lifecycle_outcome_status")
    common = {"candidate_key": row["candidate_key"], "decision_date": row["candidate_decision_date"],
              "strategy_family": row["strategy_family"], "entry_scenario": row["entry_scenario"],
              "exit_scenario": row["exit_scenario"], "management_signal_session": signal_session,
              "exit_order_eligible_session": eligible_session,
              "quote_based_exit_classification": lifecycle_status,
              "entry_ohlc_classification": entry["classification"],
              "entry_supported_under_ohlc_model": entry["classification"] in {STATUS_RANGE_TOUCH, STATUS_MULTILEG_FEASIBLE},
              "actual_execution": False}
    if not common["entry_supported_under_ohlc_model"]:
        return {**common, "classification": "NO_HYPOTHETICAL_ENTRY", "reason": "ENTRY_NOT_RANGE_TOUCH_SUPPORTED",
                "premium_unit_net_pnl": None, "entry_limit_premium_units": entry.get("limit_premium_units"), "exit_limit_premium_units": None,
                "exit_leg_bar_record_ids": []}
    if not signal_session:
        disposition = str(lifecycle_status or "NO_MANAGEMENT_SIGNAL")
        return {**common, "classification": disposition, "reason": "NO_SIGNAL_SESSION",
                "premium_unit_net_pnl": None, "entry_limit_premium_units": entry.get("limit_premium_units"), "exit_limit_premium_units": None,
                "exit_leg_bar_record_ids": []}
    if not eligible_session or row.get("expired_or_due_contracts") or lifecycle_status == STATUS_LIFECYCLE_BLOCKED:
        return {**common, "classification": STATUS_LIFECYCLE_BLOCKED, "reason": "EXPIRATION_OR_LIFECYCLE_BOUNDARY",
                "premium_unit_net_pnl": None, "entry_limit_premium_units": entry.get("limit_premium_units"), "exit_limit_premium_units": None,
                "exit_leg_bar_record_ids": []}
    if quote_observation is None:
        return {**common, "classification": STATUS_UNAVAILABLE, "reason": "SIGNAL_SESSION_QUOTE_OBSERVATION_MISSING",
                "premium_unit_net_pnl": None, "entry_limit_premium_units": entry.get("limit_premium_units"), "exit_limit_premium_units": None,
                "exit_leg_bar_record_ids": []}
    close_quotes, limit = close_order_limit(candidate, str(signal_session), quote_observation, row["exit_scenario"])
    if close_quotes is None or limit is None:
        return {**common, "classification": STATUS_UNAVAILABLE, "reason": "SIGNAL_SESSION_FIXED_LIMIT_UNAVAILABLE",
                "premium_unit_net_pnl": None, "entry_limit_premium_units": entry.get("limit_premium_units"), "exit_limit_premium_units": None,
                "exit_leg_bar_record_ids": []}
    bars_by_contract = {}
    hashes = {}
    refs = []
    for leg in close_quotes:
        pair = (leg["contract_id"], str(eligible_session))
        item = eod.get(pair, {"status": "OHLC_UNAVAILABLE", "reason": "REQUEST_PAIR_NOT_BOUND"})
        refs.append(bar_identity_record(pair, item, bar_records))
        if item.get("row"):
            bars_by_contract[leg["contract_id"]] = item["row"]
            hashes[leg["contract_id"]] = item["row"]["source_sha256"]
    outcome = evaluate_order_range(order_legs=close_quotes, bars_by_contract=bars_by_contract,
                                   limit_premium_units=limit, decision_session=str(signal_session),
                                   execution_session=str(eligible_session), source_hash_by_contract=hashes)
    entry_limit = float(entry["limit_premium_units"])
    is_exit_touch = outcome["classification"] in {STATUS_RANGE_TOUCH, STATUS_MULTILEG_FEASIBLE}
    if not is_exit_touch:
        completed_classification = "EXIT_NOT_COMPLETED_ONE_ATTEMPT"
        pnl = None
    else:
        completed_classification = (
            "OPTIMISTIC_MULTILEG_RANGE_COMPLETED_RESEARCH_SCENARIO"
            if STATUS_MULTILEG_FEASIBLE in {entry["classification"], outcome["classification"]}
            else "COMPLETED_OHLC_RANGE_TOUCH_MODELED_OUTCOME"
        )
        pnl = -(entry_limit + float(limit))
    return {**common, "classification": outcome["classification"],
            "lifecycle_result": completed_classification, "reason": outcome.get("reason"),
            "entry_limit_premium_units": entry_limit, "exit_limit_premium_units": limit,
            "premium_unit_net_pnl": pnl,
            "verified_dollar_pnl": None,
            "package_min_cashflow_premium_units": outcome.get("package_min_cashflow_premium_units"),
            "package_max_cashflow_premium_units": outcome.get("package_max_cashflow_premium_units"),
            "exit_leg_bar_record_ids": refs,
            "leg_extrema_synchronized": False if len(close_quotes) > 1 else None,
            "exit_reattempt_policy": "NONE",
            "settlement_exercise_assignment": "NOT_MODELED_SEPARATE_LIFECYCLE_POLICY_REQUIRED"}


def summarize(entry_rows: list[dict[str, Any]], exit_rows: list[dict[str, Any]], source_bindings: dict[str, Any]) -> dict[str, Any]:
    entry_counts = Counter(row["classification"] for row in entry_rows)
    exit_counts = Counter(row["classification"] for row in exit_rows)
    lifecycle_counts = Counter(row.get("lifecycle_result", row["classification"]) for row in exit_rows)
    by_family = defaultdict(Counter)
    for row in entry_rows:
        by_family[row["strategy_family"]]["entry:" + row["classification"]] += 1
        base = str(row.get("quote_based_classification") or "UNKNOWN")
        by_family[row["strategy_family"]]["entry_quote:" + base] += 1
    for row in exit_rows:
        by_family[row["strategy_family"]]["exit:" + row["classification"]] += 1
        by_family[row["strategy_family"]]["lifecycle:" + str(row.get("lifecycle_result", row["classification"]))] += 1
    pnl_values = [float(x["premium_unit_net_pnl"]) for x in exit_rows if x.get("premium_unit_net_pnl") is not None]
    return {
        "entry_classifications": dict(sorted(entry_counts.items())),
        "exit_classifications": dict(sorted(exit_counts.items())),
        "lifecycle_classifications": dict(sorted(lifecycle_counts.items())),
        "candidate_family_classifications": {k: dict(sorted(v.items())) for k, v in sorted(by_family.items())},
        "completed_premium_unit_outcomes": len(pnl_values),
        "premium_unit_net_pnl_summary": ({"minimum": min(pnl_values), "maximum": max(pnl_values),
                                          "mean": sum(pnl_values) / len(pnl_values)} if pnl_values else None),
        "verified_dollar_outcomes": 0,
        "source_partition_count": len(source_bindings),
        "source_partition_rows": sum(int(x.get("decoded_rows", 0)) for x in source_bindings.values()),
    }


def load_inputs() -> tuple[dict[str, Any], dict[str, Any]]:
    evidence = {}
    for key, rel in INPUTS.items():
        path = ROOT / rel
        evidence[key] = {"path": rel, "sha256": sha_file(path), "bytes": path.stat().st_size}
        if key.endswith("manifest"):
            evidence[key]["verified"] = verify_manifest(path)
    result565 = read_json(ROOT / INPUTS["package565_result"])
    result574 = read_json(ROOT / INPUTS["package574_result"])
    validation574 = read_json(ROOT / INPUTS["package574_validator"])
    if (result565.get("candidate_count") != 395 or result565.get("candidate_scenario_records") != 1975 or
            result565.get("candidate_session_marks") != 3790 or result565.get("scenario_daily_observations") != 18950):
        raise ReplayError("PACKAGE565_COHORT_PRECONDITION_MISMATCH")
    if (result574.get("candidate_count") != 395 or result574.get("entry_scenario_count") != 1975 or
            result574.get("exit_scenario_count") != 5 or validation574.get("output_scenario_rows") != 9875 or
            result574.get("deterministic_byte_identical_double_replay") is not True):
        raise ReplayError("PACKAGE574_COHORT_PRECONDITION_MISMATCH")
    if validation574.get("decision") != "SIXTEEN_FAMILY_MODELED_EXIT_INDEPENDENTLY_VALIDATED":
        raise ReplayError("PACKAGE574_INDEPENDENT_VALIDATION_INVALID")
    return evidence, {"565": result565, "574": result574, "574_validation": validation574}


def main() -> int:
    started = time.perf_counter()
    tracemalloc.start()
    PACKAGE.mkdir(parents=True, exist_ok=True)
    evidence, predecessor_results = load_inputs()
    base563 = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100/date_partitions_v100"
    candidate_rows = []
    scenario_rows = []
    for path in sorted(base563.rglob("candidate_evidence.jsonl")):
        candidate_rows.extend(read_jsonl(path))
    for path in sorted(base563.rglob("scenario_results.jsonl")):
        scenario_rows.extend(read_jsonl(path))
    candidates = assert_unique(candidate_rows, lambda x: str(x["candidate_identity"]["candidate_key"]), "CANDIDATE")
    scenario_map = assert_unique(scenario_rows, lambda x: (str(x["candidate_key"]), str(x["scenario"])), "ENTRY_SCENARIO")
    if len(candidates) != 395 or len(scenario_map) != 1975 or set(candidates) != {k[0] for k in scenario_map}:
        raise ReplayError("PACKAGE563_IDENTITY_OR_CARDINALITY_MISMATCH")

    lifecycle_root = ROOT / "artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100"
    lifecycle_records = read_jsonl(lifecycle_root / "lifecycle_outcomes_v100.jsonl")
    lifecycle_map = assert_unique(lifecycle_records, lambda x: (str(x["candidate_key"]), str(x["scenario"])), "LIFECYCLE")
    if len(lifecycle_map) != 1975:
        raise ReplayError("PACKAGE565_LIFECYCLE_CARDINALITY_MISMATCH")
    daily_observations = read_jsonl(lifecycle_root / "candidate_session_observations_v100.jsonl")
    daily_map = assert_unique(daily_observations, lambda x: (str(x["candidate_key"]), str(x["observation_session"])), "CANDIDATE_SESSION")
    if len(daily_map) != 3790:
        raise ReplayError("PACKAGE565_DAILY_OBSERVATION_CARDINALITY_MISMATCH")

    exit_root = ROOT / "artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/date_partitions_v101"
    frozen_exit_rows = []
    for path in sorted(exit_root.rglob("modeled_exit_scenarios.jsonl")):
        frozen_exit_rows.extend(read_jsonl(path))
    exit_map = assert_unique(frozen_exit_rows, lambda x: (str(x["candidate_key"]), str(x["entry_scenario"]), str(x["exit_scenario"])), "EXIT_SCENARIO")
    if len(exit_map) != 9875:
        raise ReplayError("PACKAGE574_EXIT_CARDINALITY_MISMATCH")

    # Request only exact contract/session observations needed by these fixed orders.
    requests: dict[tuple[str, int, int], set[tuple[str, str]]] = defaultdict(set)
    for candidate in candidates.values():
        identity = candidate["candidate_identity"]
        session = str(identity["D_plus_1_session"])
        for leg in order_legs_from_parent(candidate):
            symbol, _, _, _ = option_key(leg["contract_id"])
            y, q, _ = quarter(session)
            requests[(symbol, y, q)].add((leg["contract_id"], session))
    eod_bars, source_bindings = read_eod_sources(requests)
    bar_records: dict[tuple[str, str], dict[str, Any]] = {}
    entry_rows = []
    entry_map = {}
    for (candidate_key, scenario_name), scenario in sorted(scenario_map.items()):
        row = process_entry(candidates[candidate_key], scenario, eod_bars, bar_records)
        entry_rows.append(row)
        entry_map[(candidate_key, scenario_name)] = row

    # Only create a closing-order range check after a potential modeled OHLC entry.
    exit_requests: dict[tuple[str, int, int], set[tuple[str, str]]] = defaultdict(set)
    quote_observations = daily_map
    for key, row in exit_map.items():
        entry = entry_map[(key[0], key[1])]
        if entry["classification"] not in {STATUS_RANGE_TOUCH, STATUS_MULTILEG_FEASIBLE}:
            continue
        signal = row.get("management_signal_session")
        target = row.get("exit_order_eligible_session")
        if not signal or not target or row.get("expired_or_due_contracts"):
            continue
        for leg in order_legs_from_parent(candidates[key[0]]):
            symbol, _, _, _ = option_key(leg["contract_id"])
            y, q, _ = quarter(str(target))
            exit_requests[(symbol, y, q)].add((leg["contract_id"], str(target)))
    exit_eod, exit_source_bindings = read_eod_sources(exit_requests)
    for pair, value in exit_eod.items():
        if pair in eod_bars and eod_bars[pair].get("row") and value.get("row") and eod_bars[pair]["row"].get("source_row_sha256") != value["row"].get("source_row_sha256"):
            raise ReplayError("EOD_SOURCE_IDENTITY_CHANGED_BETWEEN_PASSES")
        eod_bars[pair] = value
    source_bindings.update(exit_source_bindings)

    output_exit_rows = []
    for key, row in sorted(exit_map.items()):
        candidate = candidates[key[0]]
        entry = entry_map[(key[0], key[1])]
        signal = row.get("management_signal_session")
        quote_obs = daily_map.get((key[0], str(signal))) if signal else None
        output_exit_rows.append(process_exit(row, candidate, entry, quote_obs, eod_bars, bar_records))

    # Independent in-process replay over frozen materialized evidence.
    entry_rows_second = [process_entry(candidates[k[0]], v, eod_bars, {}) for k, v in sorted(scenario_map.items())]
    exit_rows_second = []
    for key, row in sorted(exit_map.items()):
        c = candidates[key[0]]
        e = entry_map[(key[0], key[1])]
        signal = row.get("management_signal_session")
        exit_rows_second.append(process_exit(row, c, e, daily_map.get((key[0], str(signal))) if signal else None, eod_bars, {}))
    if b"".join(json_bytes(x) for x in entry_rows) != b"".join(json_bytes(x) for x in entry_rows_second):
        raise ReplayError("ENTRY_REPLAY_NONDETERMINISTIC")
    if b"".join(json_bytes(x) for x in output_exit_rows) != b"".join(json_bytes(x) for x in exit_rows_second):
        raise ReplayError("EXIT_REPLAY_NONDETERMINISTIC")

    # Output compact date partitions with one shared exact-bar provenance ledger.
    for path in PACKAGE.glob("date_partitions_v100"):
        if path.is_dir():
            import shutil
            shutil.rmtree(path)
    source_map = {"input_evidence": evidence, "normalized_eod_partitions": dict(sorted(source_bindings.items()))}
    (PACKAGE / "shared_provenance_v100.json").write_bytes(json_bytes(source_map))
    (PACKAGE / "eod_bar_observations_v100.jsonl").write_bytes(b"".join(json_bytes(v) for _, v in sorted(bar_records.items())))
    by_date_entry: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_date_exit: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in entry_rows:
        by_date_entry[row["decision_date"]].append(row)
    for row in output_exit_rows:
        by_date_exit[row["decision_date"]].append(row)
    file_manifest = {}
    for decision_date in sorted(set(by_date_entry) | set(by_date_exit)):
        outdir = PACKAGE / "date_partitions_v100" / decision_date
        outdir.mkdir(parents=True, exist_ok=True)
        for name, rows in (("entry_range_scenarios.jsonl", by_date_entry[decision_date]),
                           ("exit_range_scenarios.jsonl", by_date_exit[decision_date])):
            target = outdir / name
            payload = b"".join(json_bytes(row) for row in rows)
            target.write_bytes(payload)
            file_manifest[target.relative_to(ROOT).as_posix()] = {"bytes": len(payload), "sha256": sha_bytes(payload), "rows": len(rows)}
    for rel in ("shared_provenance_v100.json", "eod_bar_observations_v100.jsonl"):
        p = PACKAGE / rel
        file_manifest[p.relative_to(ROOT).as_posix()] = {"bytes": p.stat().st_size, "sha256": sha_file(p)}

    summary = summarize(entry_rows, output_exit_rows, source_bindings)
    output_rows = len(entry_rows) + len(output_exit_rows)
    if len(entry_rows) != 1975 or len(output_exit_rows) != 9875 or output_rows != 11850:
        raise ReplayError("OHLC_OUTPUT_CARDINALITY_MISMATCH")
    policy_path = PACKAGE / "OHLC_MODELED_FILL_RESEARCH_V1_v100.json"
    result = {
        "artifact_type": "signalforge_bounded_ohlc_modeled_fill_research_result_v100",
        "decision": "BOUNDED_OHLC_MODELED_FILL_RESEARCH_REPLAY_COMPLETE_OWNER_ACCEPTANCE_PENDING",
        "is_ready": True,
        "blocker_count": 0,
        "owner_policy_acceptance": "NOT_RECORDED; owner direction selected research design, immutable policy decision still required before approved expectancy use",
        "source_qualification": "NOT_RECORDED; source action prepared after complete validation",
        "candidate_count": 395,
        "entry_scenario_count": 1975,
        "exit_alternative_count": 5,
        "exit_scenario_count": 9875,
        "eod_bar_record_count": len(bar_records),
        "output_row_count": output_rows,
        "parent_universe_structures": 119832184,
        "full_universe_materialized": False,
        "expectancy_training": False,
        "ranking": False,
        "portfolio_selection": False,
        "paper_orders": False,
        "trading": False,
        "policy_specification": {"path": policy_path.relative_to(ROOT).as_posix(), "sha256": sha_file(policy_path)},
        "predecessor_evidence": evidence,
        "summary": summary,
        "deterministic_replay": {"entry_rows_byte_identical": True, "exit_rows_byte_identical": True},
        "outputs": file_manifest,
        "resource_measurements": {"elapsed_seconds": round(time.perf_counter() - started, 6),
                                  "python_tracemalloc_peak_bytes": tracemalloc.get_traced_memory()[1],
                                  "output_bytes": sum(x["bytes"] for x in file_manifest.values())},
        "next_action": "Run the independent validator and prepare separate owner POLICY_ACCEPTANCE and SOURCE_QUALIFICATION decisions; do not record owner decisions automatically.",
    }
    tracemalloc.stop()
    (PACKAGE / "result_v100.json").write_bytes(json_bytes(result))
    (PACKAGE / "output_manifest_v100.json").write_bytes(json_bytes({"files": file_manifest, "result_sha256": sha_file(PACKAGE / "result_v100.json")}))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"BOUNDED_OHLC_RESEARCH_FAILED:{type(exc).__name__}:{exc}", file=sys.stderr)
        raise


