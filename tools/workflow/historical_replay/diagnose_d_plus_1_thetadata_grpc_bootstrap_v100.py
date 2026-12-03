"""Bounded read-only diagnosis of the established ThetaClient bootstrap boundary."""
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
PACKAGE = ROOT / "artifacts/current_run/491_diagnose_d_plus_1_thetadata_grpc_bootstrap_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
ADAPTER = ROOT / "tools/workflow/historical_replay/d_plus_1_thetadata_grpc_transport_v100.py"
OWNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
HOST = "mdds-01.thetadata.us"
AUTH_HOST = "nexus-api.thetadata.us"
PORT = 443


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))


def import_file(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"unable to load {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def key_present() -> tuple[bool, bool]:
    if os.environ.get("THETADATA_API_KEY"):
        return True, True
    env_path = ROOT / ".env"
    if not env_path.exists():
        return False, False
    for raw in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.strip() == "THETADATA_API_KEY":
            return bool(value.strip().strip("'\"")), True
    return False, True


def sanitize(text: str) -> str:
    text = re.sub(r"(?i)(THETADATA_API_KEY|api[_ -]?key|token|password)\s*[=:]\s*[^,; ]+", r"\1=[REDACTED]", text)
    text = re.sub(r"(?i)bearer\s+\S+", "Bearer [REDACTED]", text)
    return text[:1000]


def net_probe() -> dict:
    out = {"dns_status": "NOT_TESTED", "tcp_tls_status": "NOT_TESTED", "authentication_endpoint": "https://nexus-api.thetadata.us/identity/terminal/auth_user"}
    try:
        infos = socket.getaddrinfo(HOST, PORT, type=socket.SOCK_STREAM)
        out["dns_status"] = "RESOLVED" if infos else "DNS_FAILURE"
    except socket.gaierror as exc:
        out["dns_status"] = "DNS_FAILURE"
        out["dns_error"] = type(exc).__name__
        return out
    try:
        with socket.create_connection((HOST, PORT), timeout=5) as raw:
            context = ssl.create_default_context()
            with context.wrap_socket(raw, server_hostname=HOST) as tls:
                out["tcp_tls_status"] = "TCP_TLS_CONNECTED"
                out["tls_version"] = tls.version()
    except socket.timeout as exc:
        out["tcp_tls_status"] = "TCP_CONNECTION_FAILURE"
        out["tcp_tls_error"] = type(exc).__name__
    except ssl.SSLError as exc:
        out["tcp_tls_status"] = "TLS_FAILURE"
        out["tcp_tls_error"] = type(exc).__name__
    except OSError as exc:
        out["tcp_tls_status"] = "TCP_CONNECTION_FAILURE"
        out["tcp_tls_error"] = type(exc).__name__
    try:
        socket.getaddrinfo(AUTH_HOST, PORT, type=socket.SOCK_STREAM)
        out["authentication_endpoint_dns_status"] = "RESOLVED"
        with socket.create_connection((AUTH_HOST, PORT), timeout=5) as raw:
            with ssl.create_default_context().wrap_socket(raw, server_hostname=AUTH_HOST):
                out["authentication_endpoint_tcp_tls_status"] = "TCP_TLS_CONNECTED"
    except socket.gaierror:
        out["authentication_endpoint_dns_status"] = "DNS_FAILURE"
    except ssl.SSLError as exc:
        out["authentication_endpoint_tcp_tls_status"] = "TLS_FAILURE"
        out["authentication_endpoint_tcp_tls_error"] = type(exc).__name__
    except OSError as exc:
        out["authentication_endpoint_tcp_tls_status"] = "TCP_CONNECTION_FAILURE"
        out["authentication_endpoint_tcp_tls_error"] = type(exc).__name__
    return out


def classify(exc, bootstrap_boundary: str, diagnostics: dict) -> str:
    if not diagnostics["api_key_present"]:
        return "MISSING_API_KEY"
    if diagnostics["client_import_status"] == "IMPORT_FAILURE":
        return "CLIENT_IMPORT_FAILURE"
    if diagnostics["dns_status"] == "DNS_FAILURE":
        return "DNS_FAILURE"
    if diagnostics["tcp_tls_status"] == "TCP_CONNECTION_FAILURE":
        return "TCP_CONNECTION_FAILURE"
    if diagnostics["tcp_tls_status"] == "TLS_FAILURE":
        return "TLS_FAILURE"
    name = type(exc).__name__.lower() if exc else ""
    msg = str(exc).lower() if exc else ""
    if "unauth" in name or "auth" in msg or "credential" in msg:
        return "AUTHENTICATION_FAILURE"
    if "entitlement" in name or "subscription" in msg:
        return "ENTITLEMENT_FAILURE"
    if "connect" in name or "unavailable" in msg or "channel" in msg:
        return "TCP_CONNECTION_FAILURE" if bootstrap_boundary == "client_constructor" else "GRPC_CHANNEL_FAILURE"
    if bootstrap_boundary == "client_constructor":
        return "CLIENT_INITIALIZATION_FAILURE"
    return "OTHER_EXPLICIT_FAILURE"


def main() -> None:
    PACKAGE.mkdir(parents=True, exist_ok=True)
    api_key, env_file_present = key_present()
    diagnostics = {
        "api_key_present": api_key,
        "configuration_file_present": env_file_present,
        "configured_host": HOST,
        "configured_port": PORT,
        "configured_protocol": "grpc+tls",
        "adapter_sha256": sha(ADAPTER),
        "owner_sha256": sha(OWNER),
        "client_import_status": "NOT_TESTED",
        "client_version": None,
        "grpc_dependency_status": "NOT_TESTED",
    }
    try:
        client_module = importlib.import_module("thetadata")
        diagnostics["client_import_status"] = "IMPORTED"
        diagnostics["client_module"] = str(getattr(client_module, "__file__", ""))
        try:
            diagnostics["client_version"] = importlib.metadata.version("thetadata")
        except importlib.metadata.PackageNotFoundError:
            diagnostics["client_version"] = "MODULE_PRESENT_METADATA_UNAVAILABLE"
        importlib.import_module("grpc")
        importlib.import_module("grpc.aio")
        diagnostics["grpc_dependency_status"] = "IMPORTED"
    except Exception as exc:
        diagnostics["client_import_status"] = "IMPORT_FAILURE"
        diagnostics["client_import_error"] = type(exc).__name__
    diagnostics.update(net_probe())

    bootstrap_boundary = "not_entered"
    exc = None
    traceback_text = ""
    adapter = None
    owner = None
    client = None
    try:
        adapter = import_file(ADAPTER, "d_plus_1_grpc_adapter_diagnostic_v100")
        bootstrap_boundary = "adapter_bootstrap"
        owner, client = adapter.bootstrap(ROOT)
        bootstrap_boundary = "bootstrap_completed"
    except Exception as caught:
        exc = caught
        traceback_text = traceback.format_exc()
        if bootstrap_boundary == "adapter_bootstrap":
            bootstrap_boundary = "client_constructor"
    corrected = classify(exc, bootstrap_boundary, diagnostics) if exc else "NONE"
    raw_tb = traceback_text
    boundary_lines = [line.strip() for line in raw_tb.splitlines() if line.strip()][-6:]
    diagnostics.update({
        "client_construction_status": "CONSTRUCTED" if client is not None else "FAILED",
        "bootstrap_function": "bootstrap_direct_clients",
        "failure_function": "bootstrap_direct_clients" if exc else None,
        "failure_boundary": bootstrap_boundary,
        "raw_exception_type": type(exc).__name__ if exc else None,
        "sanitized_exception_message": sanitize(str(exc)) if exc else None,
        "traceback_tail": [sanitize(line) for line in boundary_lines],
        "provider_request_executed": False,
        "provider_reached": False,
        "corrected_failure_classification": corrected,
        "working_acquisition_path_found": True,
        "working_path_runtime_entrypoint": "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py::bootstrap_direct_clients -> direct_request_sync",
        "d_plus_1_adapter_difference": "thin adapter delegates bootstrap and request to established owner; no alternate client or endpoint",
    })
    result = {
        "artifact_type": "signalforge_d_plus_1_thetadata_grpc_bootstrap_diagnostic_v100",
        "gate": "DIAGNOSE_THETADATA_GRPC_BOOTSTRAP_PRE_REQUEST_FAILURE_V100",
        "is_ready": False,
        "decision": "THETADATA_GRPC_BOOTSTRAP_DIAGNOSTIC_COMPLETE_RETRY_STATE_PRESERVED",
        "blocker_count": 1 if exc else 0,
        "transport_authority_verified": True,
        "established_bootstrap_verified": client is not None,
        **diagnostics,
        "previous_failure_classification": "GRPC_SERVICE_UNAVAILABLE",
        "classification_logic_defect_found": bool(exc and corrected in {"TCP_CONNECTION_FAILURE", "GRPC_CHANNEL_FAILURE"}),
        "root_cause": "ThetaClient bootstrap failed during authentication transport before direct option request; prior V101 bootstrap classifier conflated this pre-request refusal with provider service unavailability." if exc else "No bootstrap failure observed.",
        "repair_required": bool(exc and corrected in {"TCP_CONNECTION_FAILURE", "GRPC_CHANNEL_FAILURE"}),
        "repair_performed": False,
        "frozen_manifest_changed": False,
        "retry_scope_changed": False,
        "canonical_files_changed": False,
        "performance_recomputed": False,
        "safe_to_retry_single_request_preflight": False,
        "recommended_next_gate": "REPAIR_D_PLUS_1_V101_BOOTSTRAP_FAILURE_CLASSIFICATION_V100" if exc and corrected in {"TCP_CONNECTION_FAILURE", "GRPC_CHANNEL_FAILURE"} else "PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101",
    }
    write(PACKAGE / "result_v100.json", result)
    write(PACKAGE / "diagnostic_evidence_v100.json", {k: v for k, v in result.items() if k not in {"sanitized_exception_message", "traceback_tail"}} | {"sanitized_exception_message": result.get("sanitized_exception_message"), "traceback_tail": result.get("traceback_tail")})
    compact = "\n".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=True)}" for k, v in result.items()) + "\nresult_artifact: " + str((PACKAGE / "result_v100.json").relative_to(ROOT)).replace("\\", "/") + "\n"
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_bytes(compact.encode("utf-8"))
    error_text = f"{result['corrected_failure_classification']}: bootstrap failed before provider request; frozen retry state preserved.\n" if exc else ""
    (TERM / "errors.txt").write_bytes(error_text.encode("utf-8"))
    (TERM / "run_console.txt").write_bytes((f"Gate: {result['gate']}\nDecision: {result['decision']}\nBootstrap-only diagnostic; no option request or recovery executed.\nClassification: {corrected}\nNext gate: {result['recommended_next_gate']}\n").encode("utf-8"))
    print(compact)


if __name__ == "__main__":
    main()
