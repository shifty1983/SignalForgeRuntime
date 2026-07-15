from __future__ import annotations

import importlib.util
import json
from pathlib import Path


MODULE_PATH = Path(
    "tools/quantconnect/"
    "generate_signalforge_option_quote_backfill_algorithms.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "signalforge_quote_algorithm_generator",
        MODULE_PATH,
    )
    assert spec is not None
    assert spec.loader is not None

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generates_cleanup_enabled_project(
    tmp_path: Path,
) -> None:
    module = load_module()

    batch_id = "signalforge_option_quote_batch_00001"
    batch_path = tmp_path / f"{batch_id}.json"
    batch_path.write_text(
        json.dumps({
            "batch_id": batch_id,
            "source_mode": "repair",
            "request_count": 1,
            "contract_count": 1,
            "requests": [{
                "request_id": "request-1",
                "symbol": "SPY",
                "quote_date": "2026-06-01",
                "contract_count": 1,
                "contracts": [{
                    "exact_key": (
                        "SPY|2026-06-01|"
                        "2026-06-19|600|call"
                    ),
                    "option_symbol": "SPY TEST",
                    "expiration": "2026-06-19",
                    "strike": 600.0,
                    "option_right": "call",
                }],
            }],
        }),
        encoding="utf-8",
    )

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps({
            "is_ready": True,
            "batch_count": 1,
            "contract_count": 1,
            "batch_inventory": [{
                "batch_id": batch_id,
                "json_path": str(batch_path),
            }],
        }),
        encoding="utf-8",
    )

    output_dir = tmp_path / "generated"

    summary = module.generate_all(
        batch_manifest_path=manifest_path,
        output_dir=output_dir,
        run_id="repair_test",
        object_store_root="quote_test",
        payload_part_characters=100,
        rows_per_part=500,
        only_batch_ids=set(),
    )

    assert summary["is_ready"]
    assert summary["generated_batch_count"] == 1

    main_path = (
        output_dir
        / "projects"
        / batch_id
        / "main.py"
    )
    source = main_path.read_text(encoding="utf-8")

    assert "History[QuoteBar]" in source
    assert "RemoveSecurity" in source
    assert "ROWS_PER_PART = 500" in source
    assert (
        "quantconnect_exact_contract_"
        "quote_bar_history"
    ) in source


def test_only_batch_filter(
    tmp_path: Path,
) -> None:
    module = load_module()

    inventory = []

    for number in (1, 2):
        batch_id = (
            "signalforge_option_quote_batch_"
            + str(number).zfill(5)
        )
        batch_path = tmp_path / f"{batch_id}.json"
        batch_path.write_text(
            json.dumps({
                "batch_id": batch_id,
                "source_mode": "daily_refresh",
                "request_count": 0,
                "contract_count": 0,
                "requests": [],
            }),
            encoding="utf-8",
        )
        inventory.append({
            "batch_id": batch_id,
            "json_path": str(batch_path),
        })

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps({
            "is_ready": True,
            "batch_count": 2,
            "contract_count": 0,
            "batch_inventory": inventory,
        }),
        encoding="utf-8",
    )

    selected = "signalforge_option_quote_batch_00002"

    summary = module.generate_all(
        batch_manifest_path=manifest_path,
        output_dir=tmp_path / "generated",
        run_id="daily_test",
        object_store_root="quote_test",
        payload_part_characters=100,
        rows_per_part=500,
        only_batch_ids={selected},
    )

    assert summary["is_ready"]
    assert summary["generated_batch_count"] == 1
    assert summary["projects"][0]["batch_id"] == selected
