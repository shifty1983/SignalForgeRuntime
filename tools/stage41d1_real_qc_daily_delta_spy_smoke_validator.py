from __future__ import annotations

import gzip
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()

RUN_ID = "20260709_spy_smoke"
INPUT_DIR = REPO / f"data/incoming/quantconnect/daily/{RUN_ID}"
OUT = REPO / "artifacts/stage41d1_real_qc_daily_delta_spy_smoke_validation"
RUNTIME_OUT = OUT / "runtime_output"
IMPORT_SUMMARY = OUT / "signalforge_daily_eod_delta_import_real_spy_smoke_summary.json"

REQUIRED_FILES = [
    "underlying_eod_prices.jsonl.gz",
    "option_universe_eod.jsonl.gz",
    "option_quote_eod.jsonl.gz",
    "manifest.json",
]

MAX_OBJECT_BYTES = 45 * 1024 * 1024


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except Exception:
        return path.as_posix()


def read_jsonl_gz(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    rows = []

    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()

            if not line:
                continue

            value = json.loads(line)

            if isinstance(value, dict):
                rows.append(value)

            if limit is not None and len(rows) >= limit:
                break

    return rows


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []

    if not path.exists():
        return rows

    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()

            if line:
                rows.append(json.loads(line))

    return rows


def non_null_count(rows: list[dict[str, Any]], key: str) -> int:
    return sum(1 for row in rows if row.get(key) not in (None, ""))


def inspect_input_file(file_name: str) -> dict[str, Any]:
    path = INPUT_DIR / file_name

    report = {
        "file_name": file_name,
        "path": rel(path),
        "exists": path.exists(),
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "under_target_single_object_size": path.exists() and path.stat().st_size < MAX_OBJECT_BYTES,
        "row_count": None,
        "sample_row": None,
        "error": None,
    }

    if not path.exists():
        return report

    try:
        if file_name.endswith(".jsonl.gz"):
            rows = read_jsonl_gz(path)
            report["row_count"] = len(rows)
            report["sample_row"] = rows[0] if rows else None
        elif file_name.endswith(".json"):
            value = json.loads(path.read_text(encoding="utf-8"))
            report["row_count"] = None
            report["sample_row"] = value
    except Exception as exc:
        report["error"] = repr(exc)

    return report


def run_importer() -> dict[str, Any]:
    OUT.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "tools/quantconnect/signalforge_daily_eod_delta_importer.py",
        "--input-dir",
        str(INPUT_DIR),
        "--output-root",
        str(RUNTIME_OUT),
        "--summary-path",
        str(IMPORT_SUMMARY),
    ]

    result = subprocess.run(
        cmd,
        cwd=str(REPO),
        text=True,
        capture_output=True,
        timeout=120,
    )

    return {
        "cmd": cmd,
        "returncode": result.returncode,
        "stdout_head": result.stdout[:4000],
        "stderr_head": result.stderr[:4000],
        "summary_exists": IMPORT_SUMMARY.exists(),
        "summary": json.loads(IMPORT_SUMMARY.read_text(encoding="utf-8")) if IMPORT_SUMMARY.exists() else None,
    }


def inspect_runtime_outputs() -> list[dict[str, Any]]:
    targets = [
        RUNTIME_OUT / "market_prices/signalforge_market_price_history.jsonl",
        RUNTIME_OUT / "options/option_universe_eod.jsonl",
        RUNTIME_OUT / "option_quotes/option_quote_snapshot.jsonl",
    ]

    reports = []

    for path in targets:
        rows = read_jsonl(path)

        reports.append({
            "path": rel(path),
            "exists": path.exists(),
            "row_count": len(rows),
            "sample_row": rows[0] if rows else None,
        })

    return reports


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    input_reports = [inspect_input_file(name) for name in REQUIRED_FILES]

    blockers = []

    for report in input_reports:
        if not report["exists"]:
            blockers.append(f"missing_input_file:{report['file_name']}")
        elif report.get("error"):
            blockers.append(f"input_file_read_error:{report['file_name']}:{report['error']}")
        elif report["file_name"].endswith(".jsonl.gz") and not report.get("row_count"):
            blockers.append(f"input_file_empty:{report['file_name']}")
        elif not report["under_target_single_object_size"]:
            blockers.append(f"input_file_exceeds_target_single_object_size:{report['file_name']}")

    importer_report = None
    runtime_reports = []

    if not blockers:
        importer_report = run_importer()

        if importer_report["returncode"] != 0:
            blockers.append("importer_failed")

        runtime_reports = inspect_runtime_outputs()

        for report in runtime_reports:
            if not report["exists"] or report["row_count"] <= 0:
                blockers.append(f"runtime_output_missing_or_empty:{report['path']}")

    quote_rows = []
    quote_path = INPUT_DIR / "option_quote_eod.jsonl.gz"

    if quote_path.exists():
        try:
            quote_rows = read_jsonl_gz(quote_path)
        except Exception:
            quote_rows = []

    quote_coverage = {
        "row_count": len(quote_rows),
        "bid_count": non_null_count(quote_rows, "bid"),
        "ask_count": non_null_count(quote_rows, "ask"),
        "last_count": non_null_count(quote_rows, "last"),
        "open_interest_count": non_null_count(quote_rows, "open_interest"),
        "iv_count": non_null_count(quote_rows, "implied_volatility"),
        "delta_count": non_null_count(quote_rows, "delta"),
    }

    warnings = []

    if quote_coverage["row_count"] > 0 and quote_coverage["bid_count"] == 0 and quote_coverage["ask_count"] == 0:
        warnings.append("quote_rows_present_but_bid_ask_missing")

    if quote_coverage["row_count"] > 0 and quote_coverage["iv_count"] == 0:
        warnings.append("quote_rows_present_but_iv_missing")

    summary = {
        "adapter_type": "stage41d1_real_qc_daily_delta_spy_smoke_validator",
        "artifact_type": "signalforge_stage41d1_real_qc_daily_delta_spy_smoke_validation",
        "contract": "stage41d1_real_qc_daily_delta_spy_smoke_validation",
        "run_id": RUN_ID,
        "input_dir": rel(INPUT_DIR),
        "is_ready": len(blockers) == 0,
        "closure_state": "real_qc_spy_smoke_import_validated" if len(blockers) == 0 else "real_qc_spy_smoke_import_blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "input_reports": input_reports,
        "quote_coverage": quote_coverage,
        "importer_report": importer_report,
        "runtime_output_reports": runtime_reports,
        "paths": {
            "summary_path": "artifacts/stage41d1_real_qc_daily_delta_spy_smoke_validation/signalforge_stage41d1_real_qc_daily_delta_spy_smoke_validation_summary.json",
            "detail_path": "artifacts/stage41d1_real_qc_daily_delta_spy_smoke_validation/signalforge_stage41d1_real_qc_daily_delta_spy_smoke_validation_detail.json",
        },
    }

    detail = dict(summary)

    (OUT / "signalforge_stage41d1_real_qc_daily_delta_spy_smoke_validation_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage41d1_real_qc_daily_delta_spy_smoke_validation_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
