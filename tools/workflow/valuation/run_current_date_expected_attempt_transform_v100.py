from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median

from signalforge.engines.portfolio_construction.portfolio_decision_field_transforms_v100 import (
    expected_attempt_pnl_dollars,
)


def canonical(row: dict) -> bytes:
    return (json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("utf-8")


def run(source: Path, output: Path) -> dict:
    rows = []
    values = []
    digest = hashlib.sha256()
    output.parent.mkdir(parents=True, exist_ok=True)
    with source.open("r", encoding="utf-8-sig") as stream, output.open("wb") as target:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            execution = row["execution_fill"]
            structural = execution["structural_execution_prior"]
            dollar_costs = execution.get("execution_cost_dollarization") or {}
            structural_dollars = dollar_costs.get("structural_costs") or {}
            if (
                dollar_costs.get("marketable_quote_cost_status") != "VERIFIED_DOLLARS"
                or structural_dollars.get("status") != "VERIFIED_DOLLARS"
                or execution.get("expected_attempt_cost_status") != "VERIFIED_DOLLARS"
            ):
                value = None
                status = "UNVALUED_EXECUTION_COST_AUTHORITY"
            else:
                value = expected_attempt_pnl_dollars(
                    expected_pnl_dollars=row["objectives"]["expected_pnl"],
                    expected_entry_slippage_dollars=structural_dollars["expected_entry_slippage_dollars"],
                    full_fill_probability=structural["structure_full_fill_probability_independence_prior"],
                    legging_proxy_dollars=structural_dollars["expected_legging_cost_proxy_dollars"],
                )
                status = "ACCEPTED"
            if value is not None and not math.isfinite(value):
                raise ValueError("expected_attempt_pnl_dollars_nonfinite")
            enriched = dict(row)
            enriched["portfolio_decision_fields"] = {
                "status": status,
                "expected_attempt_pnl_dollars": value,
                "expected_attempt_formula": "full_fill_probability * (expected_pnl_dollars - expected_entry_slippage_dollars) - legging_proxy_dollars",
                "unit": "USD",
                "marketable_quote_cost_in_objective": False,
                "historical_expectancy_used": False,
            }
            encoded = canonical(enriched)
            digest.update(encoded)
            target.write(encoded)
            rows.append(enriched)
            if value is not None:
                values.append(value)
    return {
        "input_rows": len(rows),
        "output_rows": len(rows),
        "populated": len(values),
        "unvalued": len(rows) - len(values),
        "missing": len(rows) - len(values),
        "invalid": 0,
        "finite": sum(math.isfinite(v) for v in values),
        "positive": sum(v > 0 for v in values),
        "zero": sum(v == 0 for v in values),
        "negative": sum(v < 0 for v in values),
        "minimum": min(values) if values else None,
        "median": median(values) if values else None,
        "maximum": max(values) if values else None,
        "output_sha256": digest.hexdigest(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--diagnostics", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.source, args.output)
    args.diagnostics.parent.mkdir(parents=True, exist_ok=True)
    args.diagnostics.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
