from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterable, Mapping

MODEL_ID = "signalforge_alpaca_option_contract_multiplier_authority_v100"
MODEL_VERSION = "1.0.0"

PAPER_BASE_URL = "https://paper-api.alpaca.markets"
CONTRACTS_PATH = "/v2/options/contracts"
CONTRACT_PATH = "/v2/options/contracts/{symbol_or_id}"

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
            "alpaca_credentials_missing:set APCA_API_KEY_ID and "
            "APCA_API_SECRET_KEY in this PowerShell session"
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
    params: Mapping[str, Any] | None = None,
    timeout_seconds: float = 30.0,
    max_attempts: int = 5,
) -> Any:
    if not path.startswith("/"):
        raise ValueError("path_must_begin_with_slash")

    query = ""
    if params:
        cleaned = {
            k: v
            for k, v in params.items()
            if v is not None and v != ""
        }
        if cleaned:
            query = "?" + urllib.parse.urlencode(cleaned)

    url = PAPER_BASE_URL + path + query
    headers = {
        "APCA-API-KEY-ID": credentials["api_key"],
        "APCA-API-SECRET-KEY": credentials["api_secret"],
        "Accept": "application/json",
        "User-Agent": "SignalForge-Alpaca-Multiplier/1.0",
    }

    last_error = None
    for attempt in range(1, max_attempts + 1):
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(
                request,
                timeout=timeout_seconds,
            ) as response:
                raw = response.read()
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
            time.sleep(min(2.0 ** (attempt - 1), 8.0))

    raise RuntimeError(f"alpaca_request_failed:{path}:{last_error}")


def get_contracts_page(
    *,
    credentials: Mapping[str, str],
    underlying_symbols: Iterable[str],
    expiration_date_gte: str,
    expiration_date_lte: str,
    page_token: str | None = None,
    limit: int = 10000,
) -> dict[str, Any]:
    payload = _request_json(
        CONTRACTS_PATH,
        credentials=credentials,
        params={
            "underlying_symbols": ",".join(
                sorted({str(x).upper() for x in underlying_symbols})
            ),
            "expiration_date_gte": expiration_date_gte,
            "expiration_date_lte": expiration_date_lte,
            "limit": int(limit),
            "page_token": page_token,
        },
    )
    if not isinstance(payload, dict):
        raise RuntimeError("alpaca_contracts_response_not_object")
    contracts = payload.get("option_contracts")
    if not isinstance(contracts, list):
        raise RuntimeError("alpaca_contracts_response_missing_option_contracts")
    return payload


def get_contract(
    symbol_or_id: str,
    *,
    credentials: Mapping[str, str],
) -> dict[str, Any]:
    encoded = urllib.parse.quote(str(symbol_or_id), safe="")
    payload = _request_json(
        CONTRACT_PATH.format(symbol_or_id=encoded),
        credentials=credentials,
    )
    if not isinstance(payload, dict):
        raise RuntimeError("alpaca_contract_response_not_object")
    return payload


def validate_contract_multiplier(
    contract: Mapping[str, Any],
) -> dict[str, Any]:
    symbol = str(contract.get("symbol") or "").strip().upper()
    if not symbol:
        raise ValueError("contract_symbol_missing")

    size_raw = contract.get("size")
    if size_raw is None or isinstance(size_raw, bool):
        raise ValueError(f"{symbol}:size_missing")

    try:
        size = float(size_raw)
    except Exception as exc:
        raise ValueError(f"{symbol}:size_nonfinite") from exc

    if not math.isfinite(size) or size <= 0:
        raise ValueError(f"{symbol}:size_not_positive_finite")

    return {
        "contract_identifier": symbol,
        "contract_multiplier": size,
        "multiplier_source": "ALPACA_OPTION_CONTRACT_SIZE",
        "alpaca_contract_id": contract.get("id"),
        "underlying_symbol": contract.get("underlying_symbol"),
        "expiration_date": contract.get("expiration_date"),
        "option_type": contract.get("type"),
        "strike_price": contract.get("strike_price"),
        "status": contract.get("status"),
        "tradable": contract.get("tradable"),
    }
