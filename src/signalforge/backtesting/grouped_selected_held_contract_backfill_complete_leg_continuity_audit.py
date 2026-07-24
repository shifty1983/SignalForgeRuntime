from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import time
import zipfile
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


SCHEMA_VERSION = (
    "signalforge_grouped_selected_held_contract_backfill_"
    "complete_leg_continuity_audit.v1_0_0"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_held_contract_backfill_"
    "complete_leg_continuity_audit"
)

EXPECTED_DELIVERY_ZIP_SHA256 = (
    "42109aa075549d037e6f9630776351190c1c78f27ecd7b5cb3a0252183087fe3"
)
EXPECTED_DELIVERY_TREE_SHA256 = (
    "0de7bc59bc5b14ee2331026aaea01a05134bdd64b59ba65304b142cd51009b24"
)
EXPECTED_DELIVERY_FILE_COUNT = 185
EXPECTED_DELIVERY_BATCH_COUNT = 36
EXPECTED_DELIVERY_REQUEST_COUNT = 2_107
EXPECTED_DELIVERY_VALID_CONTRACT_COUNT = 2_001
EXPECTED_DELIVERY_VALID_QUOTE_ROW_COUNT = 25_654

EXPECTED_RIGHT_CENSORING_SUMMARY_SHA256 = (
    "de2fbd563f3371c2da68eb3b6a15723732e96ac9dfd577a525163102270f3970"
)
EXPECTED_STRUCTURE_CLASSIFICATION_SHA256 = (
    "de6f049448541f456f8237dcf0baa6139b502588d20afdee75e0bd0572ba05e4"
)
EXPECTED_LEG_QUOTE_SCOPE_SHA256 = (
    "acab98f643e69f3e71143fd37451ce9ce3ef8c5a1bc0c8595fb4083b2f976ded"
)
EXPECTED_QUOTES_VALID_SHA256 = (
    "8ba896bd4556d713dfdf8e68d070efb416d4c2912b5941b6278b1dce4b141321"
)

EXPECTED_STRUCTURE_COUNT = 1_544
EXPECTED_SELECTED_LEG_ROW_COUNT = 3_623
EXPECTED_RIGHT_CENSORING_CLASS = (
    "contract_history_truncated_while_source_continued"
)
EXTERNAL_LAYER_ID = "L900_QUANTCONNECT_HELD_CONTRACT_BACKFILL"
EXTERNAL_LAYER_TYPE = "quantconnect_research_daily_quotebar"
EXTERNAL_SOURCE_PATH = (
    "external://quantconnect/research/daily-quotebar/"
    "held-contract-backfill"
)
EXTERNAL_SOURCE_PRIORITY = 1
ORIGINAL_SOURCE_PRIORITY = 0
ROW_TOLERANCE = 1e-9


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def normalize_option_symbol(value: Any) -> str:
    return re.sub(r"\s+", "", clean(value).upper())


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


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(
            dict(value),
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def write_jsonl(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(
                json.dumps(dict(row), sort_keys=True, default=str)
                + "\n"
            )
    os.replace(temporary, path)


def write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                fields.append(key)

    with path.open(
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as handle:
        if not fields:
            handle.write("")
            return
        writer = csv.DictWriter(
            handle,
            fieldnames=fields,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def relation_columns(
    connection: Any,
    relation_name: str,
) -> set[str]:
    return {
        clean(row[0])
        for row in connection.execute(
            f"DESCRIBE SELECT * FROM {relation_name}"
        ).fetchall()
    }


def query_dicts(
    connection: Any,
    sql: str,
) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [
        description[0]
        for description in cursor.description
    ]
    return [
        dict(zip(columns, row))
        for row in cursor.fetchall()
    ]


def latest_ready_right_censoring_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_grouped_selected_winner_right_censoring_"
        "construction_audit_summary.json"
    )
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob(filename),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    for path in candidates:
        try:
            value = read_json(path)
        except Exception:
            continue

        metrics = value.get("metrics") or {}
        if (
            sha256(path) == EXPECTED_RIGHT_CENSORING_SUMMARY_SHA256
            and bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and int(
                metrics.get("history_ended_structure_count") or 0
            )
            == EXPECTED_STRUCTURE_COUNT
            and int(
                metrics.get("history_ended_leg_row_count") or 0
            )
            == EXPECTED_SELECTED_LEG_ROW_COUNT
            and (
                metrics.get("right_censoring_class_counts") or {}
            )
            == {
                EXPECTED_RIGHT_CENSORING_CLASS:
                    EXPECTED_STRUCTURE_COUNT
            }
        ):
            return path, value

    raise FileNotFoundError(
        "No ready pinned right-censoring construction audit "
        "summary was found."
    )


def discover_inputs(
    repo_root: Path,
) -> dict[str, Any]:
    summary_path, summary = latest_ready_right_censoring_summary(
        repo_root
    )
    paths = summary.get("paths") or {}
    inputs = summary.get("inputs") or {}

    structure_path = Path(clean(paths.get("structure_classification")))
    leg_path = Path(clean(paths.get("leg_quote_scope")))
    quotes_valid_path = Path(clean(inputs.get("quotes_valid_path")))

    required = (
        (
            structure_path,
            EXPECTED_STRUCTURE_CLASSIFICATION_SHA256,
            "right-censoring structure classification",
        ),
        (
            leg_path,
            EXPECTED_LEG_QUOTE_SCOPE_SHA256,
            "right-censoring selected-leg quote scope",
        ),
        (
            quotes_valid_path,
            EXPECTED_QUOTES_VALID_SHA256,
            "validated continuity quote warehouse",
        ),
    )

    for path, expected, label in required:
        if not path.is_file():
            raise FileNotFoundError(f"Missing {label}: {path}")
        actual = sha256(path)
        if actual != expected:
            raise ValueError(
                f"{label} changed.\n"
                f"Expected: {expected}\n"
                f"Actual:   {actual}"
            )

    return {
        "right_censoring_summary_path": summary_path,
        "right_censoring_summary": summary,
        "structure_path": structure_path,
        "leg_path": leg_path,
        "quotes_valid_path": quotes_valid_path,
    }


def canonical_delivery_tree(
    delivery_path: Path,
) -> dict[str, Any]:
    delivery_path = delivery_path.resolve()
    if not delivery_path.exists():
        raise FileNotFoundError(delivery_path)

    file_bytes: dict[str, bytes] = {}
    source_type: str
    source_zip_sha256: str | None = None

    if delivery_path.is_file():
        if delivery_path.suffix.lower() != ".zip":
            raise ValueError(
                "Delivery source must be a directory or ZIP file."
            )
        source_type = "zip"
        source_zip_sha256 = sha256(delivery_path)
        with zipfile.ZipFile(delivery_path) as archive:
            infos = [
                info
                for info in archive.infolist()
                if not info.is_dir()
            ]
            names = [info.filename for info in infos]
            prefix = ""
            expected_prefix = (
                "held_contract_quantconnect_refresh/"
            )
            if all(
                name.startswith(expected_prefix)
                for name in names
            ):
                prefix = expected_prefix

            for info in infos:
                relative = info.filename
                if prefix:
                    relative = relative[len(prefix):]
                relative = relative.replace("\\", "/").lstrip("/")
                if not relative:
                    continue
                if relative in file_bytes:
                    raise ValueError(
                        "Duplicate relative path in delivery ZIP: "
                        f"{relative}"
                    )
                file_bytes[relative] = archive.read(info.filename)

    elif delivery_path.is_dir():
        source_type = "directory"
        for path in sorted(delivery_path.rglob("*")):
            if not path.is_file():
                continue
            relative = (
                path.relative_to(delivery_path)
                .as_posix()
                .lstrip("/")
            )
            if relative in file_bytes:
                raise ValueError(
                    "Duplicate relative path in delivery directory: "
                    f"{relative}"
                )
            file_bytes[relative] = path.read_bytes()
    else:
        raise ValueError(
            "Delivery source must be a directory or ZIP file."
        )

    inventory = [
        {
            "relative_path": relative,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        for relative, data in sorted(file_bytes.items())
    ]
    tree_payload = json.dumps(
        inventory,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    tree_sha256 = hashlib.sha256(tree_payload).hexdigest()

    return {
        "delivery_path": delivery_path,
        "source_type": source_type,
        "source_zip_sha256": source_zip_sha256,
        "tree_sha256": tree_sha256,
        "file_count": len(file_bytes),
        "file_bytes": file_bytes,
        "inventory": inventory,
    }


def _member_by_basename(
    members: Sequence[str],
    basename: str,
) -> str:
    matches = [
        member
        for member in members
        if Path(member).name == basename
    ]
    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one {basename} in delivery source; "
            f"found {len(matches)}."
        )
    return matches[0]


def _parse_jsonl_bytes(data: bytes) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in data.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError("Delivery JSONL row is not an object.")
        rows.append(value)
    return rows


def _finite_float(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def validate_delivery_source(
    *,
    delivery_path: Path,
    cache_root: Path,
    strict_hash: bool = True,
) -> dict[str, Any]:
    delivery = canonical_delivery_tree(delivery_path)
    file_bytes = delivery["file_bytes"]
    members = sorted(file_bytes)

    if strict_hash:
        if (
            clean(delivery["tree_sha256"])
            != EXPECTED_DELIVERY_TREE_SHA256
        ):
            raise ValueError(
                "QuantConnect delivery content tree changed.\n"
                f"Expected: {EXPECTED_DELIVERY_TREE_SHA256}\n"
                f"Actual:   {delivery['tree_sha256']}"
            )
        if int(delivery["file_count"]) != EXPECTED_DELIVERY_FILE_COUNT:
            raise ValueError(
                "QuantConnect delivery file count changed: "
                f"{delivery['file_count']}."
            )

    cache_root.mkdir(parents=True, exist_ok=True)
    valid_output = cache_root / "quantconnect_valid_quotes.jsonl"
    diagnostic_output = (
        cache_root / "quantconnect_quote_diagnostics.jsonl"
    )
    request_output = (
        cache_root / "quantconnect_contract_requests.jsonl"
    )
    contract_status_output = (
        cache_root / "quantconnect_contract_status.csv"
    )

    queue_name = _member_by_basename(
        members,
        "signalforge_held_contract_qc_refresh_queue.json",
    )
    report_name = _member_by_basename(
        members,
        "signalforge_held_contract_qc_refresh_action_report.json",
    )
    install_name = _member_by_basename(
        members,
        "signalforge_held_contract_quantconnect_refresh_install.json",
    )

    queue = json.loads(
        file_bytes[queue_name].decode("utf-8-sig")
    )
    report = json.loads(
        file_bytes[report_name].decode("utf-8-sig")
    )
    install = json.loads(
        file_bytes[install_name].decode("utf-8-sig")
    )

    batch_payload_names = sorted(
        name
        for name in members
        if name.startswith("batch_payloads/")
        and name.endswith(".json")
    )
    summary_names = sorted(
        name
        for name in members
        if name.startswith("batch_results/")
        and name.endswith("_summary.json")
    )
    research_payload_names = sorted(
        name
        for name in members
        if name.endswith("_research_payload.json")
    )
    valid_names = sorted(
        name
        for name in members
        if name.endswith("_valid_quotes.jsonl")
    )
    diagnostic_names = sorted(
        name
        for name in members
        if name.endswith("_diagnostics.jsonl")
    )

    counts = {
        len(batch_payload_names),
        len(summary_names),
        len(research_payload_names),
        len(valid_names),
        len(diagnostic_names),
    }
    if len(counts) != 1:
        raise ValueError(
            "Delivery batch component counts do not reconcile."
        )
    batch_count = len(batch_payload_names)
    if strict_hash and batch_count != EXPECTED_DELIVERY_BATCH_COUNT:
        raise ValueError(
            f"Delivery batch count changed: {batch_count}."
        )

    batch_payloads: dict[str, dict[str, Any]] = {}
    for name in batch_payload_names:
        payload = json.loads(
            file_bytes[name].decode("utf-8-sig")
        )
        batch_payloads[payload["batch_id"]] = payload

    summaries: dict[str, tuple[str, dict[str, Any]]] = {}
    for name in summary_names:
        payload = json.loads(
            file_bytes[name].decode("utf-8-sig")
        )
        summaries[payload["batch_id"]] = (name, payload)

    research_payloads: dict[
        str,
        tuple[str, dict[str, Any]],
    ] = {}
    for name in research_payload_names:
        payload = json.loads(
            file_bytes[name].decode("utf-8-sig")
        )
        research_payloads[payload["batch_id"]] = (
            name,
            payload,
        )

    valid_name_by_batch = {
        Path(name).name.replace("_valid_quotes.jsonl", ""):
            name
        for name in valid_names
    }
    diagnostic_name_by_batch = {
        Path(name).name.replace("_diagnostics.jsonl", ""):
            name
        for name in diagnostic_names
    }

    if not (
        set(batch_payloads)
        == set(summaries)
        == set(research_payloads)
        == set(valid_name_by_batch)
        == set(diagnostic_name_by_batch)
    ):
        raise ValueError(
            "Delivery batch IDs do not reconcile across components."
        )

    request_rows: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    diagnostic_rows: list[dict[str, Any]] = []
    exact_keys: set[tuple[str, str]] = set()
    request_symbols: set[str] = set()

    for batch_id in sorted(batch_payloads):
        batch = batch_payloads[batch_id]
        _, summary = summaries[batch_id]
        research_name, research = research_payloads[batch_id]
        valid_name = valid_name_by_batch[batch_id]
        diagnostic_name = diagnostic_name_by_batch[batch_id]

        batch_valid = _parse_jsonl_bytes(
            file_bytes[valid_name]
        )
        batch_diagnostics = _parse_jsonl_bytes(
            file_bytes[diagnostic_name]
        )

        if (
            hashlib.sha256(
                file_bytes[valid_name]
            ).hexdigest()
            != clean(summary.get("valid_quotes_sha256"))
        ):
            raise ValueError(
                f"Valid-quote hash mismatch: {batch_id}"
            )
        if (
            hashlib.sha256(
                file_bytes[diagnostic_name]
            ).hexdigest()
            != clean(summary.get("diagnostics_sha256"))
        ):
            raise ValueError(
                f"Diagnostic hash mismatch: {batch_id}"
            )
        if (
            hashlib.sha256(
                file_bytes[research_name]
            ).hexdigest()
            != clean(summary.get("research_payload_sha256"))
        ):
            raise ValueError(
                f"Research payload hash mismatch: {batch_id}"
            )

        if len(batch_valid) != int(
            summary.get("valid_quote_row_count") or 0
        ):
            raise ValueError(
                f"Valid-row count mismatch: {batch_id}"
            )
        if len(batch_diagnostics) != int(
            summary.get("diagnostic_row_count") or 0
        ):
            raise ValueError(
                f"Diagnostic count mismatch: {batch_id}"
            )

        manifest = research.get("manifest") or {}
        if bool(manifest.get("object_store_used")):
            raise ValueError(
                f"Object Store use reported: {batch_id}"
            )
        if not bool(summary.get("data_ready")):
            raise ValueError(
                f"Delivery batch is not data-ready: {batch_id}"
            )
        if int(summary.get("blocker_count") or 0) != 0:
            raise ValueError(
                f"Delivery batch has blockers: {batch_id}"
            )

        request_by_symbol: dict[str, dict[str, Any]] = {}
        for request in batch.get("requests") or []:
            symbol = normalize_option_symbol(
                request.get("option_symbol")
            )
            if not symbol or symbol in request_symbols:
                raise ValueError(
                    "Delivery request identities are not unique."
                )
            request_symbols.add(symbol)
            request_by_symbol[symbol] = request
            request_rows.append(
                {
                    **request,
                    "option_symbol": symbol,
                    "source_batch_id": batch_id,
                }
            )

        for row in batch_valid:
            symbol = normalize_option_symbol(
                row.get("requested_option_symbol")
                or row.get("option_symbol")
            )
            request = request_by_symbol.get(symbol)
            if request is None:
                raise ValueError(
                    f"Unrequested valid quote identity: {symbol}"
                )

            quote_date = dt.date.fromisoformat(
                clean(row.get("quote_date"))[:10]
            )
            start = dt.date.fromisoformat(
                clean(request.get("request_start_date"))[:10]
            )
            end = dt.date.fromisoformat(
                clean(request.get("request_end_date"))[:10]
            )
            if not start <= quote_date <= end:
                raise ValueError(
                    f"Out-of-window valid quote: "
                    f"{symbol} {quote_date}"
                )

            bid = _finite_float(row.get("bid"))
            ask = _finite_float(row.get("ask"))
            mid = _finite_float(row.get("mid"))
            if (
                bid is None
                or ask is None
                or mid is None
                or bid < 0
                or ask < bid
                or abs(mid - ((bid + ask) / 2.0))
                    > ROW_TOLERANCE
            ):
                raise ValueError(
                    f"Invalid quote marked valid: "
                    f"{symbol} {quote_date}"
                )

            key = (symbol, quote_date.isoformat())
            if key in exact_keys:
                raise ValueError(
                    f"Duplicate external exact key: {key}"
                )
            exact_keys.add(key)

            valid_rows.append(
                {
                    **row,
                    "option_symbol_norm": symbol,
                    "quote_date": quote_date.isoformat(),
                    "bid": bid,
                    "ask": ask,
                    "mid": mid,
                    "layer_id": EXTERNAL_LAYER_ID,
                    "layer_type": EXTERNAL_LAYER_TYPE,
                    "source_path": EXTERNAL_SOURCE_PATH,
                }
            )

        diagnostic_rows.extend(batch_diagnostics)

    requested_count = len(request_rows)
    valid_contract_count = len(
        {
            row["option_symbol_norm"]
            for row in valid_rows
        }
    )

    if strict_hash:
        if requested_count != EXPECTED_DELIVERY_REQUEST_COUNT:
            raise ValueError(
                "Delivery request count changed: "
                f"{requested_count}."
            )
        if (
            valid_contract_count
            != EXPECTED_DELIVERY_VALID_CONTRACT_COUNT
        ):
            raise ValueError(
                "Delivery valid-contract count changed: "
                f"{valid_contract_count}."
            )
        if (
            len(valid_rows)
            != EXPECTED_DELIVERY_VALID_QUOTE_ROW_COUNT
        ):
            raise ValueError(
                "Delivery valid-quote row count changed: "
                f"{len(valid_rows)}."
            )

    if bool(report.get("object_store_used")):
        raise ValueError("Delivery report shows Object Store use.")
    if int(report.get("blocked_batch_count") or 0) != 0:
        raise ValueError("Delivery report contains blocked batches.")
    if int(report.get("data_ready_batch_count") or 0) != batch_count:
        raise ValueError(
            "Delivery report data-ready batch count mismatch."
        )
    if not bool(report.get("all_batches_data_ready")):
        raise ValueError(
            "Delivery report is not fully data-ready."
        )
    if bool(install.get("object_store_used")):
        raise ValueError(
            "Delivery install manifest shows Object Store use."
        )

    write_jsonl(valid_output, valid_rows)
    write_jsonl(diagnostic_output, diagnostic_rows)
    write_jsonl(request_output, request_rows)

    valid_counts = Counter(
        row["option_symbol_norm"]
        for row in valid_rows
    )
    diagnostic_state_counts: dict[str, Counter[str]] = {}
    for row in diagnostic_rows:
        symbol = normalize_option_symbol(
            row.get("requested_option_symbol")
            or row.get("option_symbol")
        )
        state = clean(row.get("quote_resolution_state")) or "unknown"
        diagnostic_state_counts.setdefault(
            symbol,
            Counter(),
        )[state] += 1

    contract_status_rows: list[dict[str, Any]] = []
    for request in request_rows:
        symbol = request["option_symbol"]
        states = diagnostic_state_counts.get(symbol, Counter())
        contract_status_rows.append(
            {
                "contract_window_id":
                    request.get("contract_window_id"),
                "option_symbol_norm": symbol,
                "request_priority":
                    request.get("request_priority"),
                "request_start_date":
                    request.get("request_start_date"),
                "request_end_date":
                    request.get("request_end_date"),
                "valid_quote_row_count":
                    valid_counts.get(symbol, 0),
                "has_valid_quote":
                    valid_counts.get(symbol, 0) > 0,
                "invalid_quote_row_count":
                    states.get("invalid_quote", 0),
                "no_quote_history_row_count":
                    states.get(
                        "no_quote_history_in_window",
                        0,
                    ),
            }
        )
    write_csv(contract_status_output, contract_status_rows)

    return {
        "delivery_path": delivery["delivery_path"],
        "delivery_source_type": delivery["source_type"],
        "delivery_zip_sha256": delivery["source_zip_sha256"],
        "delivery_tree_sha256": delivery["tree_sha256"],
        "file_count": delivery["file_count"],
        "batch_count": batch_count,
        "request_count": len(request_rows),
        "valid_contract_count": valid_contract_count,
        "valid_quote_row_count": len(valid_rows),
        "diagnostic_row_count": len(diagnostic_rows),
        "valid_quotes_jsonl": valid_output,
        "diagnostics_jsonl": diagnostic_output,
        "requests_jsonl": request_output,
        "contract_status_csv": contract_status_output,
        "report": report,
        "queue": queue,
        "install": install,
    }


def validate_delivery_zip(
    *,
    delivery_path: Path,
    cache_root: Path,
    strict_hash: bool = True,
) -> dict[str, Any]:
    """Backward-compatible alias for directory-or-ZIP delivery validation."""
    return validate_delivery_source(
        delivery_path=delivery_path,
        cache_root=cache_root,
        strict_hash=strict_hash,
    )

def _open_connection(
    *,
    temp_directory: Path,
    threads: int,
    memory_limit: str,
) -> Any:
    import duckdb

    temp_directory.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect()
    connection.execute(
        f"PRAGMA threads={max(1, int(threads))}"
    )
    connection.execute(
        "PRAGMA preserve_insertion_order=false"
    )
    connection.execute(
        f"PRAGMA memory_limit={sql_literal(memory_limit)}"
    )
    connection.execute(
        f"PRAGMA temp_directory="
        f"{sql_literal(temp_directory.as_posix())}"
    )
    return connection


def install_source_views(
    *,
    connection: Any,
    structure_path: Path,
    leg_path: Path,
    quotes_valid_path: Path,
    delivery: Mapping[str, Any],
) -> None:
    connection.execute(
        f"""
        CREATE TEMP TABLE target_structures AS
        SELECT trim(structure_id) AS structure_id,
               trim(source_strategy_candidate_id)
                   AS source_strategy_candidate_id,
               CAST(decision_date AS DATE) AS decision_date,
               trim(symbol) AS symbol,
               trim(strategy) AS strategy,
               CAST(holding_period_days AS INTEGER)
                   AS holding_period_days,
               trim(outcome_geometry_class)
                   AS outcome_geometry_class,
               CAST(target_exit_date AS DATE)
                   AS target_exit_date,
               CAST(original_end_date AS DATE)
                   AS original_end_date,
               CAST(extension_end_date AS DATE)
                   AS extension_end_date,
               CAST(earliest_expiration AS DATE)
                   AS earliest_expiration,
               CAST(selected_leg_count AS INTEGER)
                   AS selected_leg_count,
               trim(right_censoring_class)
                   AS right_censoring_class
          FROM read_csv_auto(
               {sql_literal(structure_path.as_posix())},
               header=true,
               all_varchar=true
          )
         WHERE trim(right_censoring_class)=
               {sql_literal(EXPECTED_RIGHT_CENSORING_CLASS)}
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE target_legs AS
        SELECT trim(structure_id) AS structure_id,
               CAST(leg_index AS INTEGER) AS leg_index,
               upper(
                   replace(
                       trim(option_symbol_norm),
                       ' ',
                       ''
                   )
               ) AS option_symbol_norm,
               TRY_CAST(entry_bid AS DOUBLE) AS entry_bid,
               TRY_CAST(entry_ask AS DOUBLE) AS entry_ask,
               TRY_CAST(entry_mid AS DOUBLE) AS entry_mid,
               CAST(
                   contract_history_ended_before_target_flag
                   AS INTEGER
               ) AS history_ended_before_target_flag
          FROM read_csv_auto(
               {sql_literal(leg_path.as_posix())},
               header=true,
               all_varchar=true
          )
        """
    )
    connection.execute(
        f"""
        CREATE TEMP VIEW original_quotes_raw AS
        SELECT *
          FROM read_parquet(
               {sql_literal(quotes_valid_path.as_posix())}
          )
        """
    )
    required_quote_columns = {
        "option_symbol_norm",
        "quote_date",
        "layer_id",
        "layer_type",
        "source_path",
        "bid",
        "ask",
        "mid",
    }
    missing = sorted(
        required_quote_columns
        - relation_columns(connection, "original_quotes_raw")
    )
    if missing:
        raise ValueError(
            "Validated continuity quote warehouse schema changed; "
            f"missing columns={missing}"
        )

    connection.execute(
        f"""
        CREATE TEMP VIEW external_quotes_raw AS
        SELECT *
          FROM read_json_auto(
               {sql_literal(
                   Path(
                       delivery["valid_quotes_jsonl"]
                   ).as_posix()
               )},
               format='newline_delimited',
               union_by_name=true
          )
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE external_contract_status AS
        SELECT trim(contract_window_id)
                   AS contract_window_id,
               upper(
                   replace(
                       trim(option_symbol_norm),
                       ' ',
                       ''
                   )
               ) AS option_symbol_norm,
               CAST(request_priority AS INTEGER)
                   AS request_priority,
               CAST(request_start_date AS DATE)
                   AS request_start_date,
               CAST(request_end_date AS DATE)
                   AS request_end_date,
               CAST(valid_quote_row_count AS INTEGER)
                   AS valid_quote_row_count,
               lower(trim(has_valid_quote))
                   IN ('true','1','yes')
                   AS has_valid_quote,
               CAST(invalid_quote_row_count AS INTEGER)
                   AS invalid_quote_row_count,
               CAST(no_quote_history_row_count AS INTEGER)
                   AS no_quote_history_row_count
          FROM read_csv_auto(
               {sql_literal(
                   Path(
                       delivery["contract_status_csv"]
                   ).as_posix()
               )},
               header=true,
               all_varchar=true
          )
        """
    )


def validate_target_scope(connection: Any) -> dict[str, int]:
    counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM target_structures)::BIGINT,
          (
            SELECT COUNT(DISTINCT structure_id)
              FROM target_structures
          )::BIGINT,
          (SELECT COUNT(*) FROM target_legs)::BIGINT,
          (
            SELECT COUNT(DISTINCT structure_id)
              FROM target_legs
          )::BIGINT,
          (
            SELECT COUNT(*)
              FROM (
                    SELECT structure_id,leg_index
                      FROM target_legs
                     GROUP BY 1,2
                    HAVING COUNT(*)<>1
                   )
          )::BIGINT,
          (
            SELECT COUNT(*)
              FROM target_structures s
              LEFT JOIN (
                    SELECT structure_id,
                           COUNT(*)::INTEGER AS leg_count
                      FROM target_legs
                     GROUP BY 1
              ) l USING (structure_id)
             WHERE COALESCE(l.leg_count,0)
                   <>s.selected_leg_count
          )::BIGINT
        """
    ).fetchone()

    result = {
        "structure_row_count": int(counts[0] or 0),
        "unique_structure_count": int(counts[1] or 0),
        "leg_row_count": int(counts[2] or 0),
        "leg_structure_count": int(counts[3] or 0),
        "duplicate_structure_leg_key_count":
            int(counts[4] or 0),
        "selected_leg_count_mismatch_count":
            int(counts[5] or 0),
    }

    if result != {
        "structure_row_count": EXPECTED_STRUCTURE_COUNT,
        "unique_structure_count": EXPECTED_STRUCTURE_COUNT,
        "leg_row_count": EXPECTED_SELECTED_LEG_ROW_COUNT,
        "leg_structure_count": EXPECTED_STRUCTURE_COUNT,
        "duplicate_structure_leg_key_count": 0,
        "selected_leg_count_mismatch_count": 0,
    }:
        raise ValueError(
            "Target right-censoring scope changed: "
            + json.dumps(result, sort_keys=True)
        )
    return result


def build_shadow_continuity_relations(
    connection: Any,
) -> None:
    connection.execute(
        f"""
        CREATE TEMP TABLE original_quote_candidates AS
        SELECT l.structure_id,
               l.leg_index,
               l.option_symbol_norm,
               CAST(q.quote_date AS DATE) AS quote_date,
               trim(q.layer_id) AS layer_id,
               trim(q.layer_type) AS layer_type,
               trim(q.source_path) AS source_path,
               CAST(q.bid AS DOUBLE) AS bid,
               CAST(q.ask AS DOUBLE) AS ask,
               CAST(q.mid AS DOUBLE) AS mid,
               {ORIGINAL_SOURCE_PRIORITY}::INTEGER
                   AS source_priority,
               'original_continuity' AS source_kind,
               TRY_CAST(
                   regexp_extract(trim(q.layer_id),'L([0-9]+)',1)
                   AS INTEGER
               ) AS numeric_layer_rank,
               CASE
                 WHEN q.mid IS NULL OR ABS(q.mid)<=1e-12
                   THEN NULL
                 ELSE (q.ask-q.bid)/ABS(q.mid)
               END AS relative_spread
          FROM target_legs l
          JOIN target_structures s USING (structure_id)
          JOIN original_quotes_raw q
            ON upper(
                   replace(
                       trim(q.option_symbol_norm),
                       ' ',
                       ''
                   )
               )=l.option_symbol_norm
           AND CAST(q.quote_date AS DATE)
               BETWEEN s.target_exit_date
                   AND s.extension_end_date
         WHERE q.bid IS NOT NULL
           AND q.ask IS NOT NULL
           AND q.mid IS NOT NULL
           AND isfinite(q.bid)
           AND isfinite(q.ask)
           AND isfinite(q.mid)
           AND q.bid>=0
           AND q.ask>=q.bid
           AND q.mid>=q.bid-{ROW_TOLERANCE}
           AND q.mid<=q.ask+{ROW_TOLERANCE}
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE external_quote_candidates AS
        SELECT l.structure_id,
               l.leg_index,
               l.option_symbol_norm,
               CAST(q.quote_date AS DATE) AS quote_date,
               {sql_literal(EXTERNAL_LAYER_ID)} AS layer_id,
               {sql_literal(EXTERNAL_LAYER_TYPE)} AS layer_type,
               {sql_literal(EXTERNAL_SOURCE_PATH)} AS source_path,
               CAST(q.bid AS DOUBLE) AS bid,
               CAST(q.ask AS DOUBLE) AS ask,
               CAST(q.mid AS DOUBLE) AS mid,
               {EXTERNAL_SOURCE_PRIORITY}::INTEGER
                   AS source_priority,
               'quantconnect_backfill' AS source_kind,
               900::INTEGER AS numeric_layer_rank,
               CASE
                 WHEN q.mid IS NULL OR ABS(q.mid)<=1e-12
                   THEN NULL
                 ELSE (q.ask-q.bid)/ABS(q.mid)
               END AS relative_spread
          FROM target_legs l
          JOIN target_structures s USING (structure_id)
          JOIN external_quotes_raw q
            ON upper(
                   replace(
                       trim(q.option_symbol_norm),
                       ' ',
                       ''
                   )
               )=l.option_symbol_norm
           AND CAST(q.quote_date AS DATE)
               BETWEEN s.target_exit_date
                   AND s.extension_end_date
         WHERE q.bid IS NOT NULL
           AND q.ask IS NOT NULL
           AND q.mid IS NOT NULL
           AND isfinite(q.bid)
           AND isfinite(q.ask)
           AND isfinite(q.mid)
           AND q.bid>=0
           AND q.ask>=q.bid
           AND q.mid>=q.bid-{ROW_TOLERANCE}
           AND q.mid<=q.ask+{ROW_TOLERANCE}
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE source_layer_conflicts AS
        SELECT structure_id,
               leg_index,
               option_symbol_norm,
               quote_date,
               source_kind,
               layer_id,
               COUNT(*)::INTEGER AS physical_row_count,
               MAX(bid)-MIN(bid) AS bid_range,
               MAX(ask)-MIN(ask) AS ask_range,
               MAX(mid)-MIN(mid) AS mid_range
          FROM (
                SELECT * FROM original_quote_candidates
                UNION ALL
                SELECT * FROM external_quote_candidates
          )
         GROUP BY 1,2,3,4,5,6
        HAVING MAX(bid)-MIN(bid)>{ROW_TOLERANCE}
            OR MAX(ask)-MIN(ask)>{ROW_TOLERANCE}
            OR MAX(mid)-MIN(mid)>{ROW_TOLERANCE}
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE original_quote_layer_dedup AS
        SELECT structure_id,
               leg_index,
               option_symbol_norm,
               quote_date,
               layer_id,
               layer_type,
               source_path,
               bid,
               ask,
               mid,
               source_priority,
               source_kind,
               numeric_layer_rank,
               relative_spread
          FROM (
                SELECT q.*,
                       ROW_NUMBER() OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             quote_date,
                             layer_id
                           ORDER BY
                             source_path,
                             relative_spread,
                             bid,
                             ask,
                             mid
                       ) AS physical_row_number
                  FROM original_quote_candidates q
               )
         WHERE physical_row_number=1
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE external_quote_dedup AS
        SELECT structure_id,
               leg_index,
               option_symbol_norm,
               quote_date,
               layer_id,
               layer_type,
               source_path,
               bid,
               ask,
               mid,
               source_priority,
               source_kind,
               numeric_layer_rank,
               relative_spread
          FROM (
                SELECT q.*,
                       ROW_NUMBER() OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             quote_date
                           ORDER BY
                             source_path,
                             relative_spread,
                             bid,
                             ask,
                             mid
                       ) AS physical_row_number
                  FROM external_quote_candidates q
               )
         WHERE physical_row_number=1
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE original_leg_date_selected AS
        SELECT structure_id,
               leg_index,
               option_symbol_norm,
               quote_date,
               layer_id,
               layer_type,
               source_path,
               bid,
               ask,
               mid,
               source_priority,
               source_kind,
               numeric_layer_rank,
               relative_spread
          FROM (
                SELECT q.*,
                       ROW_NUMBER() OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             quote_date
                           ORDER BY
                             COALESCE(numeric_layer_rank,899),
                             layer_id,
                             source_path,
                             relative_spread,
                             bid,
                             ask,
                             mid
                       ) AS leg_date_row_number
                  FROM original_quote_layer_dedup q
               )
         WHERE leg_date_row_number=1
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE all_quote_candidates AS
        SELECT * FROM original_leg_date_selected
        UNION ALL
        SELECT * FROM external_quote_dedup
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE selected_leg_date_quotes AS
        SELECT structure_id,
               leg_index,
               option_symbol_norm,
               quote_date,
               layer_id,
               layer_type,
               source_path,
               bid,
               ask,
               mid,
               source_priority,
               source_kind,
               numeric_layer_rank,
               relative_spread
          FROM (
                SELECT q.*,
                       ROW_NUMBER() OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             quote_date
                           ORDER BY
                             source_priority,
                             COALESCE(numeric_layer_rank,999),
                             layer_id,
                             source_path,
                             relative_spread,
                             bid,
                             ask,
                             mid
                       ) AS leg_date_row_number
                  FROM all_quote_candidates q
               )
         WHERE leg_date_row_number=1
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE structure_common_dates AS
        SELECT q.structure_id,
               q.quote_date,
               COUNT(*)::INTEGER AS covered_leg_count,
               SUM(
                   CASE
                     WHEN q.source_kind='quantconnect_backfill'
                     THEN 1 ELSE 0
                   END
               )::INTEGER AS quantconnect_leg_count,
               SUM(
                   CASE
                     WHEN q.source_kind='original_continuity'
                     THEN 1 ELSE 0
                   END
               )::INTEGER AS original_leg_count
          FROM selected_leg_date_quotes q
          JOIN target_structures s USING (structure_id)
         GROUP BY 1,2,s.selected_leg_count
        HAVING COUNT(*)=s.selected_leg_count
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE selected_structure_dates AS
        SELECT structure_id,
               quote_date AS selected_close_date,
               CASE
                 WHEN quote_date<=original_end_date
                   THEN 'primary_window'
                 ELSE 'extension_window'
               END AS selected_window_class,
               quantconnect_leg_count,
               original_leg_count
          FROM (
                SELECT d.*,
                       s.original_end_date,
                       ROW_NUMBER() OVER (
                           PARTITION BY d.structure_id
                           ORDER BY
                             CASE
                               WHEN d.quote_date
                                    <=s.original_end_date
                                 THEN 0 ELSE 1
                             END,
                             d.quote_date
                       ) AS structure_date_row_number
                  FROM structure_common_dates d
                  JOIN target_structures s USING (structure_id)
               )
         WHERE structure_date_row_number=1
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE selected_full_structure_quote_rows AS
        SELECT d.structure_id,
               s.source_strategy_candidate_id,
               s.decision_date,
               s.symbol,
               s.strategy,
               s.holding_period_days,
               s.outcome_geometry_class,
               s.target_exit_date,
               s.original_end_date,
               s.extension_end_date,
               d.selected_close_date,
               d.selected_window_class,
               q.leg_index,
               q.option_symbol_norm,
               l.entry_bid,
               l.entry_ask,
               l.entry_mid,
               q.bid AS exit_bid,
               q.ask AS exit_ask,
               q.mid AS exit_mid,
               q.source_kind,
               q.layer_id,
               q.layer_type,
               q.source_path,
               q.source_priority,
               q.numeric_layer_rank,
               q.relative_spread
          FROM selected_structure_dates d
          JOIN target_structures s USING (structure_id)
          JOIN selected_leg_date_quotes q
            ON q.structure_id=d.structure_id
           AND q.quote_date=d.selected_close_date
          JOIN target_legs l
            ON l.structure_id=q.structure_id
           AND l.leg_index=q.leg_index
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE leg_window_coverage AS
        SELECT l.structure_id,
               l.leg_index,
               l.option_symbol_norm,
               COUNT(DISTINCT q.quote_date)::INTEGER
                   AS merged_valid_date_count,
               COUNT(DISTINCT CASE
                       WHEN q.source_kind='original_continuity'
                       THEN q.quote_date
                     END)::INTEGER
                   AS original_valid_date_count,
               COUNT(DISTINCT CASE
                       WHEN q.source_kind='quantconnect_backfill'
                       THEN q.quote_date
                     END)::INTEGER
                   AS quantconnect_valid_date_count,
               MIN(q.quote_date) AS first_merged_valid_date,
               MAX(q.quote_date) AS last_merged_valid_date,
               MAX(
                   CASE
                     WHEN c.option_symbol_norm IS NOT NULL
                     THEN 1 ELSE 0
                   END
               )::INTEGER AS quantconnect_requested_flag,
               MAX(
                   CASE
                     WHEN c.has_valid_quote
                     THEN 1 ELSE 0
                   END
               )::INTEGER AS quantconnect_valid_contract_flag,
               MAX(COALESCE(c.invalid_quote_row_count,0))::INTEGER
                   AS quantconnect_invalid_quote_row_count,
               MAX(COALESCE(c.no_quote_history_row_count,0))::INTEGER
                   AS quantconnect_no_history_row_count
          FROM target_legs l
          LEFT JOIN all_quote_candidates q
            ON q.structure_id=l.structure_id
           AND q.leg_index=l.leg_index
          LEFT JOIN external_contract_status c
            ON c.option_symbol_norm=l.option_symbol_norm
         GROUP BY 1,2,3
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE structure_continuity_audit AS
        WITH leg_rollup AS (
            SELECT structure_id,
                   SUM(
                       CASE
                         WHEN merged_valid_date_count=0
                         THEN 1 ELSE 0
                       END
                   )::INTEGER AS missing_leg_count,
                   SUM(quantconnect_requested_flag)::INTEGER
                       AS quantconnect_requested_leg_count,
                   SUM(quantconnect_valid_contract_flag)::INTEGER
                       AS quantconnect_valid_contract_leg_count,
                   SUM(
                       CASE
                         WHEN original_valid_date_count>0
                         THEN 1 ELSE 0
                       END
                   )::INTEGER AS original_covered_leg_count,
                   SUM(
                       CASE
                         WHEN quantconnect_valid_date_count>0
                         THEN 1 ELSE 0
                       END
                   )::INTEGER AS quantconnect_covered_leg_count
              FROM leg_window_coverage
             GROUP BY 1
        )
        SELECT s.structure_id,
               s.source_strategy_candidate_id,
               s.decision_date,
               s.symbol,
               s.strategy,
               s.holding_period_days,
               s.outcome_geometry_class,
               s.target_exit_date,
               s.original_end_date,
               s.extension_end_date,
               s.earliest_expiration,
               s.selected_leg_count,
               COALESCE(l.missing_leg_count,0)
                   AS missing_leg_count,
               COALESCE(l.quantconnect_requested_leg_count,0)
                   AS quantconnect_requested_leg_count,
               COALESCE(l.quantconnect_valid_contract_leg_count,0)
                   AS quantconnect_valid_contract_leg_count,
               COALESCE(l.original_covered_leg_count,0)
                   AS original_covered_leg_count,
               COALESCE(l.quantconnect_covered_leg_count,0)
                   AS quantconnect_covered_leg_count,
               d.selected_close_date,
               d.selected_window_class,
               COALESCE(d.original_leg_count,0)
                   AS selected_original_leg_count,
               COALESCE(d.quantconnect_leg_count,0)
                   AS selected_quantconnect_leg_count,
               d.selected_close_date IS NOT NULL
                   AS full_common_date_flag,
               CASE
                 WHEN d.selected_close_date IS NOT NULL
                      AND d.quantconnect_leg_count=0
                   THEN 'original_only_common_date'
                 WHEN d.selected_close_date IS NOT NULL
                      AND d.quantconnect_leg_count
                          =s.selected_leg_count
                   THEN 'quantconnect_all_legs'
                 WHEN d.selected_close_date IS NOT NULL
                   THEN 'quantconnect_assisted'
                 WHEN COALESCE(l.missing_leg_count,0)>0
                   THEN 'missing_leg_quote_in_acceptable_window'
                 ELSE 'no_same_date_alignment_across_all_legs'
               END AS continuity_state,
               CASE
                 WHEN d.selected_close_date IS NULL
                   THEN false
                 ELSE true
               END AS shadow_outcome_recompute_eligible,
               false AS canonical_outcome_fill_authorized
          FROM target_structures s
          LEFT JOIN leg_rollup l USING (structure_id)
          LEFT JOIN selected_structure_dates d USING (structure_id)
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE unresolved_leg_gaps AS
        SELECT a.structure_id,
               a.source_strategy_candidate_id,
               a.decision_date,
               a.symbol,
               a.strategy,
               a.holding_period_days,
               a.target_exit_date,
               a.original_end_date,
               a.extension_end_date,
               a.continuity_state,
               l.leg_index,
               l.option_symbol_norm,
               l.merged_valid_date_count,
               l.original_valid_date_count,
               l.quantconnect_valid_date_count,
               l.first_merged_valid_date,
               l.last_merged_valid_date,
               l.quantconnect_requested_flag,
               l.quantconnect_valid_contract_flag,
               l.quantconnect_invalid_quote_row_count,
               l.quantconnect_no_history_row_count,
               CASE
                 WHEN l.merged_valid_date_count=0
                      AND l.quantconnect_requested_flag=0
                   THEN 'not_requested_and_no_original_quote'
                 WHEN l.merged_valid_date_count=0
                      AND l.quantconnect_valid_contract_flag=0
                      AND l.quantconnect_no_history_row_count>0
                   THEN 'quantconnect_no_history_and_no_original_quote'
                 WHEN l.merged_valid_date_count=0
                      AND l.quantconnect_valid_contract_flag=0
                      AND l.quantconnect_invalid_quote_row_count>0
                   THEN 'quantconnect_only_invalid_and_no_original_quote'
                 WHEN l.merged_valid_date_count=0
                   THEN 'no_valid_quote_in_acceptable_window'
                 ELSE 'leg_has_quotes_but_no_full_structure_alignment'
               END AS unresolved_leg_state
          FROM structure_continuity_audit a
          JOIN leg_window_coverage l USING (structure_id)
         WHERE NOT a.full_common_date_flag
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE quantconnect_original_overlap AS
        SELECT o.structure_id,
               o.leg_index,
               o.option_symbol_norm,
               o.quote_date,
               o.layer_id AS original_layer_id,
               o.source_path AS original_source_path,
               o.bid AS original_bid,
               o.ask AS original_ask,
               o.mid AS original_mid,
               e.bid AS quantconnect_bid,
               e.ask AS quantconnect_ask,
               e.mid AS quantconnect_mid,
               ABS(o.bid-e.bid) AS absolute_bid_difference,
               ABS(o.ask-e.ask) AS absolute_ask_difference,
               ABS(o.mid-e.mid) AS absolute_mid_difference,
               CASE
                 WHEN ABS(o.mid)<=1e-12
                   THEN NULL
                 ELSE ABS(o.mid-e.mid)/ABS(o.mid)
               END AS relative_mid_difference
          FROM original_leg_date_selected o
          JOIN external_quote_dedup e
            USING (
              structure_id,
              leg_index,
              option_symbol_norm,
              quote_date
            )
        """
    )


def continuity_metrics(
    connection: Any,
) -> dict[str, Any]:
    structure_row = connection.execute(
        """
        SELECT COUNT(*)::BIGINT AS structure_count,
               SUM(
                   CASE
                     WHEN full_common_date_flag
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS full_common_date_count,
               SUM(
                   CASE
                     WHEN selected_window_class='primary_window'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS primary_count,
               SUM(
                   CASE
                     WHEN selected_window_class='extension_window'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS extension_count,
               SUM(
                   CASE
                     WHEN continuity_state='original_only_common_date'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS original_only_count,
               SUM(
                   CASE
                     WHEN continuity_state='quantconnect_assisted'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS quantconnect_assisted_count,
               SUM(
                   CASE
                     WHEN continuity_state='quantconnect_all_legs'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS quantconnect_all_legs_count,
               SUM(
                   CASE
                     WHEN continuity_state=
                          'missing_leg_quote_in_acceptable_window'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS missing_leg_structure_count,
               SUM(
                   CASE
                     WHEN continuity_state=
                          'no_same_date_alignment_across_all_legs'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS alignment_only_structure_count
          FROM structure_continuity_audit
        """
    ).fetchone()

    selected_row = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(
                   CASE
                     WHEN source_kind='quantconnect_backfill'
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN source_kind='original_continuity'
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               COUNT(*)-COUNT(
                   DISTINCT
                   structure_id
                   || ':'
                   || CAST(leg_index AS VARCHAR)
               )::BIGINT,
               SUM(
                   CASE
                     WHEN exit_bid IS NULL
                          OR exit_ask IS NULL
                          OR exit_mid IS NULL
                          OR NOT isfinite(exit_bid)
                          OR NOT isfinite(exit_ask)
                          OR NOT isfinite(exit_mid)
                          OR exit_bid<0
                          OR exit_ask<exit_bid
                          OR exit_mid<exit_bid-{tol}
                          OR exit_mid>exit_ask+{tol}
                     THEN 1 ELSE 0
                   END
               )::BIGINT
          FROM selected_full_structure_quote_rows
        """.format(tol=ROW_TOLERANCE)
    ).fetchone()

    expected_selected_rows = connection.execute(
        """
        SELECT COALESCE(SUM(selected_leg_count),0)::BIGINT
          FROM structure_continuity_audit
         WHERE full_common_date_flag
        """
    ).fetchone()[0]

    conflict_count = connection.execute(
        "SELECT COUNT(*)::BIGINT FROM source_layer_conflicts"
    ).fetchone()[0]

    external_preference_violation_count = connection.execute(
        """
        SELECT COUNT(*)::BIGINT
          FROM selected_full_structure_quote_rows q
          JOIN original_leg_date_selected o
            ON o.structure_id=q.structure_id
           AND o.leg_index=q.leg_index
           AND o.quote_date=q.selected_close_date
         WHERE q.source_kind='quantconnect_backfill'
        """
    ).fetchone()[0]

    selected_date_mismatch_count = connection.execute(
        """
        SELECT COUNT(*)::BIGINT
          FROM selected_full_structure_quote_rows q
          JOIN selected_structure_dates d USING (structure_id)
         WHERE q.selected_close_date<>d.selected_close_date
        """
    ).fetchone()[0]

    overlap_row = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               AVG(absolute_mid_difference),
               MAX(absolute_mid_difference),
               AVG(relative_mid_difference),
               MAX(relative_mid_difference)
          FROM quantconnect_original_overlap
        """
    ).fetchone()

    full_common_date_count = int(structure_row[1] or 0)
    unresolved_count = (
        EXPECTED_STRUCTURE_COUNT - full_common_date_count
    )

    return {
        "structure_count": int(structure_row[0] or 0),
        "full_common_date_count": full_common_date_count,
        "primary_window_common_date_count":
            int(structure_row[2] or 0),
        "extension_window_common_date_count":
            int(structure_row[3] or 0),
        "original_only_common_date_count":
            int(structure_row[4] or 0),
        "quantconnect_assisted_common_date_count":
            int(structure_row[5] or 0),
        "quantconnect_all_legs_common_date_count":
            int(structure_row[6] or 0),
        "missing_leg_unresolved_structure_count":
            int(structure_row[7] or 0),
        "alignment_only_unresolved_structure_count":
            int(structure_row[8] or 0),
        "unresolved_structure_count": unresolved_count,
        "selected_quote_row_count": int(selected_row[0] or 0),
        "selected_quote_structure_count":
            int(selected_row[1] or 0),
        "selected_quantconnect_quote_row_count":
            int(selected_row[2] or 0),
        "selected_original_quote_row_count":
            int(selected_row[3] or 0),
        "duplicate_selected_structure_leg_count":
            int(selected_row[4] or 0),
        "invalid_selected_quote_row_count":
            int(selected_row[5] or 0),
        "expected_selected_quote_row_count":
            int(expected_selected_rows or 0),
        "source_layer_conflict_count":
            int(conflict_count or 0),
        "external_preference_violation_count":
            int(external_preference_violation_count or 0),
        "selected_date_mismatch_count":
            int(selected_date_mismatch_count or 0),
        "cross_source_overlap_row_count":
            int(overlap_row[0] or 0),
        "cross_source_overlap_average_absolute_mid_difference":
            (
                float(overlap_row[1])
                if overlap_row[1] is not None
                else None
            ),
        "cross_source_overlap_maximum_absolute_mid_difference":
            (
                float(overlap_row[2])
                if overlap_row[2] is not None
                else None
            ),
        "cross_source_overlap_average_relative_mid_difference":
            (
                float(overlap_row[3])
                if overlap_row[3] is not None
                else None
            ),
        "cross_source_overlap_maximum_relative_mid_difference":
            (
                float(overlap_row[4])
                if overlap_row[4] is not None
                else None
            ),
    }


def build_checks(
    *,
    target_scope: Mapping[str, Any],
    delivery: Mapping[str, Any],
    metrics: Mapping[str, Any],
) -> dict[str, bool]:
    return {
        "right_censoring_structure_count_exact":
            int(target_scope["structure_row_count"])
            == EXPECTED_STRUCTURE_COUNT,
        "right_censoring_leg_count_exact":
            int(target_scope["leg_row_count"])
            == EXPECTED_SELECTED_LEG_ROW_COUNT,
        "structure_ids_unique":
            int(target_scope["unique_structure_count"])
            == EXPECTED_STRUCTURE_COUNT,
        "structure_leg_keys_unique":
            int(
                target_scope[
                    "duplicate_structure_leg_key_count"
                ]
            )
            == 0,
        "selected_leg_counts_reconcile":
            int(
                target_scope[
                    "selected_leg_count_mismatch_count"
                ]
            )
            == 0,
        "delivery_tree_hash_exact":
            clean(delivery["delivery_tree_sha256"])
            == EXPECTED_DELIVERY_TREE_SHA256,
        "delivery_files_exact":
            int(delivery["file_count"])
            == EXPECTED_DELIVERY_FILE_COUNT,
        "delivery_batches_exact":
            int(delivery["batch_count"])
            == EXPECTED_DELIVERY_BATCH_COUNT,
        "delivery_requests_exact":
            int(delivery["request_count"])
            == EXPECTED_DELIVERY_REQUEST_COUNT,
        "delivery_valid_contracts_exact":
            int(delivery["valid_contract_count"])
            == EXPECTED_DELIVERY_VALID_CONTRACT_COUNT,
        "delivery_valid_quote_rows_exact":
            int(delivery["valid_quote_row_count"])
            == EXPECTED_DELIVERY_VALID_QUOTE_ROW_COUNT,
        "source_layer_quote_conflicts_zero":
            int(metrics["source_layer_conflict_count"]) == 0,
        "selected_quote_rows_reconcile":
            int(metrics["selected_quote_row_count"])
            == int(
                metrics["expected_selected_quote_row_count"]
            ),
        "selected_quote_structures_reconcile":
            int(metrics["selected_quote_structure_count"])
            == int(metrics["full_common_date_count"]),
        "selected_structure_leg_keys_unique":
            int(
                metrics[
                    "duplicate_selected_structure_leg_count"
                ]
            )
            == 0,
        "selected_quotes_valid":
            int(metrics["invalid_selected_quote_row_count"])
            == 0,
        "original_quotes_preferred":
            int(metrics["external_preference_violation_count"])
            == 0,
        "selected_dates_exact":
            int(metrics["selected_date_mismatch_count"]) == 0,
        "structure_state_counts_reconcile":
            int(metrics["full_common_date_count"])
            + int(metrics["unresolved_structure_count"])
            == EXPECTED_STRUCTURE_COUNT,
        "primary_extension_counts_reconcile":
            int(metrics["primary_window_common_date_count"])
            + int(metrics["extension_window_common_date_count"])
            == int(metrics["full_common_date_count"]),
        "no_outcomes_recomputed": True,
        "no_canonical_mutation": True,
        "no_portfolio_replay": True,
        "no_expectancy_training": True,
        "no_promotion_or_commit": True,
    }


def run_audit_with_inputs(
    *,
    repo_root: Path,
    delivery_path: Path,
    output_dir: Path,
    inputs: Mapping[str, Any],
    threads: int = 4,
    memory_limit: str = "8GB",
    strict_delivery_hash: bool = True,
) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    cache_key = hashlib.sha256(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "right_censoring_summary_sha256":
                    sha256(
                        Path(
                            inputs[
                                "right_censoring_summary_path"
                            ]
                        )
                    ),
                "structure_sha256":
                    sha256(Path(inputs["structure_path"])),
                "leg_sha256":
                    sha256(Path(inputs["leg_path"])),
                "quotes_valid_sha256":
                    sha256(Path(inputs["quotes_valid_path"])),
                "delivery_sha256":
                    clean(canonical_delivery_tree(delivery_path)['tree_sha256']),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]

    cache_root = (
        repo_root
        / "artifacts"
        / "grouped_selected_held_contract_backfill_"
          "complete_leg_continuity_audit_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    delivery = validate_delivery_zip(
        delivery_path=delivery_path,
        cache_root=cache_root / "delivery",
        strict_hash=strict_delivery_hash,
    )

    connection = _open_connection(
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )
    install_source_views(
        connection=connection,
        structure_path=Path(inputs["structure_path"]),
        leg_path=Path(inputs["leg_path"]),
        quotes_valid_path=Path(inputs["quotes_valid_path"]),
        delivery=delivery,
    )
    target_scope = validate_target_scope(connection)
    build_shadow_continuity_relations(connection)
    metrics = continuity_metrics(connection)
    checks = build_checks(
        target_scope=target_scope,
        delivery=delivery,
        metrics=metrics,
    )
    failed_checks = sorted(
        key
        for key, value in checks.items()
        if not value
    )
    blockers = [
        f"failed_check:{key}"
        for key in failed_checks
    ]

    output_relations = {
        "structure_continuity":
            "structure_continuity_audit",
        "selected_structure_dates":
            "selected_structure_dates",
        "selected_quote_rows":
            "selected_full_structure_quote_rows",
        "unresolved_leg_gaps":
            "unresolved_leg_gaps",
        "cross_source_overlap":
            "quantconnect_original_overlap",
        "source_layer_conflicts":
            "source_layer_conflicts",
    }

    output_paths: dict[str, str] = {}
    output_hashes: dict[str, str] = {}
    for label, relation in output_relations.items():
        path = (
            output_dir
            / (
                "signalforge_held_contract_backfill_"
                f"{label}.csv"
            )
        )
        rows = query_dicts(
            connection,
            f"SELECT * FROM {relation}",
        )
        write_csv(path, rows)
        output_paths[label] = str(path)
        output_hashes[label] = sha256(path)

    selected_quotes_parquet = (
        cache_root
        / "signalforge_held_contract_backfill_"
          "selected_full_structure_quote_rows.parquet"
    )
    structure_audit_parquet = (
        cache_root
        / "signalforge_held_contract_backfill_"
          "structure_continuity_audit.parquet"
    )
    connection.execute(
        f"""
        COPY (
          SELECT *
            FROM selected_full_structure_quote_rows
        )
        TO {sql_literal(selected_quotes_parquet.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    connection.execute(
        f"""
        COPY (
          SELECT *
            FROM structure_continuity_audit
        )
        TO {sql_literal(structure_audit_parquet.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    by_strategy_horizon = query_dicts(
        connection,
        """
        SELECT strategy,
               holding_period_days,
               COUNT(*)::BIGINT AS structure_count,
               SUM(
                   CASE
                     WHEN full_common_date_flag
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS full_common_date_count,
               SUM(
                   CASE
                     WHEN selected_window_class='primary_window'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS primary_window_count,
               SUM(
                   CASE
                     WHEN selected_window_class='extension_window'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS extension_window_count,
               SUM(
                   CASE
                     WHEN continuity_state=
                          'missing_leg_quote_in_acceptable_window'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS missing_leg_count,
               SUM(
                   CASE
                     WHEN continuity_state=
                          'no_same_date_alignment_across_all_legs'
                     THEN 1 ELSE 0
                   END
               )::BIGINT AS alignment_only_count
          FROM structure_continuity_audit
         GROUP BY 1,2
         ORDER BY 1,2
        """,
    )
    by_strategy_horizon_path = (
        output_dir
        / "signalforge_held_contract_backfill_"
          "continuity_by_strategy_horizon.csv"
    )
    write_csv(by_strategy_horizon_path, by_strategy_horizon)
    output_paths["by_strategy_horizon"] = str(
        by_strategy_horizon_path
    )
    output_hashes["by_strategy_horizon"] = sha256(
        by_strategy_horizon_path
    )

    summary = {
        "adapter_type":
            "grouped_selected_held_contract_backfill_"
            "complete_leg_continuity_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": (
            1
            if int(metrics["unresolved_structure_count"]) > 0
            else 0
        ),
        "warnings": (
            [
                "Some right-censored structures remain without a "
                "complete same-date quote set."
            ]
            if int(metrics["unresolved_structure_count"]) > 0
            else []
        ),
        "checks": checks,
        "inputs": {
            "right_censoring_summary_path":
                str(inputs["right_censoring_summary_path"]),
            "right_censoring_summary_sha256":
                sha256(
                    Path(
                        inputs[
                            "right_censoring_summary_path"
                        ]
                    )
                ),
            "structure_classification_path":
                str(inputs["structure_path"]),
            "structure_classification_sha256":
                sha256(Path(inputs["structure_path"])),
            "leg_quote_scope_path":
                str(inputs["leg_path"]),
            "leg_quote_scope_sha256":
                sha256(Path(inputs["leg_path"])),
            "quotes_valid_path":
                str(inputs["quotes_valid_path"]),
            "quotes_valid_sha256":
                sha256(Path(inputs["quotes_valid_path"])),
            "quantconnect_delivery_path":
                str(delivery_path.resolve()),
            "quantconnect_delivery_source_type":
                delivery["delivery_source_type"],
            "quantconnect_delivery_tree_sha256":
                delivery["delivery_tree_sha256"],
            "quantconnect_delivery_zip_sha256":
                delivery["delivery_zip_sha256"],
        },
        "target_scope": target_scope,
        "delivery": {
            "file_count": delivery["file_count"],
            "batch_count": delivery["batch_count"],
            "request_count": delivery["request_count"],
            "valid_contract_count":
                delivery["valid_contract_count"],
            "valid_quote_row_count":
                delivery["valid_quote_row_count"],
            "diagnostic_row_count":
                delivery["diagnostic_row_count"],
            "object_store_used": False,
        },
        "metrics": metrics,
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "validated_quantconnect_quotes_jsonl":
                str(delivery["valid_quotes_jsonl"]),
            "selected_quote_rows_parquet":
                str(selected_quotes_parquet),
            "selected_quote_rows_parquet_sha256":
                sha256(selected_quotes_parquet),
            "structure_continuity_parquet":
                str(structure_audit_parquet),
            "structure_continuity_parquet_sha256":
                sha256(structure_audit_parquet),
        },
        "paths": output_paths,
        "output_hashes": output_hashes,
        "assessment": {
            "quantconnect_delivery_validated": True,
            "complete_leg_same_date_continuity_audited": True,
            "shadow_outcome_recompute_authorized":
                (
                    not blockers
                    and int(
                        metrics[
                            "full_common_date_count"
                        ]
                    )
                    > 0
                ),
            "shadow_outcome_recompute_scope":
                "full_common_date_flag=true structures only",
            "canonical_outcome_fill_authorized": False,
            "canonical_quote_ingestion_authorized": False,
            "recovery_policy_change_authorized": False,
            "portfolio_replay_authorized": False,
            "expectancy_training_authorized": False,
        },
        "authorization": {
            "quantconnect_quotes_ingested_to_shadow_cache": True,
            "canonical_quote_warehouse_mutated": False,
            "outcomes_recomputed": False,
            "outcome_stream_mutated": False,
            "portfolio_replay_performed": False,
            "expectancy_training_performed": False,
            "promotion_performed": False,
            "commit_performed": False,
        },
        "runtime_seconds": time.monotonic() - started,
    }

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_held_contract_"
          "backfill_complete_leg_continuity_audit_summary.json"
    )
    summary["paths"]["summary"] = str(summary_path)
    write_json(summary_path, summary)

    validation_path = output_dir / "validation.json"
    write_json(
        validation_path,
        {
            "is_ready": not blockers,
            "check_count": len(checks),
            "failed_check_count": len(failed_checks),
            "failed_checks": failed_checks,
            "checks": checks,
        },
    )

    report_path = (
        output_dir
        / "signalforge_grouped_selected_held_contract_"
          "backfill_complete_leg_continuity_audit_report.md"
    )
    report_path.write_text(
        "\n".join(
            [
                "# Held-contract backfill complete-leg continuity audit",
                "",
                f"- Ready: **{summary['is_ready']}**",
                f"- Blockers: **{len(blockers)}**",
                (
                    "- Target right-censored structures: "
                    f"**{EXPECTED_STRUCTURE_COUNT:,}**"
                ),
                (
                    "- Full same-date structure coverage: "
                    f"**{metrics['full_common_date_count']:,}**"
                ),
                (
                    "- Primary-window structures: "
                    f"**{metrics['primary_window_common_date_count']:,}**"
                ),
                (
                    "- Extension-window structures: "
                    f"**{metrics['extension_window_common_date_count']:,}**"
                ),
                (
                    "- Remaining unresolved structures: "
                    f"**{metrics['unresolved_structure_count']:,}**"
                ),
                (
                    "- Selected QuantConnect quote rows: "
                    f"**{metrics['selected_quantconnect_quote_row_count']:,}**"
                ),
                (
                    "- Selected original quote rows: "
                    f"**{metrics['selected_original_quote_row_count']:,}**"
                ),
                "",
                "## Boundary",
                "",
                "- QuantConnect quotes were materialized only in an audit cache.",
                "- Canonical quote data was not changed.",
                "- Outcomes were not recomputed.",
                "- Portfolio replay and expectancy training were not run.",
                "",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    connection.close()
    return summary


def run_audit(
    *,
    repo_root: Path,
    delivery_path: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
) -> dict[str, Any]:
    inputs = discover_inputs(repo_root.resolve())
    return run_audit_with_inputs(
        repo_root=repo_root,
        delivery_path=delivery_path,
        output_dir=output_dir,
        inputs=inputs,
        threads=threads,
        memory_limit=memory_limit,
        strict_delivery_hash=True,
    )
