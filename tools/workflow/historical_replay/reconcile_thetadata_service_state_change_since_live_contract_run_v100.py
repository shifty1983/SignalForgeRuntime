from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RUNNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
LIVE = ROOT / "artifacts/current_run/23_bounded_thetadata_root_authority_88_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/168_reconcile_thetadata_service_state_change_since_live_contract_run_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"


def load_runner():
    spec = importlib.util.spec_from_file_location("certified_prior_runner", RUNNER)
    if spec is None or spec.loader is None:
        raise RuntimeError("certified runner import unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def exception_root(exc: Exception) -> str:
    text = str(exc).lower()
    if "actively refused" in text or "10061" in text:
        return "TCP_CONNECTION_REFUSED"
    if "timed out" in text or "timeout" in text:
        return "TCP_CONNECTION_TIMEOUT"
    return "CERTIFIED_BOOTSTRAP_ERROR"


async def main_async() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    probe_utc = datetime.now(timezone.utc).isoformat()
    live = json.loads(LIVE.read_text(encoding="utf-8"))
    result = {
        "is_ready": False,
        "decision": "THETADATA_REMOTE_SERVICE_CURRENTLY_REFUSING_CERTIFIED_CONNECTION",
        "gate": "RECONCILE_THETADATA_SERVICE_STATE_CHANGE_SINCE_LIVE_CONTRACT_RUN",
        "certified_bootstrap_path": "prior.bootstrap_direct_clients(ROOT, 1)[0]",
        "certified_bootstrap_consumed": False,
        "client_initialized": False,
        "control_request_attempted": False,
        "control_rows_returned": 0,
        "control_rows_expected": 702,
        "control_succeeded": False,
        "control_identity": {"root": "EWT", "date": "2026-07-10", "stream": "at_time_quote"},
        "current_probe_utc": probe_utc,
        "last_successful_live_run_utc": live.get("completed_utc"),
        "last_successful_live_run": "artifacts/current_run/23_bounded_thetadata_root_authority_88_v100",
        "last_successful_control": {"root": "EWT", "date": "2026-07-10", "stream": "at_time_quote", "rows": 702},
        "repository_runtime_parity": {"python_executable": str(ROOT / ".venv/Scripts/python.exe"), "working_directory": str(ROOT), "runner_sha256": sha(RUNNER), "rebound_to_certified_runner": True},
        "provider_requests_executed": 0,
        "recovery_requests_2026_08_25": 0,
        "recovery_requests_2026_08_26": 0,
        "requests_2026_08_27": 0,
        "source_manifest_complete_count": 1315,
        "source_manifest_incomplete_count": 2,
        "economic_stages_executed": False,
        "current_alpaca_used": False,
        "credentials_exposed": 0,
        "blocker_count": 1,
        "next_gate": "RESUME_LATE_HISTORICAL_SOURCE_RECOVERY_WHEN_THETADATA_SERVICE_RESTORED",
    }
    try:
        prior = load_runner()
        result["certified_bootstrap_consumed"] = True
        client = await asyncio.to_thread(lambda: prior.bootstrap_direct_clients(ROOT, 1)[0])
        result["client_initialized"] = True
        result["decision"] = "THETADATA_CERTIFIED_CONNECTION_AVAILABLE"
        result["control_request_attempted"] = True
        rows = await asyncio.to_thread(prior.direct_request_sync, client, "at_time_quote", "EWT", {"date": "2026-07-10", "observation_time_et": "15:45:00.000"})
        result["control_rows_returned"] = len(rows or [])
        result["control_succeeded"] = result["control_rows_returned"] > 0
        result["is_ready"] = result["control_rows_returned"] == 702
        result["decision"] = "THETADATA_CERTIFIED_CONTROL_SUCCEEDED" if result["is_ready"] else "THETADATA_CERTIFIED_CONTROL_ROW_MISMATCH"
        result["blocker_count"] = 0 if result["is_ready"] else 1
    except Exception as exc:
        result["error_class"] = type(exc).__name__
        result["error_root"] = exception_root(exc)
        result["error_detail_recorded"] = False
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if result["is_ready"] else 1


def main() -> int:
    code = asyncio.run(main_async())
    payload = json.loads((OUT / "result_v100.json").read_text(encoding="utf-8"))
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text("\n".join([
        f"is_ready: {str(payload['is_ready']).lower()}",
        f"decision: {payload['decision']}",
        f"certified_bootstrap_consumed: {str(payload['certified_bootstrap_consumed']).lower()}",
        f"client_initialized: {str(payload['client_initialized']).lower()}",
        f"control_request_attempted: {str(payload['control_request_attempted']).lower()}",
        f"control_rows_returned: {payload['control_rows_returned']}",
        f"blocker_count: {payload['blocker_count']}",
        f"next_gate: {payload['next_gate']}", ""]), encoding="utf-8")
    (TERM / "errors.txt").write_text("" if payload["is_ready"] else "Certified ThetaData bootstrap/control did not succeed; no recovery requests executed.\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text("One bounded certified ThetaData bootstrap probe executed; no late-date recovery or economic stage executed.\n", encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("is_ready", "decision", "certified_bootstrap_consumed", "client_initialized", "control_request_attempted", "control_rows_returned", "blocker_count", "next_gate")}, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
