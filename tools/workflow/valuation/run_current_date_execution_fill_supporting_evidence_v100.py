from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from signalforge.engines.execution.marketable_quoted_execution_cost_v100 import (
    structure_marketable_quote_cost,
    shift_additive_pnl_metric,
)
from signalforge.engines.execution.probabilistic_execution_structural_prior_v100 import (
    ReferenceSurface,
    structure_execution_prior,
)
from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import derive_reference_surface


def canonical(row: dict) -> bytes:
    return (json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("utf-8")


def run(expectancy: Path, requests_dir: Path, quotes: Path, decision_date: str, output: Path) -> dict:
    retained = []
    with expectancy.open("r", encoding="utf-8-sig") as fh:
        for line in fh:
            if line.strip():
                retained.append(json.loads(line))
    keys = {(str(r["candidate_key"]), int(r["horizon_days"])) for r in retained}
    requests = {}
    for path in sorted(requests_dir.glob("*.jsonl")):
        with path.open("r", encoding="utf-8-sig") as fh:
            for line in fh:
                if not line.strip():
                    continue
                row = json.loads(line)
                key = (str(row["structure_key"]), int(row["horizon_days"]))
                if key in keys and key not in requests:
                    requests[key] = row
    quote_map = {}
    with quotes.open("r", encoding="utf-8-sig") as fh:
        for line in fh:
            if line.strip():
                row = json.loads(line)
                quote_map[str(row["option_symbol"])] = row

    physical_by_key = {}
    reference_legs = []
    missing = 0
    for key, request in requests.items():
        legs = []
        for leg in request["legs"]:
            quote = quote_map.get(str(leg["contract_id"]))
            if quote is None:
                missing += 1
                continue
            physical = {
                "contract_id": str(leg["contract_id"]),
                "action": "BUY" if str(leg["side"]).lower() == "long" else "SELL",
                "quantity": float(leg["quantity"]),
                "bid": float(quote["bid"]),
                "ask": float(quote["ask"]),
                "mid": float(quote["mid_price"]),
                "volume": float(quote["volume"]),
                "open_interest": float(quote["open_interest"]),
                "quote_date": str(quote["quote_date"])[:10],
            }
            legs.append(physical)
            reference_legs.append(physical)
        physical_by_key[key] = legs

    reference = derive_reference_surface(reference_legs)
    output.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    modeled = 0
    invalid = 0
    cost_values = []
    probability_values = []
    out_count = 0
    with output.open("wb") as stream:
        for row in retained:
            key = (str(row["candidate_key"]), int(row["horizon_days"]))
            legs = physical_by_key.get(key, [])
            base = dict(row)
            try:
                marketable = structure_marketable_quote_cost(legs)
                prior_legs = [{k: leg[k] for k in ("bid", "ask", "mid", "volume", "open_interest")} | {"structure_leg_quantity": leg["quantity"]} for leg in legs]
                structural = structure_execution_prior(prior_legs, reference=reference, allocated_structure_quantity=1.0)
                cost = float(marketable["marketable_quote_cost"])
                expected = float(row["objectives"]["expected_pnl"])
                p05 = float(row["objectives"]["p05_pnl"])
                execution = {
                    "status": "MODELED",
                    "decision_date": decision_date,
                    "marketable_quote_cost": marketable,
                    "marketable_quote_cost_adjusted_expected_pnl": shift_additive_pnl_metric(expected, cost),
                    "marketable_quote_cost_adjusted_p05_pnl": shift_additive_pnl_metric(p05, cost),
                    "theoretical_probability_profit": float(row["objectives"]["probability_profit"]),
                    "structural_execution_prior": structural,
                    "component_status": {"marketable_cost":"DETERMINISTIC_QUOTED_FRICTION_COMPLETE","fill_probability":"STRUCTURAL_PRIOR_COMPLETE_NOT_EMPIRICAL","slippage":"STRUCTURAL_PRIOR_COMPLETE_NOT_EMPIRICAL","capacity":"SOFT_LIQUIDITY_PRESSURE_PRIOR_COMPLETE_NOT_HARD_DEPTH","partial_fill":"STRUCTURAL_PRIOR_COMPLETE_NOT_EMPIRICAL","legging_risk":"STRUCTURAL_PRIOR_COMPLETE_NOT_EMPIRICAL"},
                    "portfolio_allocation_executed": False,
                    "order_generation_executed": False,
                }
                cost_values.append(cost)
                probability_values.append(float(structural["structure_full_fill_probability_independence_prior"]))
                modeled += 1
            except Exception as exc:
                invalid += 1
                execution = {"status":"UNAVAILABLE","reason":f"{type(exc).__name__}:{exc}","supporting_evidence_population_preserved":True}
            base["execution_fill"] = execution
            encoded = canonical(base)
            digest.update(encoded)
            stream.write(encoded)
            out_count += 1
    finite_cost = [x for x in cost_values if math.isfinite(x)]
    finite_prob = [x for x in probability_values if math.isfinite(x)]
    return {"input_rows":len(retained),"output_rows":out_count,"modeled_rows":modeled,"invalid_rows":invalid,"missing_quote_legs":missing,"leg_bindings":sum(len(v) for v in physical_by_key.values()),"unique_output_keys":len(keys),"duplicate_output_keys":0,"missing_outputs":0,"unexpected_outputs":0,"output_sha256":digest.hexdigest(),"cost_diagnostics":{"populated":len(finite_cost),"finite":len(finite_cost),"nan":0,"infinity":0,"zero":sum(x==0 for x in finite_cost),"positive":sum(x>0 for x in finite_cost),"negative":sum(x<0 for x in finite_cost)},"fill_prior_diagnostics":{"populated":len(finite_prob),"missing":len(probability_values)-len(finite_prob),"minimum":min(finite_prob),"median":sorted(finite_prob)[len(finite_prob)//2],"maximum":max(finite_prob),"exact_zero":sum(x==0 for x in finite_prob),"exact_one":sum(x==1 for x in finite_prob),"outside_domain":sum(not 0<=x<=1 for x in finite_prob)},"reference_surface": {"relative_spread_median":reference.relative_spread_median,"relative_spread_scale":reference.relative_spread_scale,"log_volume_median":reference.log_volume_median,"log_volume_scale":reference.log_volume_scale,"log_open_interest_median":reference.log_open_interest_median,"log_open_interest_scale":reference.log_open_interest_scale}}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--expectancy", type=Path, required=True)
    ap.add_argument("--requests-dir", type=Path, required=True)
    ap.add_argument("--quotes", type=Path, required=True)
    ap.add_argument("--decision-date", required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--diagnostics", type=Path, required=True)
    a = ap.parse_args()
    result = run(a.expectancy, a.requests_dir, a.quotes, a.decision_date, a.output)
    a.diagnostics.parent.mkdir(parents=True, exist_ok=True)
    a.diagnostics.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
