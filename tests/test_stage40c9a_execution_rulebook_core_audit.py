from __future__ import annotations

import importlib.util
from pathlib import Path


MODULE_PATH = Path("tools/stage40c9a_execution_rulebook_core_audit.py")


def load_module():
    spec = importlib.util.spec_from_file_location("stage40c9a_audit", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_stage_and_audit_tools_are_excluded() -> None:
    module = load_module()
    assert module.is_stage_or_audit_tool(Path("tools/stage40d4a_legacy_rulebook_reference_classification.py"))
    assert module.is_stage_or_audit_tool(Path("tools/audit_execution_translation_rulebook_modes.py"))
    assert not module.is_stage_or_audit_tool(Path("tools/run_execution_translation.py"))


def test_cli_is_not_counted_as_production_candidate() -> None:
    module = load_module()
    assert module.classify(
        Path("src/signalforge/backtesting/portfolio_execution_translation_rulebook_cli.py")
    ) == "execution_translation_rulebook_cli_adapter"
    assert module.classify(
        Path("src/signalforge/backtesting/portfolio_execution_translation_rulebook.py")
    ) == "execution_translation_rulebook_core_candidate"
