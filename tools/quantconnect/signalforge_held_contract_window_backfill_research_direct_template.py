# SignalForge held-contract QuantConnect Research all-pending pull
#
# Paste this entire script into one QuantConnect Research cell and run it.
# It processes all pending internal batches in one cell.
#
# Memory remains bounded because each internal batch contains at most 60
# option subscriptions and removes its subscriptions before the next batch.
#
# A complete checkpoint export block is printed after every internal batch.
# If the notebook becomes unresponsive, copy all complete blocks and run
# local finish. The next local start generates only the remaining batches.
#
# This script does not read from or write to Object Store.

from AlgorithmImports import *
from datetime import datetime, timedelta
import base64
import gc
import gzip
import hashlib
import json
import math
import sys
import time
import traceback


RUN_ID = "__RUN_ID__"
ALL_BATCH_PAYLOAD_B64 = "__ALL_BATCH_PAYLOAD_B64__"
ROWS_PER_PART = 500
CHARS_PER_PRINT_CHUNK = 5000
SLEEP_EVERY_N_CHUNKS = 10


def decode_all_batches(encoded):
    raw = gzip.decompress(base64.b64decode(encoded))
    value = json.loads(raw.decode("utf-8"))

    if not isinstance(value, dict):
        raise ValueError("All-batch payload must be an object.")
    if str(value.get("execution_mode") or "") != (
        "all_pending_batches_single_cell"
    ):
        raise ValueError("Unexpected execution mode.")
    if not isinstance(value.get("batches"), list):
        raise ValueError("All-batch payload is missing batches.")
    return value


def safe_float(value):
    if value is None:
        return None
    try:
        result = float(value)
    except Exception:
        return None
    return result if math.isfinite(result) else None


def side_close(side):
    if side is None:
        return None

    value = getattr(side, "close", None)
    if value is None:
        value = getattr(side, "Close", None)
    return safe_float(value)


def compact_symbol(value):
    return "".join(str(value or "").upper().split())


def bar_symbol(bar):
    value = getattr(bar, "symbol", None)
    if value is None:
        value = getattr(bar, "Symbol", None)
    return value


def bar_end_time(bar):
    value = getattr(bar, "end_time", None)
    if value is None:
        value = getattr(bar, "EndTime", None)
    return value


def data_dictionary_items(data_dictionary):
    items = getattr(data_dictionary, "items", None)
    if callable(items):
        return items()

    keys = getattr(data_dictionary, "keys", None)
    if callable(keys):
        return [
            (key, data_dictionary[key])
            for key in keys()
        ]

    pairs = []
    for item in data_dictionary:
        key = getattr(item, "key", None)
        if key is None:
            key = getattr(item, "Key", None)

        value = getattr(item, "value", None)
        if value is None:
            value = getattr(item, "Value", None)

        if key is not None and value is not None:
            pairs.append((key, value))
    return pairs


def missing_row(request, lean_symbol, reason, message=""):
    return {
        "artifact_type":
            "signalforge_held_contract_quantconnect_research_quote_row",
        "batch_id": "",
        "contract_window_id": request.get("contract_window_id"),
        "request_priority": request.get("request_priority"),
        "underlying_symbol": request.get("underlying_symbol"),
        "quote_date": "",
        "option_symbol": compact_symbol(request.get("option_symbol")),
        "lean_symbol": str(lean_symbol) if lean_symbol is not None else "",
        "requested_option_symbol":
            compact_symbol(request.get("option_symbol")),
        "expiration": str(request.get("expiration") or "")[:10],
        "strike": safe_float(request.get("strike")),
        "option_right": str(request.get("option_right") or "").lower(),
        "bid": None,
        "ask": None,
        "mid": None,
        "quote_resolution_state": reason,
        "quote_resolution_reason": str(message)[:3500],
        "source": "quantconnect_research_direct_daily_quotebar",
        "source_batch_id": "",
    }


def quote_row(batch_id, request, symbol, bar):
    end_time = bar_end_time(bar)
    if end_time is None:
        return None

    quote_date = end_time.date()
    start = datetime.strptime(
        str(request.get("request_start_date") or "")[:10],
        "%Y-%m-%d",
    ).date()
    end = datetime.strptime(
        str(request.get("request_end_date") or "")[:10],
        "%Y-%m-%d",
    ).date()

    if not (start <= quote_date <= end):
        return None

    bid_side = getattr(bar, "bid", None)
    if bid_side is None:
        bid_side = getattr(bar, "Bid", None)

    ask_side = getattr(bar, "ask", None)
    if ask_side is None:
        ask_side = getattr(bar, "Ask", None)

    bid = side_close(bid_side)
    ask = side_close(ask_side)
    state = "quote_found"
    reason = ""

    if bid is None or ask is None or bid < 0 or ask < bid:
        state = "invalid_quote"
        reason = "bid_or_ask_missing_negative_or_crossed"

    return {
        "artifact_type":
            "signalforge_held_contract_quantconnect_research_quote_row",
        "batch_id": batch_id,
        "contract_window_id": request.get("contract_window_id"),
        "request_priority": request.get("request_priority"),
        "underlying_symbol": request.get("underlying_symbol"),
        "quote_date": quote_date.isoformat(),
        "option_symbol": compact_symbol(request.get("option_symbol")),
        "lean_symbol": str(symbol),
        "requested_option_symbol":
            compact_symbol(request.get("option_symbol")),
        "expiration": str(request.get("expiration") or "")[:10],
        "strike": safe_float(request.get("strike")),
        "option_right": str(request.get("option_right") or "").lower(),
        "bid": bid,
        "ask": ask,
        "mid":
            ((bid + ask) / 2.0)
            if bid is not None and ask is not None
            else None,
        "quote_resolution_state": state,
        "quote_resolution_reason": reason,
        "source": "quantconnect_research_direct_daily_quotebar",
        "source_batch_id": batch_id,
    }


def remove_security_safely(qb, symbol):
    try:
        qb.remove_security(symbol)
    except Exception:
        try:
            qb.RemoveSecurity(symbol)
        except Exception:
            pass


def run_batch(batch):
    batch_id = str(batch.get("batch_id") or "")
    requests = batch.get("requests") or []
    qb = QuantBook()
    qb.set_time_zone(TimeZones.NEW_YORK)

    minimum_start = min(
        datetime.strptime(
            str(request.get("request_start_date") or "")[:10],
            "%Y-%m-%d",
        )
        for request in requests
    )
    maximum_end = max(
        datetime.strptime(
            str(request.get("request_end_date") or "")[:10],
            "%Y-%m-%d",
        )
        for request in requests
    )
    # QuantBook's start date is the latest date available to history
    # requests. Place it after the requested window so every requested bar is
    # historical relative to the QuantBook analysis time.
    latest_history_date = maximum_end + timedelta(days=2)
    qb.set_start_date(
        latest_history_date.year,
        latest_history_date.month,
        latest_history_date.day,
    )
    qb.set_end_date(
        (latest_history_date + timedelta(days=1)).year,
        (latest_history_date + timedelta(days=1)).month,
        (latest_history_date + timedelta(days=1)).day,
    )

    underlying_by_ticker = {}
    request_by_symbol_text = {}
    symbol_by_requested = {}
    option_symbols = []
    errors = []

    try:
        for request in requests:
            requested = compact_symbol(request.get("option_symbol"))
            underlying_ticker = str(
                request.get("underlying_symbol") or ""
            ).upper()

            if underlying_ticker not in underlying_by_ticker:
                underlying_by_ticker[underlying_ticker] = qb.add_equity(
                    underlying_ticker,
                    Resolution.DAILY,
                    data_normalization_mode=DataNormalizationMode.RAW,
                ).symbol

            symbol = SymbolRepresentation.parse_option_ticker_osi(
                str(request.get("osi_ticker") or "")
            )
            if symbol.underlying != underlying_by_ticker[underlying_ticker]:
                raise ValueError(
                    "Parsed option underlying mismatch: "
                    + requested
                    + " / "
                    + str(symbol.underlying)
                    + " / "
                    + str(underlying_by_ticker[underlying_ticker])
                )

            qb.add_option_contract(
                symbol,
                Resolution.DAILY,
                fill_forward=False,
            )
            symbol_text = str(symbol)
            request_by_symbol_text[symbol_text] = request
            symbol_by_requested[requested] = symbol
            option_symbols.append(symbol)

        history = qb.history[QuoteBar](
            option_symbols,
            minimum_start,
            maximum_end + timedelta(days=1),
            Resolution.DAILY,
        )

        rows = []
        observed_keys = set()
        observed_requested = set()
        history_dictionary_count = 0
        history_quote_bar_count = 0

        # History<T>(IEnumerable<Symbol>, ...) returns a sequence of
        # DataDictionary<T> objects, not a flat sequence of QuoteBar objects.
        for data_dictionary in history:
            history_dictionary_count += 1

            for symbol, bar in data_dictionary_items(data_dictionary):
                history_quote_bar_count += 1
                symbol_text = str(symbol)
                request = request_by_symbol_text.get(symbol_text)

                if request is None:
                    continue

                row = quote_row(batch_id, request, symbol, bar)
                if row is None:
                    continue

                key = (
                    row["requested_option_symbol"],
                    row["quote_date"],
                )
                if key in observed_keys:
                    continue

                observed_keys.add(key)
                observed_requested.add(
                    row["requested_option_symbol"]
                )
                rows.append(row)

        for request in requests:
            requested = compact_symbol(request.get("option_symbol"))
            if requested in observed_requested:
                continue

            row = missing_row(
                request,
                symbol_by_requested.get(requested),
                "no_quote_history_in_window",
            )
            row["batch_id"] = batch_id
            row["source_batch_id"] = batch_id
            rows.append(row)

        return rows, errors, {
            "latest_history_date": latest_history_date.date().isoformat(),
            "history_dictionary_count": history_dictionary_count,
            "history_quote_bar_count": history_quote_bar_count,
        }

    except Exception as exc:
        message = str(exc)
        stack = traceback.format_exc()[:3500]
        rows = []

        for request in requests:
            requested = compact_symbol(request.get("option_symbol"))
            errors.append(
                {
                    "batch_id": batch_id,
                    "contract_window_id":
                        request.get("contract_window_id"),
                    "requested_option_symbol": requested,
                    "error_type": "batch_exception",
                    "error_message": message[:3500],
                    "stacktrace_head": stack,
                }
            )
            row = missing_row(
                request,
                symbol_by_requested.get(requested),
                "batch_exception",
                message,
            )
            row["batch_id"] = batch_id
            row["source_batch_id"] = batch_id
            rows.append(row)

        return rows, errors, {
            "latest_history_date": latest_history_date.date().isoformat(),
            "history_dictionary_count": 0,
            "history_quote_bar_count": 0,
        }

    finally:
        for symbol in option_symbols:
            remove_security_safely(qb, symbol)
        for symbol in underlying_by_ticker.values():
            remove_security_safely(qb, symbol)
        del qb
        gc.collect()


def emit_batch_export(batch, rows, errors, history_diagnostics):
    batch_id = str(batch.get("batch_id") or "")
    parts = []
    part_count = max(
        1,
        int(math.ceil(len(rows) / float(ROWS_PER_PART))),
    )

    for index in range(part_count):
        part_rows = rows[
            index * ROWS_PER_PART:
            (index + 1) * ROWS_PER_PART
        ]
        parts.append(
            {
                "part_index": index + 1,
                "payload": {
                    "artifact_type":
                        "signalforge_held_contract_quantconnect_"
                        "research_quote_part",
                    "batch_id": batch_id,
                    "part_index": index + 1,
                    "part_count": part_count,
                    "row_count": len(part_rows),
                    "rows": part_rows,
                },
            }
        )

    valid_count = sum(
        str(row.get("quote_resolution_state") or "") == "quote_found"
        for row in rows
    )

    manifest = {
        "artifact_type":
            "signalforge_held_contract_quantconnect_research_manifest",
        "batch_id": batch_id,
        "transport_mode": "research_direct_no_object_store",
        "execution_mode": "all_pending_batches_single_cell",
        "object_store_used": False,
        "request_count": int(batch.get("request_count") or 0),
        "output_row_count": len(rows),
        "valid_quote_row_count": valid_count,
        "diagnostic_row_count": len(rows) - valid_count,
        "error_count": len(errors),
        "part_count": part_count,
        "fill_forward_used": False,
        "history_resolution": "daily",
        "latest_history_date":
            history_diagnostics.get("latest_history_date"),
        "history_dictionary_count": int(
            history_diagnostics.get("history_dictionary_count") or 0
        ),
        "history_quote_bar_count": int(
            history_diagnostics.get("history_quote_bar_count") or 0
        ),
        "is_ready": valid_count > 0,
        "blockers": (
            []
            if valid_count > 0
            else ["no_valid_quotes_returned_for_batch"]
        ),
    }

    payload = {
        "artifact_type":
            "signalforge_held_contract_quantconnect_research_export",
        "batch_id": batch_id,
        "transport_mode": "research_direct_no_object_store",
        "execution_mode": "all_pending_batches_single_cell",
        "manifest": manifest,
        "parts": parts,
        "errors": {
            "artifact_type":
                "signalforge_held_contract_quantconnect_research_errors",
            "batch_id": batch_id,
            "error_count": len(errors),
            "errors": errors,
        },
    }

    raw = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    compressed = gzip.compress(raw, compresslevel=9)
    encoded = base64.b64encode(compressed).decode("ascii")
    chunks = [
        encoded[index:index + CHARS_PER_PRINT_CHUNK]
        for index in range(0, len(encoded), CHARS_PER_PRINT_CHUNK)
    ]

    print("SIGNALFORGE_HELD_CONTRACT_BACKFILL_EXPORT_BEGIN")
    print("batch_id=" + batch_id)
    print("transport_mode=research_direct_no_object_store")
    print("execution_mode=all_pending_batches_single_cell")
    print("object_store_used=false")
    print("raw_sha256=" + hashlib.sha256(raw).hexdigest())
    print(
        "compressed_sha256="
        + hashlib.sha256(compressed).hexdigest()
    )
    print("chunk_count=" + str(len(chunks)))

    for index, chunk in enumerate(chunks, start=1):
        print(
            "SIGNALFORGE_HELD_CONTRACT_BACKFILL_EXPORT_CHUNK "
            + str(index).zfill(6)
            + " "
            + chunk
        )
        if (
            SLEEP_EVERY_N_CHUNKS > 0
            and index % SLEEP_EVERY_N_CHUNKS == 0
        ):
            time.sleep(0.25)

    print("SIGNALFORGE_HELD_CONTRACT_BACKFILL_EXPORT_END")
    sys.stdout.flush()


all_payload = decode_all_batches(ALL_BATCH_PAYLOAD_B64)
batches = all_payload.get("batches") or []

print(
    "SIGNALFORGE_HELD_CONTRACT_ALL_BATCHES_RUN_BEGIN "
    + RUN_ID
)
print("internal_batch_count=" + str(len(batches)))
print(
    "request_count="
    + str(
        sum(
            int(batch.get("request_count") or 0)
            for batch in batches
        )
    )
)
sys.stdout.flush()

for ordinal, batch in enumerate(batches, start=1):
    batch_id = str(batch.get("batch_id") or "")
    print(
        "SIGNALFORGE_HELD_CONTRACT_BATCH_PROGRESS "
        + str(ordinal)
        + "/"
        + str(len(batches))
        + " "
        + batch_id
        + " START"
    )
    sys.stdout.flush()

    rows, errors, history_diagnostics = run_batch(batch)
    emit_batch_export(
        batch,
        rows,
        errors,
        history_diagnostics,
    )

    print(
        "SIGNALFORGE_HELD_CONTRACT_BATCH_PROGRESS "
        + str(ordinal)
        + "/"
        + str(len(batches))
        + " "
        + batch_id
        + " COMPLETE"
    )
    sys.stdout.flush()

print(
    "SIGNALFORGE_HELD_CONTRACT_ALL_BATCHES_RUN_END "
    + RUN_ID
)
