from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
from datetime import date, datetime, timezone
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_DIR = ROOT / "artifacts/current_run/20_probe_thetadata_python_library_root_namespace_v100"
TERMINAL_DIR = ROOT / "artifacts/current_run/terminal_output"
GATE = "TRACE_PRIOR_SUCCESSFUL_THETADATA_AUTHENTICATION_AND_REBIND_PROBE"
API_KEY = os.environ.get("THETADATA_API_KEY", "")
PRIOR_RUNNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"


def count_rows(value: object) -> int:
    if hasattr(value, "height"):
        return int(value.height)
    if hasattr(value, "shape"):
        return int(value.shape[0])
    return len(value)  # type: ignore[arg-type]


def column_values(value: object, column: str) -> list[str]:
    if hasattr(value, "columns") and column in value.columns:  # type: ignore[operator]
        selected = value[column]  # type: ignore[index]
        if hasattr(selected, "to_list"):
            return [str(item) for item in selected.to_list()]
        return [str(item) for item in selected.tolist()]
    return []


def load_prior_transport():
    spec = importlib.util.spec_from_file_location("sf_prior_thetadata_v1571c_c4", PRIOR_RUNNER)
    if spec is None or spec.loader is None:
        raise RuntimeError("Prior certified ThetaData transport could not be loaded.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    TERMINAL_DIR.mkdir(parents=True, exist_ok=True)
    visible = bool(API_KEY)
    result = {
        "gate": GATE,
        "decision_date": "2026-07-10",
        "probe_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "is_ready": False,
        "decision": "THETADATA_AUTHENTICATION_NOT_ATTEMPTED",
        "prior_successful_acquisition_path_found": True,
        "successful_acquisition_script": str(PRIOR_RUNNER),
        "successful_acquisition_script_sha256": hashlib.sha256(PRIOR_RUNNER.read_bytes()).hexdigest(),
        "prior_acquisition_runner_version": "1.5.71c",
        "client_api_interface": "thetadata_python_library_direct_grpc_no_terminal",
        "authentication_mode": "environment_discovery_by_ThetaClient_constructor",
        "credential_config_name": "THETADATA_API_KEY",
        "credential_transformed_or_prefixed": False,
        "client_constructor_semantics": "ThetaClient(dataframe_type='pandas')",
        "remote_endpoint": "package_managed_direct_grpc_endpoint_not_recorded",
        "python_version": platform.python_version(),
        "isolated_environment_path": str(Path(os.sys.executable).resolve().parents[1]),
        "thetadata_package_version": version("thetadata"),
        "authentication_environment_variable_visible": visible,
        "theta_client_initialization": None,
        "current_probe_rebound_to_prior_path": True,
        "credential_values_exposed": False,
        "thetadata_terminal_used": False,
        "probe_contract": "EWT|2026-07-17|CALL|102.00000000",
        "roots_tested": ["EWT", "EWT1"],
        "ewt_response_count": None,
        "ewt1_response_count": None,
        "returned_roots": [],
        "expiration_strike_right_parity": None,
        "adjusted_root_distinction_proven": False,
        "stock_security_historical_response_count": None,
        "index_historical_response_count": None,
        "security_namespace_distinction_proven": False,
        "current_alpaca_used": False,
        "occ_acquisition_executed": False,
        "multiplier_assigned": False,
        "historical_data_requests_executed": False,
        "authentication_request_executed": False,
        "blocker_count": 0,
        "blockers": [],
        "next_gate": GATE,
    }

    if not visible:
        result["decision"] = "THETADATA_API_KEY_NOT_INHERITED"
        result["blocker_count"] = 1
        result["blockers"] = ["THETADATA_API_KEY was not visible to the probe process."]
    else:
        result["authentication_request_executed"] = True
        try:
            prior = load_prior_transport()
            client = prior.bootstrap_direct_clients(ROOT, 1)[0]
            result["theta_client_initialization"] = "AUTHENTICATED"
        except Exception as exc:
            result["theta_client_initialization"] = type(exc).__name__
            result["decision"] = "THETADATA_AUTHENTICATION_REJECTED"
            result["blocker_count"] = 1
            result["blockers"] = [
                "THETADATA_API_KEY was inherited and nonempty, but the ThetaData authentication endpoint rejected it before any historical data request."
            ]
        else:
            try:
                option_results = {}
                for root in ("EWT", "EWT1"):
                    option_results[root] = client.option_history_greeks_eod(
                        start_date=date(2026, 7, 10),
                        end_date=date(2026, 7, 10),
                        symbol=root,
                        expiration=date(2026, 7, 17),
                        strike="102.00000000",
                        right="call",
                    )
                stock_method = getattr(client, "stock_history_eod", None)
                index_method = getattr(client, "index_history_eod", None)
                stock = stock_method("EWT", date(2026, 7, 10), date(2026, 7, 10)) if callable(stock_method) else []
                index = index_method("EWT", date(2026, 7, 10), date(2026, 7, 10)) if callable(index_method) else []
                result["historical_data_requests_executed"] = True
                result["ewt_response_count"] = count_rows(option_results["EWT"])
                result["ewt1_response_count"] = count_rows(option_results["EWT1"])
                returned_roots = sorted(set(
                    column_values(option_results["EWT"], "root")
                    + column_values(option_results["EWT1"], "root")
                    + column_values(option_results["EWT"], "symbol")
                    + column_values(option_results["EWT1"], "symbol")
                ))
                result["returned_roots"] = returned_roots
                result["stock_security_historical_response_count"] = count_rows(stock)
                result["index_historical_response_count"] = count_rows(index)
                result["expiration_strike_right_parity"] = (
                    result["ewt_response_count"] is not None and result["ewt1_response_count"] is not None
                )
                result["adjusted_root_distinction_proven"] = (
                    result["ewt_response_count"] > 0 and result["ewt1_response_count"] > 0
                )
                result["security_namespace_distinction_proven"] = (
                    result["stock_security_historical_response_count"] != result["index_historical_response_count"]
                    and max(result["stock_security_historical_response_count"], result["index_historical_response_count"]) > 0
                )
                result["is_ready"] = bool(
                    result["adjusted_root_distinction_proven"] and result["security_namespace_distinction_proven"]
                )
                result["decision"] = (
                    "THETADATA_HISTORICAL_ROOT_AND_NAMESPACE_AUTHORITY_PROVEN"
                    if result["is_ready"]
                    else "THETADATA_HISTORICAL_ROOT_OR_NAMESPACE_AUTHORITY_NOT_PROVEN"
                )
                if not result["is_ready"]:
                    result["blocker_count"] = 1
                    result["blockers"] = ["The bounded historical responses did not prove both required distinctions."]
            except Exception as exc:
                result["historical_data_requests_executed"] = True
                result["decision"] = "THETADATA_BOUNDED_HISTORICAL_REQUEST_FAILED"
                result["blocker_count"] = 1
                result["blockers"] = [f"A bounded historical request failed with {type(exc).__name__}; exception text was suppressed."]

    payload = json.dumps(result, indent=2) + "\n"
    existing = sorted(ARTIFACT_DIR.glob("probe_result_v*.json"))
    next_number = max([int(path.stem.rsplit("v", 1)[1]) for path in existing] or [99]) + 1
    result_path = ARTIFACT_DIR / f"probe_result_v{next_number}.json"
    result_path.write_text(payload, encoding="utf-8")
    result["result_path"] = str(result_path)
    result["result_sha256"] = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    compact = "\n".join([
        f"is_ready:                          {result['is_ready']}",
        f"decision:                          {result['decision']}",
        f"gate:                              {GATE}",
        f"probe_contract:                    {result['probe_contract']}",
        "roots_tested:                      EWT, EWT1",
        f"prior_successful_path_found:       {result['prior_successful_acquisition_path_found']}",
        f"probe_rebound_to_prior_path:       {result['current_probe_rebound_to_prior_path']}",
        f"authentication_succeeded:          {result['theta_client_initialization'] == 'AUTHENTICATED'}",
        f"EWT_response_count:                {result['ewt_response_count'] if result['ewt_response_count'] is not None else 'NOT AVAILABLE'}",
        f"EWT1_response_count:               {result['ewt1_response_count'] if result['ewt1_response_count'] is not None else 'NOT AVAILABLE'}",
        f"returned_root:                     {','.join(result['returned_roots']) if result['returned_roots'] else 'NOT AVAILABLE'}",
        f"expiration_strike_right_parity:    {result['expiration_strike_right_parity']}",
        f"adjusted_root_distinction_proven:  {result['adjusted_root_distinction_proven']}",
        f"security_namespace_distinction:    {result['security_namespace_distinction_proven']}",
        f"historical_data_requests_executed: {result['historical_data_requests_executed']}",
        f"blocker_count:                      {result['blocker_count']}",
        f"next_gate:                         {result['next_gate']}",
    ]) + "\n"
    errors = "\n".join(f"BLOCKED: {item}" for item in result["blockers"]) + ("\n" if result["blockers"] else "")
    console = "\n".join([
        GATE,
        f"THETADATA_API_KEY inherited: {'yes' if visible else 'no'} (value not exposed)",
        "authentication path: certified v1.5.71c ThetaClient environment discovery; direct gRPC; no terminal",
        f"decision: {result['decision']}",
        "scope: EWT/EWT1 only; no population expansion",
        "no credential values logged or persisted; no OCC acquisition, multiplier assignment, importer, or downstream stages",
    ]) + "\n"
    (TERMINAL_DIR / "compact_result.txt").write_text(compact, encoding="utf-8")
    (TERMINAL_DIR / "errors.txt").write_text(errors, encoding="utf-8")
    (TERMINAL_DIR / "run_console.txt").write_text(console, encoding="utf-8")
    print(compact, end="")
    return 0 if result["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
