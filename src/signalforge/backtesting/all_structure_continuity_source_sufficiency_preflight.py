from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import time
from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "signalforge_all_structure_continuity_source_sufficiency_preflight.v1"
EXPECTED_STRUCTURES = 6_023_199
EXPECTED_LEGS = 17_596_253
EXPECTED_CONTROLS = 77_470
EXPECTED_REQUIRED_IDENTITIES = 151_187


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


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
        number = Decimal(text)
    except (InvalidOperation, ValueError):
        return text
    if not number.is_finite():
        return text
    if number.is_zero():
        return "0"
    rendered = format(number.normalize(), "f")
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


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def write_csv(path: Path, rows: list[Mapping[str, Any]]) -> None:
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


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def parquet_glob(root: Path, table: str) -> str:
    return str((root / "parquet" / table / "**" / "*.parquet").resolve()).replace("\\", "/")


def _existing_file(value: Any) -> Path | None:
    path = Path(clean(value))
    return path if path.is_file() else None


def _latest_ready_summary(
    repo_root: Path,
    filename: str,
    predicate,
    *,
    excluded_parts: set[str] | None = None,
) -> tuple[Path, dict[str, Any]]:
    excluded = {part.lower() for part in (excluded_parts or set())}
    candidates = sorted(
        (
            path
            for path in repo_root.joinpath("artifacts").rglob(filename)
            if not excluded.intersection({part.lower() for part in path.parts})
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            value = read_json(path)
        except Exception:
            continue
        if bool(value.get("is_ready")) and int(value.get("blocker_count") or 0) == 0 and predicate(value):
            return path, value
    raise FileNotFoundError(f"No ready {filename} satisfying the required contract was found.")


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    structure_summary_path, structure_summary = _latest_ready_summary(
        repo_root,
        "signalforge_all_rule_compliant_structure_universe_materialization_summary.json",
        lambda value: (
            int(value.get("materialized_structure_row_count") or 0) == EXPECTED_STRUCTURES
            and int(value.get("materialized_leg_row_count") or 0) == EXPECTED_LEGS
            and int(value.get("current_control_materialized_count") or 0) == EXPECTED_CONTROLS
        ),
    )
    structure_cache_root = Path(clean((structure_summary.get("cache") or {}).get("cache_root")))
    if not (structure_cache_root / "parquet" / "structures").is_dir():
        raise FileNotFoundError(f"Structure cache is missing: {structure_cache_root}")

    coverage_summary_path, coverage_summary = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_contract_quote_coverage_scope_audit_summary.json",
        lambda value: (
            int((value.get("metrics") or {}).get("source_structure_count") or 0) == EXPECTED_STRUCTURES
            and int((value.get("metrics") or {}).get("source_leg_row_count") or 0) == EXPECTED_LEGS
            and int((value.get("metrics") or {}).get("distinct_structure_contract_key_count") or 0)
            == EXPECTED_REQUIRED_IDENTITIES
        ),
    )

    continuity_summary_path, continuity_summary = _latest_ready_summary(
        repo_root,
        "signalforge_option_contract_continuity_identity_retention_audit_summary.json",
        lambda value: (
            int(value.get("input_structure_count") or 0) == EXPECTED_CONTROLS
            and _existing_file((value.get("paths") or {}).get("layer_scan_summary_path")) is not None
            and _existing_file(value.get("input_execution_feature_path")) is not None
        ),
        excluded_parts={"ascesc", "referenced_small_files"},
    )

    layer_scan_summary_path = Path(clean((continuity_summary.get("paths") or {}).get("layer_scan_summary_path")))
    source_rows: list[dict[str, Any]] = []
    with layer_scan_summary_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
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
                    "prior_source_rows_scanned": int(float(row.get("source_rows_scanned") or 0)),
                    "prior_matched_rows": int(float(row.get("matched_rows") or 0))
                    if clean(row.get("matched_rows"))
                    else 0,
                }
            )

    execution_path = Path(clean(continuity_summary.get("input_execution_feature_path")))
    if execution_path.is_file() and not any(item["path"] == execution_path for item in source_rows):
        source_rows.insert(
            0,
            {
                "layer_id": "L00_execution_feature",
                "layer_type": "execution_feature",
                "path": execution_path,
                "bytes": execution_path.stat().st_size,
                "sha256_first_64mb": "",
                "prior_source_rows_scanned": 0,
                "prior_matched_rows": 0,
            },
        )
    if not source_rows:
        raise FileNotFoundError("No original continuity source layers were available.")

    return {
        "structure_summary_path": structure_summary_path,
        "structure_summary": structure_summary,
        "structure_cache_root": structure_cache_root,
        "coverage_summary_path": coverage_summary_path,
        "coverage_summary": coverage_summary,
        "continuity_summary_path": continuity_summary_path,
        "continuity_summary": continuity_summary,
        "layer_scan_summary_path": layer_scan_summary_path,
        "source_rows": source_rows,
    }


def _describe_columns(connection: Any, relation: str) -> set[str]:
    return {clean(row[0]) for row in connection.execute(f"DESCRIBE {relation}").fetchall()}


def _right_expression(columns: set[str]) -> str:
    if "option_right" in columns:
        return "l.option_right"
    if "right" in columns:
        return "l.right"
    return "NULL"


def _scalar(row: Mapping[str, Any], names: Iterable[str]) -> Any:
    for name in names:
        value = row.get(name)
        if value is not None and not isinstance(value, (dict, list, tuple, set)) and clean(value):
            return value
    return None


def source_identity(row: Mapping[str, Any]) -> tuple[str, str]:
    option_symbol = normalize_option_symbol(
        _scalar(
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
    underlying = _scalar(
        row,
        (
            "underlying_symbol",
            "selected_symbol",
            "underlying",
            "symbol",
        ),
    )
    expiration = _scalar(row, ("expiration", "requested_expiration"))
    strike = _scalar(row, ("strike", "requested_strike"))
    right = _scalar(row, ("option_right", "right", "requested_option_right"))
    if right is None:
        is_call = row.get("is_call")
        is_put = row.get("is_put")
        if str(is_call).strip().lower() in {"true", "1", "yes"}:
            right = "call"
        elif str(is_put).strip().lower() in {"true", "1", "yes"}:
            right = "put"
    key = ""
    if clean(underlying) and clean(expiration) and clean(strike) and clean(right):
        key = contract_key(underlying, expiration, strike, right)
    return option_symbol, key


def _scan_jsonl_source(
    *,
    source: Mapping[str, Any],
    required_symbols: set[str],
    required_keys: set[str],
    progress_every: int = 250_000,
) -> dict[str, Any]:
    path = Path(source["path"])
    started = time.monotonic()
    source_symbols: set[str] = set()
    source_keys: set[str] = set()
    matched_symbols: set[str] = set()
    matched_keys: set[str] = set()
    row_count = 0
    parsed_object_count = 0
    malformed_count = 0
    identityless_count = 0
    matched_row_count = 0

    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            if not line.strip():
                continue
            row_count += 1
            try:
                value = json.loads(line)
            except Exception:
                malformed_count += 1
                continue
            if not isinstance(value, dict):
                malformed_count += 1
                continue
            parsed_object_count += 1
            symbol, key = source_identity(value)
            if symbol:
                source_symbols.add(symbol)
            if key:
                source_keys.add(key)
            if not symbol and not key:
                identityless_count += 1
                continue
            symbol_match = bool(symbol and symbol in required_symbols)
            key_match = bool(key and key in required_keys)
            if symbol_match or key_match:
                matched_row_count += 1
                if symbol_match:
                    matched_symbols.add(symbol)
                if key_match:
                    matched_keys.add(key)
            if row_count % progress_every == 0:
                elapsed = max(time.monotonic() - started, 0.001)
                print(
                    f"[scan:{source['layer_id']}] rows={row_count:,} "
                    f"matched_rows={matched_row_count:,} "
                    f"required_symbols={len(matched_symbols):,} "
                    f"required_keys={len(matched_keys):,} "
                    f"rate={row_count/elapsed:,.0f}/s",
                    flush=True,
                )

    return {
        "layer_id": source["layer_id"],
        "layer_type": source["layer_type"],
        "path": str(path),
        "bytes": path.stat().st_size,
        "source_row_count": row_count,
        "parsed_object_count": parsed_object_count,
        "malformed_row_count": malformed_count,
        "identityless_row_count": identityless_count,
        "source_distinct_option_symbol_count": len(source_symbols),
        "source_distinct_contract_key_count": len(source_keys),
        "matched_required_row_count": matched_row_count,
        "matched_required_option_symbol_count": len(matched_symbols),
        "matched_required_contract_key_count": len(matched_keys),
        "matched_symbols": matched_symbols,
        "matched_keys": matched_keys,
        "runtime_seconds": time.monotonic() - started,
        "scan_state": "scanned",
    }


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    fields = [item[0] for item in cursor.description]
    return [dict(zip(fields, row)) for row in cursor.fetchall()]


def run_preflight(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
    sample_limit: int = 1000,
) -> dict[str, Any]:
    import duckdb

    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    inputs = discover_inputs(repo_root)

    print("[inputs] ready all-structure universe, coverage audit, and original continuity sources", flush=True)

    db_path = output_dir / "signalforge_all_structure_continuity_source_sufficiency_preflight.duckdb"
    connection = duckdb.connect(str(db_path))
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA threads={int(threads)}")
    connection.execute(f"PRAGMA memory_limit={sql_literal(memory_limit)}")

    structure_glob = parquet_glob(inputs["structure_cache_root"], "structures")
    legs_glob = parquet_glob(inputs["structure_cache_root"], "legs")
    connection.execute(
        f"CREATE OR REPLACE VIEW structures_all AS "
        f"SELECT * FROM read_parquet({sql_literal(structure_glob)}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE OR REPLACE VIEW legs_all AS "
        f"SELECT * FROM read_parquet({sql_literal(legs_glob)}, hive_partitioning=true)"
    )
    leg_columns = _describe_columns(connection, "legs_all")
    right_expr = _right_expression(leg_columns)

    print("[requirements] deriving distinct identities from all 17,596,253 structure legs", flush=True)
    connection.execute("DROP TABLE IF EXISTS required_leg_scope")
    connection.execute(
        f"""
        CREATE TABLE required_leg_scope AS
        WITH normalized AS (
            SELECT l.structure_id,
                   l.leg_index,
                   upper(regexp_replace(COALESCE(CAST(l.option_symbol AS VARCHAR),''),'\\s+','','g'))
                       AS option_symbol_norm,
                   upper(COALESCE(CAST(s.symbol AS VARCHAR),'')) AS underlying_symbol,
                   CAST(l.expiration AS DATE) AS expiration,
                   CAST(l.strike AS DOUBLE) AS strike_numeric,
                   lower(COALESCE(CAST({right_expr} AS VARCHAR),'')) AS right_raw,
                   CAST(s.decision_date AS DATE) AS decision_date,
                   CAST(s.decision_year AS INTEGER) AS decision_year,
                   CAST(s.strategy AS VARCHAR) AS strategy,
                   CAST(s.holding_period_days AS INTEGER) AS holding_period_days,
                   CAST(s.is_current_control AS BOOLEAN) AS is_current_control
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
        SELECT *,
               concat(
                   underlying_symbol,'|',
                   strftime(expiration,'%Y-%m-%d'),'|',
                   CASE WHEN strike_norm='' THEN '0' ELSE strike_norm END,'|',
                   option_right_norm
               ) AS contract_key
          FROM keyed
        """
    )
    connection.execute("DROP TABLE IF EXISTS required_identities")
    connection.execute(
        """
        CREATE TABLE required_identities AS
        SELECT DISTINCT option_symbol_norm, contract_key
          FROM required_leg_scope
        """
    )

    counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT AS leg_rows,
               COUNT(DISTINCT structure_id)::BIGINT AS structures,
               COUNT(DISTINCT CASE WHEN is_current_control THEN structure_id END)::BIGINT AS controls,
               COUNT(DISTINCT option_symbol_norm)::BIGINT AS option_symbols,
               COUNT(DISTINCT contract_key)::BIGINT AS contract_keys,
               COUNT(*) FILTER (WHERE option_symbol_norm='')::BIGINT AS blank_symbol_leg_rows,
               COUNT(*) FILTER (WHERE contract_key LIKE '||%')::BIGINT AS incomplete_key_leg_rows
          FROM required_leg_scope
        """
    ).fetchone()
    required_pair_count = int(connection.execute("SELECT COUNT(*) FROM required_identities").fetchone()[0])

    required_rows = connection.execute(
        "SELECT option_symbol_norm, contract_key FROM required_identities"
    ).fetchall()
    required_symbols = {clean(row[0]) for row in required_rows if clean(row[0])}
    required_keys = {clean(row[1]) for row in required_rows if clean(row[1])}

    source_results: list[dict[str, Any]] = []
    global_source_symbols: set[str] = set()
    global_source_keys: set[str] = set()
    global_matched_symbols: set[str] = set()
    global_matched_keys: set[str] = set()
    physical_cache: dict[tuple[int, str], dict[str, Any]] = {}

    for source in inputs["source_rows"]:
        physical_key = (int(source["bytes"]), clean(source.get("sha256_first_64mb")))
        if physical_key[1] and physical_key in physical_cache:
            original = physical_cache[physical_key]
            alias = {
                key: value
                for key, value in original.items()
                if key not in {"matched_symbols", "matched_keys"}
            }
            alias.update(
                {
                    "layer_id": source["layer_id"],
                    "layer_type": source["layer_type"],
                    "path": str(source["path"]),
                    "scan_state": "duplicate_source_reused",
                    "duplicate_of_layer_id": original["layer_id"],
                    "runtime_seconds": 0.0,
                }
            )
            source_results.append(alias)
            print(
                f"[scan:{source['layer_id']}] duplicate of {original['layer_id']}; reused coverage",
                flush=True,
            )
            continue

        print(f"[scan:{source['layer_id']}] {source['path']}", flush=True)
        result = _scan_jsonl_source(
            source=source,
            required_symbols=required_symbols,
            required_keys=required_keys,
        )
        physical_cache[physical_key] = result
        global_source_symbols.update(result["source_distinct_option_symbol_count"] and result["matched_symbols"] or set())
        global_source_keys.update(result["source_distinct_contract_key_count"] and result["matched_keys"] or set())
        global_matched_symbols.update(result["matched_symbols"])
        global_matched_keys.update(result["matched_keys"])
        source_results.append(result)

    # The source-total union above deliberately retains only required identities,
    # because unrestricted source identity sets are not needed for the decision.
    match_rows: list[tuple[str, str, bool, bool, bool, str]] = []
    for symbol, key in required_rows:
        symbol_text = clean(symbol)
        key_text = clean(key)
        symbol_match = bool(symbol_text and symbol_text in global_matched_symbols)
        key_match = bool(key_text and key_text in global_matched_keys)
        matched = symbol_match or key_match
        if symbol_match and key_match:
            mode = "exact_symbol_and_contract_key"
        elif symbol_match:
            mode = "exact_symbol_only"
        elif key_match:
            mode = "contract_key_only"
        else:
            mode = "unmatched"
        match_rows.append((symbol_text, key_text, symbol_match, key_match, matched, mode))

    connection.execute("DROP TABLE IF EXISTS source_identity_match")
    connection.execute(
        """
        CREATE TABLE source_identity_match (
            option_symbol_norm VARCHAR,
            contract_key VARCHAR,
            exact_symbol_match BOOLEAN,
            contract_key_match BOOLEAN,
            source_identity_match BOOLEAN,
            source_match_mode VARCHAR
        )
        """
    )
    for start in range(0, len(match_rows), 25_000):
        connection.executemany(
            "INSERT INTO source_identity_match VALUES (?,?,?,?,?,?)",
            match_rows[start : start + 25_000],
        )

    print("[coverage] calculating complete source identity coverage by structure", flush=True)
    connection.execute("DROP TABLE IF EXISTS structure_source_coverage")
    connection.execute(
        """
        CREATE TABLE structure_source_coverage AS
        SELECT l.structure_id,
               any_value(l.is_current_control) AS is_current_control,
               any_value(l.decision_year) AS decision_year,
               any_value(l.strategy) AS strategy,
               any_value(l.holding_period_days) AS holding_period_days,
               COUNT(*)::INTEGER AS leg_count,
               SUM(CASE WHEN m.source_identity_match THEN 1 ELSE 0 END)::INTEGER AS matched_leg_count,
               CASE WHEN SUM(CASE WHEN m.source_identity_match THEN 1 ELSE 0 END)=COUNT(*)
                    THEN 1 ELSE 0 END AS complete_source_identity_flag
          FROM required_leg_scope l
          JOIN source_identity_match m USING (option_symbol_norm, contract_key)
         GROUP BY l.structure_id
        """
    )

    by_candidate_type = _query_dicts(
        connection,
        """
        SELECT CASE WHEN is_current_control THEN 'current_control' ELSE 'expanded_alternative' END AS candidate_type,
               COUNT(*)::BIGINT AS structure_count,
               SUM(complete_source_identity_flag)::BIGINT AS complete_source_identity_structure_count,
               SUM(CASE WHEN complete_source_identity_flag=0 THEN 1 ELSE 0 END)::BIGINT
                   AS incomplete_source_identity_structure_count,
               SUM(complete_source_identity_flag)*1.0/COUNT(*) AS complete_source_identity_fraction
          FROM structure_source_coverage
         GROUP BY candidate_type
         ORDER BY candidate_type
        """,
    )
    by_year = _query_dicts(
        connection,
        """
        SELECT decision_year,
               CASE WHEN is_current_control THEN 'current_control' ELSE 'expanded_alternative' END AS candidate_type,
               COUNT(*)::BIGINT AS structure_count,
               SUM(complete_source_identity_flag)::BIGINT AS complete_source_identity_structure_count,
               SUM(CASE WHEN complete_source_identity_flag=0 THEN 1 ELSE 0 END)::BIGINT
                   AS incomplete_source_identity_structure_count
          FROM structure_source_coverage
         GROUP BY decision_year,candidate_type
         ORDER BY decision_year,candidate_type
        """,
    )
    by_strategy_horizon = _query_dicts(
        connection,
        """
        SELECT strategy, holding_period_days,
               CASE WHEN is_current_control THEN 'current_control' ELSE 'expanded_alternative' END AS candidate_type,
               COUNT(*)::BIGINT AS structure_count,
               SUM(complete_source_identity_flag)::BIGINT AS complete_source_identity_structure_count,
               SUM(CASE WHEN complete_source_identity_flag=0 THEN 1 ELSE 0 END)::BIGINT
                   AS incomplete_source_identity_structure_count
          FROM structure_source_coverage
         GROUP BY strategy,holding_period_days,candidate_type
         ORDER BY strategy,holding_period_days,candidate_type
        """,
    )
    identity_modes = _query_dicts(
        connection,
        """
        SELECT source_match_mode,
               COUNT(*)::BIGINT AS required_identity_count
          FROM source_identity_match
         GROUP BY source_match_mode
         ORDER BY required_identity_count DESC,source_match_mode
        """,
    )
    unmatched_samples = _query_dicts(
        connection,
        f"""
        SELECT l.structure_id, l.leg_index, l.option_symbol_norm, l.contract_key,
               l.decision_date, l.strategy, l.holding_period_days, l.is_current_control
          FROM required_leg_scope l
          JOIN source_identity_match m USING (option_symbol_norm,contract_key)
         WHERE NOT m.source_identity_match
         ORDER BY md5(concat(l.structure_id,'|',CAST(l.leg_index AS VARCHAR)))
         LIMIT {int(sample_limit)}
        """,
    )

    sanitized_layer_rows: list[dict[str, Any]] = []
    for row in source_results:
        sanitized_layer_rows.append(
            {
                key: value
                for key, value in row.items()
                if key not in {"matched_symbols", "matched_keys"}
            }
        )

    paths = {
        "by_candidate_type": output_dir / "signalforge_continuity_source_coverage_by_candidate_type.csv",
        "by_year": output_dir / "signalforge_continuity_source_coverage_by_year.csv",
        "by_strategy_horizon": output_dir / "signalforge_continuity_source_coverage_by_strategy_horizon.csv",
        "identity_modes": output_dir / "signalforge_continuity_required_identity_match_modes.csv",
        "source_layers": output_dir / "signalforge_continuity_source_layer_sufficiency.csv",
        "unmatched_samples": output_dir / "signalforge_continuity_unmatched_required_identity_samples.csv",
    }
    write_csv(paths["by_candidate_type"], by_candidate_type)
    write_csv(paths["by_year"], by_year)
    write_csv(paths["by_strategy_horizon"], by_strategy_horizon)
    write_csv(paths["identity_modes"], identity_modes)
    write_csv(paths["source_layers"], sanitized_layer_rows)
    write_csv(paths["unmatched_samples"], unmatched_samples)

    matched_identity_count = sum(1 for row in match_rows if row[4])
    required_identity_fraction = matched_identity_count / required_pair_count if required_pair_count else 0.0
    control_row = next((row for row in by_candidate_type if row["candidate_type"] == "current_control"), {})
    alternative_row = next((row for row in by_candidate_type if row["candidate_type"] == "expanded_alternative"), {})
    control_fraction = float(control_row.get("complete_source_identity_fraction") or 0.0)
    alternative_fraction = float(alternative_row.get("complete_source_identity_fraction") or 0.0)

    if required_identity_fraction >= 0.99 and alternative_fraction >= 0.95:
        assessment = "original_sources_sufficient_for_shadow_continuity_expansion"
        recommended_next_action = (
            "build a shadow all-structure continuity index and validated Parquet warehouse from these "
            "original source layers, then rerun control parity and outcome materialization"
        )
    elif required_identity_fraction >= 0.90:
        assessment = "original_sources_partially_sufficient_targeted_backfill_required"
        recommended_next_action = (
            "build the shadow expanded index for available identities and create a no-lookahead "
            "backfill manifest for the remaining required contracts before outcome materialization"
        )
    else:
        assessment = "original_sources_insufficient_full_historical_contract_backfill_required"
        recommended_next_action = (
            "retrieve historical lifecycle quotes for unmatched required contracts from the original "
            "provider before rebuilding outcomes; do not train expectancy"
        )

    checks = {
        "source_structure_count_exact": int(counts[1]) == EXPECTED_STRUCTURES,
        "source_leg_count_exact": int(counts[0]) == EXPECTED_LEGS,
        "current_control_count_exact": int(counts[2]) == EXPECTED_CONTROLS,
        "required_contract_identity_count_exact": int(counts[4]) == EXPECTED_REQUIRED_IDENTITIES,
        "required_identity_pair_count_nonzero": required_pair_count > 0,
        "original_source_layers_scanned": any(row.get("scan_state") == "scanned" for row in source_results),
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [key for key, value in checks.items() if not value]

    summary = {
        "adapter_type": "all_structure_continuity_source_sufficiency_preflight_builder",
        "artifact_type": "signalforge_all_structure_continuity_source_sufficiency_preflight",
        "schema_version": SCHEMA_VERSION,
        "contract": "all_structure_continuity_source_sufficiency_preflight",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "structure_summary_path": str(inputs["structure_summary_path"]),
            "structure_summary_sha256": sha256(inputs["structure_summary_path"]),
            "structure_cache_root": str(inputs["structure_cache_root"]),
            "coverage_summary_path": str(inputs["coverage_summary_path"]),
            "coverage_summary_sha256": sha256(inputs["coverage_summary_path"]),
            "continuity_summary_path": str(inputs["continuity_summary_path"]),
            "continuity_summary_sha256": sha256(inputs["continuity_summary_path"]),
            "layer_scan_summary_path": str(inputs["layer_scan_summary_path"]),
            "layer_scan_summary_sha256": sha256(inputs["layer_scan_summary_path"]),
            "source_layer_count": len(inputs["source_rows"]),
        },
        "metrics": {
            "source_structure_count": int(counts[1]),
            "source_leg_row_count": int(counts[0]),
            "source_current_control_count": int(counts[2]),
            "required_option_symbol_count": int(counts[3]),
            "required_contract_key_count": int(counts[4]),
            "required_identity_pair_count": required_pair_count,
            "blank_option_symbol_leg_row_count": int(counts[5]),
            "incomplete_contract_key_leg_row_count": int(counts[6]),
            "matched_required_identity_count": matched_identity_count,
            "unmatched_required_identity_count": required_pair_count - matched_identity_count,
            "matched_required_identity_fraction": required_identity_fraction,
            "matched_required_option_symbol_count": len(global_matched_symbols),
            "matched_required_contract_key_count": len(global_matched_keys),
            "control_complete_source_identity_fraction": control_fraction,
            "alternative_complete_source_identity_fraction": alternative_fraction,
            "source_layer_count_scanned": sum(row.get("scan_state") == "scanned" for row in source_results),
            "duplicate_source_layer_count_reused": sum(
                row.get("scan_state") == "duplicate_source_reused" for row in source_results
            ),
        },
        "assessment": {
            "source_sufficiency_state": assessment,
            "training_authorized": False,
            "identity_presence_is_not_lifecycle_completeness": True,
            "interpretation": (
                "This preflight proves whether the original historical source files contain the "
                "required contract identities. It does not yet prove that every contract has a "
                "valid quote on each requested lifecycle date."
            ),
        },
        "paths": {key: str(value) for key, value in paths.items()},
        "database_path": str(db_path),
        "recommended_next_action": recommended_next_action,
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "training_authorized": False,
        "paper_candidate_lock_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    summary_path = output_dir / "signalforge_all_structure_continuity_source_sufficiency_preflight_summary.json"
    summary["paths"]["summary"] = str(summary_path)
    write_json(summary_path, summary)
    connection.close()

    print("", flush=True)
    print("--- all-structure continuity source sufficiency preflight compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"required_identities: {summary['metrics']['required_identity_pair_count']:,}",
        flush=True,
    )
    print(
        f"matched_required_identities: {summary['metrics']['matched_required_identity_count']:,}",
        flush=True,
    )
    print(
        f"matched_required_identity_fraction: "
        f"{summary['metrics']['matched_required_identity_fraction']:.6f}",
        flush=True,
    )
    print(
        f"control_complete_source_identity_fraction: "
        f"{summary['metrics']['control_complete_source_identity_fraction']:.6f}",
        flush=True,
    )
    print(
        f"alternative_complete_source_identity_fraction: "
        f"{summary['metrics']['alternative_complete_source_identity_fraction']:.6f}",
        flush=True,
    )
    print(
        f"source_sufficiency_state: {summary['assessment']['source_sufficiency_state']}",
        flush=True,
    )
    print("training_authorized: False", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
