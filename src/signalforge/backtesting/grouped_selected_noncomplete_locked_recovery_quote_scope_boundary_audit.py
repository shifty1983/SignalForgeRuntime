from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from signalforge.backtesting import (
    all_structure_bulk_outcome_parity_preflight as parity,
)
from signalforge.backtesting import (
    grouped_selected_noncomplete_locked_recovery_economic_preflight as economic,
)
from signalforge.engines.outcomes import (
    multi_expiration_exact_date_coordinated_close as exact_date_engine,
)

SCHEMA_VERSION = (
    "signalforge_grouped_selected_noncomplete_locked_recovery_"
    "quote_scope_boundary_audit.v1"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_noncomplete_locked_recovery_"
    "quote_scope_boundary_audit"
)

EXPECTED_FAILED_SUMMARY_SHA256 = (
    "a3722797fb6aef45669743041904d24eccc1b74d4217e2baa4b06a8426495e84"
)
EXPECTED_ECONOMIC_SOURCE_SHA256 = (
    "59c7385a7de755ed9b083571c45ff00139305913e83296189dfdfeb761f65d23"
)
EXPECTED_PARITY_SOURCE_SHA256 = (
    "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
)
EXPECTED_ENGINE_SOURCE_SHA256 = (
    "e035c05d45d539290613b0ed49501949a6e43bce51ec5d08c274fd90011913d7"
)

EXPECTED_CANDIDATES = 194
EXPECTED_STRUCTURE_LEGS = 430
EXPECTED_SYNTHETIC_IDENTITIES = 426
EXPECTED_COMMON_LAYER_STRUCTURES = 101
EXPECTED_LOCKED_CROSS_LAYER_STRUCTURES = 88
EXPECTED_FALLBACK_CROSS_LAYER_STRUCTURES = 5

BOUNDARY_PREFIX = "locked_boundary"
SYNTHETIC_LAYER_ID = economic.BRIDGE_LAYER_ID


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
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
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fields,
            extrasaction="ignore",
        )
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


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _verify_source(path: Path, expected: str, label: str) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {label}: {path}")
    actual = sha256(path)
    if actual != expected:
        raise ValueError(
            f"{label} changed: expected {expected}, found {actual}"
        )


def _latest_failed_summary(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_grouped_selected_noncomplete_locked_"
        "recovery_economic_preflight_summary.json"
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
        bridge = metrics.get("direct_bridge_counts") or {}
        engine = value.get("engine_evidence") or {}
        classifications = engine.get("classification_counts") or {}
        if (
            not bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 5
            and int(metrics.get("locked_candidate_count") or 0)
            == EXPECTED_CANDIDATES
            and int(bridge.get("selected_quote_row_count") or 0)
            == EXPECTED_STRUCTURE_LEGS
            and int(bridge.get("synthetic_quote_count") or 0)
            == EXPECTED_SYNTHETIC_IDENTITIES
            and int(
                classifications.get(
                    "exact_date_missing_one_or_more_legs",
                    0,
                )
            )
            == EXPECTED_CANDIDATES
            and sha256(path) == EXPECTED_FAILED_SUMMARY_SHA256
        ):
            return path, value
    raise FileNotFoundError(
        f"No pinned failed {filename} satisfied the boundary-audit contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    failed_path, failed = _latest_failed_summary(repo_root)

    economic_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_noncomplete_locked_recovery_economic_preflight.py"
    )
    parity_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "all_structure_bulk_outcome_parity_preflight.py"
    )
    engine_source = (
        repo_root
        / "src/signalforge/engines/outcomes/"
        / "multi_expiration_exact_date_coordinated_close.py"
    )
    _verify_source(
        economic_source,
        EXPECTED_ECONOMIC_SOURCE_SHA256,
        "v1.0.5 economic preflight source",
    )
    _verify_source(
        parity_source,
        EXPECTED_PARITY_SOURCE_SHA256,
        "bulk parity source",
    )
    _verify_source(
        engine_source,
        EXPECTED_ENGINE_SOURCE_SHA256,
        "native exact-date engine source",
    )

    source_inputs = failed.get("inputs") or {}
    candidate_path = Path(clean(source_inputs.get("locked_candidate_path")))
    quote_path = Path(clean(source_inputs.get("quotes_valid_path")))
    structure_root = Path(clean(source_inputs.get("structure_cache_root")))

    for label, path in (
        ("locked candidate cache", candidate_path),
        ("continuity quote cache", quote_path),
    ):
        if not path.is_file():
            raise FileNotFoundError(f"Missing {label}: {path}")
    if not structure_root.is_dir():
        raise FileNotFoundError(
            f"Missing structure cache root: {structure_root}"
        )

    if sha256(candidate_path) != clean(
        source_inputs.get("locked_candidate_sha256")
    ):
        raise ValueError("Locked candidate cache hash changed.")
    if sha256(quote_path) != clean(
        source_inputs.get("quotes_valid_sha256")
    ):
        raise ValueError("Continuity quote cache hash changed.")

    return {
        "failed_summary_path": failed_path,
        "failed_summary": failed,
        "economic_source": economic_source,
        "parity_source": parity_source,
        "engine_source": engine_source,
        "candidate_path": candidate_path,
        "quotes_valid_path": quote_path,
        "structure_cache_root": structure_root,
    }


def _relation_schema(connection: Any, relation: str) -> list[dict[str, Any]]:
    return _query_dicts(
        connection,
        f"DESCRIBE {quote_identifier(relation)}",
    )


def _relation_exists(connection: Any, relation: str) -> bool:
    return (
        connection.execute(
            """
            SELECT COUNT(*)
              FROM information_schema.tables
             WHERE table_name=?
            """,
            [relation],
        ).fetchone()[0]
        > 0
    )


def _create_reference_selected(connection: Any, candidate_path: Path) -> None:
    connection.execute(
        f"""
        CREATE TEMP TABLE locked_candidates AS
        SELECT *
          FROM read_parquet({sql_literal(candidate_path.as_posix())})
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE reference_selected AS
        WITH leg_geometry AS (
            SELECT l.structure_id,
                   COUNT(DISTINCT l.leg_index)::INTEGER
                       AS selected_leg_count,
                   MIN(CAST(l.expiration AS DATE))::DATE
                       AS earliest_expiration,
                   MAX(CAST(l.expiration AS DATE))::DATE
                       AS latest_expiration
              FROM legs_all l
              JOIN locked_candidates c USING (structure_id)
             GROUP BY 1
        )
        SELECT
          c.* EXCLUDE (earliest_expiration),
          {sql_literal(economic.LOCKED_POLICY_ID)}
              AS coordinated_close_policy_id,
          CASE
            WHEN c.prescribed_close_date<c.scheduled_target_exit_date
              THEN 'prior_common_date'
            WHEN c.prescribed_close_date=c.scheduled_target_exit_date
              THEN 'exact_target'
            WHEN c.prescribed_close_date>c.scheduled_target_exit_date
              THEN 'forward_common_date'
            ELSE NULL
          END AS close_source,
          c.prescribed_close_date AS selected_close_date,
          g.selected_leg_count,
          g.earliest_expiration,
          g.latest_expiration
        FROM locked_candidates c
        JOIN leg_geometry g USING (structure_id)
        """
    )


def run_audit(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    inputs = discover_inputs(repo_root)
    connection = economic._open_connection(
        inputs={
            "structure_cache_root": inputs["structure_cache_root"],
            "quotes_valid_path": inputs["quotes_valid_path"],
        },
        temp_directory=(
            repo_root
            / "artifacts"
            / "grouped_selected_noncomplete_locked_recovery_"
            "quote_scope_boundary_audit_tmp"
        ),
        threads=threads,
        memory_limit=memory_limit,
    )

    _create_reference_selected(
        connection,
        inputs["candidate_path"],
    )
    target_projection = (
        economic._activate_locked_prescribed_target_projection(
            connection
        )
    )
    bridge = economic._install_locked_exact_date_quote_bridge(
        connection
    )

    quote_relation = clean(bridge.get("active_quote_relation"))
    pre_engine_direct = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT r.structure_id)::BIGINT,
               COUNT(DISTINCT (r.structure_id,l.leg_index))::BIGINT,
               SUM(CASE WHEN q.layer_id={sql_literal(SYNTHETIC_LAYER_ID)}
                        THEN 1 ELSE 0 END)::BIGINT
          FROM reference_selected r
          JOIN legs_all l USING (structure_id)
          JOIN {quote_identifier(quote_relation)} q
            ON q.option_symbol_norm=upper(
                   replace(COALESCE(l.option_symbol,''),' ','')
               )
           AND q.quote_date=r.selected_close_date
           AND q.layer_id={sql_literal(SYNTHETIC_LAYER_ID)}
        """
    ).fetchone()

    exact_date_engine._create_source_projection(
        connection,
        coordinated_policy_id=economic.LOCKED_POLICY_ID,
        economic_policy_id=economic.LOCKED_POLICY_ID,
    )
    exact_date_engine._activate_projected_sources(connection)

    post_projection_direct = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT r.structure_id)::BIGINT,
               COUNT(DISTINCT (r.structure_id,l.leg_index))::BIGINT,
               SUM(CASE WHEN q.layer_id={sql_literal(SYNTHETIC_LAYER_ID)}
                        THEN 1 ELSE 0 END)::BIGINT
          FROM core_selected_policy_rows r
          JOIN core_projected_legs l USING (structure_id)
          JOIN {quote_identifier(quote_relation)} q
            ON q.option_symbol_norm=upper(
                   replace(COALESCE(l.option_symbol,''),' ','')
               )
           AND q.quote_date=r.selected_close_date
           AND q.layer_id={sql_literal(SYNTHETIC_LAYER_ID)}
        """
    ).fetchone()

    parity.build_scope_tables(
        connection,
        prefix=BOUNDARY_PREFIX,
        structure_filter_sql="TRUE",
    )

    leg_quotes_relation = f"{BOUNDARY_PREFIX}_leg_quotes"
    planning_relation = f"{BOUNDARY_PREFIX}_planning_outcomes"
    legs_relation = f"{BOUNDARY_PREFIX}_legs"
    structures_relation = f"{BOUNDARY_PREFIX}_structures"

    boundary_exact = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT r.structure_id)::BIGINT,
               COUNT(DISTINCT (q.structure_id,q.leg_index))::BIGINT,
               SUM(CASE WHEN q.layer_id={sql_literal(SYNTHETIC_LAYER_ID)}
                        THEN 1 ELSE 0 END)::BIGINT
          FROM core_selected_policy_rows r
          LEFT JOIN {quote_identifier(leg_quotes_relation)} q
            ON q.structure_id=r.structure_id
           AND q.quote_date=r.selected_close_date
        """
    ).fetchone()

    boundary_all = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               COUNT(DISTINCT (structure_id,leg_index))::BIGINT,
               SUM(CASE WHEN layer_id={sql_literal(SYNTHETIC_LAYER_ID)}
                        THEN 1 ELSE 0 END)::BIGINT
          FROM {quote_identifier(leg_quotes_relation)}
        """
    ).fetchone()

    planning_states = _query_dicts(
        connection,
        f"""
        SELECT data_state,COUNT(*)::BIGINT AS structure_count
          FROM {quote_identifier(planning_relation)}
         GROUP BY 1
         ORDER BY 1
        """,
    )
    layer_counts = _query_dicts(
        connection,
        f"""
        SELECT q.layer_id,
               COUNT(*)::BIGINT AS quote_row_count,
               COUNT(DISTINCT q.structure_id)::BIGINT
                   AS structure_count,
               COUNT(DISTINCT (q.structure_id,q.leg_index))::BIGINT
                   AS structure_leg_count
          FROM {quote_identifier(leg_quotes_relation)} q
          JOIN core_selected_policy_rows r USING (structure_id)
         WHERE q.quote_date=r.selected_close_date
         GROUP BY 1
         ORDER BY quote_row_count DESC,1
        """,
    )

    missing_rows = _query_dicts(
        connection,
        f"""
        SELECT r.structure_id,
               r.selected_close_date,
               r.selected_leg_count,
               l.leg_index,
               l.option_symbol,
               upper(replace(COALESCE(l.option_symbol,''),' ','')) 
                   AS expected_option_symbol_norm,
               COUNT(q.structure_id)::INTEGER
                   AS boundary_exact_quote_row_count,
               string_agg(
                   DISTINCT COALESCE(q.layer_id,''),
                   '|'
                   ORDER BY COALESCE(q.layer_id,'')
               ) AS boundary_exact_layers
          FROM core_selected_policy_rows r
          JOIN core_projected_legs l USING (structure_id)
          LEFT JOIN {quote_identifier(leg_quotes_relation)} q
            ON q.structure_id=r.structure_id
           AND q.leg_index=l.leg_index
           AND q.quote_date=r.selected_close_date
         GROUP BY 1,2,3,4,5,6
        HAVING COUNT(q.structure_id)=0
         ORDER BY r.structure_id,l.leg_index
        """,
    )

    relation_rows = []
    for relation in (
        quote_relation,
        "reference_selected",
        "core_selected_policy_rows",
        "core_projected_structures",
        "core_projected_legs",
        structures_relation,
        legs_relation,
        leg_quotes_relation,
        planning_relation,
    ):
        if _relation_exists(connection, relation):
            for row in _relation_schema(connection, relation):
                relation_rows.append(
                    {
                        "relation": relation,
                        **row,
                    }
                )

    direct_before_count = int(pre_engine_direct[2] or 0)
    direct_after_count = int(post_projection_direct[2] or 0)
    boundary_exact_count = int(boundary_exact[2] or 0)
    boundary_synthetic_count = int(boundary_exact[3] or 0)

    if direct_before_count < EXPECTED_STRUCTURE_LEGS:
        boundary_class = "bridge_relation_missing_expected_structure_leg_rows"
    elif direct_after_count < EXPECTED_STRUCTURE_LEGS:
        boundary_class = "engine_source_projection_changes_leg_quote_identity"
    elif boundary_exact_count < EXPECTED_STRUCTURE_LEGS:
        boundary_class = "parity_scope_drops_exact_bridge_rows"
    elif boundary_synthetic_count < EXPECTED_STRUCTURE_LEGS:
        boundary_class = "parity_scope_relabels_or_deduplicates_bridge_layer"
    else:
        boundary_class = "engine_classification_boundary_after_leg_quote_scope"

    checks = {
        "failed_summary_exact":
            sha256(inputs["failed_summary_path"])
            == EXPECTED_FAILED_SUMMARY_SHA256,
        "economic_source_exact":
            sha256(inputs["economic_source"])
            == EXPECTED_ECONOMIC_SOURCE_SHA256,
        "parity_source_exact":
            sha256(inputs["parity_source"])
            == EXPECTED_PARITY_SOURCE_SHA256,
        "engine_source_exact":
            sha256(inputs["engine_source"])
            == EXPECTED_ENGINE_SOURCE_SHA256,
        "target_projection_structure_count_exact":
            int(target_projection["projected_structure_count"])
            == EXPECTED_CANDIDATES,
        "bridge_structure_count_exact":
            int(bridge["selected_structure_count"])
            == EXPECTED_CANDIDATES,
        "bridge_structure_leg_count_exact":
            int(bridge["selected_structure_leg_count"])
            == EXPECTED_STRUCTURE_LEGS,
        "bridge_provenance_split_exact":
            int(bridge["common_layer_structure_count"])
            == EXPECTED_COMMON_LAYER_STRUCTURES
            and int(bridge["locked_cross_layer_structure_count"])
            == EXPECTED_LOCKED_CROSS_LAYER_STRUCTURES
            and int(bridge["fallback_cross_layer_structure_count"])
            == EXPECTED_FALLBACK_CROSS_LAYER_STRUCTURES,
        "boundary_class_identified":
            boundary_class
            in {
                "bridge_relation_missing_expected_structure_leg_rows",
                "engine_source_projection_changes_leg_quote_identity",
                "parity_scope_drops_exact_bridge_rows",
                "parity_scope_relabels_or_deduplicates_bridge_layer",
                "engine_classification_boundary_after_leg_quote_scope",
            },
        "economic_outcomes_not_merged": True,
        "portfolio_replay_not_performed": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    paths = {
        "relation_schemas":
            output_dir
            / "signalforge_locked_recovery_boundary_relation_schemas.csv",
        "exact_layer_counts":
            output_dir
            / "signalforge_locked_recovery_boundary_exact_layer_counts.csv",
        "planning_states":
            output_dir
            / "signalforge_locked_recovery_boundary_planning_states.csv",
        "missing_structure_legs":
            output_dir
            / "signalforge_locked_recovery_boundary_missing_structure_legs.csv",
    }
    write_csv(paths["relation_schemas"], relation_rows)
    write_csv(paths["exact_layer_counts"], layer_counts)
    write_csv(paths["planning_states"], planning_states)
    write_csv(paths["missing_structure_legs"], missing_rows)

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_noncomplete_locked_recovery_"
        "quote_scope_boundary_audit_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_noncomplete_locked_recovery_"
            "quote_scope_boundary_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "failed_summary_path": str(inputs["failed_summary_path"]),
            "failed_summary_sha256":
                sha256(inputs["failed_summary_path"]),
            "economic_source_path": str(inputs["economic_source"]),
            "economic_source_sha256":
                sha256(inputs["economic_source"]),
            "parity_source_path": str(inputs["parity_source"]),
            "parity_source_sha256":
                sha256(inputs["parity_source"]),
            "engine_source_path": str(inputs["engine_source"]),
            "engine_source_sha256":
                sha256(inputs["engine_source"]),
            "candidate_path": str(inputs["candidate_path"]),
            "candidate_sha256": sha256(inputs["candidate_path"]),
            "quotes_valid_path": str(inputs["quotes_valid_path"]),
            "quotes_valid_sha256": sha256(inputs["quotes_valid_path"]),
            "structure_cache_root": str(inputs["structure_cache_root"]),
        },
        "metrics": {
            "target_projection_counts": target_projection,
            "bridge_counts": bridge,
            "pre_engine_direct_match": {
                "row_count": int(pre_engine_direct[0] or 0),
                "structure_count": int(pre_engine_direct[1] or 0),
                "structure_leg_count": int(pre_engine_direct[2] or 0),
                "synthetic_layer_row_count": int(pre_engine_direct[3] or 0),
            },
            "post_projection_direct_match": {
                "row_count": int(post_projection_direct[0] or 0),
                "structure_count": int(post_projection_direct[1] or 0),
                "structure_leg_count": int(post_projection_direct[2] or 0),
                "synthetic_layer_row_count": int(post_projection_direct[3] or 0),
            },
            "boundary_scope_all_leg_quotes": {
                "row_count": int(boundary_all[0] or 0),
                "structure_count": int(boundary_all[1] or 0),
                "structure_leg_count": int(boundary_all[2] or 0),
                "synthetic_layer_row_count": int(boundary_all[3] or 0),
            },
            "boundary_scope_exact_leg_quotes": {
                "row_count": int(boundary_exact[0] or 0),
                "structure_count": int(boundary_exact[1] or 0),
                "structure_leg_count": int(boundary_exact[2] or 0),
                "synthetic_layer_row_count": int(boundary_exact[3] or 0),
            },
            "boundary_missing_structure_leg_count":
                len(missing_rows),
            "boundary_classification": boundary_class,
        },
        "assessment": {
            "quote_scope_boundary_identified": not blockers,
            "economic_preflight_fix_authorized": not blockers,
            "outcome_merge_authorized": False,
            "portfolio_replay_authorized": False,
            "expectancy_training_authorized": False,
            "interpretation": (
                "The audit isolates whether the 430 validated bridge "
                "structure-leg rows disappear before source projection, "
                "during engine projection, inside parity leg-quote extraction, "
                "or only after the leg-quote scope is built."
            ),
        },
        "recommended_next_action": (
            "apply one narrowly scoped adapter correction at the identified "
            f"boundary: {boundary_class}. Re-run the economic preflight only "
            "after the boundary counts reconcile."
            if not blockers
            else "resolve boundary-audit blockers before another economic run."
        ),
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "canonical_mutation_policy": "none",
        "economic_preflight_performed": False,
        "outcome_merge_performed": False,
        "portfolio_replay_performed": False,
        "expectancy_trained": False,
        "training_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    economic._drop_scope(connection, BOUNDARY_PREFIX)
    connection.close()

    print("", flush=True)
    print("--- locked recovery quote-scope boundary audit compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        "pre_engine_direct_structure_leg_count: "
        f"{direct_before_count:,}",
        flush=True,
    )
    print(
        "post_projection_direct_structure_leg_count: "
        f"{direct_after_count:,}",
        flush=True,
    )
    print(
        "boundary_exact_structure_leg_count: "
        f"{boundary_exact_count:,}",
        flush=True,
    )
    print(
        "boundary_exact_synthetic_row_count: "
        f"{boundary_synthetic_count:,}",
        flush=True,
    )
    print(f"boundary_classification: {boundary_class}", flush=True)
    print("economic_preflight_performed: False", flush=True)
    print("outcome_merge_authorized: False", flush=True)
    print("portfolio_replay_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
