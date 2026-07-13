from __future__ import annotations

import importlib


def test_backtesting_execution_translation_adapter_uses_core_exports():
    core = importlib.import_module(
        "signalforge.engines.execution.translation_rulebook"
    )
    adapter = importlib.import_module(
        "signalforge.backtesting.portfolio_execution_translation_rulebook"
    )

    assert (
        adapter.build_portfolio_execution_translation_rulebook
        is core.build_portfolio_execution_translation_rulebook
    )
    assert adapter.build_execution_translation_rulebook is core.build_execution_translation_rulebook
