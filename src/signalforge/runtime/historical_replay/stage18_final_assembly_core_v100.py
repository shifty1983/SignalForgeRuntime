from __future__ import annotations
from pathlib import Path
import hashlib
import json
from typing import Any, Mapping, Sequence

def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as stream:
        return [json.loads(line) for line in stream if line.strip()]

def _lookup(rows: Sequence[Mapping[str, Any]]) -> dict[tuple[str, int], Mapping[str, Any]]:
    return {(str(row["candidate_key"]), int(row["horizon_days"])): row for row in rows}

def assemble_final_historical_decision_rows(binding_rows: Sequence[Mapping[str, Any]], execution_lookup: Mapping[tuple[str,int], Mapping[str,Any]], expected_lookup: Mapping[tuple[str,int], Mapping[str,Any]], risk_lookup: Mapping[tuple[str,int], Mapping[str,Any]], decision_date: str, construction_path: str, construction_sha256: str, execution_path: str, execution_sha256: str, expected_path: str, expected_sha256: str, risk_path: str, risk_sha256: str) -> list[dict[str, Any]]:
    out=[]
    for row in binding_rows:
        key=(str(row['candidate_key']),int(row['horizon_days'])); ex=execution_lookup[key]; ea=expected_lookup[key]; risk=risk_lookup[key]; source=row['construction_source']
        execution = ex["execution_fill"]
        expected_attempt = ea.get("expected_attempt_pnl_dollars")
        out.append({
            "decision_date": decision_date,
            "candidate_key": row["candidate_key"],
            "symbol": row["symbol"],
            "operator_id": row["operator_id"],
            "horizon_days": row["horizon_days"],
            "objectives": row["objectives"],
            "pareto_disposition": row["pareto_disposition"],
            "construction_reference": {
                "candidate_key": source["candidate_key"],
                "decision_date": source.get("decision_date"),
                "legs": source.get("legs", []),
                "source_path": construction_path,
                "source_sha256": construction_sha256,
            },
            "execution_fill": {
                "status": execution["status"],
                "model_class": execution.get("model_class"),
                "marketable_quote_cost": execution.get("marketable_quote_cost"),
                "marketable_quote_cost_unit": "OPTION_PREMIUM_POINTS_TIMES_CONTRACTS",
                "marketable_quote_cost_dollarization": execution.get("execution_cost_dollarization"),
                "structural_execution_prior": execution.get("structural_execution_prior"),
                "adjusted_expected_pnl": execution.get("marketable_quote_cost_adjusted_expected_pnl"),
                "adjusted_expected_pnl_unit": "USD" if execution.get("marketable_quote_cost_adjusted_expected_pnl_dollars") is not None else "UNVALUED",
                "adjusted_expected_pnl_dollars": execution.get("marketable_quote_cost_adjusted_expected_pnl_dollars"),
                "adjusted_p05_pnl": execution.get("marketable_quote_cost_adjusted_p05_pnl"),
                "adjusted_p05_pnl_unit": "USD" if execution.get("marketable_quote_cost_adjusted_p05_pnl_dollars") is not None else "UNVALUED",
                "adjusted_p05_pnl_dollars": execution.get("marketable_quote_cost_adjusted_p05_pnl_dollars"),
            },
            "expected_attempt_pnl_after_modeled_execution": expected_attempt,
            "expected_attempt_pnl_dollars": expected_attempt,
            "expected_attempt_cost_unit": ea.get("expected_attempt_cost_unit", "UNVALUED"),
            "expected_attempt_status": ea.get("status"),
            "exact_max_loss_dollars": risk.get("exact_max_loss_dollars"),
            "provenance": {
                "stage15_path": execution_path,
                "stage15_sha256": execution_sha256,
                "stage16_path": expected_path,
                "stage16_sha256": expected_sha256,
                "stage17_path": risk_path,
                "stage17_sha256": risk_sha256,
                "future_outcome_fields_consumed": 0,
            },
        })
    out.sort(key=lambda x:(x['candidate_key'],int(x['horizon_days'])))
    return out

def assemble_stage18_from_memory(*, binding_rows: Sequence[Mapping[str, Any]], execution_rows: Sequence[Mapping[str, Any]], expected_rows: Sequence[Mapping[str, Any]], risk_rows: Sequence[Mapping[str, Any]], decision_date: str, construction_path: str, construction_sha256: str, execution_path: str, execution_sha256: str, expected_path: str, expected_sha256: str, risk_path: str, risk_sha256: str) -> list[dict[str, Any]]:
    """Assemble Stage18 directly from validated Stage17 inputs."""
    return assemble_final_historical_decision_rows(binding_rows, _lookup(execution_rows), _lookup(expected_rows), _lookup(risk_rows), decision_date, construction_path, construction_sha256, execution_path, execution_sha256, expected_path, expected_sha256, risk_path, risk_sha256)

def assemble_stage18_from_files(*, binding_path: str | Path, execution_path: str | Path, expected_path: str | Path, risk_path: str | Path, decision_date: str, construction_path: str | Path) -> list[dict[str, Any]]:
    """File-backed compatibility API; loads durable Stage17 rows then delegates."""
    bp, ep, xp, rp, cp = (Path(x).resolve() for x in (binding_path, execution_path, expected_path, risk_path, construction_path))
    return assemble_stage18_from_memory(binding_rows=_load_jsonl(bp), execution_rows=_load_jsonl(ep), expected_rows=_load_jsonl(xp), risk_rows=_load_jsonl(rp), decision_date=decision_date, construction_path=str(cp), construction_sha256=_sha256(cp), execution_path=str(ep), execution_sha256=_sha256(ep), expected_path=str(xp), expected_sha256=_sha256(xp), risk_path=str(rp), risk_sha256=_sha256(rp))
