"""Thin D+1 transport adapter over the established ThetaClient direct-gRPC owner."""
from __future__ import annotations

import datetime as dt
import importlib.util
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
ESTABLISHED_RUNNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
AUTHORITY_ENDPOINT = "mdds-01.thetadata.us:443"
AUTHENTICATION_SOURCE = "THETADATA_API_KEY via established ThetaClient bootstrap"


@dataclass(frozen=True)
class FrozenRequest:
    symbol: str
    observation_date: str
    expiration: str
    right: str
    strike: float
    contract_identity: str
    required_leg_count: int


def _owner():
    spec = importlib.util.spec_from_file_location("signalforge_established_thetadata_owner", ESTABLISHED_RUNNER)
    if spec is None or spec.loader is None:
        raise RuntimeError("Established ThetaData owner could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bootstrap(repo: Path = ROOT):
    """Use the existing authenticated ThetaClient factory; never read/print credentials."""
    owner = _owner()
    client = owner.bootstrap_direct_clients(repo, 1)[0]
    return owner, client


def _date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-":
        return text[:10]
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return None


def _row_date(row: dict[str, Any]) -> str | None:
    for name in ("observation_date", "quote_date", "date"):
        value = _date(row.get(name))
        if value:
            return value
    for name in ("timestamp", "quote_timestamp"):
        value = row.get(name)
        if value:
            try:
                return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat()
            except ValueError:
                continue
    return None


def _right(row: dict[str, Any]) -> str:
    value = str(row.get("right") or row.get("option_right") or row.get("option_type") or row.get("type") or "").strip().lower()
    return {"c": "call", "calls": "call", "p": "put", "puts": "put"}.get(value, value)


def _strike(row: dict[str, Any]) -> float | None:
    try:
        value = float(row.get("strike") if row.get("strike") is not None else row.get("strike_price"))
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def _expiration(row: dict[str, Any]) -> str | None:
    return _date(row.get("expiration") or row.get("expiration_date") or row.get("expiry") or row.get("expiry_date"))


def exact_row(row: dict[str, Any], request: FrozenRequest) -> bool:
    symbol = str(row.get("symbol") or row.get("underlying_symbol") or row.get("root") or "").strip().upper()
    return (
        symbol == request.symbol.upper()
        and _expiration(row) == request.expiration
        and _right(row) == request.right.lower()
        and _strike(row) is not None
        and round(_strike(row), 8) == round(request.strike, 8)
        and _row_date(row) == request.observation_date
    )


def request_symbol_date(owner, client, request: FrozenRequest, observation_time: str = "15:45:00.000") -> list[dict[str, Any]]:
    """One established direct-gRPC wildcard request, narrowed locally by exact identity/date."""
    return owner.direct_request_sync(client, "at_time_quote", request.symbol.upper(), {
        "date": request.observation_date,
        "session_close_et": "16:00:00",
        "observation_time_et": observation_time,
    })


def exact_matches(rows: list[dict[str, Any]], request: FrozenRequest) -> list[dict[str, Any]]:
    return [row for row in rows if exact_row(row, request)]


def classify_exception(owner, exc: Exception) -> str:
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    if owner.provider_no_data_exception(exc):
        return "SUCCESS_NO_DATA"
    if owner.fatal_direct_exception(exc):
        if "entitlement" in name or "entitlement" in text or "subscription" in name or "subscription" in text:
            return "ENTITLEMENT_FAILURE"
        return "AUTHENTICATION_FAILURE"
    if any(term in name or term in text for term in ("timeout", "deadline exceeded")):
        return "TIMEOUT"
    if owner.transient_backend_exception(exc) or any(term in name or term in text for term in ("connect", "unavailable", "connection reset", "connection refused")):
        return "GRPC_SERVICE_UNAVAILABLE"
    return "OTHER_EXPLICIT_SOURCE_FAILURE"


def classify_response(owner, request: FrozenRequest, rows: list[dict[str, Any]] | None = None, exc: Exception | None = None) -> dict[str, Any]:
    if exc is not None:
        status = classify_exception(owner, exc)
        return {"transport_status": status, "exact_match_count": 0, "exception_type": type(exc).__name__, "exception_message_recorded": True}
    rows = rows or []
    exact = exact_matches(rows, request)
    if exact:
        return {"transport_status": "SUCCESS_WITH_DATA", "exact_match_count": len(exact), "exception_type": None, "exception_message_recorded": False}
    return {"transport_status": "SUCCESS_NO_DATA", "exact_match_count": 0, "returned_row_count": len(rows), "exception_type": None, "exception_message_recorded": False}


def recovery_status(owner, request: FrozenRequest, rows: list[dict[str, Any]] | None = None, exc: Exception | None = None) -> str:
    result = classify_response(owner, request, rows, exc)
    if result["transport_status"] == "SUCCESS_WITH_DATA":
        return "RECOVERED_EXACT"
    if result["transport_status"] == "SUCCESS_NO_DATA":
        return "PROVIDER_CONFIRMED_NO_DATA" if exc is not None else "EXACT_CONTRACT_NOT_FOUND"
    if result["transport_status"] in {"AUTHENTICATION_FAILURE", "ENTITLEMENT_FAILURE", "GRPC_SERVICE_UNAVAILABLE", "TIMEOUT"}:
        return "SOURCE_UNAVAILABLE"
    return "OTHER_EXPLICIT_FAILURE"


def transport_contract() -> dict[str, Any]:
    return {
        "owner_module": str(ESTABLISHED_RUNNER.relative_to(ROOT)).replace("\\", "/"),
        "client_factory": "bootstrap_direct_clients",
        "request_method": "direct_request_sync(client, at_time_quote, symbol, session)",
        "endpoint": AUTHORITY_ENDPOINT,
        "authentication_source": AUTHENTICATION_SOURCE,
        "request_semantics": "exact manifest symbol and observation_date; established wildcard contract query; local exact contract/date filter",
        "date_representation": "YYYY-MM-DD session date converted by established owner to datetime.date",
        "observation_time": "15:45:00.000 ET",
        "response_representation": "established owner dataframe_rows list[dict]",
        "provenance_policy": "Caller records exact request identity, source authority, physical response provenance and response digest; adapter does not persist evidence",
        "fallbacks": [],
        "localhost_rest_dependency": False,
    }
