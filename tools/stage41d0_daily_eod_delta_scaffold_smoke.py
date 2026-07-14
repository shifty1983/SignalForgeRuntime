from __future__ import annotations

import gzip
import json
import py_compile
import subprocess
import sys
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
OUT = REPO / "artifacts/stage41d0_daily_eod_delta_scaffold_smoke"

RUN_DATE = "20260709"
INPUT_DIR = OUT / "incoming" / RUN_DATE
RUNTIME_OUT = OUT / "runtime_output"
IMPORT_SUMMARY = OUT / "signalforge_daily_eod_delta_import_smoke_summary.json"

GENERATED_COMPONENTS = {
    "qc_delta_export_template": REPO / "tools/quantconnect/signalforge_daily_eod_delta_export_algorithm_template.py",
    "local_delta_importer": REPO / "tools/quantconnect/signalforge_daily_eod_delta_importer.py",
    "manual_refresh_runner": REPO / "tools/run_signalforge_daily_data_refresh.ps1",
}

LEGACY_PLACEHOLDER_EXPORTER = REPO / "tools/quantconnect/signalforge_daily_eod_export_algorithm_template.py"


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except Exception:
        return path.as_posix()


def write_jsonl_gz(path: Path, rows: list[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)

    payload = "".join(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n" for row in rows)
    encoded = payload.encode("utf-8")

    with gzip.open(path, "wb") as handle:
        handle.write(encoded)

    return path.stat().st_size


def count_jsonl(path: Path) -> int:
    if not path.exists():
        return 0

    count = 0

    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if line.strip():
                count += 1

    return count


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []

    rows = []

    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

    return rows


def compile_python(path: Path) -> dict[str, Any]:
    report = {
        "path": rel(path),
        "exists": path.exists(),
        "compile_ok": None,
        "compile_error": None,
    }

    if not path.exists():
        return report

    try:
        py_compile.compile(str(path), doraise=True)
        report["compile_ok"] = True
    except Exception as exc:
        report["compile_ok"] = False
        report["compile_error"] = repr(exc)

    return report


def create_synthetic_delta() -> dict[str, Any]:
    INPUT_DIR.mkdir(parents=True, exist_ok=True)

    underlying_rows = [
        {
            "date": "2026-07-09",
            "symbol": "SPY",
            "open": 620.0,
            "high": 625.0,
            "low": 618.0,
            "close": 623.5,
            "volume": 75000000,
            "source": "synthetic_stage41d0",
        }
    ]

    option_universe_rows = [
        {
            "date": "2026-07-09",
            "underlying_symbol": "SPY",
            "contract_symbol": "SPY 20260717 C 625",
            "expiration": "2026-07-17",
            "strike": 625.0,
            "right": "Call",
            "source": "synthetic_stage41d0",
        },
        {
            "date": "2026-07-09",
            "underlying_symbol": "SPY",
            "contract_symbol": "SPY 20260717 P 620",
            "expiration": "2026-07-17",
            "strike": 620.0,
            "right": "Put",
            "source": "synthetic_stage41d0",
        },
    ]

    option_quote_rows = [
        {
            "date": "2026-07-09",
            "underlying_symbol": "SPY",
            "contract_symbol": "SPY 20260717 C 625",
            "expiration": "2026-07-17",
            "strike": 625.0,
            "right": "Call",
            "bid": 4.10,
            "ask": 4.35,
            "last": 4.22,
            "volume": 12000,
            "open_interest": 55000,
            "implied_volatility": 0.18,
            "delta": 0.47,
            "gamma": 0.04,
            "theta": -0.18,
            "vega": 0.21,
            "source": "synthetic_stage41d0",
        },
        {
            "date": "2026-07-09",
            "underlying_symbol": "SPY",
            "contract_symbol": "SPY 20260717 P 620",
            "expiration": "2026-07-17",
            "strike": 620.0,
            "right": "Put",
            "bid": 3.75,
            "ask": 3.95,
            "last": 3.86,
            "volume": 9000,
            "open_interest": 42000,
            "implied_volatility": 0.19,
            "delta": -0.42,
            "gamma": 0.04,
            "theta": -0.17,
            "vega": 0.20,
            "source": "synthetic_stage41d0",
        },
    ]

    sizes = {
        "underlying_eod_prices.jsonl.gz": write_jsonl_gz(INPUT_DIR / "underlying_eod_prices.jsonl.gz", underlying_rows),
        "option_universe_eod.jsonl.gz": write_jsonl_gz(INPUT_DIR / "option_universe_eod.jsonl.gz", option_universe_rows),
        "option_quote_eod.jsonl.gz": write_jsonl_gz(INPUT_DIR / "option_quote_eod.jsonl.gz", option_quote_rows),
    }

    manifest = {
        "artifact_type": "signalforge_quantconnect_daily_eod_delta_manifest",
        "export_date": "2026-07-09",
        "symbol_count": 1,
        "underlying_eod_price_row_count": len(underlying_rows),
        "option_universe_row_count": len(option_universe_rows),
        "option_quote_row_count": len(option_quote_rows),
        "object_store_base_key": "signalforge/daily/20260709",
        "warnings": [],
        "synthetic_smoke_test": True,
    }

    (INPUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")

    return {
        "input_dir": rel(INPUT_DIR),
        "gzip_sizes": sizes,
        "manifest": manifest,
    }


def run_importer() -> dict[str, Any]:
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
        timeout=30,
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

    component_reports = {
        name: {
            "path": rel(path),
            "exists": path.exists(),
            "size_bytes": path.stat().st_size if path.exists() else None,
        }
        for name, path in GENERATED_COMPONENTS.items()
    }

    compile_reports = {
        name: compile_python(path)
        for name, path in GENERATED_COMPONENTS.items()
        if path.suffix == ".py"
    }

    synthetic_delta = create_synthetic_delta()
    importer_report = run_importer()
    runtime_reports = inspect_runtime_outputs()

    blockers = []

    for name, report in component_reports.items():
        if not report["exists"]:
            blockers.append(f"missing_generated_component:{name}:{report['path']}")

    for name, report in compile_reports.items():
        if report["compile_ok"] is not True:
            blockers.append(f"compile_failed:{name}:{report['compile_error']}")

    if importer_report["returncode"] != 0:
        blockers.append("local_delta_importer_failed")

    for report in runtime_reports:
        if not report["exists"] or report["row_count"] <= 0:
            blockers.append(f"runtime_output_missing_or_empty:{report['path']}")

    naming_reconciliation = {
        "chosen_exporter_template": rel(GENERATED_COMPONENTS["qc_delta_export_template"]),
        "older_budget_placeholder_path": rel(LEGACY_PLACEHOLDER_EXPORTER),
        "older_budget_placeholder_exists": LEGACY_PLACEHOLDER_EXPORTER.exists(),
        "resolution": "use daily_eod_delta exporter naming going forward",
    }

    summary = {
        "adapter_type": "stage41d0_daily_eod_delta_scaffold_smoke_runner",
        "artifact_type": "signalforge_stage41d0_daily_eod_delta_scaffold_smoke",
        "contract": "stage41d0_daily_eod_delta_scaffold_smoke",
        "is_ready": len(blockers) == 0,
        "closure_state": "daily_eod_delta_scaffold_smoke_passed" if len(blockers) == 0 else "daily_eod_delta_scaffold_smoke_blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "component_reports": component_reports,
        "compile_reports": compile_reports,
        "synthetic_delta": synthetic_delta,
        "importer_report": importer_report,
        "runtime_output_reports": runtime_reports,
        "naming_reconciliation": naming_reconciliation,
        "paths": {
            "summary_path": "artifacts/stage41d0_daily_eod_delta_scaffold_smoke/signalforge_stage41d0_daily_eod_delta_scaffold_smoke_summary.json",
            "detail_path": "artifacts/stage41d0_daily_eod_delta_scaffold_smoke/signalforge_stage41d0_daily_eod_delta_scaffold_smoke_detail.json",
        },
    }

    detail = dict(summary)

    (OUT / "signalforge_stage41d0_daily_eod_delta_scaffold_smoke_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage41d0_daily_eod_delta_scaffold_smoke_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
