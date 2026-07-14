from __future__ import annotations

import gzip
import json
from datetime import date
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
OUT = REPO / "artifacts/stage41c_quantconnect_daily_eod_payload_budget_plan"

CANONICAL_ROOT = REPO / "data/canonical/signalforge_pipeline"

OBJECT_STORE_FREE_BYTES = 50 * 1024 * 1024
TARGET_SINGLE_OBJECT_MAX_BYTES = 45 * 1024 * 1024

CANONICAL_FILES = {
    "stage15_candidate_input": CANONICAL_ROOT / "15_leg_selection_candidate_input_term_hpd5/signalforge_v13_v21_primary_execution_qualified_strategy_candidates_term_hpd5.jsonl",
    "stage16_leg_selection": CANONICAL_ROOT / "16_leg_selection/signalforge_historical_strategy_leg_selection_rows.jsonl",
    "stage17_quote_outcomes": CANONICAL_ROOT / "17_quote_outcomes_term_hpd5_exit10/signalforge_historical_strategy_quote_outcome_rows.jsonl",
    "stage18_expectancy": CANONICAL_ROOT / "18_walk_forward_expectancy/signalforge_walk_forward_expectancy_rows.jsonl",
    "stage21_selection": CANONICAL_ROOT / "21_strategy_selection_pruned_core_plus_credit/signalforge_historical_strategy_selection_rows.jsonl",
}

DAILY_PAYLOADS = [
    {
        "name": "underlying_eod_prices",
        "description": "one EOD bar per active universe symbol",
        "recommended_key_template": "signalforge/daily/{YYYYMMDD}/underlying_eod_prices.json.gz",
        "source": "QuantConnect History/AddEquity daily resolution",
        "required": True,
    },
    {
        "name": "option_universe_eod",
        "description": "daily option universe snapshot with contract, strike, expiry, right, IV/Greeks/open interest where available",
        "recommended_key_template": "signalforge/daily/{YYYYMMDD}/option_universe_eod.json.gz",
        "source": "QuantConnect option universe / option chain daily snapshot",
        "required": True,
    },
    {
        "name": "option_quote_eod",
        "description": "EOD or end-of-session bid/ask/last quote snapshot for contracts needed by strategy construction",
        "recommended_key_template": "signalforge/daily/{YYYYMMDD}/option_quote_eod.json.gz",
        "source": "QuantConnect option quote history/exporter",
        "required": True,
    },
    {
        "name": "qc_manifest",
        "description": "metadata: date, symbol count, contract count, schema version, byte sizes, warnings",
        "recommended_key_template": "signalforge/daily/{YYYYMMDD}/manifest.json",
        "source": "daily exporter",
        "required": True,
    },
]


def count_jsonl(path: Path) -> int:
    if not path.exists():
        return 0

    count = 0
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if line.strip():
                count += 1
    return count


def sample_jsonl(path: Path, limit: int = 5000) -> list[dict[str, Any]]:
    rows = []

    if not path.exists():
        return rows

    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()

            if not line:
                continue

            try:
                row = json.loads(line)
            except Exception:
                continue

            if isinstance(row, dict):
                rows.append(row)

            if len(rows) >= limit:
                break

    return rows


def compressed_size_estimate(rows: list[dict[str, Any]], projected_rows: int) -> dict[str, Any]:
    if not rows or projected_rows <= 0:
        return {
            "sample_rows": len(rows),
            "sample_raw_bytes": 0,
            "sample_gzip_bytes": 0,
            "projected_rows": projected_rows,
            "projected_raw_bytes": 0,
            "projected_gzip_bytes": 0,
        }

    sample_text = "".join(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n" for row in rows).encode("utf-8")
    sample_gzip = gzip.compress(sample_text)

    raw_per_row = len(sample_text) / len(rows)
    gzip_per_row = len(sample_gzip) / len(rows)

    return {
        "sample_rows": len(rows),
        "sample_raw_bytes": len(sample_text),
        "sample_gzip_bytes": len(sample_gzip),
        "projected_rows": projected_rows,
        "projected_raw_bytes": int(raw_per_row * projected_rows),
        "projected_gzip_bytes": int(gzip_per_row * projected_rows),
    }


def unique_values(rows: list[dict[str, Any]], keys: list[str]) -> dict[str, int]:
    out = {}

    for key in keys:
        values = set()

        for row in rows:
            value = row.get(key)

            if value not in (None, ""):
                values.add(str(value))

        out[key] = len(values)

    return out


def inspect_canonical_file(name: str, path: Path) -> dict[str, Any]:
    rows = sample_jsonl(path)
    row_count = count_jsonl(path)

    return {
        "name": name,
        "path": path.as_posix(),
        "exists": path.exists(),
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "row_count": row_count,
        "sample_count": len(rows),
        "sample_uniques": unique_values(
            rows,
            [
                "symbol",
                "underlying_symbol",
                "strategy",
                "strategy_name",
                "date",
                "decision_date",
                "quote_date",
            ],
        ),
        "compressed_estimate_full_file": compressed_size_estimate(rows, row_count),
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    canonical_reports = [
        inspect_canonical_file(name, path)
        for name, path in CANONICAL_FILES.items()
    ]

    # Conservative initial projection:
    # Use canonical Stage 16/17 row counts as a proxy for a fully constructed daily opportunity set.
    stage16 = next((row for row in canonical_reports if row["name"] == "stage16_leg_selection"), None)
    stage17 = next((row for row in canonical_reports if row["name"] == "stage17_quote_outcomes"), None)

    projected_candidate_rows = stage16["row_count"] if stage16 else 0
    projected_quote_rows = stage17["row_count"] if stage17 else 0

    budget_plan = {
        "object_store_free_bytes": OBJECT_STORE_FREE_BYTES,
        "target_single_object_max_bytes": TARGET_SINGLE_OBJECT_MAX_BYTES,
        "daily_payloads": DAILY_PAYLOADS,
        "projection_notes": [
            "Canonical Stage 16/17 row counts are historical full-window artifacts, not one-day payloads.",
            "They are used here only as conservative upper-bound references before building the daily QC exporter.",
            "Actual daily Object Store files should be date-sharded and gzip-compressed.",
        ],
        "projected_candidate_rows_reference": projected_candidate_rows,
        "projected_quote_rows_reference": projected_quote_rows,
    }

    required_new_components = [
        {
            "component": "quantconnect_daily_eod_export_algorithm",
            "path": "tools/quantconnect/signalforge_daily_eod_export_algorithm_template.py",
            "purpose": "Run in QC cloud/research/backtest context and write latest EOD price/options snapshots to Object Store.",
        },
        {
            "component": "quantconnect_daily_eod_download_runner",
            "path": "tools/quantconnect/daily_eod_qc_object_store_downloader.py",
            "purpose": "Download the date-sharded Object Store files locally.",
        },
        {
            "component": "local_daily_paper_runner",
            "path": "tools/run_signalforge_daily_paper_pipeline.ps1",
            "purpose": "Merge latest QC files, rebuild behavior/regime/decision artifacts, and emit paper trade tickets.",
        },
    ]

    summary = {
        "adapter_type": "stage41c_quantconnect_daily_eod_payload_budget_planner",
        "artifact_type": "signalforge_stage41c_quantconnect_daily_eod_payload_budget_plan",
        "contract": "stage41c_quantconnect_daily_eod_payload_budget_plan",
        "asof_date": date.today().isoformat(),
        "is_ready": True,
        "closure_state": "quantconnect_daily_eod_payload_budget_planned",
        "budget_plan": budget_plan,
        "canonical_reports": canonical_reports,
        "required_new_components": required_new_components,
        "decision": "use QuantConnect now, but redesign daily pulls as date-sharded compact EOD deltas suitable for manual local paper-trading workflow and future free-tier validation",
        "paths": {
            "summary_path": "artifacts/stage41c_quantconnect_daily_eod_payload_budget_plan/signalforge_stage41c_quantconnect_daily_eod_payload_budget_plan_summary.json",
            "detail_path": "artifacts/stage41c_quantconnect_daily_eod_payload_budget_plan/signalforge_stage41c_quantconnect_daily_eod_payload_budget_plan_detail.json",
        },
    }

    detail = dict(summary)

    (OUT / "signalforge_stage41c_quantconnect_daily_eod_payload_budget_plan_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage41c_quantconnect_daily_eod_payload_budget_plan_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
