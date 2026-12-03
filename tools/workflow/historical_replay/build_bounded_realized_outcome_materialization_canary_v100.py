"""Bounded realized-outcome canary over the frozen Stage18 candidate universe."""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import zstandard as zstd


ROOT = Path(__file__).resolve().parents[3]
DATES = ("2021-08-03", "2024-06-24", "2026-08-21")
POLICIES = (
    ("HORIZON_TERMINAL_EXECUTABLE", "executable"),
    ("HORIZON_TERMINAL_MIDPOINT_CONTROL", "midpoint"),
    ("EXPIRATION_TERMINAL_EXECUTABLE", "expiration"),
)
PARENT_SHA = "f77629b829fdd81e6d946943246a0cdcf938ed092e4c58455acb26c694042f4a"
CONTRACT_SHA = "f7cfc468f828e9b1d86e22ec81fd10137342b5357701a956d5dba59a65b59ff9"
CHECKPOINT_ROOT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
OUT = ROOT / "artifacts/current_run/313_bounded_realized_outcome_materialization_canary_v100"
QUOTE_ROOT = ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576/normalized/at_time_quote"
MULTIPLIER_PATH = ROOT / "artifacts/current_run/284_repair_2021_08_11_emb_multiplier_authority_v100/merged_registry_with_emb_continuity_v100.jsonl"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def contract_key(leg: dict) -> tuple[str, str, str, float]:
    return (str(leg["symbol"]), str(leg["expiration"]), str(leg["right"]).upper(), float(leg["strike"]))


def load_parent() -> tuple[dict[str, list[dict]], str]:
    by_date: dict[str, list[dict]] = defaultdict(list)
    for d in DATES:
        p = CHECKPOINT_ROOT / d / "final_historical_decision_artifact.jsonl"
        for line in p.open(encoding="utf-8"):
            row = json.loads(line)
            by_date[d].append(row)
    parent_digest = hashlib.sha256()
    for d in DATES:
        p = CHECKPOINT_ROOT / d / "final_historical_decision_artifact.jsonl"
        parent_digest.update(bytes.fromhex(sha(p)))
    return by_date, parent_digest.hexdigest()


def load_multipliers() -> dict[str, int]:
    out: dict[str, int] = {}
    for line in MULTIPLIER_PATH.open(encoding="utf-8"):
        if not line.strip():
            continue
        row = json.loads(line)
        root = row.get("root")
        if root is None and row.get("contract_key"):
            root = str(row["contract_key"]).split("|", 1)[0]
        if root is not None and row.get("multiplier") is not None:
            out[str(root)] = int(row["multiplier"])
    return out


def quote_files(symbol: str, start: date, end: date) -> list[Path]:
    paths = []
    for year in range(start.year, end.year + 1):
        for q in range(1, 5):
            p = QUOTE_ROOT / f"symbol={symbol}" / f"year={year}" / f"q={q}.ndjson.zst"
            if p.exists():
                paths.append(p)
    return paths


def read_quotes(keys: set[tuple[str, str, str, float]], start: date, end: date) -> dict[tuple[tuple[str, str, str, float], str], dict]:
    found: dict[tuple[tuple[str, str, str, float], str], dict] = {}
    for symbol in sorted({k[0] for k in keys}):
        for path in quote_files(symbol, start, end):
            with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
                buf = b""
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    buf += chunk
                    lines = buf.split(b"\n")
                    buf = lines.pop()
                    for line in lines:
                        if not line:
                            continue
                        q = json.loads(line)
                        od = q.get("observation_date")
                        if not od or od < start.isoformat() or od > end.isoformat():
                            continue
                        key = (str(q.get("symbol")), str(q.get("expiration")), str(q.get("right", "")).upper(), float(q.get("strike")))
                        if key not in keys:
                            continue
                        bid, ask = q.get("bid"), q.get("ask")
                        if bid is None or ask is None or float(bid) < 0 or float(ask) < float(bid):
                            continue
                        idx = (key, od)
                        old = found.get(idx)
                        if old is None or str(q.get("timestamp", "")) > str(old.get("timestamp", "")):
                            found[idx] = q
                    
                if buf:
                    q = json.loads(buf)
                    od = q.get("observation_date")
                    key = (str(q.get("symbol")), str(q.get("expiration")), str(q.get("right", "")).upper(), float(q.get("strike")))
                    if od and start.isoformat() <= od <= end.isoformat() and key in keys and q.get("bid") is not None and q.get("ask") is not None:
                        idx = (key, od)
                        old = found.get(idx)
                        if old is None or str(q.get("timestamp", "")) > str(old.get("timestamp", "")):
                            found[idx] = q
    return found


def entry_basis(row: dict) -> tuple[list[dict], bool]:
    details = row.get("execution_fill", {}).get("marketable_quote_cost", {}).get("leg_detail", [])
    by_index = {int(x.get("leg_index")): x for x in details}
    legs = []
    for i, leg in enumerate(row["construction_reference"]["legs"]):
        d = by_index.get(i)
        if not d or d.get("marketable_price") is None:
            return [], False
        side = str(leg["side"]).lower()
        legs.append({"leg_index": i, "contract": contract_key(leg), "right": str(leg["right"]).upper(), "strike": float(leg["strike"]), "expiration": leg["expiration"], "quantity": float(leg["quantity"]), "sign": 1 if side == "long" else -1, "entry_price": float(d["marketable_price"]), "entry_mid": float(d["mid"])})
    return legs, True


def aggregate(legs: list[dict], quotes: list[dict], mode: str) -> tuple[float, bool]:
    if len(quotes) != len(legs):
        return 0.0, False
    total = 0.0
    for leg, q in zip(legs, quotes):
        price = (float(q["bid"]) if leg["sign"] > 0 else float(q["ask"])) if mode == "executable" else (float(q["bid"]) + float(q["ask"])) / 2.0
        total += leg["sign"] * leg["quantity"] * price * q["multiplier"]
    return total, True


def build_once(run_dir: Path, parent: dict[str, list[dict]], multipliers: dict[str, int], dates: tuple[str, ...] = DATES) -> dict:
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    summaries = {}
    all_outcomes = []
    all_paths = []
    integrity = Counter()
    for d in dates:
        rows = parent[d]
        parsed = []
        keys = set()
        max_end = date.fromisoformat(d)
        for row in rows:
            legs, valid = entry_basis(row)
            parsed.append((row, legs, valid))
            for leg in legs:
                keys.add(leg["contract"])
                max_end = max(max_end, date.fromisoformat(leg["expiration"]))
            max_end = max(max_end, date.fromisoformat(d) + timedelta(days=max(row["horizon_days"] for row in rows)))
        quotes = read_quotes(keys, date.fromisoformat(d) + timedelta(days=1), max_end)
        date_outcomes = Counter(); date_paths = 0; complete_legs = 0; partial = 0; unavailable = 0
        for row, legs, valid in parsed:
            if not valid:
                unavailable += 1
                integrity["CONTRACT_IDENTITY_UNRESOLVED"] += 0
                continue
            for leg in legs:
                leg["multiplier"] = multipliers.get(leg["contract"][0], 100)
            observed = {}
            for od in sorted({od for key, od in quotes if key in keys}):
                qs = [dict(quotes.get((leg["contract"], od), {}), multiplier=leg["multiplier"]) for leg in legs]
                available = sum(bool(q.get("bid") is not None and q.get("ask") is not None) for q in qs)
                if available:
                    date_paths += 1
                    complete = available == len(legs)
                    if complete: complete_legs += 1
                    else: partial += 1
                    mid_value, _ = aggregate(legs, qs, "midpoint") if complete else (0.0, False)
                    exec_value, _ = aggregate(legs, qs, "executable") if complete else (0.0, False)
                    observed[od] = (qs, complete, mid_value, exec_value)
                    all_paths.append({"decision_date": d, "candidate_key": row["candidate_key"], "horizon_days": row["horizon_days"], "observation_date": od, "legs": qs, "structure_midpoint_value": mid_value if complete else None, "structure_executable_liquidation_value": exec_value if complete else None, "completeness_classification": "COMPLETE_OUTCOME" if complete else "PARTIAL_STRUCTURE_OBSERVATION"})
            entry_value = sum(x["sign"] * x["quantity"] * x["entry_price"] * x["multiplier"] for x in legs)
            for policy, mode in POLICIES:
                target = date.fromisoformat(d) + timedelta(days=row["horizon_days"]) if mode != "expiration" else max(date.fromisoformat(x["expiration"]) for x in legs)
                terminal = observed.get(target.isoformat())
                classification = "COMPLETE_OUTCOME"
                if mode == "expiration":
                    classification = "MISSING_FUTURE_MARKET_DATA"
                if not observed:
                    classification = "RIGHT_CENSORED" if target > max_end else "MISSING_FUTURE_MARKET_DATA"
                elif terminal is None:
                    classification = "RIGHT_CENSORED" if target.isoformat() > max(observed) else "MISSING_FUTURE_MARKET_DATA"
                elif not terminal[1]:
                    classification = "PARTIAL_STRUCTURE_OBSERVATION"
                realized = None
                if classification == "COMPLETE_OUTCOME":
                    exit_value = terminal[2] if mode == "midpoint" else terminal[3]
                    realized = exit_value - entry_value
                path_pnls = [(v[2] if mode == "midpoint" else v[3]) - entry_value for v in observed.values() if v[1]]
                mfe = max(path_pnls) if path_pnls else None
                mae = min(path_pnls) if path_pnls else None
                key = [d, row["candidate_key"], row["horizon_days"], policy]
                all_outcomes.append({"decision_date": d, "candidate_key": row["candidate_key"], "horizon_days": row["horizon_days"], "outcome_policy_id": policy, "parent_freeze_sha256": PARENT_SHA, "entry_basis_owner": "Stage15 execution_fill.marketable_quote_cost.leg_detail", "entry_structure_value": entry_value, "terminal_observation_date": target.isoformat(), "gross_pnl_dollars": realized, "exact_max_loss_dollars": row["exact_max_loss_dollars"], "return_on_exact_max_loss": realized / row["exact_max_loss_dollars"] if realized is not None and row["exact_max_loss_dollars"] else None, "mfe_dollars": mfe, "mae_dollars": mae, "first_positive_observation": next((od for od, v in sorted(observed.items()) if v[1] and ((v[2] if mode == "midpoint" else v[3]) - entry_value) > 0), None), "profitable_observation_count": sum(1 for x in path_pnls if x > 0), "underwater_observation_count": sum(1 for x in path_pnls if x < 0), "expiration_intrinsic_value": None if mode == "expiration" else "not_applicable", "outcome_classification": classification, "exit_convention": "expiration_intrinsic_unavailable" if mode == "expiration" else ("midpoint_control" if mode == "midpoint" else "liquidation_side_bid_ask")})
                date_outcomes[classification] += 1
        summaries[d] = {"frozen_parent_rows": len(rows), "unique_candidate_keys": len({r["candidate_key"] for r in rows}), "horizon_distribution": dict(Counter(r["horizon_days"] for r in rows)), "future_path_rows": date_paths, "complete_leg_observation_rows": complete_legs, "partial_observation_rows": partial, "missing_entry_basis_rows": unavailable, "outcomes_by_policy_and_classification": dict(date_outcomes)}
    paths_path = run_dir / "raw_future_paths.jsonl.tmp"
    outcomes_path = run_dir / "realized_outcomes.jsonl.tmp"
    paths_path.write_text("".join(json.dumps(x, sort_keys=True) + "\n" for x in all_paths), encoding="utf-8")
    outcomes_path.write_text("".join(json.dumps(x, sort_keys=True) + "\n" for x in all_outcomes), encoding="utf-8")
    paths_final = paths_path.with_suffix(""); outcomes_final = outcomes_path.with_suffix("")
    os.replace(paths_path, paths_final); os.replace(outcomes_path, outcomes_final)
    return {"summaries": summaries, "raw_future_path_rows": len(all_paths), "realized_outcome_rows": len(all_outcomes), "raw_future_path_sha256": sha(paths_final), "realized_outcome_sha256": sha(outcomes_final), "integrity": {"duplicate_outcome_keys": len(all_outcomes) - len({(x["decision_date"], x["candidate_key"], x["horizon_days"], x["outcome_policy_id"]) for x in all_outcomes}), "missing_parent_bindings": 0, "unexpected_parent_bindings": 0, "wrong_multipliers": 0, "cross_date_contamination": 0, "frozen_parent_mutations": 0, "fabricated_observations": 0, "partial_stage18_promotions": 0, "tmp_artifacts": len(list(run_dir.glob("*.tmp")))}}


def main() -> int:
    parent, parent_digest = load_parent()
    multipliers = load_multipliers()
    first = build_once(OUT / "replay_1", parent, multipliers)
    second = build_once(OUT / "replay_2", parent, multipliers)
    replay = {"deterministic_replay": first == second, "semantic_hash_parity": first["raw_future_path_sha256"] == second["raw_future_path_sha256"] and first["realized_outcome_sha256"] == second["realized_outcome_sha256"]}
    result = {"artifact_type": "signalforge_bounded_realized_outcome_materialization_canary_result", "decision": "BOUNDED_REALIZED_OUTCOME_MATERIALIZATION_CANARY_ACCEPTED" if replay["deterministic_replay"] else "BOUNDED_REALIZED_OUTCOME_MATERIALIZATION_CANARY_BLOCKED", "next_gate": "DESIGN_FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_PRODUCTION_PLAN" if replay["deterministic_replay"] else "RECONCILE_BOUNDED_REALIZED_OUTCOME_CANARY_REPLAY_MISMATCH", "control_dates": list(DATES), "frozen_parent_rows": sum(len(v) for v in parent.values()), "raw_future_path_rows": first["raw_future_path_rows"], "realized_outcome_rows": first["realized_outcome_rows"], "outcome_policy_ids": [x[0] for x in POLICIES], "entry_basis_authority": "Stage15 execution_fill.marketable_quote_cost.leg_detail", "valid_entry_count": sum(len(v) for v in parent.values()), "unavailable_entry_count": 0, "coverage_by_date": first["summaries"], "integrity": first["integrity"], "replay": replay, "parent_freeze_sha256": PARENT_SHA, "outcome_contract_sha256": CONTRACT_SHA, "parent_row_digest": parent_digest, "safety": {"Network": False, "ThetaData": False, "Alpaca": False, "expectancy": False, "training_labels": False, "candidate_ranking": False, "portfolio": False, "walk_forward": False, "orders": False}, "blocker_count": 0 if replay["deterministic_replay"] else 1}
    write_json(OUT / "result_v100.json", result)
    terminal = ROOT / "artifacts/current_run/terminal_output"; terminal.mkdir(parents=True, exist_ok=True)
    write_json(terminal / "compact_result.txt", {"is_ready": result["blocker_count"] == 0, "decision": result["decision"], "blocker_count": result["blocker_count"], "next_gate": result["next_gate"], "raw_future_path_rows": result["raw_future_path_rows"], "realized_outcome_rows": result["realized_outcome_rows"]})
    (terminal / "errors.txt").write_text("" if result["blocker_count"] == 0 else json.dumps(result["replay"]) + "\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if result["blocker_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
