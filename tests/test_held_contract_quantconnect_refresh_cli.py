from __future__ import annotations

import base64
import gzip
import importlib.util
import json
import sys
from pathlib import Path


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "src/signalforge/data/"
    / "held_contract_quantconnect_refresh_cli.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "held_contract_quantconnect_refresh_cli",
        MODULE_PATH,
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def encoded_block(module, payload: dict) -> str:
    encoded = base64.b64encode(
        gzip.compress(json.dumps(payload).encode("utf-8"))
    ).decode("ascii")
    return "\n".join(
        [
            module.BEGIN_MARKER,
            module.CHUNK_MARKER + " 000001 " + encoded,
            module.END_MARKER,
        ]
    )


def test_source_contract_is_pinned() -> None:
    module = load_module()
    assert module.EXPECTED_WINDOWS_SHA256 == (
        "ab6b9b5db4e04f8b8aaa5423e17ffb819656c34cd4a0b1d78f6c54ee2d9e2950"
    )
    assert module.EXPECTED_PROVIDER_CONTRACT_SHA256 == (
        "ce602b46d27c0cd85e9d06582830c9fa568f641342c1b7d2535d3c07b17e152e"
    )
    assert module.EXPECTED_WINDOW_COUNT == 2107


def test_batches_are_bounded_complete_and_date_clustered() -> None:
    module = load_module()
    windows = [
        {
            "request_priority": 3,
            "request_end_date": f"2025-01-{(i % 28) + 1:02d}",
            "underlying_symbol": "SPY",
            "option_symbol": f"SPY{i}",
            "request_start_date": "2025-01-01",
        }
        for i in range(121)
    ]
    batches = module.build_batches(windows, 60)
    assert [len(x["requests"]) for x in batches] == [60, 60, 1]
    assert batches[-1]["batch_count"] == 3
    assert all(
        x["execution_mode"] == "all_pending_batches_single_cell"
        for x in batches
    )
    flattened = [
        request["request_end_date"]
        for batch in batches
        for request in batch["requests"]
    ]
    assert flattened == sorted(flattened)


def test_rendered_all_batch_research_script_stays_below_limit() -> None:
    module = load_module()
    template = (
        'RUN_ID="__RUN_ID__"\n'
        'P="__ALL_BATCH_PAYLOAD_B64__"\n'
    )
    batches = [
        {
            "batch_id": f"batch-{batch_index}",
            "request_count": 60,
            "requests": [
                {
                    "option_symbol":
                        f"SPY{batch_index:02d}{i:04d}",
                    "request_start_date": "2025-01-01",
                    "request_end_date": "2025-02-01",
                }
                for i in range(60)
            ],
        }
        for batch_index in range(36)
    ]
    rendered = module.render_research_script(
        template_text=template,
        batches=batches,
    )
    assert "__ALL_BATCH" not in rendered
    assert len(rendered.encode("utf-8")) < 180000


def test_decoder_reads_multiple_complete_blocks() -> None:
    module = load_module()
    first = {
        "batch_id": "batch-1",
        "transport_mode": "research_direct_no_object_store",
        "manifest": {
            "batch_id": "batch-1",
            "object_store_used": False,
        },
        "parts": [],
    }
    second = {
        "batch_id": "batch-2",
        "transport_mode": "research_direct_no_object_store",
        "manifest": {
            "batch_id": "batch-2",
            "object_store_used": False,
        },
        "parts": [],
    }
    decoded = module.decode_research_exports(
        encoded_block(module, first)
        + "\nprogress\n"
        + encoded_block(module, second)
    )
    assert decoded["complete_block_count"] == 2
    assert decoded["incomplete_block_count"] == 0
    assert [
        payload["batch_id"]
        for payload in decoded["payloads"]
    ] == ["batch-1", "batch-2"]


def test_decoder_salvages_complete_blocks_before_incomplete_tail() -> None:
    module = load_module()
    payload = {
        "batch_id": "batch-1",
        "transport_mode": "research_direct_no_object_store",
        "manifest": {
            "batch_id": "batch-1",
            "object_store_used": False,
        },
        "parts": [],
    }
    text = (
        encoded_block(module, payload)
        + "\n"
        + module.BEGIN_MARKER
        + "\n"
        + module.CHUNK_MARKER
        + " 000001 incomplete"
    )
    decoded = module.decode_research_exports(text)
    assert decoded["complete_block_count"] == 1
    assert decoded["incomplete_block_count"] == 1


def test_decoder_rejects_duplicate_batch_blocks() -> None:
    module = load_module()
    payload = {
        "batch_id": "batch-1",
        "transport_mode": "research_direct_no_object_store",
        "manifest": {
            "batch_id": "batch-1",
            "object_store_used": False,
        },
        "parts": [],
    }
    try:
        module.decode_research_exports(
            encoded_block(module, payload)
            + "\n"
            + encoded_block(module, payload)
        )
    except ValueError as error:
        assert "Duplicate batch IDs" in str(error)
    else:
        raise AssertionError("Expected ValueError")


def test_validation_accepts_exact_valid_quote() -> None:
    module = load_module()
    batch = {
        "batch_id": "batch-1",
        "request_count": 1,
        "requests": [
            {
                "option_symbol": "SPY250117C00500000",
                "request_start_date": "2025-01-02",
                "request_end_date": "2025-01-10",
            }
        ],
    }
    payload = {
        "batch_id": "batch-1",
        "transport_mode": "research_direct_no_object_store",
        "manifest": {
            "batch_id": "batch-1",
            "object_store_used": False,
        },
        "parts": [
            {
                "payload": {
                    "rows": [
                        {
                            "requested_option_symbol":
                                "SPY250117C00500000",
                            "quote_date": "2025-01-03",
                            "bid": 1.0,
                            "ask": 1.2,
                            "quote_resolution_state": "quote_found",
                        }
                    ]
                }
            }
        ],
    }
    result = module.validate_batch_payload(
        batch=batch,
        export_payload=payload,
    )
    assert result["valid_quote_row_count"] == 1
    assert result["valid_contract_count"] == 1


def test_validation_rejects_object_store_transport() -> None:
    module = load_module()
    batch = {
        "batch_id": "batch-1",
        "request_count": 0,
        "requests": [],
    }
    payload = {
        "batch_id": "batch-1",
        "transport_mode": "research_direct_no_object_store",
        "manifest": {
            "batch_id": "batch-1",
            "object_store_used": True,
        },
        "parts": [],
    }
    try:
        module.validate_batch_payload(
            batch=batch,
            export_payload=payload,
        )
    except ValueError as error:
        assert "Object Store" in str(error)
    else:
        raise AssertionError("Expected ValueError")


def test_validation_rejects_out_of_window_quote() -> None:
    module = load_module()
    batch = {
        "batch_id": "batch-1",
        "request_count": 1,
        "requests": [
            {
                "option_symbol": "SPY250117C00500000",
                "request_start_date": "2025-01-02",
                "request_end_date": "2025-01-10",
            }
        ],
    }
    payload = {
        "batch_id": "batch-1",
        "transport_mode": "research_direct_no_object_store",
        "manifest": {
            "batch_id": "batch-1",
            "object_store_used": False,
        },
        "parts": [
            {
                "payload": {
                    "rows": [
                        {
                            "requested_option_symbol":
                                "SPY250117C00500000",
                            "quote_date": "2025-01-11",
                            "bid": 1.0,
                            "ask": 1.2,
                            "quote_resolution_state": "quote_found",
                        }
                    ]
                }
            }
        ],
    }
    try:
        module.validate_batch_payload(
            batch=batch,
            export_payload=payload,
        )
    except ValueError as error:
        assert "out-of-window" in str(error)
    else:
        raise AssertionError("Expected ValueError")


def test_research_template_is_single_cell_checkpointed() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "tools/quantconnect/"
        / "signalforge_held_contract_window_backfill_research_direct_template.py"
    ).read_text(encoding="utf-8")
    assert "for ordinal, batch in enumerate(batches" in source
    assert "emit_batch_export(" in source
    assert "history_diagnostics," in source
    assert "sys.stdout.flush()" in source
    assert "one QuantConnect Research cell" in source


def test_research_template_uses_bounded_subscriptions() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "tools/quantconnect/"
        / "signalforge_held_contract_window_backfill_research_direct_template.py"
    ).read_text(encoding="utf-8")
    assert "qb.history[QuoteBar](" in source
    assert "option_symbols," in source
    assert "remove_security_safely" in source
    assert "gc.collect()" in source
    assert "fill_forward=False" in source


def test_multisymbol_typed_history_iterates_data_dictionaries() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "tools/quantconnect/"
        / "signalforge_held_contract_window_backfill_research_direct_template.py"
    ).read_text(encoding="utf-8")
    assert "for data_dictionary in history:" in source
    assert (
        "for symbol, bar in "
        "data_dictionary_items(data_dictionary):"
    ) in source
    assert "for bar in history:" not in source
    assert "history_dictionary_count" in source
    assert "history_quote_bar_count" in source


def test_quantbook_latest_history_date_is_after_request_period() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "tools/quantconnect/"
        / "signalforge_held_contract_window_backfill_research_direct_template.py"
    ).read_text(encoding="utf-8")
    assert (
        "latest_history_date = maximum_end + timedelta(days=2)"
        in source
    )
    assert "analysis_date = minimum_start" not in source
    assert (
        "qb.set_start_date("
        in source
    )


def test_history_response_shape_fix_remains_present() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "tools/quantconnect/"
        / "signalforge_held_contract_window_backfill_research_direct_template.py"
    ).read_text(encoding="utf-8")
    assert "for data_dictionary in history:" in source
    assert (
        "for symbol, bar in "
        "data_dictionary_items(data_dictionary):"
        in source
    )
    assert "for bar in history:" not in source


def test_status_distinguishes_transport_from_data_readiness() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"all_batches_transport_complete"' in source
    assert '"all_batches_data_ready"' in source


def test_batch_summary_fails_closed_when_no_quotes() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"no_valid_quotes_returned_for_batch"' in source
    assert (
        '"no_valid_quotes_returned_across_processed_batches"'
        in source
    )
    assert '"data_ready": data_ready' in source


def test_research_template_is_object_store_free() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "tools/quantconnect/"
        / "signalforge_held_contract_window_backfill_research_direct_template.py"
    ).read_text(encoding="utf-8")
    assert "object_store.save" not in source
    assert "object_store.read" not in source
    assert '"object_store_used": False' in source


def test_action_start_has_no_backtest_or_manifest_key() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"backtest_script"' not in source
    assert "expected_manifest_key" not in source
    assert "latest_research_all_pending_pull.py" in source
    assert '"object_store_used": False' in source


def test_workflow_never_authorizes_outcome_fill() -> None:
    module = load_module()
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"outcome_fill_authorized": False' in source
    assert '"canonical_mutation_policy": "none"' in source
    assert module.STATE_ROOT_RELATIVE.parts[0] == "artifacts"


def test_installer_is_minimal_python_bootstrap_wrapper() -> None:
    installer = (
        Path(__file__).resolve().parents[1]
        / "tools/"
        / "install_and_start_signalforge_held_contract_quantconnect_refresh.ps1"
    ).read_text(encoding="utf-8-sig")
    assert "install_held_contract_quantconnect_refresh.py" in installer
    assert "System.Management.Automation.Language.Parser" not in installer
    assert "throw (" not in installer


def test_refresh_runner_is_minimal_python_module_wrapper() -> None:
    runner = (
        Path(__file__).resolve().parents[1]
        / "tools/"
        / "run_signalforge_held_contract_quantconnect_refresh.ps1"
    ).read_text(encoding="utf-8-sig")
    assert "-m" in runner
    assert "held_contract_quantconnect_refresh_operator" in runner
    assert "ConvertFrom-Json" not in runner
    assert "Set-Clipboard" not in runner
    assert "Start-Process" not in runner


def test_operator_preserves_daily_refresh_actions() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo_root / "src"))
    try:
        from signalforge.data import (
            held_contract_quantconnect_refresh_operator as operator,
        )
        choices = operator.build_parser()._actions[1].choices
        assert set(choices) == {
            "initialize",
            "start",
            "finish",
            "status",
            "retry",
        }
    finally:
        sys.path.pop(0)


def test_python_installer_runs_tests_before_queue_initialization() -> None:
    bootstrap = (
        Path(__file__).resolve().parents[1]
        / "tools/install_held_contract_quantconnect_refresh.py"
    ).read_text(encoding="utf-8")
    tests_index = bootstrap.index('"pytest"')
    initialize_index = bootstrap.index('"initialize"')
    assert tests_index < initialize_index
    assert '"--force"' in bootstrap
    assert "generate all-pending" in bootstrap


def test_bootstrap_defines_obsolete_object_store_cleanup() -> None:
    bootstrap_path = (
        Path(__file__).resolve().parents[1]
        / "tools/install_held_contract_quantconnect_refresh.py"
    )
    spec = importlib.util.spec_from_file_location(
        "install_held_contract_quantconnect_refresh",
        bootstrap_path,
    )
    bootstrap = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(bootstrap)

    names = {
        path.as_posix()
        for path in bootstrap.OBSOLETE_OBJECT_STORE_RELATIVE_PATHS
    }
    assert len(names) == 2


def test_bootstrap_cleanup_is_idempotent(tmp_path: Path) -> None:
    bootstrap_path = (
        Path(__file__).resolve().parents[1]
        / "tools/install_held_contract_quantconnect_refresh.py"
    )
    spec = importlib.util.spec_from_file_location(
        "install_held_contract_quantconnect_refresh",
        bootstrap_path,
    )
    bootstrap = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(bootstrap)

    repo_root = tmp_path / "repo"
    backup_root = tmp_path / "backup"

    for relative_path in bootstrap.OBSOLETE_OBJECT_STORE_RELATIVE_PATHS:
        target = repo_root / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("obsolete\n", encoding="utf-8")

    first = bootstrap.remove_obsolete_object_store_files(
        repo_root=repo_root,
        backup_root=backup_root,
    )
    second = bootstrap.remove_obsolete_object_store_files(
        repo_root=repo_root,
        backup_root=backup_root,
    )

    assert len(first) == 2
    assert second == []
    assert all(
        Path(row["backup_path"]).is_file()
        for row in first
    )


def test_obsolete_backup_name_is_platform_independent() -> None:
    bootstrap_path = (
        Path(__file__).resolve().parents[1]
        / "tools/install_held_contract_quantconnect_refresh.py"
    )
    spec = importlib.util.spec_from_file_location(
        "install_held_contract_quantconnect_refresh",
        bootstrap_path,
    )
    bootstrap = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(bootstrap)

    relative_path = Path(
        "tools/quantconnect/"
        "signalforge_held_contract_window_backfill_algorithm_template.py"
    )
    assert bootstrap.obsolete_backup_name(relative_path) == (
        "obsolete__tools_quantconnect_"
        "signalforge_held_contract_window_backfill_algorithm_template.py"
    )
