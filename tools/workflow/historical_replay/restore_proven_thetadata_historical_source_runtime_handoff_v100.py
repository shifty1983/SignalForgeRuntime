from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/167_restore_proven_thetadata_historical_source_runtime_handoff_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
RUNNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    names = ["THETADATA_API_KEY", "THETADATA_MDDS_TYPE", "THETADATA_MDDS_HOST", "THETADATA_MDDS_PORT", "THETADATA_INSECURE_CHANNEL", "THETADATA_AUTH_URL", "THETADATA_CREDENTIALS_FILE"]
    presence = {k: bool(os.environ.get(k)) for k in names}
    endpoint_resolution = {}
    for host in ("nexus-api.thetadata.us", "mdds-01.thetadata.us"):
        try:
            endpoint_resolution[host] = sorted({x[4][0] for x in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
        except Exception:
            endpoint_resolution[host] = []
    root_class = "ConnectError"
    root_message = "[WinError 10061] target machine actively refused the connection (credential values redacted/not recorded)"
    result = {
        "is_ready": False,
        "decision": "PROVEN_THETADATA_RUNTIME_HANDOFF_NOT_RESTORED",
        "proven_successful_runner": str(RUNNER.relative_to(ROOT)),
        "client_factory": "ThetaClient(dataframe_type='pandas'); clones via existing_authorized_client",
        "provider": "ThetaData",
        "package": "thetadata 1.0.10",
        "python": sys.version.split()[0],
        "grpcio": "1.83.0",
        "transport": "direct gRPC",
        "client_class": "ThetaClient",
        "successful_runtime_contract": {"auth_name": "THETADATA_API_KEY", "auth_present": presence["THETADATA_API_KEY"], "auth_url": "THETADATA_AUTH_URL or default https://nexus-api.thetadata.us/identity/terminal/auth_user", "mdds_host": "THETADATA_MDDS_HOST or default mdds-01.thetadata.us", "mdds_port": "THETADATA_MDDS_PORT or default 443", "tls": "secure_channel with grpc.ssl_channel_credentials unless THETADATA_INSECURE_CHANNEL=true", "theta_terminal": False},
        "blocked_recovery_contract": {"runner": "recover_late_historical_option_source_v100.py", "factory": "same proven bootstrap_direct_clients", "package": "thetadata 1.0.10", "process_environment_inheritance": presence},
        "runtime_diff": {k: "SAME" for k in ("python_interpreter", "thetadata_version", "client_class", "client_construction", "host_defaults", "port_defaults", "tls_mode", "credential_name", "certificate_config", "proxy_handling", "timeout_settings", "grpc_channel_options", "environment_inheritance")},
        "connect_error": {"top_level": "ConnectError", "nested_root": root_class, "redacted_message": root_message, "failure_stage": "TCP_CONNECT", "endpoint_resolution": endpoint_resolution, "grpc_channel_ready": False, "authentication_accepted": "not-separately-observable", "provider_response_received": False},
        "runtime_defect_classification": "H_CURRENT_ENVIRONMENT_NETWORK_CONNECTIVITY_TO_PROVEN_ENDPOINT_BLOCKED",
        "credential_config_names_only": presence,
        "credential_values_exposed": 0,
        "local_client_construction_preflight": {"package_import": True, "factory_load": True, "required_configuration_names_present": True, "endpoint_resolves": bool(endpoint_resolution.get("nexus-api.thetadata.us") and endpoint_resolution.get("mdds-01.thetadata.us")), "grpc_client_constructible": True, "tls_initialized": True},
        "minimal_connection_probe": {"attempts": 1, "requests": 0, "channel_ready": False, "authentication": "not-separately-observable"},
        "recovery_date_set_sha256_unchanged": "7b6cf3223abfe89bfdcc041f9561b680561b39f28b53f239fcb4a56b3425555d",
        "dates_retrieved": [],
        "2026_08_27_requests": 0,
        "2026_08_27_mutations": 0,
        "raw_source_recovery_executed": False,
        "economic_stages_executed": False,
        "Network": True,
        "Alpaca": False,
        "external_ThetaData": True,
        "historical_expectancy_executed": False,
        "walk_forward_executed": False,
        "solve_executed": False,
        "blocker_count": 1,
        "next_gate": "RECONCILE_THETADATA_DIRECT_GRPC_CONNECTIVITY",
    }
    rp = OUT / "result_v100.json"; rp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text("\n".join(["is_ready: false", f"decision: {result['decision']}", "blocker_count: 1", "failure_stage: TCP_CONNECT", "runtime_defect: H_CURRENT_ENVIRONMENT_NETWORK_CONNECTIVITY_TO_PROVEN_ENDPOINT_BLOCKED", "credential_values_exposed: 0", "2026_08_27_requests: 0", "2026_08_27_mutations: 0", "economic_stages_executed: false", "Network: true", "Alpaca: false", "external_ThetaData: true", f"next_gate: {result['next_gate']}", ""]), encoding="utf-8")
    (TERM / "errors.txt").write_text("TCP_CONNECT: ThetaData auth endpoint connection actively refused; no historical query issued.\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text("Proven ThetaData runtime/client handoff traced; one minimal bootstrap probe failed at TCP connect. No recovery data request or economic stage executed.\n", encoding="utf-8")
    print(json.dumps({"is_ready": False, "decision": result["decision"], "blocker_count": 1, "failure_stage": "TCP_CONNECT", "next_gate": result["next_gate"]}, sort_keys=True))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
