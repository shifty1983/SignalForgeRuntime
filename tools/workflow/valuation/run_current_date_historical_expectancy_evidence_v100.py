from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from signalforge.runtime.historical_replay.single_date_historical_expectancy_adapter_v100 import build_annotations


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--decision-date", required=True)
    ap.add_argument("--pareto", type=Path, required=True)
    ap.add_argument("--outcomes", type=Path, required=True)
    ap.add_argument("--mapping", type=Path, required=True)
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--diagnostics", type=Path, required=True)
    args = ap.parse_args()
    rows, diagnostics = build_annotations(
        decision_date=args.decision_date,
        pareto_path=args.pareto,
        outcome_path=args.outcomes,
        mapping_path=args.mapping,
        accepted_terminal_snapshot_path=args.snapshot,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with args.output.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            encoded = (json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("utf-8")
            digest.update(encoded)
            stream.write(encoded.decode("utf-8"))
    diagnostics = dict(diagnostics)
    diagnostics.update({
        "decision_date": args.decision_date,
        "output_row_count": len(rows),
        "output_sha256": digest.hexdigest(),
        "expectancy_sign_filtering": False,
        "ranking_executed": False,
        "selection_executed": False,
        "current_date_outcomes_consumed": 0,
        "post_decision_outcomes_consumed": 0,
    })
    args.diagnostics.write_text(json.dumps(diagnostics, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(diagnostics, sort_keys=True))


if __name__ == "__main__":
    main()
