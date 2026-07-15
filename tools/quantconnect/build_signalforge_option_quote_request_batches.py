from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"
DATE_FIELDS = (
    "required_quote_date", "quote_date", "run_date", "as_of_date",
    "export_date", "market_date", "trade_date", "date",
)
SYMBOL_FIELDS = (
    "underlying_symbol", "requested_underlying_symbol", "symbol",
    "ticker", "underlying",
)
OPTION_SYMBOL_FIELDS = (
    "option_symbol", "requested_option_symbol", "contract_symbol",
)
OCC_SYMBOL_FIELDS = ("occ_symbol", "requested_occ_symbol")
EXPIRATION_FIELDS = (
    "expiration", "expiration_date", "expiry", "expiry_date",
)
STRIKE_FIELDS = ("strike", "strike_price")
RIGHT_FIELDS = ("option_right", "right", "put_call")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def first_present(row: dict[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def normalize_date(value: Any, name: str) -> str:
    text = str(value or "").strip()[:10]
    if not DATE_RE.fullmatch(text):
        raise ValueError(f"Invalid {name}: {value!r}")
    return text


def normalize_symbol(value: Any) -> str:
    text = str(value or "").strip().upper()
    if not text:
        raise ValueError("Missing underlying symbol")
    return text


def normalize_right(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"call", "c", "0"}:
        return "call"
    if text in {"put", "p", "1"}:
        return "put"
    raise ValueError(f"Invalid option right: {value!r}")


def normalize_strike(value: Any) -> tuple[float, str]:
    try:
        strike = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid strike: {value!r}") from exc

    if not math.isfinite(strike) or strike < 0:
        raise ValueError(f"Invalid strike: {value!r}")

    text = format(strike, ".10f").rstrip("0").rstrip(".") or "0"
    return strike, text


def stable_hash(value: str, length: int = 24) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]


def normalize_input_row(
    row: dict[str, Any],
    *,
    line_number: int,
    source_mode: str,
) -> dict[str, Any]:
    quote_date = normalize_date(
        first_present(row, DATE_FIELDS),
        "quote date",
    )
    symbol = normalize_symbol(first_present(row, SYMBOL_FIELDS))
    expiration = normalize_date(
        first_present(row, EXPIRATION_FIELDS),
        "expiration",
    )
    strike, strike_text = normalize_strike(
        first_present(row, STRIKE_FIELDS)
    )
    option_right = normalize_right(
        first_present(row, RIGHT_FIELDS)
    )

    exact_key = "|".join(
        (symbol, quote_date, expiration, strike_text, option_right)
    )

    option_symbol = first_present(row, OPTION_SYMBOL_FIELDS)
    occ_symbol = first_present(row, OCC_SYMBOL_FIELDS)

    contract = {
        "option_symbol": str(option_symbol) if option_symbol else None,
        "occ_symbol": str(occ_symbol) if occ_symbol else None,
        "expiration": expiration,
        "strike": strike,
        "option_right": option_right,
        "exact_key": exact_key,
        "source_mode": source_mode,
        "source_line_number": line_number,
    }

    for name in ("quantity", "role", "selected_strategy"):
        if row.get(name) not in (None, ""):
            contract[name] = row[name]

    return {
        "symbol": symbol,
        "quote_date": quote_date,
        "exact_key": exact_key,
        "contract": contract,
    }


def load_normalized(
    path: Path,
    *,
    source_mode: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = []
    seen = set()
    malformed = []
    duplicate_count = 0

    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue

            try:
                raw = json.loads(line)
                if not isinstance(raw, dict):
                    raise ValueError("Input row must be a JSON object")

                normalized = normalize_input_row(
                    raw,
                    line_number=line_number,
                    source_mode=source_mode,
                )

                if normalized["exact_key"] in seen:
                    duplicate_count += 1
                    continue

                seen.add(normalized["exact_key"])
                rows.append(normalized)

            except Exception as exc:
                malformed.append({
                    "line_number": line_number,
                    "error": f"{type(exc).__name__}: {exc}",
                })

    rows.sort(
        key=lambda row: (
            row["quote_date"],
            row["symbol"],
            row["contract"]["expiration"],
            row["contract"]["strike"],
            row["contract"]["option_right"],
        )
    )

    return rows, {
        "input_path": str(path),
        "source_mode": source_mode,
        "normalized_contract_count": len(rows),
        "duplicate_exact_key_count": duplicate_count,
        "malformed_count": len(malformed),
        "malformed_samples": malformed[:20],
    }


def build_requests(
    normalized_rows: list[dict[str, Any]],
    *,
    max_contracts_per_request: int,
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for row in normalized_rows:
        grouped[(row["quote_date"], row["symbol"])].append(
            row["contract"]
        )

    requests = []

    for (quote_date, symbol), contracts in sorted(grouped.items()):
        for part_index, start in enumerate(
            range(0, len(contracts), max_contracts_per_request),
            start=1,
        ):
            part = contracts[start:start + max_contracts_per_request]
            seed = f"{quote_date}|{symbol}|" + "|".join(
                contract["exact_key"] for contract in part
            )
            requests.append({
                "artifact_type": "signalforge_option_quote_request",
                "schema_version": SCHEMA_VERSION,
                "request_id": "sf_oqr_" + stable_hash(seed),
                "symbol": symbol,
                "quote_date": quote_date,
                "request_part_index": part_index,
                "contract_count": len(part),
                "contracts": part,
            })

    return requests


def build_batches(
    requests: list[dict[str, Any]],
    *,
    max_contracts_per_batch: int,
    source_mode: str,
) -> list[dict[str, Any]]:
    batches = []
    current = []
    current_count = 0

    def flush() -> None:
        nonlocal current, current_count
        if not current:
            return

        batch_id = (
            "signalforge_option_quote_batch_"
            + str(len(batches) + 1).zfill(5)
        )
        batches.append({
            "artifact_type": "signalforge_option_quote_request_batch",
            "schema_version": SCHEMA_VERSION,
            "batch_id": batch_id,
            "source_mode": source_mode,
            "request_count": len(current),
            "contract_count": current_count,
            "requests": current,
        })
        current = []
        current_count = 0

    for request in requests:
        count = int(request["contract_count"])
        if count > max_contracts_per_batch:
            raise ValueError(
                f"Request {request['request_id']} exceeds batch cap"
            )

        if current and current_count + count > max_contracts_per_batch:
            flush()

        current.append(request)
        current_count += count

    flush()
    return batches


def write_outputs(
    *,
    output_dir: Path,
    requests: list[dict[str, Any]],
    batches: list[dict[str, Any]],
    input_report: dict[str, Any],
    source_mode: str,
    max_contracts_per_batch: int,
    max_contracts_per_request: int,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    batches_dir = output_dir / "batches"
    batches_dir.mkdir(parents=True, exist_ok=True)

    requests_path = (
        output_dir / "signalforge_option_quote_requests.jsonl"
    )
    requests_path.write_text(
        "\n".join(
            json.dumps(request, sort_keys=True, separators=(",", ":"))
            for request in requests
        ) + ("\n" if requests else ""),
        encoding="utf-8",
    )

    inventory = []

    for batch in batches:
        batch_id = batch["batch_id"]
        raw = json.dumps(
            batch,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        compressed = gzip.compress(raw, compresslevel=9)
        encoded = base64.b64encode(compressed).decode("ascii")

        json_path = batches_dir / f"{batch_id}.json"
        payload_path = batches_dir / f"{batch_id}.json.gz.b64.txt"
        json_path.write_bytes(raw)
        payload_path.write_text(encoded + "\n", encoding="ascii")

        inventory.append({
            "batch_id": batch_id,
            "request_count": batch["request_count"],
            "contract_count": batch["contract_count"],
            "json_path": str(json_path),
            "payload_path": str(payload_path),
            "raw_bytes": len(raw),
            "compressed_bytes": len(compressed),
            "compressed_sha256": hashlib.sha256(
                compressed
            ).hexdigest(),
        })

    dates = sorted({request["quote_date"] for request in requests})
    symbols = sorted({request["symbol"] for request in requests})
    contract_count = sum(
        int(request["contract_count"]) for request in requests
    )

    summary = {
        "adapter_type": "signalforge_option_quote_request_batch_builder",
        "artifact_type": "signalforge_option_quote_request_batch_manifest",
        "schema_version": SCHEMA_VERSION,
        "is_ready": (
            input_report["malformed_count"] == 0
            and contract_count > 0
            and bool(batches)
        ),
        "source_mode": source_mode,
        "input": input_report,
        "request_count": len(requests),
        "contract_count": contract_count,
        "batch_count": len(batches),
        "date_count": len(dates),
        "symbol_count": len(symbols),
        "dates": dates,
        "max_contracts_per_request": max_contracts_per_request,
        "max_contracts_per_batch": max_contracts_per_batch,
        "requests_path": str(requests_path),
        "batch_inventory": inventory,
        "data_mutation_policy": "read_only_input_no_canonical_mutation",
    }

    summary_path = (
        output_dir
        / "signalforge_option_quote_request_batch_manifest.json"
    )
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    summary["summary_path"] = str(summary_path)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Normalize repair or daily-discovery option quote rows "
            "into deterministic bounded QCAlgorithm batches."
        )
    )
    parser.add_argument("--input-manifest", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument(
        "--source-mode",
        required=True,
        choices=("repair", "daily_refresh"),
    )
    parser.add_argument(
        "--max-contracts-per-batch",
        type=int,
        default=5000,
    )
    parser.add_argument(
        "--max-contracts-per-request",
        type=int,
        default=1000,
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()

    if args.max_contracts_per_batch <= 0:
        raise ValueError("--max-contracts-per-batch must be positive")
    if args.max_contracts_per_request <= 0:
        raise ValueError("--max-contracts-per-request must be positive")
    if args.max_contracts_per_request > args.max_contracts_per_batch:
        raise ValueError(
            "--max-contracts-per-request cannot exceed batch cap"
        )

    normalized, input_report = load_normalized(
        args.input_manifest,
        source_mode=args.source_mode,
    )
    requests = build_requests(
        normalized,
        max_contracts_per_request=args.max_contracts_per_request,
    )
    batches = build_batches(
        requests,
        max_contracts_per_batch=args.max_contracts_per_batch,
        source_mode=args.source_mode,
    )
    summary = write_outputs(
        output_dir=args.output_dir,
        requests=requests,
        batches=batches,
        input_report=input_report,
        source_mode=args.source_mode,
        max_contracts_per_batch=args.max_contracts_per_batch,
        max_contracts_per_request=args.max_contracts_per_request,
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    if not summary["is_ready"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
