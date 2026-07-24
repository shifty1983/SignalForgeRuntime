from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "signalforge_all_structure_shadow_continuity_warehouse.v1_0_1"
ARTIFACT_TYPE = "signalforge_all_structure_shadow_continuity_warehouse"
CACHE_VALIDATION_ARTIFACT_TYPE = "signalforge_continuity_cache_validation"
EXPECTED_STRUCTURES = 6_023_199
EXPECTED_LEGS = 17_596_253
EXPECTED_CONTROLS = 77_470
EXPECTED_REQUIRED_IDENTITIES = 151_187


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json_atomic(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                fields.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def normalize_option_symbol(value: Any) -> str:
    return re.sub(r"\s+", "", clean(value).upper())


def normalize_right(value: Any) -> str:
    text = clean(value).lower()
    if text in {"c", "call", "optionright.call", "0"} or text.endswith(".call"):
        return "call"
    if text in {"p", "put", "optionright.put", "1"} or text.endswith(".put"):
        return "put"
    return text


def normalize_strike(value: Any) -> str:
    text = clean(value)
    if not text:
        return ""
    try:
        value_decimal = Decimal(text)
    except (InvalidOperation, ValueError):
        return text
    if not value_decimal.is_finite():
        return text
    if value_decimal.is_zero():
        return "0"
    rendered = format(value_decimal.normalize(), "f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def contract_key(symbol: Any, expiration: Any, strike: Any, right: Any) -> str:
    return "|".join(
        [
            clean(symbol).upper(),
            clean(expiration)[:10],
            normalize_strike(strike),
            normalize_right(right),
        ]
    )


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def parquet_glob(root: Path, table: str) -> str:
    return str((root / "parquet" / table / "**" / "*.parquet").resolve()).replace("\\", "/")


def as_number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def as_date_text(value: Any) -> str:
    text = clean(value)[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    return ""


def first_scalar(row: Mapping[str, Any], fields: Sequence[str]) -> Any:
    for field in fields:
        value = row.get(field)
        if value is None or isinstance(value, (dict, list, tuple, set)):
            continue
        if clean(value):
            return value
    return None


def infer_right(row: Mapping[str, Any]) -> Any:
    value = first_scalar(
        row,
        (
            "option_right",
            "right",
            "requested_option_right",
            "put_call",
            "call_put",
            "option_type",
        ),
    )
    if value is not None:
        return value
    if clean(row.get("is_call")).lower() in {"true", "1", "yes"}:
        return "call"
    if clean(row.get("is_put")).lower() in {"true", "1", "yes"}:
        return "put"
    return None


def source_identity(row: Mapping[str, Any]) -> tuple[str, str]:
    option_symbol = normalize_option_symbol(
        first_scalar(
            row,
            (
                "option_symbol",
                "contract_symbol",
                "occ_symbol",
                "canonical_contract_symbol",
                "requested_option_symbol",
                "contract",
            ),
        )
    )
    underlying = first_scalar(
        row,
        (
            "underlying_symbol",
            "selected_symbol",
            "underlying",
            "asset_symbol",
            "ticker",
            "symbol",
        ),
    )
    expiration = first_scalar(
        row,
        (
            "expiration",
            "requested_expiration",
            "expiration_date",
            "expiry",
            "expiry_date",
        ),
    )
    strike = first_scalar(
        row,
        (
            "strike",
            "requested_strike",
            "strike_price",
            "option_strike",
        ),
    )
    right = infer_right(row)
    key = ""
    if clean(underlying) and clean(expiration) and clean(strike) and clean(right):
        key = contract_key(underlying, expiration, strike, right)
    return option_symbol, key


def normalized_quote(
    row: Mapping[str, Any],
    *,
    canonical_option_symbol: str,
    canonical_contract_key: str,
    layer_id: str,
    layer_type: str,
    source_path: Path,
) -> tuple[Any, ...] | None:
    quote_date = as_date_text(
        first_scalar(
            row,
            (
                "quote_date",
                "date",
                "as_of_date",
                "asof_date",
                "trade_date",
                "decision_date",
            ),
        )
    )
    if not quote_date:
        return None

    bid = as_number(first_scalar(row, ("bid", "bid_price")))
    ask = as_number(first_scalar(row, ("ask", "ask_price")))
    mid = as_number(first_scalar(row, ("mid", "mid_price", "mark", "mark_price")))
    if mid is None and bid is not None and ask is not None:
        mid = (bid + ask) / 2.0

    if bid is None or ask is None or mid is None or bid < 0 or ask < bid:
        return None

    explicit_complete = row.get("quote_complete")
    if explicit_complete is not None and clean(explicit_complete).lower() in {
        "false",
        "0",
        "no",
    }:
        return None

    volume = as_number(first_scalar(row, ("volume",)))
    open_interest = as_number(first_scalar(row, ("open_interest", "openInterest")))
    delta = as_number(first_scalar(row, ("delta",)))

    spread = ask - bid
    return (
        layer_id,
        layer_type,
        str(source_path),
        canonical_option_symbol,
        canonical_contract_key,
        quote_date,
        bid,
        ask,
        mid,
        volume,
        open_interest,
        delta,
        1,
        spread,
    )


def _latest_ready(
    repo_root: Path,
    filename: str,
    predicate,
    *,
    excluded_parts: set[str] | None = None,
) -> tuple[Path, dict[str, Any]]:
    excluded = {part.lower() for part in (excluded_parts or set())}
    paths = sorted(
        (
            path
            for path in repo_root.joinpath("artifacts").rglob(filename)
            if not excluded.intersection({part.lower() for part in path.parts})
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in paths:
        try:
            value = read_json(path)
        except Exception:
            continue
        if bool(value.get("is_ready")) and int(value.get("blocker_count") or 0) == 0 and predicate(value):
            return path, value
    raise FileNotFoundError(f"No ready {filename} satisfying the required contract was found.")


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    structure_path, structure = _latest_ready(
        repo_root,
        "signalforge_all_rule_compliant_structure_universe_materialization_summary.json",
        lambda value: (
            int(value.get("materialized_structure_row_count") or 0) == EXPECTED_STRUCTURES
            and int(value.get("materialized_leg_row_count") or 0) == EXPECTED_LEGS
            and int(value.get("current_control_materialized_count") or 0) == EXPECTED_CONTROLS
        ),
    )
    structure_cache_root = Path(clean((structure.get("cache") or {}).get("cache_root")))
    if not (structure_cache_root / "parquet" / "structures").is_dir():
        raise FileNotFoundError(f"Structure cache is missing: {structure_cache_root}")

    source_sufficiency_path, source_sufficiency = _latest_ready(
        repo_root,
        "signalforge_all_structure_continuity_source_sufficiency_preflight_summary.json",
        lambda value: (
            int((value.get("metrics") or {}).get("source_structure_count") or 0)
            == EXPECTED_STRUCTURES
            and int((value.get("metrics") or {}).get("source_leg_row_count") or 0)
            == EXPECTED_LEGS
            and int((value.get("metrics") or {}).get("required_contract_key_count") or 0)
            == EXPECTED_REQUIRED_IDENTITIES
            and float((value.get("metrics") or {}).get("matched_required_identity_fraction") or 0)
            == 1.0
            and float((value.get("metrics") or {}).get("alternative_complete_source_identity_fraction") or 0)
            == 1.0
        ),
    )

    coverage_path, coverage = _latest_ready(
        repo_root,
        "signalforge_all_structure_contract_quote_coverage_scope_audit_summary.json",
        lambda value: (
            int((value.get("metrics") or {}).get("source_structure_count") or 0)
            == EXPECTED_STRUCTURES
            and int((value.get("metrics") or {}).get("distinct_structure_contract_key_count") or 0)
            == EXPECTED_REQUIRED_IDENTITIES
        ),
    )

    current_cache_path, current_cache = _latest_ready(
        repo_root,
        "signalforge_continuity_cache_validation_summary.json",
        lambda value: Path(clean((value.get("paths") or {}).get("quotes_valid"))).is_file(),
        excluded_parts={"ascsw"},
    )
    current_quotes_path = Path(clean((current_cache.get("paths") or {}).get("quotes_valid")))
    if not current_quotes_path.is_file():
        raise FileNotFoundError(f"Current validated quotes Parquet is missing: {current_quotes_path}")

    continuity_path, continuity = _latest_ready(
        repo_root,
        "signalforge_option_contract_continuity_identity_retention_audit_summary.json",
        lambda value: (
            int(value.get("input_structure_count") or 0) == EXPECTED_CONTROLS
            and Path(clean((value.get("paths") or {}).get("layer_scan_summary_path"))).is_file()
        ),
        excluded_parts={"ascesc", "referenced_small_files"},
    )
    layer_scan_path = Path(clean((continuity.get("paths") or {}).get("layer_scan_summary_path")))
    source_rows: list[dict[str, Any]] = []
    with layer_scan_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        for row in csv.DictReader(handle):
            source_path = Path(clean(row.get("path")))
            if not source_path.is_file():
                continue
            source_rows.append(
                {
                    "layer_id": clean(row.get("layer_id")),
                    "layer_type": clean(row.get("layer_type")),
                    "path": source_path,
                    "bytes": int(float(row.get("bytes") or source_path.stat().st_size)),
                    "sha256_first_64mb": clean(row.get("sha256_first_64mb")),
                }
            )
    if not source_rows:
        raise FileNotFoundError("No original historical option source layers were available.")

    return {
        "structure_summary_path": structure_path,
        "structure_summary": structure,
        "structure_cache_root": structure_cache_root,
        "source_sufficiency_summary_path": source_sufficiency_path,
        "source_sufficiency_summary": source_sufficiency,
        "coverage_summary_path": coverage_path,
        "coverage_summary": coverage,
        "current_cache_summary_path": current_cache_path,
        "current_cache_summary": current_cache,
        "current_quotes_path": current_quotes_path,
        "continuity_summary_path": continuity_path,
        "continuity_summary": continuity,
        "layer_scan_path": layer_scan_path,
        "source_rows": source_rows,
    }


def cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "structure_summary_sha256": sha256(inputs["structure_summary_path"]),
        "source_sufficiency_summary_sha256": sha256(inputs["source_sufficiency_summary_path"]),
        "coverage_summary_sha256": sha256(inputs["coverage_summary_path"]),
        "current_quotes_sha256": sha256(inputs["current_quotes_path"]),
        "layer_scan_sha256": sha256(inputs["layer_scan_path"]),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]


def _checkpoint_path(cache_root: Path) -> Path:
    return cache_root / "signalforge_all_structure_shadow_continuity_checkpoint.json"


def load_checkpoint(cache_root: Path, key: str) -> dict[str, Any]:
    path = _checkpoint_path(cache_root)
    if path.is_file():
        value = read_json(path)
        if clean(value.get("cache_key")) != key:
            raise RuntimeError(f"Checkpoint cache key mismatch: {path}")
        if not isinstance(value.get("layers"), dict):
            raise RuntimeError(f"Checkpoint layer payload is invalid: {path}")
        return value
    value = {
        "artifact_type": "signalforge_all_structure_shadow_continuity_checkpoint",
        "schema_version": SCHEMA_VERSION,
        "cache_key": key,
        "created_utc": utc_stamp(),
        "updated_utc": utc_stamp(),
        "layers": {},
        "final": {},
    }
    write_json_atomic(path, value)
    return value


def save_checkpoint(cache_root: Path, checkpoint: Mapping[str, Any]) -> None:
    value = dict(checkpoint)
    value["updated_utc"] = utc_stamp()
    write_json_atomic(_checkpoint_path(cache_root), value)


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    fields = [item[0] for item in cursor.description]
    return [dict(zip(fields, row)) for row in cursor.fetchall()]


def prepare_required_identities(
    *,
    connection: Any,
    structure_cache_root: Path,
    current_quotes_path: Path,
    cache_root: Path,
) -> dict[str, Any]:
    required_path = cache_root / "parquet" / "required_identities.parquet"
    structure_glob = parquet_glob(structure_cache_root, "structures")
    legs_glob = parquet_glob(structure_cache_root, "legs")
    connection.execute(
        f"CREATE OR REPLACE VIEW structures_all AS "
        f"SELECT * FROM read_parquet({sql_literal(structure_glob)}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE OR REPLACE VIEW legs_all AS "
        f"SELECT * FROM read_parquet({sql_literal(legs_glob)}, hive_partitioning=true)"
    )
    leg_columns = {clean(row[0]) for row in connection.execute("DESCRIBE legs_all").fetchall()}
    right_expression = (
        "l.option_right"
        if "option_right" in leg_columns
        else "l.right"
        if "right" in leg_columns
        else "NULL"
    )

    connection.execute(
        f"""
        CREATE OR REPLACE TABLE required_identities AS
        WITH normalized AS (
            SELECT upper(regexp_replace(COALESCE(CAST(l.option_symbol AS VARCHAR),''),'\\s+','','g'))
                       AS option_symbol_norm,
                   upper(COALESCE(CAST(s.symbol AS VARCHAR),'')) AS underlying_symbol,
                   CAST(l.expiration AS DATE) AS expiration,
                   CAST(l.strike AS DOUBLE) AS strike_numeric,
                   lower(COALESCE(CAST({right_expression} AS VARCHAR),'')) AS right_raw
              FROM legs_all l
              JOIN structures_all s USING (structure_id)
        ), keyed AS (
            SELECT *,
                   CASE
                     WHEN right_raw IN ('c','call','optionright.call','0') OR right_raw LIKE '%.call'
                       THEN 'call'
                     WHEN right_raw IN ('p','put','optionright.put','1') OR right_raw LIKE '%.put'
                       THEN 'put'
                     ELSE right_raw
                   END AS option_right_norm,
                   regexp_replace(
                       regexp_replace(printf('%.8f', strike_numeric), '0+$', ''),
                       '\\.$', ''
                   ) AS strike_norm
              FROM normalized
        )
        SELECT DISTINCT option_symbol_norm,
               concat(
                   underlying_symbol,'|',
                   strftime(expiration,'%Y-%m-%d'),'|',
                   CASE WHEN strike_norm='' THEN '0' ELSE strike_norm END,'|',
                   option_right_norm
               ) AS contract_key
          FROM keyed
        """
    )
    connection.execute(
        f"CREATE OR REPLACE VIEW current_quotes AS "
        f"SELECT * FROM read_parquet({sql_literal(current_quotes_path)})"
    )
    connection.execute(
        """
        CREATE OR REPLACE TABLE current_required_identities AS
        SELECT r.*
          FROM required_identities r
         WHERE EXISTS (
                   SELECT 1 FROM current_quotes q
                    WHERE (r.option_symbol_norm<>'' AND q.option_symbol_norm=r.option_symbol_norm)
                       OR (r.contract_key<>'' AND q.contract_key=r.contract_key)
               )
        """
    )
    connection.execute(
        """
        CREATE OR REPLACE TABLE missing_required_identities AS
        SELECT r.*
          FROM required_identities r
          LEFT JOIN current_required_identities c
            USING (option_symbol_norm,contract_key)
         WHERE c.option_symbol_norm IS NULL
        """
    )
    required_path.parent.mkdir(parents=True, exist_ok=True)
    connection.execute(
        f"COPY required_identities TO {sql_literal(required_path)} "
        "(FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    values = connection.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM required_identities),
            (SELECT COUNT(*) FROM current_required_identities),
            (SELECT COUNT(*) FROM missing_required_identities),
            (SELECT COUNT(*) FROM current_quotes)
        """
    ).fetchone()
    return {
        "required_identity_count": int(values[0]),
        "current_covered_identity_count": int(values[1]),
        "missing_identity_count": int(values[2]),
        "current_quote_row_count": int(values[3]),
        "required_identities_path": required_path,
    }


BATCH_COLUMNS = [
    "layer_id",
    "layer_type",
    "source_path",
    "option_symbol_norm",
    "contract_key",
    "quote_date",
    "bid",
    "ask",
    "mid",
    "volume",
    "open_interest",
    "delta",
    "quote_complete",
    "spread",
]


def batch_frame(batch: list[tuple[Any, ...]]) -> Any:
    import pandas as pd

    return pd.DataFrame.from_records(batch, columns=BATCH_COLUMNS)


def _flush_batch(connection: Any, batch: list[tuple[Any, ...]]) -> int:
    if not batch:
        return 0

    frame = batch_frame(batch)
    relation_name = "_signalforge_quote_batch"
    connection.register(relation_name, frame)
    try:
        connection.execute(
            f"""
            INSERT INTO stage_quotes
            SELECT
                layer_id,
                layer_type,
                source_path,
                option_symbol_norm,
                contract_key,
                CAST(quote_date AS DATE),
                CAST(bid AS DOUBLE),
                CAST(ask AS DOUBLE),
                CAST(mid AS DOUBLE),
                CAST(volume AS DOUBLE),
                CAST(open_interest AS DOUBLE),
                CAST(delta AS DOUBLE),
                CAST(quote_complete AS INTEGER),
                CAST(spread AS DOUBLE)
            FROM {relation_name}
            """
        )
    finally:
        connection.unregister(relation_name)

    inserted = len(batch)
    batch.clear()
    return inserted


def build_layer(
    *,
    source: Mapping[str, Any],
    output_path: Path,
    required_by_symbol: Mapping[str, tuple[str, str]],
    required_by_key: Mapping[str, tuple[str, str]],
    batch_size: int,
    memory_limit: str,
    threads: int,
) -> dict[str, Any]:
    import duckdb

    source_path = Path(source["path"])
    layer_id = clean(source["layer_id"])
    layer_type = clean(source["layer_type"])
    stage_db = output_path.with_suffix(".duckdb")
    if stage_db.is_file():
        stage_db.unlink()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    connection = duckdb.connect(str(stage_db))
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA memory_limit={sql_literal(memory_limit)}")
    connection.execute(f"PRAGMA threads={int(threads)}")
    connection.execute(
        """
        CREATE TABLE stage_quotes (
            layer_id VARCHAR,
            layer_type VARCHAR,
            source_path VARCHAR,
            option_symbol_norm VARCHAR,
            contract_key VARCHAR,
            quote_date DATE,
            bid DOUBLE,
            ask DOUBLE,
            mid DOUBLE,
            volume DOUBLE,
            open_interest DOUBLE,
            delta DOUBLE,
            quote_complete INTEGER,
            spread DOUBLE
        )
        """
    )

    source_rows = 0
    parsed_rows = 0
    identity_matched_rows = 0
    valid_quote_rows = 0
    identity_conflict_rows = 0
    malformed_rows = 0
    batch: list[tuple[Any, ...]] = []
    flushed_quote_rows = 0
    flush_count = 0
    started = time.monotonic()

    with source_path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            if not line.strip():
                continue
            source_rows += 1
            try:
                row = json.loads(line)
            except Exception:
                malformed_rows += 1
                continue
            if not isinstance(row, dict):
                malformed_rows += 1
                continue
            parsed_rows += 1
            symbol, key = source_identity(row)
            by_symbol = required_by_symbol.get(symbol) if symbol else None
            by_key = required_by_key.get(key) if key else None
            if by_symbol is not None and by_key is not None and by_symbol != by_key:
                identity_conflict_rows += 1
                continue
            required = by_symbol or by_key
            if required is None:
                continue
            identity_matched_rows += 1
            normalized = normalized_quote(
                row,
                canonical_option_symbol=required[0],
                canonical_contract_key=required[1],
                layer_id=layer_id,
                layer_type=layer_type,
                source_path=source_path,
            )
            if normalized is None:
                continue
            valid_quote_rows += 1
            batch.append(normalized)
            if len(batch) >= batch_size:
                flush_count += 1
                print(
                    f"[scan:{layer_id}] bulk_flush={flush_count} "
                    f"batch_rows={len(batch):,} source_rows={source_rows:,}",
                    flush=True,
                )
                flushed_quote_rows += _flush_batch(connection, batch)
            if source_rows % 250_000 == 0:
                elapsed = max(time.monotonic() - started, 0.001)
                print(
                    f"[scan:{layer_id}] rows={source_rows:,} "
                    f"matched={identity_matched_rows:,} valid={valid_quote_rows:,} "
                    f"rate={source_rows/elapsed:,.0f}/s",
                    flush=True,
                )

    if batch:
        flush_count += 1
        print(
            f"[scan:{layer_id}] bulk_flush={flush_count} "
            f"batch_rows={len(batch):,} source_rows={source_rows:,}",
            flush=True,
        )
        flushed_quote_rows += _flush_batch(connection, batch)

    print(
        f"[scan:{layer_id}] deduplicating staged_rows={flushed_quote_rows:,}",
        flush=True,
    )
    if output_path.is_file():
        output_path.unlink()
    connection.execute(
        f"""
        COPY (
            SELECT layer_id,layer_type,source_path,option_symbol_norm,contract_key,
                   quote_date,bid,ask,mid,volume,open_interest,delta,quote_complete
              FROM stage_quotes
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY option_symbol_norm,contract_key,quote_date
                ORDER BY spread ASC NULLS LAST,
                         CASE WHEN volume IS NULL THEN 1 ELSE 0 END,
                         volume DESC NULLS LAST,
                         CASE WHEN open_interest IS NULL THEN 1 ELSE 0 END,
                         open_interest DESC NULLS LAST
            )=1
        ) TO {sql_literal(output_path)} (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    values = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT option_symbol_norm || '|' || contract_key)::BIGINT,
               MIN(quote_date),
               MAX(quote_date)
          FROM read_parquet({sql_literal(output_path)})
        """
    ).fetchone()
    connection.close()
    try:
        stage_db.unlink()
    except OSError:
        pass
    return {
        "layer_id": layer_id,
        "layer_type": layer_type,
        "source_path": str(source_path),
        "source_bytes": source_path.stat().st_size,
        "source_rows_scanned": source_rows,
        "parsed_object_rows": parsed_rows,
        "identity_matched_rows": identity_matched_rows,
        "valid_quote_rows_before_deduplication": valid_quote_rows,
        "bulk_flushed_quote_row_count": flushed_quote_rows,
        "bulk_flush_count": flush_count,
        "writer_mode": "pandas_duckdb_registered_batch_insert",
        "identity_conflict_rows": identity_conflict_rows,
        "malformed_rows": malformed_rows,
        "output_quote_rows": int(values[0]),
        "output_identity_count": int(values[1]),
        "first_quote_date": clean(values[2]),
        "last_quote_date": clean(values[3]),
        "output_path": str(output_path),
        "output_sha256": sha256(output_path),
        "runtime_seconds": time.monotonic() - started,
        "state": "complete",
    }


def build_final_cache(
    *,
    connection: Any,
    current_quotes_path: Path,
    layer_paths: Sequence[Path],
    final_path: Path,
) -> None:
    final_path.parent.mkdir(parents=True, exist_ok=True)
    sources = [current_quotes_path, *layer_paths]
    source_literals = ",".join(sql_literal(path) for path in sources)
    if final_path.is_file():
        final_path.unlink()
    connection.execute(
        f"""
        COPY (
            SELECT layer_id::VARCHAR AS layer_id,
                   layer_type::VARCHAR AS layer_type,
                   source_path::VARCHAR AS source_path,
                   option_symbol_norm::VARCHAR AS option_symbol_norm,
                   contract_key::VARCHAR AS contract_key,
                   CAST(quote_date AS DATE) AS quote_date,
                   CAST(bid AS DOUBLE) AS bid,
                   CAST(ask AS DOUBLE) AS ask,
                   CAST(mid AS DOUBLE) AS mid,
                   CAST(volume AS DOUBLE) AS volume,
                   CAST(open_interest AS DOUBLE) AS open_interest,
                   CAST(delta AS DOUBLE) AS delta,
                   CAST(quote_complete AS INTEGER) AS quote_complete
              FROM read_parquet([{source_literals}], union_by_name=true)
        ) TO {sql_literal(final_path)} (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )


def validate_final_cache(
    *,
    connection: Any,
    required_path: Path,
    current_quotes_path: Path,
    final_path: Path,
) -> dict[str, Any]:
    connection.execute(
        f"CREATE OR REPLACE VIEW required_validation AS "
        f"SELECT * FROM read_parquet({sql_literal(required_path)})"
    )
    connection.execute(
        f"CREATE OR REPLACE VIEW old_quotes_validation AS "
        f"SELECT * FROM read_parquet({sql_literal(current_quotes_path)})"
    )
    connection.execute(
        f"CREATE OR REPLACE VIEW final_quotes_validation AS "
        f"SELECT * FROM read_parquet({sql_literal(final_path)})"
    )
    values = connection.execute(
        """
        WITH coverage AS (
            SELECT r.option_symbol_norm,r.contract_key,
                   CASE WHEN EXISTS (
                       SELECT 1 FROM final_quotes_validation q
                        WHERE (r.option_symbol_norm<>'' AND q.option_symbol_norm=r.option_symbol_norm)
                           OR (r.contract_key<>'' AND q.contract_key=r.contract_key)
                   ) THEN 1 ELSE 0 END AS covered
              FROM required_validation r
        ), old_identities AS (
            SELECT DISTINCT option_symbol_norm,contract_key
              FROM old_quotes_validation
        ), old_slice AS (
            SELECT f.*
              FROM final_quotes_validation f
             WHERE EXISTS (
                 SELECT 1 FROM old_identities i
                  WHERE (i.option_symbol_norm<>'' AND f.option_symbol_norm=i.option_symbol_norm)
                     OR (i.contract_key<>'' AND f.contract_key=i.contract_key)
             )
        ), old_minus_final AS (
            SELECT * FROM old_quotes_validation
            EXCEPT ALL
            SELECT * FROM old_slice
        ), final_minus_old AS (
            SELECT * FROM old_slice
            EXCEPT ALL
            SELECT * FROM old_quotes_validation
        )
        SELECT
            (SELECT COUNT(*) FROM required_validation)::BIGINT,
            (SELECT SUM(covered) FROM coverage)::BIGINT,
            (SELECT COUNT(*) FROM old_quotes_validation)::BIGINT,
            (SELECT COUNT(*) FROM final_quotes_validation)::BIGINT,
            (SELECT COUNT(*) FROM old_minus_final)::BIGINT,
            (SELECT COUNT(*) FROM final_minus_old)::BIGINT,
            (SELECT COUNT(*) FROM final_quotes_validation
              WHERE quote_complete<>1 OR bid IS NULL OR ask IS NULL OR mid IS NULL
                 OR bid<0 OR ask<bid)::BIGINT
        """
    ).fetchone()
    missing_rows = _query_dicts(
        connection,
        """
        SELECT r.option_symbol_norm,r.contract_key
          FROM required_validation r
         WHERE NOT EXISTS (
             SELECT 1 FROM final_quotes_validation q
              WHERE (r.option_symbol_norm<>'' AND q.option_symbol_norm=r.option_symbol_norm)
                 OR (r.contract_key<>'' AND q.contract_key=r.contract_key)
         )
         ORDER BY r.contract_key,r.option_symbol_norm
        """,
    )
    by_layer = _query_dicts(
        connection,
        """
        SELECT layer_id,layer_type,COUNT(*)::BIGINT AS quote_row_count,
               COUNT(DISTINCT option_symbol_norm || '|' || contract_key)::BIGINT
                   AS identity_count,
               MIN(quote_date) AS first_quote_date,
               MAX(quote_date) AS last_quote_date
          FROM final_quotes_validation
         GROUP BY layer_id,layer_type
         ORDER BY layer_id,layer_type
        """,
    )
    return {
        "required_identity_count": int(values[0]),
        "covered_required_identity_count": int(values[1] or 0),
        "missing_required_identity_count": int(values[0] - (values[1] or 0)),
        "old_quote_row_count": int(values[2]),
        "final_quote_row_count": int(values[3]),
        "added_quote_row_count": int(values[3] - values[2]),
        "old_minus_final_row_count": int(values[4]),
        "final_old_identity_extra_row_count": int(values[5]),
        "invalid_final_quote_row_count": int(values[6]),
        "missing_identities": missing_rows,
        "by_layer": by_layer,
    }


def run_build(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
    batch_size: int = 50_000,
) -> dict[str, Any]:
    import duckdb

    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    inputs = discover_inputs(repo_root)
    key = cache_key(inputs)
    cache_root = repo_root / "artifacts" / "all_structure_continuity_cache" / key
    cache_root.mkdir(parents=True, exist_ok=True)
    checkpoint = load_checkpoint(cache_root, key)

    build_db = cache_root / "shadow_continuity_build.duckdb"
    connection = duckdb.connect(str(build_db))
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA memory_limit={sql_literal(memory_limit)}")
    connection.execute(f"PRAGMA threads={int(threads)}")

    print(f"[cache] key={key} root={cache_root}", flush=True)
    identity_stats = prepare_required_identities(
        connection=connection,
        structure_cache_root=inputs["structure_cache_root"],
        current_quotes_path=inputs["current_quotes_path"],
        cache_root=cache_root,
    )
    if identity_stats["required_identity_count"] != EXPECTED_REQUIRED_IDENTITIES:
        raise RuntimeError(
            f"Required identity count changed: {identity_stats['required_identity_count']}"
        )
    print(
        f"[identities] required={identity_stats['required_identity_count']:,} "
        f"current={identity_stats['current_covered_identity_count']:,} "
        f"missing={identity_stats['missing_identity_count']:,}",
        flush=True,
    )

    missing_rows = connection.execute(
        "SELECT option_symbol_norm,contract_key FROM missing_required_identities"
    ).fetchall()
    required_by_symbol = {
        clean(symbol): (clean(symbol), clean(key))
        for symbol, key in missing_rows
        if clean(symbol)
    }
    required_by_key = {
        clean(key): (clean(symbol), clean(key))
        for symbol, key in missing_rows
        if clean(key)
    }

    layer_results: list[dict[str, Any]] = []
    layer_paths: list[Path] = []
    seen_physical: dict[tuple[int, str], str] = {}
    for source in inputs["source_rows"]:
        layer_id = clean(source["layer_id"])
        safe_layer = re.sub(r"[^A-Za-z0-9_.-]+", "_", layer_id)
        output_path = cache_root / "parquet" / "new_quotes" / f"{safe_layer}.parquet"
        physical_key = (int(source["bytes"]), clean(source.get("sha256_first_64mb")))
        if physical_key[1] and physical_key in seen_physical:
            result = {
                "layer_id": layer_id,
                "layer_type": clean(source["layer_type"]),
                "source_path": str(source["path"]),
                "state": "duplicate_physical_source_skipped",
                "duplicate_of_layer_id": seen_physical[physical_key],
                "source_rows_scanned": 0,
                "output_quote_rows": 0,
                "runtime_seconds": 0.0,
            }
            layer_results.append(result)
            checkpoint["layers"][layer_id] = result
            save_checkpoint(cache_root, checkpoint)
            print(
                f"[scan:{layer_id}] duplicate of {seen_physical[physical_key]}; skipped",
                flush=True,
            )
            continue
        seen_physical[physical_key] = layer_id

        prior = checkpoint["layers"].get(layer_id) or {}
        if (
            prior.get("state") == "complete"
            and output_path.is_file()
            and clean(prior.get("output_sha256")) == sha256(output_path)
        ):
            result = dict(prior)
            layer_results.append(result)
            layer_paths.append(output_path)
            print(
                f"[scan:{layer_id}] checkpoint complete rows="
                f"{int(result.get('output_quote_rows') or 0):,}",
                flush=True,
            )
            continue

        print(f"[scan:{layer_id}] source={source['path']}", flush=True)
        result = build_layer(
            source=source,
            output_path=output_path,
            required_by_symbol=required_by_symbol,
            required_by_key=required_by_key,
            batch_size=batch_size,
            memory_limit=memory_limit,
            threads=threads,
        )
        checkpoint["layers"][layer_id] = result
        save_checkpoint(cache_root, checkpoint)
        layer_results.append(result)
        layer_paths.append(output_path)
        print(
            f"[scan:{layer_id}] complete rows={result['output_quote_rows']:,} "
            f"identities={result['output_identity_count']:,}",
            flush=True,
        )

    final_path = cache_root / "parquet" / "quotes_valid.parquet"
    final_checkpoint = checkpoint.get("final") or {}
    if not (
        final_checkpoint.get("state") == "complete"
        and final_path.is_file()
        and clean(final_checkpoint.get("sha256")) == sha256(final_path)
    ):
        print("[final] merging current validated quotes with new all-structure layers", flush=True)
        build_final_cache(
            connection=connection,
            current_quotes_path=inputs["current_quotes_path"],
            layer_paths=layer_paths,
            final_path=final_path,
        )
        checkpoint["final"] = {
            "state": "complete",
            "path": str(final_path),
            "sha256": sha256(final_path),
            "bytes": final_path.stat().st_size,
        }
        save_checkpoint(cache_root, checkpoint)

    print("[validation] checking identity coverage and exact old-cache preservation", flush=True)
    validation = validate_final_cache(
        connection=connection,
        required_path=identity_stats["required_identities_path"],
        current_quotes_path=inputs["current_quotes_path"],
        final_path=final_path,
    )
    connection.close()

    layer_results_path = output_dir / "signalforge_all_structure_shadow_continuity_source_layers.csv"
    coverage_path = output_dir / "signalforge_all_structure_shadow_continuity_required_identity_coverage.csv"
    quote_layer_path = output_dir / "signalforge_all_structure_shadow_continuity_quote_counts_by_layer.csv"
    missing_path = output_dir / "signalforge_all_structure_shadow_continuity_missing_valid_identities.csv"
    write_csv(layer_results_path, layer_results)
    write_csv(
        coverage_path,
        [
            {
                "required_identity_count": validation["required_identity_count"],
                "covered_required_identity_count": validation["covered_required_identity_count"],
                "missing_required_identity_count": validation["missing_required_identity_count"],
                "coverage_fraction": (
                    validation["covered_required_identity_count"]
                    / validation["required_identity_count"]
                    if validation["required_identity_count"]
                    else 0.0
                ),
                "current_covered_identity_count": identity_stats["current_covered_identity_count"],
                "newly_required_identity_count": identity_stats["missing_identity_count"],
            }
        ],
    )
    write_csv(quote_layer_path, validation["by_layer"])
    write_csv(missing_path, validation["missing_identities"])

    checks = {
        "source_structure_count_exact": int(
            (inputs["source_sufficiency_summary"].get("metrics") or {}).get(
                "source_structure_count"
            )
            or 0
        )
        == EXPECTED_STRUCTURES,
        "source_leg_count_exact": int(
            (inputs["source_sufficiency_summary"].get("metrics") or {}).get(
                "source_leg_row_count"
            )
            or 0
        )
        == EXPECTED_LEGS,
        "required_identity_count_exact": validation["required_identity_count"]
        == EXPECTED_REQUIRED_IDENTITIES,
        "all_required_identities_have_valid_quote_history": validation[
            "missing_required_identity_count"
        ]
        == 0,
        "old_validated_quote_rows_preserved_exactly": (
            validation["old_minus_final_row_count"] == 0
            and validation["final_old_identity_extra_row_count"] == 0
        ),
        "final_quotes_all_valid": validation["invalid_final_quote_row_count"] == 0,
        "final_quote_row_count_not_smaller": validation["final_quote_row_count"]
        >= validation["old_quote_row_count"],
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [key for key, value in checks.items() if not value]

    cache_validation_summary_path = (
        output_dir / "signalforge_continuity_cache_validation_summary.json"
    )
    summary_path = (
        output_dir / "signalforge_all_structure_shadow_continuity_warehouse_summary.json"
    )
    common = {
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "cache_key": key,
        "cache_root": str(cache_root),
        "inputs": {
            "structure_summary_path": str(inputs["structure_summary_path"]),
            "structure_summary_sha256": sha256(inputs["structure_summary_path"]),
            "source_sufficiency_summary_path": str(
                inputs["source_sufficiency_summary_path"]
            ),
            "source_sufficiency_summary_sha256": sha256(
                inputs["source_sufficiency_summary_path"]
            ),
            "coverage_summary_path": str(inputs["coverage_summary_path"]),
            "coverage_summary_sha256": sha256(inputs["coverage_summary_path"]),
            "current_cache_summary_path": str(inputs["current_cache_summary_path"]),
            "current_cache_summary_sha256": sha256(inputs["current_cache_summary_path"]),
            "current_quotes_path": str(inputs["current_quotes_path"]),
            "current_quotes_sha256": sha256(inputs["current_quotes_path"]),
            "continuity_summary_path": str(inputs["continuity_summary_path"]),
            "continuity_summary_sha256": sha256(inputs["continuity_summary_path"]),
            "layer_scan_path": str(inputs["layer_scan_path"]),
            "layer_scan_sha256": sha256(inputs["layer_scan_path"]),
        },
        "metrics": {
            **{
                key: value
                for key, value in validation.items()
                if key not in {"missing_identities", "by_layer"}
            },
            "current_covered_identity_count": identity_stats[
                "current_covered_identity_count"
            ],
            "newly_required_identity_count": identity_stats["missing_identity_count"],
            "source_layer_count": len(inputs["source_rows"]),
            "source_layer_count_materialized": sum(
                row.get("state") == "complete" for row in layer_results
            ),
            "duplicate_physical_source_layer_count_skipped": sum(
                row.get("state") == "duplicate_physical_source_skipped"
                for row in layer_results
            ),
        },
        "paths": {
            "quotes_valid": str(final_path),
            "required_identities": str(identity_stats["required_identities_path"]),
            "checkpoint": str(_checkpoint_path(cache_root)),
            "source_layers": str(layer_results_path),
            "identity_coverage": str(coverage_path),
            "quote_counts_by_layer": str(quote_layer_path),
            "missing_valid_identities": str(missing_path),
            "cache_validation_summary": str(cache_validation_summary_path),
            "summary": str(summary_path),
        },
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "training_authorized": False,
        "paper_candidate_lock_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
        "recommended_next_action": (
            "rerun the all-structure bulk outcome parity preflight against this expanded "
            "validated quote cache, then rematerialize all outcomes before expectancy"
            if not blockers
            else "resolve missing valid identities or cache-validation blockers before outcome replay"
        ),
    }

    cache_validation = {
        "adapter_type": "all_structure_shadow_continuity_cache_validation_builder",
        "artifact_type": CACHE_VALIDATION_ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract": "continuity_cache_validation",
        **common,
    }
    summary = {
        "adapter_type": "all_structure_shadow_continuity_warehouse_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract": "all_structure_shadow_continuity_warehouse",
        **common,
    }
    write_json_atomic(cache_validation_summary_path, cache_validation)
    write_json_atomic(summary_path, summary)

    print("", flush=True)
    print("--- all-structure shadow continuity warehouse compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"required_identity_count: {summary['metrics']['required_identity_count']:,}",
        flush=True,
    )
    print(
        f"covered_required_identity_count: "
        f"{summary['metrics']['covered_required_identity_count']:,}",
        flush=True,
    )
    print(
        f"old_quote_row_count: {summary['metrics']['old_quote_row_count']:,}",
        flush=True,
    )
    print(
        f"added_quote_row_count: {summary['metrics']['added_quote_row_count']:,}",
        flush=True,
    )
    print(
        f"final_quote_row_count: {summary['metrics']['final_quote_row_count']:,}",
        flush=True,
    )
    print(
        f"old_cache_parity_exact: "
        f"{checks['old_validated_quote_rows_preserved_exactly']}",
        flush=True,
    )
    print("expectancy_trained: False", flush=True)
    print(f"quotes_valid: {final_path}", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
