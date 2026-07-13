from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from signalforge.engines.options_behavior.option_behavior_state import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_signalforge_option_behavior_state,
    read_jsonl,
)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, default=str) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build historical or current SignalForge option-behavior state from "
            "canonical contract-level option rows."
        )
    )
    parser.add_argument("--option-contract-rows", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument(
        "--mode",
        choices=(HISTORICAL_REPLAY_MODE, CURRENT_DECISION_MODE),
        default=HISTORICAL_REPLAY_MODE,
    )
    parser.add_argument(
        "--decision-date",
        default=None,
        help="Exact YYYY-MM-DD date required for a specific current decision. No prior-date carry-forward is performed.",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    artifact = build_signalforge_option_behavior_state(
        read_jsonl(args.option_contract_rows),
        mode=args.mode,
        decision_date=args.decision_date,
    )

    rows_path = output_dir / "signalforge_option_behavior_state_rows.jsonl"
    summary_path = output_dir / "signalforge_option_behavior_state_summary.json"
    artifact_path = output_dir / "signalforge_option_behavior_state.json"

    _write_jsonl(rows_path, list(artifact["option_behavior_items"]))

    summary = {
        key: value
        for key, value in artifact.items()
        if key not in {"option_behavior_items", "options_behavior_items"}
    }
    summary["paths"] = {
        "rows": str(rows_path),
        "summary": str(summary_path),
        "artifact": str(artifact_path),
    }

    artifact_path.write_text(
        json.dumps(artifact, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0 if artifact.get("is_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
