from __future__ import annotations

import importlib.util
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "audit_hybrid_balanced_core_integration.py"
)

SPEC = importlib.util.spec_from_file_location(
    "hybrid_audit",
    SCRIPT,
)
assert SPEC is not None
assert SPEC.loader is not None

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_ast_functions_discovers_signature(tmp_path) -> None:
    path = tmp_path / "sample.py"
    path.write_text(
        "def example(a, b=1, *, c=None):\n"
        "    return a + b\n",
        encoding="utf-8",
    )

    functions = MODULE.ast_functions(path)

    assert functions == [
        {
            "name": "example",
            "lineno": 1,
            "end_lineno": 2,
            "arguments": ["a", "b", "c"],
            "is_async": False,
        }
    ]


def test_containing_function_uses_smallest_scope() -> None:
    functions = [
        {
            "name": "outer",
            "lineno": 1,
            "end_lineno": 20,
        },
        {
            "name": "inner",
            "lineno": 5,
            "end_lineno": 10,
        },
    ]

    assert (
        MODULE.containing_function(
            functions,
            7,
        )
        == "inner"
    )


def test_role_classification() -> None:
    roles = MODULE.classify_role(
        "src/signalforge/engines/execution/"
        "translation_rulebook.py"
    )

    assert "core_execution" in roles
