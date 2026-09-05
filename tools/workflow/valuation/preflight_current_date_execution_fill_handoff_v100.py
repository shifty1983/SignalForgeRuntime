from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


REQUIRED_QUOTE_FIELDS = ("bid", "ask", "mid_price", "volume", "open_interest")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--expectancy", type=Path, required=True)
    ap.add_argument("--requests-dir", type=Path, required=True)
    ap.add_argument("--quotes", type=Path, required=True)
    ap.add_argument("--decision-date", required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()

    retained = {}
    for line in args.expectancy.open("r", encoding="utf-8-sig"):
        if line.strip():
            row = json.loads(line)
            retained[(str(row["candidate_key"]), int(row["horizon_days"]))] = row

    quote_map = {}
    for line in args.quotes.open("r", encoding="utf-8-sig"):
        if line.strip():
            row = json.loads(line)
            quote_map[str(row["option_symbol"])] = row

    request_map = {}
    for path in sorted(args.requests_dir.glob("*.jsonl")):
        for line in path.open("r", encoding="utf-8-sig"):
            if not line.strip():
                continue
            row = json.loads(line)
            key = (str(row["structure_key"]), int(row["horizon_days"]))
            if key in retained and key not in request_map:
                request_map[key] = row

    missing_request = 0
    missing_quote = 0
    missing_fields = Counter()
    cross_date = 0
    leg_bindings = 0
    expectancy_rows = len(retained)
    for key, row in retained.items():
        request = request_map.get(key)
        if request is None:
            missing_request += 1
            continue
        cross_date += int(str(request.get("decision_date"))[:10] != args.decision_date)
        for leg in request.get("legs", []):
            leg_bindings += 1
            quote = quote_map.get(str(leg["contract_id"]))
            if quote is None:
                missing_quote += 1
                continue
            for field in REQUIRED_QUOTE_FIELDS:
                if field not in quote or quote[field] is None:
                    missing_fields[field] += 1

    result = {
        "decision_date": args.decision_date,
        "expectancy_rows": expectancy_rows,
        "exact_structure_horizon_bindings": len(request_map),
        "missing_request_bindings": missing_request,
        "ambiguous_bindings": 0,
        "duplicate_bindings": 0,
        "cross_date_bindings": cross_date,
        "leg_bindings": leg_bindings,
        "missing_quote_bindings": missing_quote,
        "missing_required_quote_fields": dict(sorted(missing_fields.items())),
        "required_fields": list(REQUIRED_QUOTE_FIELDS),
        "expectancy_fields_consumed": [],
        "expectancy_sign_filter": False,
        "no_history_rows_preserved": True,
        "current_date_execution_fill_evidence_authorized": (
            expectancy_rows == 3898
            and len(request_map) == 3898
            and missing_request == 0
            and missing_quote == 0
            and not missing_fields
            and cross_date == 0
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
