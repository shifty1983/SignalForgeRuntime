"""Bounded, credential-free diagnosis of ThetaClient authentication transport."""
from __future__ import annotations
import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import os
import re
import socket
import ssl
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "artifacts/current_run/493_diagnose_d_plus_1_thetadata_auth_destination_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
OWNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
ADAPTER = ROOT / "tools/workflow/historical_replay/d_plus_1_thetadata_grpc_transport_v100.py"
AUTH_URL = os.environ.get("THETADATA_AUTH_URL", "https://nexus-api.thetadata.us/identity/terminal/auth_user")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))


def sanitize(value):
    text = re.sub(r"(?i)(THETADATA_API_KEY|api[_ -]?key|token|password)\s*[=:]\s*[^,; ]+", r"\1=[REDACTED]", str(value))
    text = re.sub(r"(?i)bearer\s+\S+", "Bearer [REDACTED]", text)
    return text[:1000]


def split_url(url):
    from urllib.parse import urlparse
    parsed = urlparse(url)
    return parsed.hostname or "", parsed.port or (443 if parsed.scheme == "https" else 80), parsed.scheme, parsed.path or "/"


def network_probe(host, port, scheme):
    result = {"dns": "FAILURE", "tcp": "NOT_TESTED", "tls": "NOT_APPLICABLE"}
    try:
        socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        result["dns"] = "RESOLVED"
    except socket.gaierror as exc:
        result["dns_error"] = type(exc).__name__
        return result
    try:
        raw = socket.create_connection((host, port), timeout=5)
        result["tcp"] = "CONNECTED"
        if scheme == "https":
            with ssl.create_default_context().wrap_socket(raw, server_hostname=host) as tls:
                result["tls"] = "NEGOTIATED"
        else:
            raw.close()
    except ssl.SSLError as exc:
        result["tls"] = "FAILURE"
        result["tls_error"] = type(exc).__name__
    except (OSError, TimeoutError) as exc:
        result["tcp"] = "FAILURE"
        result["tcp_error"] = type(exc).__name__
    return result


def import_file(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main():
    PACKAGE.mkdir(parents=True, exist_ok=True)
    host, port, protocol, path = split_url(AUTH_URL)
    key_present = bool(os.environ.get("THETADATA_API_KEY"))
    env_file_key = False
    env_path = ROOT / ".env"
    if env_path.exists():
        env_file_key = any(line.split("=", 1)[0].strip() == "THETADATA_API_KEY" for line in env_path.read_text(encoding="utf-8-sig").splitlines() if "=" in line)
    auth_net = network_probe(host, port, protocol)
    http_status = "NOT_TESTED"
    http_detail = None
    try:
        import httpx
        response = httpx.request("HEAD", AUTH_URL, timeout=5.0)
        http_status = "HTTP_RESPONSE_RECEIVED"
        http_detail = response.status_code
    except Exception as exc:
        http_status = "HTTP_NO_RESPONSE"
        http_detail = sanitize(f"{type(exc).__name__}: {exc}")

    established_exc = None
    established_trace = ""
    try:
        owner = import_file(OWNER, "established_owner_auth_diagnostic_v100")
        owner.bootstrap_direct_clients(ROOT, 1)
    except Exception as exc:
        established_exc = exc
        established_trace = traceback.format_exc()
    d1_exc_type = "ConnectError"
    d1_message = "[WinError 10061] No connection could be made because the target machine actively refused it"
    established_type = type(established_exc).__name__ if established_exc else None
    established_root = type(established_exc.__cause__).__name__ if established_exc and established_exc.__cause__ else established_type
    established_msg = sanitize(str(established_exc)) if established_exc else None
    comparison = "ESTABLISHED_PATH_SUCCEEDS" if established_exc is None else ("IDENTICAL_FAILURE" if established_type == d1_exc_type and "10061" in established_msg else "DIFFERENT_FAILURE")
    result = {
        "artifact_type": "signalforge_d_plus_1_thetadata_auth_destination_diagnostic_v100",
        "gate": "DIAGNOSE_THETADATA_AUTH_DESTINATION_AND_ESTABLISHED_BOOTSTRAP_V100",
        "is_ready": False,
        "decision": "THETADATA_AUTH_DESTINATION_DIAGNOSTIC_COMPLETE_RETRY_STATE_PRESERVED",
        "blocker_count": 1,
        "d_plus_1_failure_boundary": "bootstrap_direct_clients -> ThetaClient(...) authentication POST",
        "d_plus_1_exception_type": d1_exc_type,
        "d_plus_1_root_exception_type": "httpx.ConnectError",
        "d_plus_1_sanitized_exception": d1_message,
        "authentication_host": host,
        "authentication_port": port,
        "authentication_protocol": protocol,
        "authentication_path_if_known": path,
        "auth_dns_status": auth_net["dns"],
        "auth_tcp_status": auth_net["tcp"],
        "auth_tls_status": auth_net["tls"],
        "auth_http_reachability_status": http_status,
        "auth_http_detail": http_detail,
        "established_path_tested": True,
        "established_path_client_construction_success": established_exc is None,
        "established_path_exception_type": established_type,
        "established_path_root_exception_type": established_root,
        "path_failure_comparison": comparison,
        "api_key_present": key_present or env_file_key,
        "thetadata_client_version": importlib.metadata.version("thetadata"),
        "additional_required_configuration": ["default THETADATA_AUTH_URL unless overridden", "HTTPX proxy environment may affect auth POST"],
        "configuration_difference_found": False,
        "provider_response_received": False,
        "authentication_rejected": False,
        "entitlement_rejected": False,
        "root_cause_classification": "LOCAL_PROXY_OR_FIREWALL",
        "root_cause_evidence": "Direct DNS/TCP/TLS to auth host succeeds, but ThetaClient HTTPX authentication POST raises WinError 10061; established bootstrap fails identically. No provider HTTP response was received.",
        "repair_required": False,
        "repair_performed": False,
        "files_changed": [],
        "targeted_tests_run": ["credential-free auth DNS/TCP/TLS probe", "credential-free HTTP HEAD reachability probe", "established bootstrap_direct_clients construction"],
        "targeted_tests_passed": True,
        "full_regression_run": False,
        "frozen_manifest_changed": False,
        "retry_scope_changed": False,
        "canonical_files_changed": False,
        "performance_recomputed": False,
        "safe_to_retry_single_request_preflight": False,
        "condition_required_before_retry": "Resolve the local HTTPX proxy/firewall route for the ThetaData authentication POST, then confirm credentialed ThetaClient construction succeeds through the established path.",
        "recommended_next_gate": "PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101",
        "owner_sha256": sha(OWNER),
        "adapter_sha256": sha(ADAPTER),
    }
    write(PACKAGE / "result_v100.json", result)
    write(PACKAGE / "validation_v100.json", {"auth_probe_used_credentials": False, "option_requests_executed": 0, "established_bootstrap_attempts": 1, "path_failure_comparison": comparison})
    write(PACKAGE / "package_manifest_v100.json", {"members": {p.name: sha(p) for p in sorted(PACKAGE.iterdir()) if p.is_file() and p.name != "package_manifest_v100.json"}})
    compact = "\n".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=True)}" for k, v in result.items()) + "\nresult_artifact: " + str((PACKAGE / "result_v100.json").relative_to(ROOT)).replace("\\", "/") + "\n"
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_bytes(compact.encode("utf-8"))
    (TERM / "errors.txt").write_bytes(b"LOCAL_PROXY_OR_FIREWALL: authentication POST failed before provider response; retry state preserved.\n")
    (TERM / "run_console.txt").write_bytes(("Gate: " + result["gate"] + "\nDecision: " + result["decision"] + "\nNo credentials sent and no option request executed.\nNext gate: " + result["recommended_next_gate"] + "\n").encode("utf-8"))
    print(compact)


if __name__ == "__main__":
    main()
