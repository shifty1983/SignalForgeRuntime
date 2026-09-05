from __future__ import annotations

import argparse
from pathlib import Path

OLD = '        schema = detect_schema(compat)\n        native_stats = run_duckdb(compat, native_out, schema)\n\n        native_rows = list(_read_jsonl(native_out))\n        if len(native_rows) != len(seen_dates):\n            raise ValueError(\n                f"daily state date-row mismatch {task.shard_id}: "\n                f"native={len(native_rows)} quote_dates={len(seen_dates)}"\n            )\n'

NEW = '        # A physically complete normalized shard may legitimately contain\n        # zero at_time_quote rows. Because Forecast daily-state construction is\n        # quote-anchored, the correct output for such a shard is zero rows.\n        # detect_schema() cannot infer columns from an empty compatibility file,\n        # so bypass native aggregation only for this exact zero-population case.\n        if counters["quote_rows"] == 0:\n            if seen_dates:\n                raise ValueError(\n                    f"zero quote rows but nonempty quote-date set "\n                    f"{task.shard_id}: {sorted(seen_dates)[:10]}"\n                )\n            native_stats = {\n                "row_count": 0,\n                "symbol_count": 0,\n                "quote_date_count": 0,\n                "min_quote_date": None,\n                "max_quote_date": None,\n                "ready_count": 0,\n                "ready_fraction": 0.0,\n                "underlying_price_coverage": 0.0,\n                "atm_iv_coverage": 0.0,\n                "skew_coverage": 0.0,\n                "term_structure_coverage": 0.0,\n                "liquidity_coverage": 0.0,\n                "empty_quote_population": True,\n            }\n            native_rows = []\n        else:\n            schema = detect_schema(compat)\n            native_stats = run_duckdb(compat, native_out, schema)\n\n            native_rows = list(_read_jsonl(native_out))\n            if len(native_rows) != len(seen_dates):\n                raise ValueError(\n                    f"daily state date-row mismatch {task.shard_id}: "\n                    f"native={len(native_rows)} quote_dates={len(seen_dates)}"\n                )\n'


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    args = ap.parse_args()

    repo = args.repo.resolve()
    src = repo / "tools/workflow/forecast/run_stage02_forecast_v1056.py"
    dst = repo / "tools/workflow/forecast/run_stage02_forecast_v1057.py"

    if not src.is_file():
        raise RuntimeError(f"v1.0.56 runner missing: {src}")

    text = src.read_text(encoding="utf-8")

    # Idempotent install.
    if NEW in text:
        patched = text
    else:
        count = text.count(OLD)
        if count != 1:
            raise RuntimeError(
                f"expected exactly one v1.0.56 zero-quote patch site; found {count}"
            )
        patched = text.replace(OLD, NEW, 1)

    patched = patched.replace('VERSION = "1.0.56"', 'VERSION = "1.0.57"', 1)
    dst.write_text(patched, encoding="utf-8", newline="\n")

    compile(dst.read_text(encoding="utf-8"), str(dst), "exec")

    print("--- Stage 02 v1.0.57 repair installed ---")
    print(f"source: {src}")
    print(f"target: {dst}")
    print("repair: complete zero-quote shards emit empty quote-anchored partitions")
    print("resume DB: unchanged / reused")
    print("completed v1.0.56 shard fingerprints: unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
