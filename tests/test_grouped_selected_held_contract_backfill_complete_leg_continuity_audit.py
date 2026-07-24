from __future__ import annotations

import importlib.util
import json
import sys
import zipfile
from pathlib import Path

import pytest


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "src/signalforge/backtesting/"
      "grouped_selected_held_contract_backfill_complete_leg_continuity_audit.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "grouped_selected_held_contract_backfill_complete_leg_continuity_audit",
        MODULE_PATH,
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def installed_or_package_installer_path() -> Path:
    repo_root = Path(__file__).resolve().parents[1]
    candidates = (
        repo_root
        / "tools/"
          "install_and_run_grouped_selected_held_contract_backfill_complete_leg_continuity_audit.ps1",
        repo_root
        / "install_and_run_grouped_selected_held_contract_backfill_complete_leg_continuity_audit.ps1",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "The complete-leg continuity audit PowerShell wrapper "
        "was not found in package or installed layout."
    )


def test_pinned_delivery_contract() -> None:
    module = load_module()
    assert module.EXPECTED_DELIVERY_ZIP_SHA256 == (
        "42109aa075549d037e6f9630776351190c1c78f27ecd7b5cb3a0252183087fe3"
    )
    assert module.EXPECTED_DELIVERY_TREE_SHA256 == (
        "0de7bc59bc5b14ee2331026aaea01a05134bdd64b59ba65304b142cd51009b24"
    )
    assert module.EXPECTED_DELIVERY_FILE_COUNT == 185
    assert module.EXPECTED_DELIVERY_BATCH_COUNT == 36
    assert module.EXPECTED_DELIVERY_REQUEST_COUNT == 2107
    assert module.EXPECTED_DELIVERY_VALID_CONTRACT_COUNT == 2001
    assert module.EXPECTED_DELIVERY_VALID_QUOTE_ROW_COUNT == 25654


def test_pinned_right_censoring_contract() -> None:
    module = load_module()
    assert module.EXPECTED_STRUCTURE_COUNT == 1544
    assert module.EXPECTED_SELECTED_LEG_ROW_COUNT == 3623
    assert module.EXPECTED_RIGHT_CENSORING_CLASS == (
        "contract_history_truncated_while_source_continued"
    )


def test_normalize_option_symbol() -> None:
    module = load_module()
    assert (
        module.normalize_option_symbol(" spy 250117c00500000 ")
        == "SPY250117C00500000"
    )


def test_sql_literal_escapes_quotes() -> None:
    module = load_module()
    assert module.sql_literal("a'b") == "'a''b'"


def test_checks_fail_closed() -> None:
    module = load_module()
    target = {
        "structure_row_count": 1544,
        "unique_structure_count": 1544,
        "leg_row_count": 3623,
        "duplicate_structure_leg_key_count": 0,
        "selected_leg_count_mismatch_count": 0,
    }
    delivery = {
        "delivery_tree_sha256": module.EXPECTED_DELIVERY_TREE_SHA256,
        "file_count": 185,
        "batch_count": 36,
        "request_count": 2107,
        "valid_contract_count": 2001,
        "valid_quote_row_count": 25654,
    }
    metrics = {
        "source_layer_conflict_count": 0,
        "selected_quote_row_count": 10,
        "expected_selected_quote_row_count": 10,
        "selected_quote_structure_count": 5,
        "full_common_date_count": 5,
        "duplicate_selected_structure_leg_count": 0,
        "invalid_selected_quote_row_count": 0,
        "external_preference_violation_count": 0,
        "selected_date_mismatch_count": 0,
        "unresolved_structure_count": 1539,
        "primary_window_common_date_count": 4,
        "extension_window_common_date_count": 1,
    }
    checks = module.build_checks(
        target_scope=target,
        delivery=delivery,
        metrics=metrics,
    )
    assert all(checks.values())

    metrics["invalid_selected_quote_row_count"] = 1
    checks = module.build_checks(
        target_scope=target,
        delivery=delivery,
        metrics=metrics,
    )
    assert checks["selected_quotes_valid"] is False


def test_module_contains_original_source_priority() -> None:
    module = load_module()
    assert module.ORIGINAL_SOURCE_PRIORITY < (
        module.EXTERNAL_SOURCE_PRIORITY
    )


def test_module_never_authorizes_canonical_fill() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"canonical_outcome_fill_authorized": False' in source
    assert '"canonical_quote_ingestion_authorized": False' in source
    assert '"canonical_quote_warehouse_mutated": False' in source
    assert '"outcomes_recomputed": False' in source


def test_complete_leg_common_date_requires_all_legs() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "HAVING COUNT(*)=s.selected_leg_count" in source


def test_original_quote_is_ranked_before_quantconnect() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "ORDER BY\n                             source_priority" in source
    assert "external_preference_violation_count" in source


def test_primary_window_is_ranked_before_extension() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "WHEN d.quote_date" in source
    assert "<=s.original_end_date" in source


def test_same_exact_date_is_used_for_selected_legs() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "q.quote_date=d.selected_close_date" in source
    assert "selected_date_mismatch_count" in source


def test_invalid_quotes_are_filtered() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "q.bid>=0" in source
    assert "q.ask>=q.bid" in source
    assert "isfinite(q.bid)" in source
    assert "isfinite(q.ask)" in source
    assert "isfinite(q.mid)" in source


def test_result_scope_is_shadow_only() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "complete_leg_continuity_audit_cache" in source
    assert '"outcome_stream_mutated": False' in source
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_training_performed": False' in source


def test_cli_exists() -> None:
    cli = (
        Path(__file__).resolve().parents[1]
        / "src/signalforge/backtesting/"
          "grouped_selected_held_contract_backfill_complete_leg_continuity_audit_cli.py"
    )
    assert cli.is_file()
    source = cli.read_text(encoding="utf-8")
    assert "--delivery-path" in source
    assert "--output-dir" in source


def test_installer_is_minimal_python_wrapper() -> None:
    installer = installed_or_package_installer_path().read_text(
        encoding="utf-8-sig"
    )
    assert "install_and_run_grouped_selected_held_contract_backfill_complete_leg_continuity_audit.py" in installer
    assert "System.Management.Automation.Language.Parser" not in installer
    assert "throw (" not in installer


def test_bootstrap_runs_tests_before_audit() -> None:
    bootstrap = (
        Path(__file__).resolve().parents[1]
        / "tools/"
          "install_and_run_grouped_selected_held_contract_backfill_complete_leg_continuity_audit.py"
    ).read_text(encoding="utf-8")
    assert bootstrap.index('"pytest"') < bootstrap.index(
        "--- complete-leg continuity audit ---"
    )


def test_delivery_validation_with_actual_pinned_zip_when_available(
    tmp_path: Path,
) -> None:
    module = load_module()
    candidate = Path("/mnt/data/held_contract_quantconnect_refresh (2).zip")
    if not candidate.is_file():
        pytest.skip("Pinned delivery ZIP not available in this environment.")

    result = module.validate_delivery_source(
        delivery_path=candidate,
        cache_root=tmp_path / "cache",
        strict_hash=True,
    )
    assert result["request_count"] == 2107
    assert result["valid_contract_count"] == 2001
    assert result["valid_quote_row_count"] == 25654
    assert Path(result["valid_quotes_jsonl"]).is_file()


def test_duckdb_integration_relation_builder_when_available(
    tmp_path: Path,
) -> None:
    duckdb = pytest.importorskip("duckdb")
    module = load_module()

    structure_path = tmp_path / "structures.csv"
    structure_path.write_text(
        "structure_id,source_strategy_candidate_id,decision_date,symbol,"
        "strategy,holding_period_days,outcome_geometry_class,"
        "target_exit_date,original_end_date,extension_end_date,"
        "earliest_expiration,selected_leg_count,right_censoring_class\n"
        "S1,C1,2025-01-01,SPY,long_call,10,same_expiration,"
        "2025-01-10,2025-01-12,2025-01-14,2025-01-17,2,"
        "contract_history_truncated_while_source_continued\n",
        encoding="utf-8",
    )
    leg_path = tmp_path / "legs.csv"
    leg_path.write_text(
        "structure_id,leg_index,option_symbol_norm,entry_bid,entry_ask,"
        "entry_mid,contract_history_ended_before_target_flag\n"
        "S1,1,SPY250117C00500000,1.0,1.2,1.1,1\n"
        "S1,2,SPY250117C00510000,0.5,0.7,0.6,1\n",
        encoding="utf-8",
    )

    quotes_path = tmp_path / "quotes.parquet"
    connection = duckdb.connect()
    connection.execute(
        """
        CREATE TABLE q(
          option_symbol_norm VARCHAR,
          quote_date DATE,
          layer_id VARCHAR,
          layer_type VARCHAR,
          source_path VARCHAR,
          bid DOUBLE,
          ask DOUBLE,
          mid DOUBLE
        )
        """
    )
    connection.execute(
        """
        INSERT INTO q VALUES
        ('SPY250117C00500000','2025-01-10','L001','base','x',2,2.2,2.1)
        """
    )
    connection.execute(
        f"COPY q TO '{quotes_path.as_posix()}' (FORMAT PARQUET)"
    )
    connection.close()

    external_path = tmp_path / "external.jsonl"
    external_path.write_text(
        json.dumps(
            {
                "option_symbol_norm": "SPY250117C00510000",
                "quote_date": "2025-01-10",
                "bid": 1.0,
                "ask": 1.2,
                "mid": 1.1,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    status_path = tmp_path / "status.csv"
    status_path.write_text(
        "contract_window_id,option_symbol_norm,request_priority,"
        "request_start_date,request_end_date,valid_quote_row_count,"
        "has_valid_quote,invalid_quote_row_count,no_quote_history_row_count\n"
        "W1,SPY250117C00510000,1,2025-01-10,2025-01-14,1,"
        "True,0,0\n",
        encoding="utf-8",
    )

    c = module._open_connection(
        temp_directory=tmp_path / "ducktmp",
        threads=1,
        memory_limit="1GB",
    )
    module.install_source_views(
        connection=c,
        structure_path=structure_path,
        leg_path=leg_path,
        quotes_valid_path=quotes_path,
        delivery={
            "valid_quotes_jsonl": external_path,
            "contract_status_csv": status_path,
        },
    )
    module.build_shadow_continuity_relations(c)
    row = c.execute(
        """
        SELECT full_common_date_flag,
               selected_close_date,
               selected_quantconnect_leg_count
          FROM structure_continuity_audit
        """
    ).fetchone()
    assert row[0] is True
    assert str(row[1]) == "2025-01-10"
    assert row[2] == 1
    c.close()



def test_canonical_delivery_tree_matches_for_zip_and_directory(
    tmp_path: Path,
) -> None:
    module = load_module()
    candidate = Path(
        "/mnt/data/held_contract_quantconnect_refresh (2).zip"
    )
    if not candidate.is_file():
        pytest.skip("Pinned delivery ZIP not available.")

    zip_tree = module.canonical_delivery_tree(candidate)
    extract_root = tmp_path / "delivery"
    extract_root.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(candidate) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            prefix = "held_contract_quantconnect_refresh/"
            relative = info.filename
            if relative.startswith(prefix):
                relative = relative[len(prefix):]
            target = extract_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info.filename))

    directory_tree = module.canonical_delivery_tree(extract_root)
    assert zip_tree["tree_sha256"] == (
        module.EXPECTED_DELIVERY_TREE_SHA256
    )
    assert directory_tree["tree_sha256"] == (
        module.EXPECTED_DELIVERY_TREE_SHA256
    )
    assert zip_tree["inventory"] == directory_tree["inventory"]


def test_delivery_directory_validates_when_actual_source_available(
    tmp_path: Path,
) -> None:
    module = load_module()
    candidate = Path(
        "/mnt/data/held_contract_quantconnect_refresh (2).zip"
    )
    if not candidate.is_file():
        pytest.skip("Pinned delivery ZIP not available.")

    extract_root = tmp_path / "delivery"
    extract_root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(candidate) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            prefix = "held_contract_quantconnect_refresh/"
            relative = info.filename
            if relative.startswith(prefix):
                relative = relative[len(prefix):]
            target = extract_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info.filename))

    result = module.validate_delivery_source(
        delivery_path=extract_root,
        cache_root=tmp_path / "cache",
        strict_hash=True,
    )
    assert result["delivery_source_type"] == "directory"
    assert result["delivery_tree_sha256"] == (
        module.EXPECTED_DELIVERY_TREE_SHA256
    )
    assert result["valid_quote_row_count"] == 25654


def test_installer_defaults_to_artifact_directory() -> None:
    installer = installed_or_package_installer_path().read_text(
        encoding="utf-8-sig"
    )
    assert "artifacts\\held_contract_quantconnect_refresh" in installer
    assert "-PathType Container" in installer
    assert "--delivery-path" in installer



def test_validate_delivery_zip_alias_forwards_delivery_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = load_module()
    observed = {}

    def fake_validate_delivery_source(
        *,
        delivery_path: Path,
        cache_root: Path,
        strict_hash: bool,
    ):
        observed["delivery_path"] = delivery_path
        observed["cache_root"] = cache_root
        observed["strict_hash"] = strict_hash
        return {"ok": True}

    monkeypatch.setattr(
        module,
        "validate_delivery_source",
        fake_validate_delivery_source,
    )

    delivery_path = tmp_path / "delivery"
    cache_root = tmp_path / "cache"
    result = module.validate_delivery_zip(
        delivery_path=delivery_path,
        cache_root=cache_root,
        strict_hash=False,
    )

    assert result == {"ok": True}
    assert observed == {
        "delivery_path": delivery_path,
        "cache_root": cache_root,
        "strict_hash": False,
    }


def test_run_path_uses_defined_delivery_path_name() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    wrapper = source[
        source.index("def validate_delivery_zip("):
        source.index("def _open_connection(")
    ]
    assert "delivery_path=delivery_path" in wrapper
    assert "delivery_path=delivery_zip" not in wrapper



def test_selected_quote_metrics_use_exit_column_names() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    function_source = source[
        source.index("def continuity_metrics("):
        source.index("def build_checks(")
    ]
    assert "WHEN exit_bid IS NULL" in function_source
    assert "OR exit_ask IS NULL" in function_source
    assert "OR exit_mid IS NULL" in function_source
    assert "isfinite(exit_bid)" in function_source
    assert "isfinite(exit_ask)" in function_source
    assert "isfinite(exit_mid)" in function_source
    assert "WHEN bid IS NULL" not in function_source


def test_selected_quote_duplicate_key_casts_leg_index() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    function_source = source[
        source.index("def continuity_metrics("):
        source.index("def build_checks(")
    ]
    assert "CAST(leg_index AS VARCHAR)" in function_source


def test_continuity_metrics_selected_query_matches_relation_schema() -> None:
    module = load_module()

    class FakeCursor:
        def __init__(self, row):
            self.row = row

        def fetchone(self):
            return self.row

    class FakeConnection:
        def __init__(self):
            self.selected_query = ""

        def execute(self, sql: str):
            normalized = " ".join(sql.split())

            if (
                "FROM structure_continuity_audit" in sql
                and "missing_leg_structure_count" in sql
            ):
                return FakeCursor(
                    (1544, 1000, 990, 10, 100, 700, 200, 500, 44)
                )

            if (
                "FROM selected_full_structure_quote_rows" in sql
                and "COUNT(DISTINCT structure_id)" in sql
            ):
                self.selected_query = sql
                assert "exit_bid" in sql
                assert "exit_ask" in sql
                assert "exit_mid" in sql
                assert "WHEN bid IS NULL" not in sql
                return FakeCursor((2300, 1000, 1300, 1000, 0, 0))

            if (
                "COALESCE(SUM(selected_leg_count),0)" in sql
            ):
                return FakeCursor((2300,))

            if "FROM source_layer_conflicts" in sql:
                return FakeCursor((0,))

            if (
                "WHERE q.source_kind='quantconnect_backfill'"
                in sql
                and "original_leg_date_selected" in sql
            ):
                return FakeCursor((0,))

            if "q.selected_close_date<>d.selected_close_date" in sql:
                return FakeCursor((0,))

            if "FROM quantconnect_original_overlap" in sql:
                return FakeCursor((0, None, None, None, None))

            raise AssertionError(
                "Unexpected continuity_metrics query: "
                + normalized[:300]
            )

    connection = FakeConnection()
    metrics = module.continuity_metrics(connection)

    assert connection.selected_query
    assert metrics["selected_quote_row_count"] == 2300
    assert metrics["invalid_selected_quote_row_count"] == 0
    assert metrics["duplicate_selected_structure_leg_count"] == 0
