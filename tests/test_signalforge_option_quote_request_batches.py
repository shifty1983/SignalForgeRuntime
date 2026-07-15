from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

MODULE_PATH = Path(
    "tools/quantconnect/"
    "build_signalforge_option_quote_request_batches.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "signalforge_option_quote_request_batches",
        MODULE_PATH,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n",
        encoding="utf-8",
    )


def test_repair_required_quote_date(tmp_path: Path) -> None:
    module = load_module()
    path = tmp_path / "repair.jsonl"
    write_jsonl(path, [{
        "symbol": "spy",
        "required_quote_date": "2026-06-01",
        "expiration": "2026-06-19",
        "strike": 600,
        "option_right": "C",
        "option_symbol": "SPY TEST",
    }])

    rows, report = module.load_normalized(
        path,
        source_mode="repair",
    )

    assert report["malformed_count"] == 0
    assert rows[0]["symbol"] == "SPY"
    assert rows[0]["quote_date"] == "2026-06-01"
    assert rows[0]["contract"]["option_right"] == "call"


def test_daily_refresh_quote_date(tmp_path: Path) -> None:
    module = load_module()
    path = tmp_path / "daily.jsonl"
    write_jsonl(path, [{
        "underlying_symbol": "QQQ",
        "quote_date": "2026-07-10",
        "expiration": "2026-07-17",
        "strike": 550,
        "option_right": "put",
        "occ_symbol": "QQQ260717P00550000",
    }])

    rows, report = module.load_normalized(
        path,
        source_mode="daily_refresh",
    )

    assert report["malformed_count"] == 0
    assert rows[0]["contract"]["option_right"] == "put"


def test_duplicate_exact_keys_are_deduplicated(
    tmp_path: Path,
) -> None:
    module = load_module()
    row = {
        "symbol": "IWM",
        "required_quote_date": "2026-06-02",
        "expiration": "2026-06-19",
        "strike": 220,
        "option_right": "call",
    }
    path = tmp_path / "duplicates.jsonl"
    write_jsonl(path, [row, row])

    rows, report = module.load_normalized(
        path,
        source_mode="repair",
    )

    assert len(rows) == 1
    assert report["duplicate_exact_key_count"] == 1


def test_batches_respect_cap(tmp_path: Path) -> None:
    module = load_module()
    rows = [{
        "symbol": "SPY",
        "required_quote_date": "2026-06-01",
        "expiration": "2026-06-19",
        "strike": 500 + index,
        "option_right": "call",
    } for index in range(12)]

    path = tmp_path / "batching.jsonl"
    write_jsonl(path, rows)

    normalized, report = module.load_normalized(
        path,
        source_mode="repair",
    )
    assert report["malformed_count"] == 0

    requests = module.build_requests(
        normalized,
        max_contracts_per_request=4,
    )
    batches = module.build_batches(
        requests,
        max_contracts_per_batch=5,
        source_mode="repair",
    )

    assert sum(batch["contract_count"] for batch in batches) == 12
    assert all(batch["contract_count"] <= 5 for batch in batches)
    assert len(batches) == 3


def test_invalid_row_is_malformed(tmp_path: Path) -> None:
    module = load_module()
    path = tmp_path / "invalid.jsonl"
    write_jsonl(path, [{
        "symbol": "SPY",
        "required_quote_date": "bad-date",
        "expiration": "2026-06-19",
        "strike": 600,
        "option_right": "call",
    }])

    rows, report = module.load_normalized(
        path,
        source_mode="repair",
    )

    assert rows == []
    assert report["malformed_count"] == 1
