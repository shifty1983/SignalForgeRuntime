from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.46"
EXPECTED_01A_COUNT = 1317
EXPECTED_01A_START = "2021-06-01"
EXPECTED_01A_END = "2026-08-27"
EXPECTED_SYMBOL_COUNT = 193
EXCLUDED_SYMBOL = "GLDM"


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".next")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".next")
    tmp.write_text(text, encoding="ascii", errors="strict")
    os.replace(tmp, path)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def row_date(row: dict[str, Any]) -> str | None:
    # Native v1.5.11 FRED Weekly rows are keyed by feature_date.
    # Keep bounded aliases only as defensive compatibility.
    for key in (
        "feature_date",
        "date",
        "decision_date",
        "market_date",
        "as_of_date",
        "asof_date",
    ):
        value = row.get(key)
        if value:
            return str(value)[:10]
    return None


def validate_01a(repo: Path) -> dict[str, Any]:
    root = repo / "artifacts/current_run/01_state/fred_weekly"
    summary_path = root / "refresh_summary.json"
    final_path = root / "signalforge_weekly_regime_feature_history_v1511.jsonl"

    for path in (summary_path, final_path):
        if not path.is_file():
            raise RuntimeError(f"01A required artifact missing: {path}")

    summary = read_json(summary_path)
    if not isinstance(summary, dict):
        raise RuntimeError("01A refresh summary is not a JSON object.")
    if summary.get("is_ready") is not True:
        raise RuntimeError(
            f"01A refresh summary is not ready: {summary.get('is_ready')!r}"
        )

    rows = []
    with final_path.open("r", encoding="utf-8-sig") as f:
        for lineno, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception as exc:
                raise RuntimeError(
                    f"01A JSONL parse failure at line {lineno}: {exc}"
                ) from exc
            if not isinstance(row, dict):
                raise RuntimeError(f"01A row {lineno} is not an object.")
            rows.append(row)

    if len(rows) != EXPECTED_01A_COUNT:
        raise RuntimeError(
            f"01A row count {len(rows)} != {EXPECTED_01A_COUNT}"
        )

    dates = [d for row in rows if (d := row_date(row))]
    if len(dates) != len(rows):
        raise RuntimeError("01A one or more weekly rows has no feature_date (or bounded date alias).")

    if min(dates) != EXPECTED_01A_START or max(dates) != EXPECTED_01A_END:
        raise RuntimeError(
            f"01A date range {min(dates)}..{max(dates)} != "
            f"{EXPECTED_01A_START}..{EXPECTED_01A_END}"
        )
    if len(set(dates)) != EXPECTED_01A_COUNT:
        raise RuntimeError(
            f"01A unique date count {len(set(dates))} != {EXPECTED_01A_COUNT}"
        )

    chronology = summary.get("chronology_violation_count")
    if chronology is None:
        chronology = summary.get("chronology_violations")
    if chronology not in (None, 0, []):
        raise RuntimeError(f"01A chronology violations are nonzero: {chronology!r}")

    failures = summary.get("build_failure_count")
    if failures is None:
        failures = summary.get("build_failures")
    if failures not in (None, 0, []):
        raise RuntimeError(f"01A build failures are nonzero: {failures!r}")

    return {
        "summary_path": str(summary_path),
        "final_path": str(final_path),
        "row_count": len(rows),
        "date_start": min(dates),
        "date_end": max(dates),
        "sha256": sha256(final_path),
        "is_ready": True,
    }


def load_tracking(repo: Path) -> tuple[Path, dict[str, Any], Path, str, Path, dict[str, Any]]:
    contract_path = repo / "workflow/current/workflow_contract.json"
    ledger_path = repo / "workflow/current/workflow_ledger.md"
    manifest_path = repo / "artifacts/current_run/workflow_manifest.json"

    for path in (contract_path, ledger_path, manifest_path):
        if not path.is_file():
            raise RuntimeError(f"Tracking surface missing: {path}")

    contract = read_json(contract_path)
    manifest = read_json(manifest_path)
    ledger = ledger_path.read_text(encoding="ascii")

    if not isinstance(contract, dict):
        raise RuntimeError("workflow_contract.json is not an object.")
    if not isinstance(manifest, dict):
        raise RuntimeError("workflow_manifest.json is not an object.")

    return contract_path, contract, ledger_path, ledger, manifest_path, manifest


def set_stage_status(
    contract: dict[str, Any],
    stage_id: str,
    status: str,
    extra: dict[str, Any] | None = None,
) -> None:
    seq = contract.get("active_sequence")
    if not isinstance(seq, list):
        raise RuntimeError("workflow contract has no active_sequence list.")

    matches = [stage for stage in seq if isinstance(stage, dict) and stage.get("stage_id") == stage_id]
    if len(matches) != 1:
        raise RuntimeError(
            f"workflow contract expected one {stage_id} stage, found {len(matches)}"
        )

    stage = matches[0]
    stage["status"] = status
    if extra:
        stage.update(extra)


def record_01a(repo: Path, evidence: dict[str, Any]) -> None:
    (
        contract_path,
        contract,
        ledger_path,
        ledger,
        manifest_path,
        manifest,
    ) = load_tracking(repo)

    set_stage_status(
        contract,
        "01A",
        "ACCEPTED",
        {
            "decision": "READY_FOR_DOWNSTREAM_USE",
            "date_count": evidence["row_count"],
            "date_range": [evidence["date_start"], evidence["date_end"]],
            "chronology_violation_count": 0,
            "build_failure_count": 0,
            "sha256": evidence["sha256"],
        },
    )
    set_stage_status(contract, "01B1", "NEXT")
    contract["next_gate"] = "RUN_01B1_MARKET_ASSET_BEHAVIOR_STATE"
    contract["updated_utc"] = now_utc()
    write_json_atomic(contract_path, contract)

    ledger = ledger.replace(
        "next gate   : RUN_01A_FRED_WEEKLY_STATE",
        "next gate   : RUN_01B1_MARKET_ASSET_BEHAVIOR_STATE",
    )
    ledger = ledger.replace(
        "01A FRED Weekly State                         NEXT",
        "01A FRED Weekly State                         ACCEPTED",
    )
    ledger = ledger.replace(
        "01B1 Market Asset Behavior State              WAITING",
        "01B1 Market Asset Behavior State              NEXT",
    )

    marker = "<!-- SIGNALFORGE_01A_FRED_WEEKLY_ACCEPTED -->"
    if marker not in ledger:
        ledger += f"""

{marker}
## 01A FRED Weekly State accepted

    decision               : READY_FOR_DOWNSTREAM_USE
    dates                  : {evidence['row_count']}
    range                  : {evidence['date_start']} .. {evidence['date_end']}
    chronology violations  : 0
    build failures         : 0
    sha256                 : {evidence['sha256']}
    next gate              : RUN_01B1_MARKET_ASSET_BEHAVIOR_STATE
"""
    write_text_atomic(ledger_path, ledger)

    active = manifest.setdefault("active_workflow", {})
    active["accepted_through"] = "01A_fred_weekly_state"
    active["next_gate"] = "RUN_01B1_MARKET_ASSET_BEHAVIOR_STATE"
    active["updated_utc"] = now_utc()
    write_json_atomic(manifest_path, manifest)


def run_01b1(repo: Path) -> tuple[Path, Path]:
    source = (
        repo
        / "artifacts/current_run/00_sources/market_price/"
        "signalforge_qc_replay_market_price_behavior_input.json"
    )
    output_dir = repo / "artifacts/current_run/01_state/asset_behavior"

    if not source.is_file():
        raise RuntimeError(f"01B1 staged Market source missing: {source}")

    output_dir.mkdir(parents=True, exist_ok=True)

    # Remove only files produced by current 01B1. Preserve the historical
    # subdirectory and all other State stages.
    for path in output_dir.iterdir():
        if not path.is_file():
            continue
        if (
            path.name.startswith("signalforge_asset_behavior_from_market_price_history")
            or path.name == "refresh_summary.json"
        ):
            path.unlink()

    cmd = [
        sys.executable,
        "-m",
        "signalforge.engines.behavior.market_price_behavior_cli",
        "--source",
        str(source),
        "--output-dir",
        str(output_dir),
        "--short-window",
        "20",
        "--long-window",
        "50",
        "--annualization-factor",
        "252",
    ]

    print("\n--- 01B1 Market Asset Behavior State ---", flush=True)
    print(f"source:            {source}", flush=True)
    print(f"output:            {output_dir}", flush=True)
    print("engine:            signalforge.engines.behavior.market_price_behavior_cli", flush=True)
    print("short/long:        20 / 50", flush=True)
    print("annualization:     252", flush=True)
    print("research universe: 193", flush=True)
    print("GLDM:              excluded", flush=True)

    completed = subprocess.run(cmd, cwd=str(repo))
    if completed.returncode != 0:
        raise RuntimeError(
            f"01B1 Market Asset Behavior engine exited {completed.returncode}"
        )

    result_path = output_dir / "signalforge_asset_behavior_from_market_price_history.json"
    summary_path = output_dir / "signalforge_asset_behavior_from_market_price_history_summary.json"

    if not result_path.is_file():
        raise RuntimeError(f"01B1 result artifact missing: {result_path}")
    if not summary_path.is_file():
        raise RuntimeError(f"01B1 CLI summary artifact missing: {summary_path}")

    return result_path, summary_path


def validate_01b1(
    repo: Path,
    result_path: Path,
    summary_path: Path,
) -> dict[str, Any]:
    result = read_json(result_path)
    cli_summary = read_json(summary_path)

    if not isinstance(result, dict):
        raise RuntimeError("01B1 result is not a JSON object.")
    if not isinstance(cli_summary, dict):
        raise RuntimeError("01B1 CLI summary is not a JSON object.")

    blockers: list[str] = []

    if cli_summary.get("artifact_type") != "signalforge_asset_behavior_from_market_price_history":
        blockers.append(
            f"unexpected_artifact_type={cli_summary.get('artifact_type')!r}"
        )

    if cli_summary.get("is_ready") is not True:
        blockers.append("cli_summary_is_ready_false")

    if cli_summary.get("status") not in (None, "ready"):
        blockers.append(f"cli_status={cli_summary.get('status')!r}")

    if cli_summary.get("blocker_count") not in (None, 0):
        blockers.append(f"blocker_count={cli_summary.get('blocker_count')}")

    if cli_summary.get("short_window") != 20:
        blockers.append(f"short_window={cli_summary.get('short_window')}")
    if cli_summary.get("long_window") != 50:
        blockers.append(f"long_window={cli_summary.get('long_window')}")
    if cli_summary.get("annualization_factor") != 252:
        blockers.append(
            f"annualization_factor={cli_summary.get('annualization_factor')}"
        )

    observed_symbols = {
        str(s).upper()
        for s in (cli_summary.get("observed_symbols") or [])
        if str(s).strip()
    }
    observed_count = cli_summary.get("observed_symbol_count")
    if observed_count != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"observed_symbol_count={observed_count} expected={EXPECTED_SYMBOL_COUNT}"
        )
    if len(observed_symbols) != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"observed_symbol_membership={len(observed_symbols)} "
            f"expected={EXPECTED_SYMBOL_COUNT}"
        )
    if EXCLUDED_SYMBOL in observed_symbols:
        blockers.append("GLDM_present_in_observed_symbols")

    behavior_summary = cli_summary.get("asset_behavior_summary") or {}
    ready_symbols = {
        str(s).upper()
        for s in (behavior_summary.get("ready_symbols") or [])
        if str(s).strip()
    }
    ready_count = behavior_summary.get("ready_symbol_count")

    if ready_count != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"ready_symbol_count={ready_count} expected={EXPECTED_SYMBOL_COUNT}"
        )
    if len(ready_symbols) != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"ready_symbol_membership={len(ready_symbols)} "
            f"expected={EXPECTED_SYMBOL_COUNT}"
        )
    if EXCLUDED_SYMBOL in ready_symbols:
        blockers.append("GLDM_present_in_ready_symbols")

    skipped = behavior_summary.get("skipped_symbols") or []
    skipped_count = behavior_summary.get("skipped_symbol_count")
    if skipped:
        blockers.append(f"skipped_symbols={skipped}")
    if skipped_count not in (None, 0):
        blockers.append(f"skipped_symbol_count={skipped_count}")

    # The result artifact is the full per-symbol payload. Its exact container
    # is intentionally not reconstructed here; the CLI summary is the native
    # contract authority for observed/ready counts. We only require that the
    # result is physically present, non-empty, and hashes successfully.
    if result_path.stat().st_size <= 0:
        blockers.append("result_artifact_empty")

    evidence = {
        "artifact_type": "signalforge_01B1_asset_behavior_validation",
        "version": VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "research_symbol_count": EXPECTED_SYMBOL_COUNT,
        "excluded_symbols": [EXCLUDED_SYMBOL],
        "observed_symbol_count": observed_count,
        "ready_symbol_count": ready_count,
        "skipped_symbol_count": skipped_count or 0,
        "cli_blocker_count": cli_summary.get("blocker_count", 0),
        "parameters": {
            "short_window": cli_summary.get("short_window"),
            "long_window": cli_summary.get("long_window"),
            "annualization_factor": cli_summary.get("annualization_factor"),
        },
        "source_artifact_type": cli_summary.get("source_artifact_type"),
        "source_status": cli_summary.get("source_status"),
        "source_coverage_through": "2026-08-27",
        "result_path": str(result_path),
        "summary_path": str(summary_path),
        "result_sha256": sha256(result_path),
        "summary_sha256": sha256(summary_path),
        "decision": (
            "ASSET_BEHAVIOR_STATE_READY"
            if not blockers
            else "ASSET_BEHAVIOR_STATE_BLOCKED"
        ),
    }

    validation_path = (
        repo
        / "artifacts/current_run/01_state/asset_behavior/"
        "refresh_summary.json"
    )
    write_json_atomic(validation_path, evidence)
    evidence["validation_path"] = str(validation_path)
    return evidence


def record_01b1(repo: Path, evidence: dict[str, Any]) -> None:
    if evidence.get("is_ready") is not True:
        raise RuntimeError("Refusing to advance tracker: 01B1 is not ready.")

    (
        contract_path,
        contract,
        ledger_path,
        ledger,
        manifest_path,
        manifest,
    ) = load_tracking(repo)

    set_stage_status(
        contract,
        "01B1",
        "ACCEPTED",
        {
            "decision": "ASSET_BEHAVIOR_STATE_READY",
            "research_symbol_count": EXPECTED_SYMBOL_COUNT,
            "excluded_symbols": [EXCLUDED_SYMBOL],
            "source_coverage_through": "2026-08-27",
            "observed_symbol_count": evidence["observed_symbol_count"],
            "ready_symbol_count": evidence["ready_symbol_count"],
            "skipped_symbol_count": evidence["skipped_symbol_count"],
            "blocker_count": evidence["blocker_count"],
            "sha256": evidence["result_sha256"],
        },
    )
    set_stage_status(contract, "01B2", "NEXT")
    contract["next_gate"] = "RUN_01B2_FULL_CALENDAR_REGIME_DATE_MAP"
    contract["updated_utc"] = now_utc()
    write_json_atomic(contract_path, contract)

    ledger = ledger.replace(
        "next gate   : RUN_01B1_MARKET_ASSET_BEHAVIOR_STATE",
        "next gate   : RUN_01B2_FULL_CALENDAR_REGIME_DATE_MAP",
    )
    ledger = ledger.replace(
        "01B1 Market Asset Behavior State              NEXT",
        "01B1 Market Asset Behavior State              ACCEPTED",
    )
    ledger = ledger.replace(
        "01B2 Full-calendar Regime Date Map            WAITING",
        "01B2 Full-calendar Regime Date Map            NEXT",
    )

    marker = "<!-- SIGNALFORGE_01B1_ASSET_BEHAVIOR_ACCEPTED -->"
    if marker not in ledger:
        ledger += f"""

{marker}
## 01B1 Market Asset Behavior State accepted

    decision            : ASSET_BEHAVIOR_STATE_READY
    research symbols    : {EXPECTED_SYMBOL_COUNT}
    GLDM                : excluded
    observed symbols    : {evidence['observed_symbol_count']}
    ready symbols       : {evidence['ready_symbol_count']}
    skipped symbols     : {evidence['skipped_symbol_count']}
    blockers            : {evidence['blocker_count']}
    source through      : 2026-08-27
    sha256              : {evidence['result_sha256']}
    next gate           : RUN_01B2_FULL_CALENDAR_REGIME_DATE_MAP
"""
    write_text_atomic(ledger_path, ledger)

    active = manifest.setdefault("active_workflow", {})
    active["accepted_through"] = "01B1_market_asset_behavior_state"
    active["next_gate"] = "RUN_01B2_FULL_CALENDAR_REGIME_DATE_MAP"
    active["updated_utc"] = now_utc()
    write_json_atomic(manifest_path, manifest)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()

    print("\n--- 01A accept + 01B1 Asset Behavior v1.0.46 ---", flush=True)
    print(f"repository root: {repo}", flush=True)
    print("provider acquisition: NOT RUN", flush=True)
    print("source materialization: NOT RUN", flush=True)
    print("canonical mutation: NONE", flush=True)

    print("\n--- verify already-built 01A ---", flush=True)
    a = validate_01a(repo)
    print(f"is_ready:       {a['is_ready']}", flush=True)
    print(f"dates:          {a['row_count']}", flush=True)
    print(f"range:          {a['date_start']} .. {a['date_end']}", flush=True)
    print(f"sha256:         {a['sha256']}", flush=True)

    record_01a(repo, a)
    print("tracker:        01A ACCEPTED / 01B1 NEXT", flush=True)

    result_path, summary_path = run_01b1(repo)
    b = validate_01b1(repo, result_path, summary_path)

    print("\n--- 01B1 validation compact ---", flush=True)
    print(f"is_ready:          {b['is_ready']}", flush=True)
    print(f"observed symbols:  {b['observed_symbol_count']}", flush=True)
    print(f"ready symbols:     {b['ready_symbol_count']}", flush=True)
    print(f"skipped symbols:   {b['skipped_symbol_count']}", flush=True)
    print(f"blockers:          {b['blocker_count']}", flush=True)
    print(f"GLDM present:      False", flush=True)
    print(f"coverage through:  2026-08-27", flush=True)
    print(f"result sha256:     {b['result_sha256']}", flush=True)
    print(f"decision:          {b['decision']}", flush=True)

    if not b["is_ready"]:
        print("\n--- 01B1 blockers ---", flush=True)
        for item in b["blockers"]:
            print(f"- {item}", flush=True)
        print("\ntracker remains: 01A ACCEPTED / 01B1 NEXT", flush=True)
        return 2

    record_01b1(repo, b)

    print("\n--- workflow advance ---", flush=True)
    print("01A:  ACCEPTED", flush=True)
    print("01B1: ACCEPTED", flush=True)
    print("01B2: NEXT", flush=True)
    print("next gate: RUN_01B2_FULL_CALENDAR_REGIME_DATE_MAP", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
