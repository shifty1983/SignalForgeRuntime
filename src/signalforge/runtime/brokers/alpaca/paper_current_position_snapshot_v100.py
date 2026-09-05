from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping

MODEL_ID = "signalforge_alpaca_paper_current_position_snapshot_adapter_v100"
MODEL_VERSION = "1.0.0"

PAPER_BASE_URL = "https://paper-api.alpaca.markets"
POSITIONS_PATH = "/v2/positions"
ACCOUNT_PATH = "/v2/account"
OPTION_CONTRACT_PATH = "/v2/options/contracts/{symbol_or_id}"

SNAPSHOT_ARTIFACT_TYPE = "signalforge_current_incumbent_positions_snapshot_v100"
SNAPSHOT_SCHEMA_VERSION = "1.0.0"

API_KEY_ENV_CANDIDATES = (
    "APCA_API_KEY_ID",
    "ALPACA_API_KEY_ID",
    "ALPACA_API_KEY",
)
API_SECRET_ENV_CANDIDATES = (
    "APCA_API_SECRET_KEY",
    "ALPACA_API_SECRET_KEY",
    "ALPACA_SECRET_KEY",
    "ALPACA_API_SECRET",
)

OCC_RE = re.compile(
    r"^(?P<root>[A-Z0-9.\-]{1,10})"
    r"(?P<date>\d{6})(?P<right>[CP])(?P<strike>\d{8})$"
)


def _first_env(names: tuple[str, ...]) -> tuple[str | None, str | None]:
    for name in names:
        value = os.environ.get(name)
        if value and value.strip():
            return name, value.strip()
    return None, None


def resolve_credentials() -> dict[str, str]:
    key_name, key = _first_env(API_KEY_ENV_CANDIDATES)
    secret_name, secret = _first_env(API_SECRET_ENV_CANDIDATES)
    if not key or not secret:
        raise RuntimeError(
            "alpaca_paper_credentials_missing:"
            "set APCA_API_KEY_ID and APCA_API_SECRET_KEY "
            "(or supported ALPACA_* equivalents)"
        )
    return {
        "api_key_env": key_name or "",
        "api_secret_env": secret_name or "",
        "api_key": key,
        "api_secret": secret,
    }


def _request_json(
    path: str,
    *,
    credentials: Mapping[str, str],
    timeout_seconds: float = 20.0,
    max_attempts: int = 4,
) -> Any:
    if not path.startswith("/"):
        raise ValueError("path_must_begin_with_slash")

    url = PAPER_BASE_URL + path
    headers = {
        "APCA-API-KEY-ID": credentials["api_key"],
        "APCA-API-SECRET-KEY": credentials["api_secret"],
        "Accept": "application/json",
        "User-Agent": "SignalForge-Alpaca-Paper-Snapshot/1.0",
    }

    last_error = None
    for attempt in range(1, max_attempts + 1):
        request = urllib.request.Request(
            url,
            headers=headers,
            method="GET",
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=timeout_seconds,
            ) as response:
                status = int(getattr(response, "status", 200))
                raw = response.read()
                if status != 200:
                    raise RuntimeError(
                        f"alpaca_http_status:{status}:{path}"
                    )
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = RuntimeError(
                f"alpaca_http_error:{exc.code}:{path}"
            )
            if exc.code not in (408, 429, 500, 502, 503, 504):
                break
        except Exception as exc:
            last_error = exc

        if attempt < max_attempts:
            time.sleep(min(2.0 ** (attempt - 1), 4.0))

    raise RuntimeError(
        f"alpaca_request_failed:{path}:{last_error}"
    )


def get_account(*, credentials: Mapping[str, str]) -> dict[str, Any]:
    payload = _request_json(
        ACCOUNT_PATH,
        credentials=credentials,
    )
    if not isinstance(payload, dict):
        raise RuntimeError("alpaca_account_response_not_object")
    return payload


def get_open_positions(
    *,
    credentials: Mapping[str, str],
) -> list[dict[str, Any]]:
    payload = _request_json(
        POSITIONS_PATH,
        credentials=credentials,
    )
    if not isinstance(payload, list):
        raise RuntimeError("alpaca_positions_response_not_list")
    rows = []
    for index, row in enumerate(payload):
        if not isinstance(row, dict):
            raise RuntimeError(
                f"alpaca_position_{index}_not_object"
            )
        rows.append(dict(row))
    return rows


def get_option_contract(
    symbol_or_id: str,
    *,
    credentials: Mapping[str, str],
) -> dict[str, Any]:
    encoded = urllib.parse.quote(str(symbol_or_id), safe="")
    payload = _request_json(
        OPTION_CONTRACT_PATH.format(symbol_or_id=encoded),
        credentials=credentials,
    )
    if not isinstance(payload, dict):
        raise RuntimeError("alpaca_option_contract_response_not_object")
    return payload


def parse_occ_symbol(symbol: str) -> dict[str, Any] | None:
    text = str(symbol or "").strip().upper()
    match = OCC_RE.match(text)
    if not match:
        return None

    date_text = match.group("date")
    try:
        expiry = dt.datetime.strptime(
            date_text,
            "%y%m%d",
        ).date().isoformat()
    except Exception:
        return None

    strike = int(match.group("strike")) / 1000.0
    return {
        "underlying_symbol": match.group("root"),
        "expiration": expiry,
        "option_right": (
            "CALL" if match.group("right") == "C" else "PUT"
        ),
        "strike": strike,
    }


def _finite_number(value: Any, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise RuntimeError(f"{field}_missing_or_nonfinite")
    try:
        number = float(value)
    except Exception as exc:
        raise RuntimeError(
            f"{field}_missing_or_nonfinite"
        ) from exc
    if not math.isfinite(number):
        raise RuntimeError(f"{field}_missing_or_nonfinite")
    return number


def _safe_optional_number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except Exception:
        return None
    return number if math.isfinite(number) else None


def account_identity_hash(account: Mapping[str, Any]) -> str:
    stable = str(
        account.get("id")
        or account.get("account_number")
        or ""
    ).strip()
    if not stable:
        raise RuntimeError("alpaca_account_identity_missing")
    return hashlib.sha256(
        stable.encode("utf-8")
    ).hexdigest()


def normalize_position(
    raw: Mapping[str, Any],
    *,
    option_contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    symbol = str(raw.get("symbol") or "").strip().upper()
    if not symbol:
        raise RuntimeError("alpaca_position_symbol_missing")

    asset_id = str(raw.get("asset_id") or "").strip()
    asset_class = str(
        raw.get("asset_class") or "unknown"
    ).strip().lower()

    raw_qty = _finite_number(
        raw.get("qty"),
        f"{symbol}.qty",
    )
    if abs(raw_qty) <= 0:
        raise RuntimeError(
            f"{symbol}.zero_quantity_open_position"
        )

    raw_side = str(raw.get("side") or "").strip().lower()
    if raw_side not in ("long", "short"):
        # Alpaca normally exposes side, but derive from signed quantity only
        # when needed.
        raw_side = "long" if raw_qty > 0 else "short"

    side = "LONG" if raw_side == "long" else "SHORT"
    structure_quantity = abs(raw_qty)

    position_id_basis = asset_id or symbol
    position_id = "alpaca:" + position_id_basis

    leg = {
        "contract_identifier": symbol,
        "side": side,
        "structure_leg_quantity": 1.0,
        "broker_contract_id": asset_id or None,
        "average_entry_price": _safe_optional_number(
            raw.get("avg_entry_price")
        ),
        "alpaca_asset_class": asset_class,
        "alpaca_exchange": raw.get("exchange"),
        "alpaca_qty_available": _safe_optional_number(
            raw.get("qty_available")
        ),
        "alpaca_current_price": _safe_optional_number(
            raw.get("current_price")
        ),
        "alpaca_market_value": _safe_optional_number(
            raw.get("market_value")
        ),
        "alpaca_cost_basis": _safe_optional_number(
            raw.get("cost_basis")
        ),
    }

    metadata_source = None
    if asset_class == "us_option":
        parsed = parse_occ_symbol(symbol) or {}
        contract = dict(option_contract or {})

        underlying = (
            contract.get("underlying_symbol")
            or parsed.get("underlying_symbol")
        )
        expiration = (
            contract.get("expiration_date")
            or parsed.get("expiration")
        )
        right_value = (
            contract.get("type")
            or contract.get("option_type")
            or parsed.get("option_right")
        )
        strike = (
            _safe_optional_number(contract.get("strike_price"))
            if contract
            else None
        )
        if strike is None:
            strike = parsed.get("strike")

        if contract:
            metadata_source = "ALPACA_OPTION_CONTRACT_ENDPOINT"
        elif parsed:
            metadata_source = "OCC_SYMBOL_PARSE_FALLBACK"
        else:
            metadata_source = "CONTRACT_IDENTIFIER_ONLY"

        if underlying:
            leg["underlying_symbol"] = str(underlying).upper()
        if expiration:
            leg["expiration"] = str(expiration)
        if right_value:
            text = str(right_value).upper()
            if text in ("CALL", "C"):
                leg["option_right"] = "CALL"
            elif text in ("PUT", "P"):
                leg["option_right"] = "PUT"
        if strike is not None:
            leg["strike"] = float(strike)

        leg["contract_metadata_source"] = metadata_source

    position = {
        "position_id": position_id,
        "symbol": (
            str(
                leg.get("underlying_symbol")
                or symbol
            ).upper()
        ),
        "structure_quantity": structure_quantity,
        "legs": [leg],
        "source_broker": "ALPACA",
        "source_environment": "PAPER",
        "alpaca_asset_id": asset_id or None,
        "alpaca_asset_class": asset_class,
        "alpaca_position_symbol": symbol,
        "alpaca_raw_side": raw_side,
        "alpaca_raw_quantity": raw_qty,
        "accounting_cost_basis": _safe_optional_number(
            raw.get("cost_basis")
        ),
        "accounting_market_value": _safe_optional_number(
            raw.get("market_value")
        ),
        "accounting_unrealized_pl": _safe_optional_number(
            raw.get("unrealized_pl")
        ),
        "current_operator": None,
        "structure_binding_status": (
            "UNBOUND_ACCOUNT_CONTRACT_POSITION"
            if asset_class == "us_option"
            else "SINGLE_ASSET_ACCOUNT_POSITION"
        ),
    }
    return position


def build_snapshot(
    *,
    account: Mapping[str, Any],
    raw_positions: list[Mapping[str, Any]],
    credentials: Mapping[str, str],
    as_of_timestamp: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    normalized_positions = []
    option_enrichment_failures = []

    for raw in raw_positions:
        symbol = str(raw.get("symbol") or "").strip().upper()
        asset_class = str(
            raw.get("asset_class") or ""
        ).strip().lower()

        contract = None
        if asset_class == "us_option" and symbol:
            try:
                contract = get_option_contract(
                    symbol,
                    credentials=credentials,
                )
            except Exception as exc:
                option_enrichment_failures.append(
                    {
                        "symbol": symbol,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    }
                )

        normalized_positions.append(
            normalize_position(
                raw,
                option_contract=contract,
            )
        )

    snapshot_id_material = (
        account_identity_hash(account)
        + "|"
        + as_of_timestamp
        + "|"
        + json.dumps(
            [
                {
                    "symbol": x.get("symbol"),
                    "qty": x.get("qty"),
                    "side": x.get("side"),
                    "asset_id": x.get("asset_id"),
                }
                for x in raw_positions
            ],
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
    )
    snapshot_id = (
        "alpaca_paper_"
        + hashlib.sha256(
            snapshot_id_material.encode("utf-8")
        ).hexdigest()[:24]
    )

    snapshot = {
        "artifact_type": SNAPSHOT_ARTIFACT_TYPE,
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "snapshot_id": snapshot_id,
        "as_of_timestamp": as_of_timestamp,
        "environment": "PAPER",
        "source_system": "ALPACA_TRADING_API_V2_POSITIONS",
        "positions": normalized_positions,
        "source_metadata": {
            "broker": "ALPACA",
            "trading_api_host": PAPER_BASE_URL,
            "positions_endpoint": POSITIONS_PATH,
            "account_identity_sha256": account_identity_hash(
                account
            ),
            "account_status": account.get("status"),
            "trading_blocked": account.get("trading_blocked"),
            "account_blocked": account.get("account_blocked"),
            "option_position_contract_enrichment_failure_count": (
                len(option_enrichment_failures)
            ),
            "multi_leg_structure_inference_executed": False,
        },
    }

    evidence = {
        "option_enrichment_failures": option_enrichment_failures,
        "raw_position_count": len(raw_positions),
        "normalized_position_count": len(normalized_positions),
        "option_position_count": sum(
            1
            for x in normalized_positions
            if x.get("alpaca_asset_class") == "us_option"
        ),
        "equity_position_count": sum(
            1
            for x in normalized_positions
            if x.get("alpaca_asset_class") == "us_equity"
        ),
        "unbound_option_contract_position_count": sum(
            1
            for x in normalized_positions
            if x.get("structure_binding_status")
            == "UNBOUND_ACCOUNT_CONTRACT_POSITION"
        ),
    }
    return snapshot, evidence
