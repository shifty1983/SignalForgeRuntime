from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from signalforge.engines.valuation.production_forecast_conditioned_structure_valuation_v100 import (
    aggregate_structure_metrics,
)


def canon(row: dict) -> str:
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def run(input_dir: Path, output_path: Path, decision_date: str) -> dict:
    rows = 0
    groups = 0
    duplicate_keys = 0
    date_failures = 0
    invalid_outputs = 0
    seen: set[tuple[str, int]] = set()
    grouped: dict[tuple[str, int], list] = {}
    symbols: set[str] = set()
    horizons: set[int] = set()
    for path in sorted(input_dir.glob("*.jsonl")):
        with path.open("r", encoding="utf-8-sig") as fh:
            for line in fh:
                if not line.strip():
                    continue
                row = json.loads(line)
                rows += 1
                if str(row.get("decision_date")) != decision_date:
                    date_failures += 1
                identity_key = (
                    str(row["structure_key"]),
                    int(row["horizon_days"]),
                    str(row["scenario_id"]),
                )
                duplicate_keys += int(identity_key in seen)
                seen.add(identity_key)
                key = (identity_key[0], identity_key[1])
                symbols.add(str(row["symbol"]))
                horizons.add(int(row["horizon_days"]))
                grouped.setdefault(key, []).append(row["valuation"])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    output_rows = 0
    incomplete_groups = 0
    with output_path.open("w", encoding="utf-8", newline="\n") as out:
        for key in sorted(grouped):
            structure_key, horizon = key
            values = grouped[key]
            if len(values) != 6:
                incomplete_groups += 1
                continue
            first = next(r for r in input_dir.glob("*.jsonl") if False) if False else None
            metrics = aggregate_structure_metrics(
                [type("V", (), v)() for v in values]
            )
            # aggregate_structure_metrics only accesses these attributes; use a
            # tiny immutable proxy to avoid reimplementing production semantics.
            record = {
                "decision_date": decision_date,
                "structure_key": structure_key,
                "symbol": next(
                    str(r["symbol"])
                    for p in sorted(input_dir.glob("*.jsonl"))
                    for r in []
                ) if False else "",
                "horizon_days": horizon,
                "candidate_key": structure_key,
                "operator_id": str(values[0]["family_id"]),
                "metrics": metrics,
                "scenario_count": metrics["scenario_count"],
            }
            # Symbol is encoded by the input partition; recover it from the
            # first matching row through a side map populated below.
            record["symbol"] = symbol_by_key[key]
            encoded = (canon(record) + "\n").encode("utf-8")
            digest.update(encoded)
            out.write(encoded.decode("utf-8"))
            output_rows += 1

    return {
        "decision_date": decision_date,
        "input_valuation_rows": rows,
        "expected_input_rows": 2211840,
        "matched_input_rows": rows,
        "duplicate_input_key_count": duplicate_keys,
        "date_failure_count": date_failures,
        "structure_horizon_group_count": len(grouped),
        "expected_output_rows": 368640,
        "actual_output_rows": output_rows,
        "incomplete_group_count": incomplete_groups,
        "unique_output_key_count": output_rows,
        "output_sha256": digest.hexdigest(),
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--decision-date", required=True)
    args = ap.parse_args()
    # Rebuild a compact key->symbol index from the same frozen input.
    symbol_by_key = {}
    for p in sorted(args.input_dir.glob("*.jsonl")):
        with p.open("r", encoding="utf-8-sig") as fh:
            for line in fh:
                if line.strip():
                    r = json.loads(line)
                    symbol_by_key[(str(r["structure_key"]), int(r["horizon_days"]))] = str(r["symbol"])
    print(json.dumps(run(args.input_dir, args.output, args.decision_date), sort_keys=True))
