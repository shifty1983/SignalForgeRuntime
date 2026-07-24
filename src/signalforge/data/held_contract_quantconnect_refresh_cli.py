from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import os
import re
import shutil
from pathlib import Path
from typing import Any


SCHEMA_VERSION = (
    "signalforge_held_contract_quantconnect_research_all_refresh.v1"
)
ARTIFACT_TYPE = (
    "signalforge_held_contract_quantconnect_research_all_refresh"
)

EXPECTED_WINDOWS_SHA256 = (
    "ab6b9b5db4e04f8b8aaa5423e17ffb819656c34cd4a0b1d78f6c54ee2d9e2950"
)
EXPECTED_PROVIDER_CONTRACT_SHA256 = (
    "ce602b46d27c0cd85e9d06582830c9fa568f641342c1b7d2535d3c07b17e152e"
)
EXPECTED_WINDOW_COUNT = 2_107
EXPECTED_MIN_DATE = "2021-06-11"
EXPECTED_MAX_DATE = "2026-06-27"

DEFAULT_CONTRACTS_PER_BATCH = 60
MIN_CONTRACTS_PER_BATCH = 1
MAX_CONTRACTS_PER_BATCH = 100
RESEARCH_CELL_LIMIT_BYTES = 180_000

WINDOWS_RELATIVE = Path(
    "tools/quantconnect/"
    "signalforge_held_contract_external_backfill_contract_windows.csv"
)
PROVIDER_CONTRACT_RELATIVE = Path(
    "tools/quantconnect/"
    "signalforge_held_contract_external_backfill_provider_contract.json"
)
RESEARCH_TEMPLATE_RELATIVE = Path(
    "tools/quantconnect/"
    "signalforge_held_contract_window_backfill_research_direct_template.py"
)

STATE_ROOT_RELATIVE = Path(
    "artifacts/held_contract_quantconnect_refresh"
)
QUEUE_FILENAME = "signalforge_held_contract_qc_refresh_queue.json"
GENERATED_DIRNAME = "generated"
PAYLOAD_DIRNAME = "batch_payloads"
RESULTS_DIRNAME = "batch_results"
INBOX_DIRNAME = "inbox"
REPORT_FILENAME = "signalforge_held_contract_qc_refresh_action_report.json"

BEGIN_MARKER = "SIGNALFORGE_HELD_CONTRACT_BACKFILL_EXPORT_BEGIN"
CHUNK_MARKER = "SIGNALFORGE_HELD_CONTRACT_BACKFILL_EXPORT_CHUNK"
END_MARKER = "SIGNALFORGE_HELD_CONTRACT_BACKFILL_EXPORT_END"


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(
                json.dumps(row, sort_keys=True, default=str) + "\n"
            )
    os.replace(temporary, path)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def as_date(value: Any) -> dt.date:
    text = clean(value)[:10]
    try:
        return dt.date.fromisoformat(text)
    except ValueError as error:
        raise ValueError(f"Invalid ISO date: {value!r}") from error


def as_float(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def normalize_option_symbol(value: Any) -> str:
    return re.sub(r"\s+", "", clean(value).upper())


def state_paths(repo_root: Path) -> dict[str, Path]:
    root = repo_root / STATE_ROOT_RELATIVE
    return {
        "root": root,
        "queue": root / QUEUE_FILENAME,
        "generated": root / GENERATED_DIRNAME,
        "payloads": root / PAYLOAD_DIRNAME,
        "results": root / RESULTS_DIRNAME,
        "inbox": root / INBOX_DIRNAME,
        "report": root / REPORT_FILENAME,
    }


def verify_source_contract(repo_root: Path) -> tuple[Path, Path]:
    windows = repo_root / WINDOWS_RELATIVE
    provider = repo_root / PROVIDER_CONTRACT_RELATIVE

    for path, expected, label in (
        (windows, EXPECTED_WINDOWS_SHA256, "contract-window manifest"),
        (provider, EXPECTED_PROVIDER_CONTRACT_SHA256, "provider contract"),
    ):
        if not path.is_file():
            raise FileNotFoundError(f"Missing {label}: {path}")
        actual = sha256(path)
        if actual != expected:
            raise ValueError(
                f"{label} changed.\nExpected: {expected}\nActual:   {actual}"
            )
    return windows, provider


def load_windows(repo_root: Path) -> list[dict[str, Any]]:
    windows_path, _ = verify_source_contract(repo_root)
    rows = read_csv(windows_path)

    if len(rows) != EXPECTED_WINDOW_COUNT:
        raise ValueError(
            "Contract-window count changed: "
            f"expected {EXPECTED_WINDOW_COUNT}, found {len(rows)}."
        )

    normalized: list[dict[str, Any]] = []
    ids: set[str] = set()
    symbols: set[str] = set()

    for row in rows:
        window_id = clean(row.get("contract_window_id"))
        symbol = normalize_option_symbol(row.get("option_symbol"))
        root = clean(
            row.get("contract_root") or row.get("underlying_symbols")
        ).upper()
        expiration = as_date(row.get("expiration"))
        start = as_date(row.get("request_start_date"))
        end = as_date(row.get("request_end_date"))
        strike = as_float(row.get("strike"))
        right = clean(row.get("option_right")).lower()

        if not window_id or window_id in ids:
            raise ValueError("Contract-window IDs must be unique.")
        if not symbol or symbol in symbols:
            raise ValueError(
                "This workflow requires one consolidated window per exact "
                "option symbol."
            )
        if not root:
            raise ValueError(f"Missing contract root for {window_id}.")
        if strike is None or strike <= 0:
            raise ValueError(f"Invalid strike for {window_id}.")
        if right not in {"call", "put"}:
            raise ValueError(f"Invalid option right for {window_id}.")
        if not (start <= end <= expiration):
            raise ValueError(
                f"Invalid request window for {window_id}: "
                f"{start}..{end}, expiry={expiration}."
            )
        if not symbol.startswith(root):
            raise ValueError(
                f"Option symbol/root mismatch for {window_id}: "
                f"{symbol} / {root}."
            )

        suffix = symbol[len(root):]
        if len(suffix) != 15:
            raise ValueError(
                f"Unexpected compact OSI suffix for {window_id}: {suffix}"
            )

        ids.add(window_id)
        symbols.add(symbol)
        normalized.append(
            {
                "contract_window_id": window_id,
                "request_priority": int(
                    float(row.get("request_priority") or 3)
                ),
                "option_symbol": symbol,
                "contract_root": root,
                "osi_ticker": f"{root} {suffix}",
                "underlying_symbol": root,
                "expiration": expiration.isoformat(),
                "option_right": right,
                "strike": strike,
                "request_start_date": start.isoformat(),
                "request_end_date": end.isoformat(),
                "calendar_days_requested": (end - start).days + 1,
                "request_reasons": clean(row.get("request_reasons")),
                "source_gap_classes": clean(row.get("source_gap_classes")),
            }
        )

    minimum = min(row["request_start_date"] for row in normalized)
    maximum = max(row["request_end_date"] for row in normalized)

    if minimum != EXPECTED_MIN_DATE or maximum != EXPECTED_MAX_DATE:
        raise ValueError(
            f"Contract-window date range changed: {minimum}..{maximum}."
        )
    return normalized


def build_batches(
    windows: list[dict[str, Any]],
    contracts_per_batch: int,
) -> list[dict[str, Any]]:
    if not (
        MIN_CONTRACTS_PER_BATCH
        <= contracts_per_batch
        <= MAX_CONTRACTS_PER_BATCH
    ):
        raise ValueError(
            "contracts_per_batch must be between "
            f"{MIN_CONTRACTS_PER_BATCH} and {MAX_CONTRACTS_PER_BATCH}."
        )

    # Date-first ordering minimizes the history span of each internal batch.
    # Priority remains part of each request and is not changed.
    ordered = sorted(
        windows,
        key=lambda row: (
            row["request_end_date"],
            int(row["request_priority"]),
            row["underlying_symbol"],
            row["option_symbol"],
        ),
    )

    batch_count = math.ceil(len(ordered) / contracts_per_batch)
    batches: list[dict[str, Any]] = []

    for index in range(batch_count):
        requests = ordered[
            index * contracts_per_batch:
            (index + 1) * contracts_per_batch
        ]
        batch_id = (
            f"sf_hcext_qc_research_{index + 1:04d}_of_{batch_count:04d}"
        )
        batches.append(
            {
                "artifact_type":
                    "signalforge_held_contract_quantconnect_research_batch",
                "schema_version": SCHEMA_VERSION,
                "transport_mode": "research_direct_no_object_store",
                "execution_mode": "all_pending_batches_single_cell",
                "batch_id": batch_id,
                "batch_index": index + 1,
                "batch_count": batch_count,
                "request_count": len(requests),
                "minimum_request_date": min(
                    row["request_start_date"] for row in requests
                ),
                "maximum_request_date": max(
                    row["request_end_date"] for row in requests
                ),
                "requests": requests,
            }
        )
    return batches


def render_research_script(
    *,
    template_text: str,
    batches: list[dict[str, Any]],
) -> str:
    if not batches:
        raise ValueError("At least one batch is required.")

    payload = {
        "artifact_type":
            "signalforge_held_contract_quantconnect_research_all_payload",
        "schema_version": SCHEMA_VERSION,
        "transport_mode": "research_direct_no_object_store",
        "execution_mode": "all_pending_batches_single_cell",
        "batch_count": len(batches),
        "request_count": sum(
            int(batch["request_count"]) for batch in batches
        ),
        "batches": batches,
    }
    payload_raw = json.dumps(
        payload,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    payload_b64 = base64.b64encode(
        gzip.compress(payload_raw, compresslevel=9)
    ).decode("ascii")

    rendered = (
        template_text
        .replace("__RUN_ID__", "sf_hcext_qc_research_all_pending")
        .replace("__ALL_BATCH_PAYLOAD_B64__", payload_b64)
    )
    if (
        "__RUN_ID__" in rendered
        or "__ALL_BATCH_PAYLOAD_B64__" in rendered
    ):
        raise ValueError(
            "Research template placeholders were not fully replaced."
        )

    byte_count = len(rendered.encode("utf-8"))
    if byte_count >= RESEARCH_CELL_LIMIT_BYTES:
        raise ValueError(
            "Rendered QuantConnect Research script exceeds "
            f"{RESEARCH_CELL_LIMIT_BYTES:,} bytes: {byte_count:,}."
        )
    return rendered


def load_queue(
    repo_root: Path,
) -> tuple[dict[str, Any], dict[str, Path]]:
    paths = state_paths(repo_root)
    if not paths["queue"].is_file():
        raise FileNotFoundError(
            "The held-contract QuantConnect queue has not been initialized."
        )
    return read_json(paths["queue"]), paths


def action_initialize(
    *,
    repo_root: Path,
    contracts_per_batch: int,
    force: bool,
) -> dict[str, Any]:
    paths = state_paths(repo_root)

    if paths["root"].exists() and force:
        shutil.rmtree(paths["root"])

    if paths["queue"].is_file():
        queue = read_json(paths["queue"])
        if (
            clean(queue.get("source_windows_sha256"))
            == EXPECTED_WINDOWS_SHA256
            and int(queue.get("contracts_per_batch") or 0)
            == contracts_per_batch
            and clean(queue.get("execution_mode"))
            == "all_pending_batches_single_cell"
        ):
            return {
                "action": "initialize",
                "state": "existing_queue_reused",
                "queue_path": str(paths["queue"]),
                "batch_count": len(queue.get("batches") or []),
                "contracts_per_batch": contracts_per_batch,
                "execution_mode": "all_pending_batches_single_cell",
            }
        raise ValueError(
            "An existing queue uses a different manifest, batch size, or "
            "execution mode. Use --force to rebuild it."
        )

    windows = load_windows(repo_root)
    batches = build_batches(windows, contracts_per_batch)

    for path in (
        paths["generated"],
        paths["payloads"],
        paths["results"],
        paths["inbox"],
    ):
        path.mkdir(parents=True, exist_ok=True)

    queue_batches: list[dict[str, Any]] = []
    for batch in batches:
        payload_path = paths["payloads"] / f"{batch['batch_id']}.json"
        write_json(payload_path, batch)
        queue_batches.append(
            {
                "batch_id": batch["batch_id"],
                "batch_index": batch["batch_index"],
                "batch_count": batch["batch_count"],
                "request_count": batch["request_count"],
                "minimum_request_date": batch["minimum_request_date"],
                "maximum_request_date": batch["maximum_request_date"],
                "payload_path": str(payload_path),
                "status": "pending",
                "attempt_count": 0,
                "result_summary_path": None,
            }
        )

    queue = {
        "artifact_type":
            "signalforge_held_contract_quantconnect_research_all_queue",
        "schema_version": SCHEMA_VERSION,
        "transport_mode": "research_direct_no_object_store",
        "execution_mode": "all_pending_batches_single_cell",
        "source_windows_path": str(repo_root / WINDOWS_RELATIVE),
        "source_windows_sha256": EXPECTED_WINDOWS_SHA256,
        "provider_contract_sha256": EXPECTED_PROVIDER_CONTRACT_SHA256,
        "contract_window_count": len(windows),
        "contracts_per_batch": contracts_per_batch,
        "batch_count": len(queue_batches),
        "active_batch_ids": [],
        "batches": queue_batches,
        "history": [],
        "object_store_used": False,
        "canonical_mutation_policy": "none",
        "outcome_fill_authorized": False,
    }
    write_json(paths["queue"], queue)

    return {
        "action": "initialize",
        "state": "queue_created",
        "queue_path": str(paths["queue"]),
        "contract_window_count": len(windows),
        "batch_count": len(queue_batches),
        "contracts_per_batch": contracts_per_batch,
        "execution_mode": "all_pending_batches_single_cell",
        "object_store_used": False,
    }


def _find_batch(
    queue: dict[str, Any],
    batch_id: str,
) -> dict[str, Any]:
    for batch in queue.get("batches") or []:
        if clean(batch.get("batch_id")) == batch_id:
            return batch
    raise KeyError(f"Unknown batch ID: {batch_id}")


def action_start(
    *,
    repo_root: Path,
) -> dict[str, Any]:
    queue, paths = load_queue(repo_root)

    selected_entries = [
        batch
        for batch in queue.get("batches") or []
        if clean(batch.get("status")) in {"pending", "active"}
    ]
    if not selected_entries:
        return {
            "action": "start",
            "state": "all_batches_complete",
            **queue_status(queue),
        }

    selected_batches: list[dict[str, Any]] = []
    for entry in selected_entries:
        if clean(entry.get("status")) == "pending":
            entry["status"] = "active"
            entry["attempt_count"] = int(
                entry.get("attempt_count") or 0
            ) + 1
        selected_batches.append(
            read_json(Path(entry["payload_path"]))
        )

    active_ids = [batch["batch_id"] for batch in selected_batches]
    queue["active_batch_ids"] = active_ids

    research_template = repo_root / RESEARCH_TEMPLATE_RELATIVE
    if not research_template.is_file():
        raise FileNotFoundError(research_template)

    research_text = render_research_script(
        template_text=research_template.read_text(encoding="utf-8"),
        batches=selected_batches,
    )

    paths["generated"].mkdir(parents=True, exist_ok=True)
    research_path = (
        paths["generated"] / "latest_research_all_pending_pull.py"
    )
    research_path.write_text(
        research_text,
        encoding="utf-8",
        newline="\n",
    )

    generation = {
        "action": "start",
        "state": "quantconnect_research_all_batches_ready",
        "transport_mode": "research_direct_no_object_store",
        "execution_mode": "all_pending_batches_single_cell",
        "object_store_used": False,
        "internal_batch_count": len(selected_batches),
        "request_count": sum(
            int(batch["request_count"]) for batch in selected_batches
        ),
        "first_batch_id": selected_batches[0]["batch_id"],
        "last_batch_id": selected_batches[-1]["batch_id"],
        "research_script": str(research_path),
        "research_bytes": research_path.stat().st_size,
        "research_sha256": sha256(research_path),
        "checkpoint_mode": "one_export_block_per_internal_batch",
        "resume_supported": True,
        "operator_sequence": [
            "paste_and_run_single_research_cell",
            "copy_all_completed_export_blocks",
            "run_signalforge_held_contract_quantconnect_refresh_finish",
        ],
        "canonical_mutation_policy": "none",
        "outcome_fill_authorized": False,
    }

    queue["last_generation"] = generation
    write_json(paths["queue"], queue)
    write_json(paths["report"], generation)
    return generation


def _decode_export_block(lines: list[str]) -> dict[str, Any]:
    chunks: dict[int, str] = {}

    for line in lines:
        if not line.startswith(CHUNK_MARKER + " "):
            continue

        parts = line.split(" ", 2)
        if len(parts) != 3:
            raise ValueError("Malformed Research export chunk line.")

        index = int(parts[1])
        if index in chunks:
            raise ValueError(f"Duplicate Research export chunk: {index}.")
        chunks[index] = parts[2].strip()

    if not chunks:
        raise ValueError("No Research export chunks were found.")

    expected_indices = list(range(1, len(chunks) + 1))
    if sorted(chunks) != expected_indices:
        raise ValueError(
            "Research export chunks are incomplete or non-contiguous."
        )

    encoded = "".join(chunks[index] for index in expected_indices)
    try:
        raw = gzip.decompress(base64.b64decode(encoded))
        payload = json.loads(raw.decode("utf-8"))
    except Exception as error:
        raise ValueError(
            "Research export payload could not be decoded."
        ) from error

    if not isinstance(payload, dict):
        raise ValueError("Decoded Research payload must be a JSON object.")
    return payload


def decode_research_exports(text: str) -> dict[str, Any]:
    lines = [line.rstrip("\r\n") for line in text.splitlines()]
    payloads: list[dict[str, Any]] = []
    incomplete_block_count = 0
    index = 0

    while index < len(lines):
        if lines[index] != BEGIN_MARKER:
            index += 1
            continue

        end_index = None
        for candidate in range(index + 1, len(lines)):
            if lines[candidate] == END_MARKER:
                end_index = candidate
                break
            if lines[candidate] == BEGIN_MARKER:
                break

        if end_index is None:
            incomplete_block_count += 1
            index += 1
            continue

        payloads.append(
            _decode_export_block(lines[index + 1:end_index])
        )
        index = end_index + 1

    if not payloads:
        raise ValueError(
            "No complete Research export blocks were found. Copy the output "
            "from the first BEGIN marker through the final completed END "
            "marker."
        )

    batch_ids = [clean(payload.get("batch_id")) for payload in payloads]
    if any(not batch_id for batch_id in batch_ids):
        raise ValueError("A Research export block is missing its batch ID.")
    if len(set(batch_ids)) != len(batch_ids):
        raise ValueError("Duplicate batch IDs were found in Research output.")

    return {
        "payloads": payloads,
        "complete_block_count": len(payloads),
        "incomplete_block_count": incomplete_block_count,
    }


def decode_research_export(text: str) -> dict[str, Any]:
    decoded = decode_research_exports(text)
    if decoded["complete_block_count"] != 1:
        raise ValueError(
            "Expected exactly one Research export block."
        )
    return decoded["payloads"][0]


def validate_batch_payload(
    *,
    batch: dict[str, Any],
    export_payload: dict[str, Any],
) -> dict[str, Any]:
    if clean(export_payload.get("batch_id")) != clean(batch.get("batch_id")):
        raise ValueError(
            "Research export batch ID does not match the queue batch."
        )
    if clean(export_payload.get("transport_mode")) != (
        "research_direct_no_object_store"
    ):
        raise ValueError("Research export transport mode is not direct.")

    request_by_symbol = {
        normalize_option_symbol(row["option_symbol"]): row
        for row in batch.get("requests") or []
    }
    if len(request_by_symbol) != int(batch.get("request_count") or 0):
        raise ValueError("Batch request identities are not unique.")

    part_rows: list[dict[str, Any]] = []
    for part in export_payload.get("parts") or []:
        payload = part.get("payload") if isinstance(part, dict) else None
        if not isinstance(payload, dict):
            continue
        rows = payload.get("rows") or []
        if not isinstance(rows, list):
            raise ValueError("Research export part rows must be a list.")
        for row in rows:
            if isinstance(row, dict):
                part_rows.append(row)

    exact_keys: set[tuple[str, str]] = set()
    valid_rows: list[dict[str, Any]] = []
    diagnostic_rows: list[dict[str, Any]] = []
    row_error_counts: dict[str, int] = {}

    for row in part_rows:
        requested_symbol = normalize_option_symbol(
            row.get("requested_option_symbol") or row.get("option_symbol")
        )
        request = request_by_symbol.get(requested_symbol)
        if request is None:
            raise ValueError(
                "QuantConnect returned an unrequested contract identity: "
                f"{requested_symbol}."
            )

        state = clean(row.get("quote_resolution_state"))
        quote_date_text = clean(row.get("quote_date"))[:10]

        if state != "quote_found":
            diagnostic_rows.append(row)
            key = state or "unknown"
            row_error_counts[key] = row_error_counts.get(key, 0) + 1
            continue

        quote_date = as_date(quote_date_text)
        start = as_date(request["request_start_date"])
        end = as_date(request["request_end_date"])

        if not (start <= quote_date <= end):
            raise ValueError(
                "QuantConnect returned an out-of-window quote: "
                f"{requested_symbol} {quote_date}."
            )

        bid = as_float(row.get("bid"))
        ask = as_float(row.get("ask"))
        if bid is None or ask is None or bid < 0 or ask < bid:
            raise ValueError(
                "A quote_found row violates the bid/ask validity contract."
            )

        key = (requested_symbol, quote_date.isoformat())
        if key in exact_keys:
            raise ValueError(
                f"Duplicate exact contract-date quote returned: {key}."
            )
        exact_keys.add(key)

        valid_rows.append(
            {
                **row,
                "option_symbol": requested_symbol,
                "requested_option_symbol": requested_symbol,
                "quote_date": quote_date.isoformat(),
                "bid": bid,
                "ask": ask,
                "mid": (bid + ask) / 2.0,
                "source": clean(row.get("source"))
                or "quantconnect_research_direct_daily_quotebar",
            }
        )

    manifest = export_payload.get("manifest") or {}
    if clean(manifest.get("batch_id")) != batch["batch_id"]:
        raise ValueError("Research manifest batch ID does not match.")
    if bool(manifest.get("object_store_used")):
        raise ValueError("Research manifest reports Object Store use.")

    found_symbols = {
        normalize_option_symbol(row["option_symbol"])
        for row in valid_rows
    }

    return {
        "valid_rows": valid_rows,
        "diagnostic_rows": diagnostic_rows,
        "valid_quote_row_count": len(valid_rows),
        "valid_contract_count": len(found_symbols),
        "requested_contract_count": len(request_by_symbol),
        "contract_without_valid_quote_count": len(
            set(request_by_symbol) - found_symbols
        ),
        "row_error_counts": dict(sorted(row_error_counts.items())),
        "research_manifest": manifest,
    }


def _save_batch_result(
    *,
    paths: dict[str, Path],
    entry: dict[str, Any],
    batch: dict[str, Any],
    payload: dict[str, Any],
    validation: dict[str, Any],
) -> dict[str, Any]:
    batch_id = batch["batch_id"]
    result_dir = paths["results"] / batch_id
    result_dir.mkdir(parents=True, exist_ok=True)

    rows_path = result_dir / f"{batch_id}_valid_quotes.jsonl"
    diagnostics_path = result_dir / f"{batch_id}_diagnostics.jsonl"
    raw_payload_path = result_dir / f"{batch_id}_research_payload.json"
    summary_path = result_dir / f"{batch_id}_summary.json"

    write_jsonl(rows_path, validation["valid_rows"])
    write_jsonl(diagnostics_path, validation["diagnostic_rows"])
    write_json(raw_payload_path, payload)

    valid_quote_row_count = int(
        validation["valid_quote_row_count"]
    )
    data_ready = valid_quote_row_count > 0
    blockers = (
        []
        if data_ready
        else ["no_valid_quotes_returned_for_batch"]
    )

    summary = {
        "artifact_type":
            "signalforge_held_contract_quantconnect_research_batch_result",
        "schema_version": SCHEMA_VERSION,
        "is_ready": data_ready,
        "data_ready": data_ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "transport_mode": "research_direct_no_object_store",
        "execution_mode": "all_pending_batches_single_cell",
        "object_store_used": False,
        "batch_id": batch_id,
        "batch_index": batch["batch_index"],
        "batch_count": batch["batch_count"],
        "requested_contract_count":
            validation["requested_contract_count"],
        "valid_contract_count": validation["valid_contract_count"],
        "contract_without_valid_quote_count":
            validation["contract_without_valid_quote_count"],
        "valid_quote_row_count": valid_quote_row_count,
        "diagnostic_row_count": len(validation["diagnostic_rows"]),
        "row_error_counts": validation["row_error_counts"],
        "valid_quotes_path": str(rows_path),
        "valid_quotes_sha256": sha256(rows_path),
        "diagnostics_path": str(diagnostics_path),
        "diagnostics_sha256": sha256(diagnostics_path),
        "research_payload_path": str(raw_payload_path),
        "research_payload_sha256": sha256(raw_payload_path),
        "outcome_fill_authorized": False,
        "canonical_mutation_policy": "none",
    }
    write_json(summary_path, summary)

    entry["status"] = "complete"
    entry["result_summary_path"] = str(summary_path)
    return summary


def action_finish(
    *,
    repo_root: Path,
    pasted_export: Path,
) -> dict[str, Any]:
    queue, paths = load_queue(repo_root)

    if not pasted_export.is_file():
        raise FileNotFoundError(pasted_export)

    decoded = decode_research_exports(
        pasted_export.read_text(
            encoding="utf-8-sig",
            errors="replace",
        )
    )

    processed_summaries: list[dict[str, Any]] = []
    skipped_complete_batch_ids: list[str] = []

    for payload in decoded["payloads"]:
        batch_id = clean(payload.get("batch_id"))
        entry = _find_batch(queue, batch_id)

        if clean(entry.get("status")) == "complete":
            skipped_complete_batch_ids.append(batch_id)
            continue

        batch = read_json(Path(entry["payload_path"]))
        validation = validate_batch_payload(
            batch=batch,
            export_payload=payload,
        )
        summary = _save_batch_result(
            paths=paths,
            entry=entry,
            batch=batch,
            payload=payload,
            validation=validation,
        )
        processed_summaries.append(summary)
        queue["history"].append(
            {
                "batch_id": batch_id,
                "action": "finish",
                "result_summary_path":
                    entry["result_summary_path"],
                "valid_quote_row_count":
                    summary["valid_quote_row_count"],
                "valid_contract_count":
                    summary["valid_contract_count"],
            }
        )

    active_ids = {
        clean(batch_id)
        for batch_id in queue.get("active_batch_ids") or []
    }
    queue["active_batch_ids"] = sorted(
        batch_id
        for batch_id in active_ids
        if clean(_find_batch(queue, batch_id).get("status")) != "complete"
    )

    queue["last_finish"] = {
        "processed_batch_count": len(processed_summaries),
        "processed_batch_ids": [
            summary["batch_id"] for summary in processed_summaries
        ],
        "skipped_complete_batch_ids": skipped_complete_batch_ids,
        "complete_block_count": decoded["complete_block_count"],
        "incomplete_block_count": decoded["incomplete_block_count"],
    }
    write_json(paths["queue"], queue)

    processed_valid_quote_row_count = sum(
        int(summary.get("valid_quote_row_count") or 0)
        for summary in processed_summaries
    )
    processed_data_ready_batch_count = sum(
        bool(summary.get("data_ready"))
        for summary in processed_summaries
    )
    processed_blocked_batch_count = (
        len(processed_summaries)
        - processed_data_ready_batch_count
    )

    result = {
        "action": "finish",
        "state": (
            "quantconnect_research_batches_saved"
            if processed_valid_quote_row_count > 0
            else "quantconnect_research_batches_saved_no_valid_quotes"
        ),
        "is_ready": processed_valid_quote_row_count > 0,
        "blocker_count": (
            0 if processed_valid_quote_row_count > 0 else 1
        ),
        "blockers": (
            []
            if processed_valid_quote_row_count > 0
            else ["no_valid_quotes_returned_across_processed_batches"]
        ),
        "processed_valid_quote_row_count":
            processed_valid_quote_row_count,
        "processed_data_ready_batch_count":
            processed_data_ready_batch_count,
        "processed_blocked_batch_count":
            processed_blocked_batch_count,
        "processed_batch_count": len(processed_summaries),
        "processed_batch_ids": [
            summary["batch_id"] for summary in processed_summaries
        ],
        "skipped_complete_batch_count":
            len(skipped_complete_batch_ids),
        "skipped_complete_batch_ids":
            skipped_complete_batch_ids,
        "complete_export_block_count":
            decoded["complete_block_count"],
        "incomplete_export_block_count":
            decoded["incomplete_block_count"],
        **queue_status(queue),
    }
    write_json(paths["report"], result)
    return result


def action_retry(
    *,
    repo_root: Path,
) -> dict[str, Any]:
    queue, paths = load_queue(repo_root)
    reset_ids: list[str] = []

    for entry in queue.get("batches") or []:
        if clean(entry.get("status")) == "active":
            entry["status"] = "pending"
            reset_ids.append(clean(entry.get("batch_id")))

    queue["active_batch_ids"] = []
    if reset_ids:
        queue["history"].append(
            {
                "action": "retry_reset",
                "batch_ids": reset_ids,
            }
        )
    write_json(paths["queue"], queue)

    result = {
        "action": "retry",
        "state": (
            "active_batches_reset_to_pending"
            if reset_ids
            else "no_active_batches"
        ),
        "reset_batch_count": len(reset_ids),
        "reset_batch_ids": reset_ids,
        **queue_status(queue),
    }
    write_json(paths["report"], result)
    return result


def queue_status(queue: dict[str, Any]) -> dict[str, Any]:
    batches = queue.get("batches") or []
    counts: dict[str, int] = {}
    total_valid_rows = 0
    total_valid_contracts = 0

    for batch in batches:
        status = clean(batch.get("status")) or "unknown"
        counts[status] = counts.get(status, 0) + 1

        summary_path = clean(batch.get("result_summary_path"))
        if summary_path and Path(summary_path).is_file():
            try:
                summary = read_json(Path(summary_path))
            except Exception:
                continue
            total_valid_rows += int(
                summary.get("valid_quote_row_count") or 0
            )
            total_valid_contracts += int(
                summary.get("valid_contract_count") or 0
            )

    data_ready_batch_count = 0
    blocked_batch_count = 0
    for batch in batches:
        summary_path = clean(batch.get("result_summary_path"))
        if not summary_path or not Path(summary_path).is_file():
            continue
        try:
            summary = read_json(Path(summary_path))
        except Exception:
            continue
        if bool(summary.get("data_ready")):
            data_ready_batch_count += 1
        elif int(summary.get("blocker_count") or 0) > 0:
            blocked_batch_count += 1

    return {
        "transport_mode": "research_direct_no_object_store",
        "execution_mode": "all_pending_batches_single_cell",
        "object_store_used": False,
        "batch_count": len(batches),
        "data_ready_batch_count": data_ready_batch_count,
        "blocked_batch_count": blocked_batch_count,
        "batch_status_counts": dict(sorted(counts.items())),
        "active_batch_ids":
            list(queue.get("active_batch_ids") or []),
        "completed_batch_count": counts.get("complete", 0),
        "remaining_batch_count":
            len(batches) - counts.get("complete", 0),
        "collected_valid_quote_row_count": total_valid_rows,
        "batch_valid_contract_count_sum": total_valid_contracts,
        "all_batches_transport_complete": (
            len(batches) > 0
            and counts.get("complete", 0) == len(batches)
        ),
        "all_batches_data_ready": (
            len(batches) > 0
            and data_ready_batch_count == len(batches)
        ),
        "all_batches_complete": (
            len(batches) > 0
            and counts.get("complete", 0) == len(batches)
        ),
        "canonical_mutation_policy": "none",
        "outcome_fill_authorized": False,
    }


def action_status(
    *,
    repo_root: Path,
) -> dict[str, Any]:
    queue, paths = load_queue(repo_root)
    result = {
        "action": "status",
        "state": "queue_status_available",
        "queue_path": str(paths["queue"]),
        "contract_window_count":
            int(queue.get("contract_window_count") or 0),
        "contracts_per_batch":
            int(queue.get("contracts_per_batch") or 0),
        **queue_status(queue),
    }
    write_json(paths["report"], result)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=("initialize", "start", "finish", "status", "retry"),
    )
    parser.add_argument("--repo-root", required=True)
    parser.add_argument(
        "--contracts-per-batch",
        type=int,
        default=DEFAULT_CONTRACTS_PER_BATCH,
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--pasted-export")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    repo_root = Path(args.repo_root).resolve()

    if args.action == "initialize":
        result = action_initialize(
            repo_root=repo_root,
            contracts_per_batch=args.contracts_per_batch,
            force=bool(args.force),
        )
    elif args.action == "start":
        result = action_start(repo_root=repo_root)
    elif args.action == "finish":
        if not args.pasted_export:
            raise ValueError("--pasted-export is required for finish.")
        result = action_finish(
            repo_root=repo_root,
            pasted_export=Path(args.pasted_export).resolve(),
        )
    elif args.action == "retry":
        result = action_retry(repo_root=repo_root)
    else:
        result = action_status(repo_root=repo_root)

    print("SF_HELD_CONTRACT_QC_REFRESH_BEGIN")
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    print("SF_HELD_CONTRACT_QC_REFRESH_END")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
