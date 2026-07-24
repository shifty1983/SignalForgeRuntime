from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

ENGINE_CONTRACT = (
    "signalforge_multi_expiration_exact_date_coordinated_close_engine.v1_0_2"
)


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def sql_literal(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def relation_columns(connection: Any, relation: str) -> set[str]:
    return {
        clean(row[0])
        for row in connection.execute(
            f"DESCRIBE {quote_identifier(relation)}"
        ).fetchall()
    }


def drop_relation_if_exists(connection: Any, name: str) -> None:
    row = connection.execute(
        """
        SELECT table_type
          FROM information_schema.tables
         WHERE table_name=?
         ORDER BY
           CASE WHEN table_schema='main' THEN 0 ELSE 1 END,
           table_schema
         LIMIT 1
        """,
        [name],
    ).fetchone()
    if row is None:
        return
    relation_type = clean(row[0]).upper()
    quoted = quote_identifier(name)
    if relation_type == "VIEW":
        connection.execute(f"DROP VIEW {quoted}")
    else:
        connection.execute(f"DROP TABLE {quoted}")


def resolve_quote_relation(connection: Any) -> str:
    available = {
        clean(row[0])
        for row in connection.execute(
            """
            SELECT table_name
              FROM information_schema.tables
             WHERE table_name IN ('quotes_valid','quotes_all')
            """
        ).fetchall()
    }
    for candidate in ("quotes_valid", "quotes_all"):
        if candidate in available:
            return candidate
    raise ValueError(
        "No active quote relation was found. Expected quotes_valid or quotes_all."
    )


def structure_projection_sql(
    structure_columns: set[str],
    *,
    economic_policy_id: str,
) -> str:
    required = {
        "structure_id",
        "decision_date",
        "holding_period_days",
    }
    missing = sorted(required - structure_columns)
    if missing:
        raise ValueError(
            "Structure warehouse cannot support exact-date coordinated close; "
            f"missing columns: {missing}"
        )

    replacements = [
        """
        CAST(
            DATE_DIFF(
                'day',
                CAST(s.decision_date AS DATE),
                CAST(r.selected_close_date AS DATE)
            )
            AS INTEGER
        ) AS holding_period_days
        """.strip(),
    ]
    appended: list[str] = []

    eligibility_policy = (
        f"{sql_literal(economic_policy_id)} AS lifecycle_policy_id"
    )
    if "lifecycle_policy_id" in structure_columns:
        replacements.append(eligibility_policy)
        appended.append(
            "s.lifecycle_policy_id AS source_lifecycle_policy_id"
        )
    else:
        appended.append(eligibility_policy)
        appended.append(
            "CAST(NULL AS VARCHAR) AS source_lifecycle_policy_id"
        )

    if "earliest_expiration" in structure_columns:
        replacements.append(
            "CAST(r.earliest_expiration AS DATE) AS earliest_expiration"
        )
    else:
        appended.append(
            "CAST(r.earliest_expiration AS DATE) AS earliest_expiration"
        )

    if "latest_expiration" in structure_columns:
        replacements.append(
            "CAST(r.earliest_expiration AS DATE) AS latest_expiration"
        )
    else:
        appended.append(
            "CAST(r.earliest_expiration AS DATE) AS latest_expiration"
        )

    replacement_sql = ",\n                   ".join(replacements)
    append_sql = (
        ",\n               " + ",\n               ".join(appended)
        if appended
        else ""
    )
    return f"""
        SELECT s.* REPLACE(
                   {replacement_sql}
               ){append_sql}
          FROM core_original_structures s
          JOIN core_selected_policy_rows r USING (structure_id)
    """


def leg_projection_sql() -> str:
    return """
        SELECT l.* REPLACE(
                   CAST(r.earliest_expiration AS DATE) AS expiration
               )
          FROM core_original_legs l
          JOIN core_selected_policy_rows r USING (structure_id)
    """


def _create_source_projection(
    connection: Any,
    *,
    coordinated_policy_id: str,
    economic_policy_id: str,
) -> None:
    connection.execute(
        "CREATE TEMP TABLE core_original_structures AS "
        "SELECT * FROM structures_all"
    )
    connection.execute(
        "CREATE TEMP TABLE core_original_legs AS "
        "SELECT * FROM legs_all"
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE core_selected_policy_rows AS
        SELECT *
          FROM reference_selected
         WHERE coordinated_close_policy_id=
               {sql_literal(coordinated_policy_id)}
        """
    )
    columns = relation_columns(connection, "core_original_structures")
    connection.execute(
        "CREATE TEMP TABLE core_projected_structures AS "
        + structure_projection_sql(
            columns,
            economic_policy_id=economic_policy_id,
        )
    )
    connection.execute(
        "CREATE TEMP TABLE core_projected_legs AS "
        + leg_projection_sql()
    )


def _activate_projected_sources(connection: Any) -> None:
    drop_relation_if_exists(connection, "structures_all")
    drop_relation_if_exists(connection, "legs_all")
    connection.execute(
        "CREATE TEMP VIEW structures_all AS "
        "SELECT * FROM core_projected_structures"
    )
    connection.execute(
        "CREATE TEMP VIEW legs_all AS "
        "SELECT * FROM core_projected_legs"
    )


def _create_residual_classification(
    connection: Any,
    *,
    initial_prefix: str,
) -> None:
    connection.execute(
        f"""
        CREATE TEMP TABLE core_residual_classification AS
        SELECT r.structure_id,
               r.source_strategy_candidate_id,
               r.symbol,
               r.decision_date,
               r.decision_year,
               r.strategy,
               r.holding_period_days,
               r.is_current_control,
               r.close_source,
               r.selected_close_date
                   AS prespecified_coordinated_close_date,
               r.earliest_expiration
                   AS original_earliest_expiration,
               r.latest_expiration
                   AS original_latest_expiration,
               p.selected_exit_date AS initial_selected_exit_date,
               p.data_state AS initial_data_state,
               c.exact_date_layer_state,
               CASE
                 WHEN p.data_state=
                          'partial_missing_target_through_forward_common_date'
                      AND c.exact_date_layer_state='exact_cross_layer_only'
                   THEN 'missing_same_layer_but_exact_cross_layer_available'
                 WHEN p.data_state=
                          'partial_missing_target_through_forward_common_date'
                      AND c.exact_date_layer_state=
                          'exact_date_missing_one_or_more_legs'
                   THEN 'missing_exact_quote_coverage_in_parity_source'
                 WHEN p.data_state='complete'
                      AND p.selected_exit_date<>r.selected_close_date
                      AND c.exact_date_layer_state='exact_cross_layer_only'
                   THEN 'later_same_layer_after_exact_cross_layer'
                 WHEN p.data_state='complete'
                      AND p.selected_exit_date<>r.selected_close_date
                      AND c.exact_date_layer_state='exact_same_layer_common'
                   THEN 'parity_did_not_choose_available_exact_same_layer'
                 WHEN p.data_state='complete'
                      AND p.selected_exit_date=r.selected_close_date
                   THEN 'complete_exact_prespecified'
                 WHEN p.data_state<>'complete'
                   THEN 'other_non_complete_execution_or_risk_state'
                 ELSE 'other_complete_date_state'
               END AS prior_residual_class
          FROM core_selected_policy_rows r
          JOIN {quote_identifier(initial_prefix + "_planning_outcomes")} p
            USING (structure_id)
          JOIN core_exact_date_layer_coverage c USING (structure_id)
        """
    )


def _create_exact_date_classification(
    connection: Any,
    *,
    initial_prefix: str,
) -> None:
    connection.execute(
        f"""
        CREATE TEMP TABLE core_exact_date_layer_coverage AS
        WITH exact_quotes AS (
            SELECT q.structure_id,
                   q.layer_id,
                   COUNT(DISTINCT q.leg_index)::INTEGER
                       AS layer_leg_count
              FROM {quote_identifier(initial_prefix + "_leg_quotes")} q
              JOIN core_selected_policy_rows r USING (structure_id)
             WHERE q.quote_date=r.selected_close_date
             GROUP BY 1,2
        ),
        exact_overall AS (
            SELECT q.structure_id,
                   COUNT(DISTINCT q.leg_index)::INTEGER
                       AS exact_overall_leg_count,
                   COUNT(DISTINCT q.layer_id)::INTEGER
                       AS exact_layer_count
              FROM {quote_identifier(initial_prefix + "_leg_quotes")} q
              JOIN core_selected_policy_rows r USING (structure_id)
             WHERE q.quote_date=r.selected_close_date
             GROUP BY 1
        ),
        exact_same_layer AS (
            SELECT e.structure_id,
                   MAX(e.layer_leg_count)::INTEGER
                       AS exact_max_same_layer_leg_count,
                   SUM(
                       CASE WHEN e.layer_leg_count=r.selected_leg_count
                            THEN 1 ELSE 0 END
                   )::INTEGER AS exact_complete_layer_count
              FROM exact_quotes e
              JOIN core_selected_policy_rows r USING (structure_id)
             GROUP BY 1
        )
        SELECT r.structure_id,
               r.selected_leg_count,
               COALESCE(o.exact_overall_leg_count,0)
                   AS exact_overall_leg_count,
               COALESCE(o.exact_layer_count,0)
                   AS exact_layer_count,
               COALESCE(s.exact_max_same_layer_leg_count,0)
                   AS exact_max_same_layer_leg_count,
               COALESCE(s.exact_complete_layer_count,0)
                   AS exact_complete_layer_count,
               CASE
                 WHEN COALESCE(o.exact_overall_leg_count,0)
                          <r.selected_leg_count
                   THEN 'exact_date_missing_one_or_more_legs'
                 WHEN COALESCE(s.exact_complete_layer_count,0)>0
                   THEN 'exact_same_layer_common'
                 ELSE 'exact_cross_layer_only'
               END AS exact_date_layer_state
          FROM core_selected_policy_rows r
          LEFT JOIN exact_overall o USING (structure_id)
          LEFT JOIN exact_same_layer s USING (structure_id)
        """
    )
    _create_residual_classification(
        connection,
        initial_prefix=initial_prefix,
    )

def _create_reference_cross_layer_quotes(
    connection: Any,
    *,
    initial_prefix: str,
    reference_policy_id: str,
) -> None:
    connection.execute(
        """
        CREATE TEMP TABLE core_cross_layer_structures AS
        SELECT r.*,
               s.selected_leg_count
          FROM core_residual_classification r
          JOIN core_selected_policy_rows s USING (structure_id)
         WHERE r.exact_date_layer_state='exact_cross_layer_only'
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE core_cross_layer_quote_rows AS
        SELECT r.structure_id,
               r.selected_leg_count,
               r.prespecified_coordinated_close_date,
               q.leg_index,
               q.layer_id,
               q.layer_type,
               q.source_path,
               q.exit_bid,
               q.exit_ask,
               q.exit_mid,
               TRY_CAST(
                   regexp_extract(q.layer_id,'L([0-9]+)',1)
                   AS INTEGER
               ) AS numeric_layer_rank,
               CASE
                 WHEN q.exit_bid IS NULL
                   OR q.exit_ask IS NULL
                   OR q.exit_mid IS NULL
                   OR NOT isfinite(q.exit_bid)
                   OR NOT isfinite(q.exit_ask)
                   OR NOT isfinite(q.exit_mid)
                   OR q.exit_bid<0
                   OR q.exit_ask<q.exit_bid
                   OR q.exit_mid<q.exit_bid-1e-9
                   OR q.exit_mid>q.exit_ask+1e-9
                 THEN 1 ELSE 0
               END::INTEGER AS invalid_quote_flag,
               CASE
                 WHEN q.exit_mid IS NULL OR ABS(q.exit_mid)<=1e-12
                 THEN NULL
                 ELSE (q.exit_ask-q.exit_bid)/ABS(q.exit_mid)
               END AS relative_spread
          FROM core_cross_layer_structures r
          JOIN {quote_identifier(initial_prefix + "_leg_quotes")} q
            USING (structure_id)
         WHERE q.quote_date=r.prespecified_coordinated_close_date
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE core_deduplicated_layer_leg_quotes AS
        SELECT *
          FROM (
                SELECT q.*,
                       COUNT(*) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       )::INTEGER AS physical_row_count,
                       MAX(exit_bid) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       )
                       -MIN(exit_bid) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       ) AS same_layer_bid_range,
                       MAX(exit_ask) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       )
                       -MIN(exit_ask) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       ) AS same_layer_ask_range,
                       MAX(exit_mid) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       )
                       -MIN(exit_mid) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       ) AS same_layer_mid_range,
                       ROW_NUMBER() OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                           ORDER BY source_path,exit_bid,exit_ask,exit_mid
                       ) AS same_layer_row_number
                  FROM core_cross_layer_quote_rows q
               )
         WHERE same_layer_row_number=1
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE core_reference_policy_quotes AS
        SELECT *
          FROM (
                SELECT {sql_literal(reference_policy_id)} AS policy_id,
                       q.*,
                       ROW_NUMBER() OVER (
                           PARTITION BY structure_id,leg_index
                           ORDER BY
                             COALESCE(numeric_layer_rank,999),
                             layer_id,
                             source_path,
                             relative_spread,
                             exit_bid,
                             exit_ask
                       ) AS policy_row_number
                  FROM core_deduplicated_layer_leg_quotes q
               )
         WHERE policy_row_number=1
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE core_reference_policy_structures AS
        SELECT q.structure_id,
               COUNT(*)::INTEGER AS selected_quote_row_count,
               COUNT(DISTINCT q.leg_index)::INTEGER
                   AS selected_leg_count,
               SUM(q.invalid_quote_flag)::INTEGER
                   AS invalid_selected_quote_count,
               SUM(
                   CASE WHEN q.physical_row_count>1
                              AND (
                                q.same_layer_bid_range>1e-9
                                OR q.same_layer_ask_range>1e-9
                                OR q.same_layer_mid_range>1e-9
                              )
                        THEN 1 ELSE 0 END
               )::INTEGER AS ambiguous_selected_layer_leg_count,
               string_agg(
                   CAST(q.leg_index AS VARCHAR)||':'||q.layer_id,
                   '|'
                   ORDER BY q.leg_index
               ) AS selected_layer_pair,
               string_agg(
                   CAST(q.leg_index AS VARCHAR)||':'||q.layer_type,
                   '|'
                   ORDER BY q.leg_index
               ) AS selected_layer_type_pair
          FROM core_reference_policy_quotes q
         GROUP BY 1
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE core_reference_quote_requests AS
        SELECT q.structure_id,
               q.leg_index,
               upper(
                   replace(COALESCE(l.option_symbol,''),' ','')
               ) AS option_symbol_norm,
               q.prespecified_coordinated_close_date AS quote_date,
               q.layer_id AS original_layer_id,
               q.layer_type AS original_layer_type,
               q.source_path AS original_source_path,
               q.exit_bid,
               q.exit_ask,
               q.exit_mid,
               q.numeric_layer_rank
          FROM core_reference_policy_quotes q
          JOIN core_projected_legs l USING (structure_id,leg_index)
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE core_reference_quote_identity_ranked AS
        SELECT *,
               COUNT(*) OVER (
                   PARTITION BY option_symbol_norm,quote_date
               )::INTEGER AS request_row_count,
               COUNT(
                   DISTINCT
                   COALESCE(CAST(exit_bid AS VARCHAR),'NULL')
                   ||'|'||
                   COALESCE(CAST(exit_ask AS VARCHAR),'NULL')
                   ||'|'||
                   COALESCE(CAST(exit_mid AS VARCHAR),'NULL')
               ) OVER (
                   PARTITION BY option_symbol_norm,quote_date
               )::INTEGER AS distinct_price_tuple_count,
               ROW_NUMBER() OVER (
                   PARTITION BY option_symbol_norm,quote_date
                   ORDER BY
                     COALESCE(numeric_layer_rank,999),
                     original_layer_id,
                     original_source_path,
                     exit_bid,
                     exit_ask,
                     exit_mid
               ) AS identity_row_number
          FROM core_reference_quote_requests
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE core_reference_quote_identity AS
        SELECT option_symbol_norm,
               quote_date,
               original_layer_id,
               original_layer_type,
               original_source_path,
               exit_bid,
               exit_ask,
               exit_mid,
               request_row_count,
               distinct_price_tuple_count
          FROM core_reference_quote_identity_ranked
         WHERE identity_row_number=1
        """
    )


def _install_synthetic_quote_source(
    connection: Any,
    *,
    synthetic_layer_id: str,
    synthetic_layer_type: str,
    synthetic_source_path: str,
) -> dict[str, Any]:
    quote_relation = resolve_quote_relation(connection)
    required = {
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
        required - relation_columns(connection, quote_relation)
    )
    if missing:
        raise ValueError(
            "Quote source cannot support exact-date coordinated close; "
            f"relation={quote_relation}, missing columns={missing}"
        )

    connection.execute(
        f"""
        CREATE TEMP TABLE core_original_quotes AS
        SELECT * FROM {quote_identifier(quote_relation)}
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE core_synthetic_quotes AS
        SELECT * EXCLUDE(match_row_number)
          FROM (
                SELECT q.* REPLACE(
                           {sql_literal(synthetic_layer_id)}
                               AS layer_id,
                           {sql_literal(synthetic_layer_type)}
                               AS layer_type,
                           {sql_literal(synthetic_source_path)}
                               AS source_path
                       ),
                       ROW_NUMBER() OVER (
                           PARTITION BY
                             q.option_symbol_norm,
                             q.quote_date
                           ORDER BY
                             q.layer_id,
                             q.source_path,
                             q.bid,
                             q.ask,
                             q.mid
                       ) AS match_row_number
                  FROM core_original_quotes q
                  JOIN core_reference_quote_identity r
                    ON q.option_symbol_norm=r.option_symbol_norm
                   AND q.quote_date=r.quote_date
                   AND q.layer_id=r.original_layer_id
                   AND q.source_path=r.original_source_path
                   AND ABS(q.bid-r.exit_bid)<=1e-9
                   AND ABS(q.ask-r.exit_ask)<=1e-9
                   AND ABS(q.mid-r.exit_mid)<=1e-9
               )
         WHERE match_row_number=1
        """
    )
    drop_relation_if_exists(connection, quote_relation)
    connection.execute(
        f"""
        CREATE TEMP VIEW {quote_identifier(quote_relation)} AS
        SELECT * FROM core_original_quotes
        UNION ALL
        SELECT * FROM core_synthetic_quotes
        """
    )

    counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM core_reference_quote_requests)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM core_reference_quote_requests)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id||':'||
                                CAST(leg_index AS VARCHAR))
             FROM core_reference_quote_requests)::BIGINT,
          (SELECT COUNT(*) FROM core_reference_quote_identity)::BIGINT,
          (SELECT COUNT(*) FROM core_synthetic_quotes)::BIGINT,
          (SELECT COUNT(*)
             FROM core_reference_quote_identity_ranked
            WHERE distinct_price_tuple_count<>1)::BIGINT
        """
    ).fetchone()
    return {
        "active_quote_relation": quote_relation,
        "request_row_count": int(counts[0]),
        "request_structure_count": int(counts[1]),
        "request_structure_leg_count": int(counts[2]),
        "reference_identity_count": int(counts[3]),
        "synthetic_quote_count": int(counts[4]),
        "price_conflict_row_count": int(counts[5] or 0),
    }


def build_native_scope(
    connection: Any,
    *,
    build_scope_tables: Callable[..., None],
    drop_scope: Callable[[Any, str], None],
    coordinated_policy_id: str,
    economic_policy_id: str,
    reference_policy_id: str,
    synthetic_layer_id: str,
    synthetic_layer_type: str,
    synthetic_source_path: str,
    initial_prefix: str = "native_initial",
    final_prefix: str = "native",
) -> Mapping[str, Any]:
    _create_source_projection(
        connection,
        coordinated_policy_id=coordinated_policy_id,
        economic_policy_id=economic_policy_id,
    )
    _activate_projected_sources(connection)

    build_scope_tables(
        connection,
        prefix=initial_prefix,
        structure_filter_sql="TRUE",
    )
    _create_exact_date_classification(
        connection,
        initial_prefix=initial_prefix,
    )
    _create_reference_cross_layer_quotes(
        connection,
        initial_prefix=initial_prefix,
        reference_policy_id=reference_policy_id,
    )
    synthetic_counts = _install_synthetic_quote_source(
        connection,
        synthetic_layer_id=synthetic_layer_id,
        synthetic_layer_type=synthetic_layer_type,
        synthetic_source_path=synthetic_source_path,
    )

    drop_relation_if_exists(connection, "structures_all")
    drop_relation_if_exists(connection, "legs_all")
    drop_scope(connection, initial_prefix)
    _activate_projected_sources(connection)

    build_scope_tables(
        connection,
        prefix=final_prefix,
        structure_filter_sql="TRUE",
    )

    connection.execute(
        f"""
        CREATE TEMP VIEW core_native_outcomes_enriched AS
        SELECT e.* REPLACE(
                   {sql_literal(coordinated_policy_id)}
                       AS lifecycle_policy_id
               ),
               r.prespecified_coordinated_close_date,
               r.original_earliest_expiration,
               r.original_latest_expiration,
               r.exact_date_layer_state,
               r.prior_residual_class,
               CASE
                 WHEN r.exact_date_layer_state=
                          'exact_cross_layer_only'
                   THEN 'exact_cross_layer_reference'
                 ELSE 'exact_same_layer'
               END AS exact_date_provenance_mode,
               p.selected_layer_pair
                   AS reference_original_layer_pair,
               p.selected_layer_type_pair
                   AS reference_original_layer_type_pair,
               o.lifecycle_policy_id
                   AS source_lifecycle_policy_id,
               {sql_literal(reference_policy_id)}
                   AS cross_layer_provenance_policy_id,
               {sql_literal(synthetic_layer_id)}
                   AS synthetic_cross_layer_id
          FROM {quote_identifier(final_prefix + "_planning_outcomes")} e
          JOIN core_residual_classification r USING (structure_id)
          JOIN core_original_structures o USING (structure_id)
          LEFT JOIN core_reference_policy_structures p
            USING (structure_id)
        """
    )
    connection.execute(
        f"""
        CREATE TEMP VIEW core_native_lineage AS
        SELECT q.structure_id,
               q.leg_index,
               q.option_symbol_norm,
               q.quote_date,
               q.original_layer_id,
               q.original_layer_type,
               q.original_source_path,
               q.exit_bid,
               q.exit_ask,
               q.exit_mid,
               {sql_literal(synthetic_layer_id)}
                   AS synthetic_layer_id,
               {sql_literal(synthetic_layer_type)}
                   AS synthetic_layer_type,
               {sql_literal(reference_policy_id)}
                   AS provenance_policy_id
          FROM core_reference_quote_requests q
        """
    )

    classification_counts = {
        clean(state): int(count)
        for state, count in connection.execute(
            """
            SELECT exact_date_layer_state,COUNT(*)::BIGINT
              FROM core_residual_classification
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    return {
        "engine_contract": ENGINE_CONTRACT,
        "initial_prefix": initial_prefix,
        "final_prefix": final_prefix,
        "classification_counts": classification_counts,
        "synthetic_counts": synthetic_counts,
    }
