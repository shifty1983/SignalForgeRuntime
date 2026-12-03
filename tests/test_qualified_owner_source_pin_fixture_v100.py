"""Isolated regression for the accepted production-owner source-pin guard."""
import ast
import hashlib
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
QUALIFICATION = ROOT / "tools/workflow/historical_replay/production_configuration_qualification_v100.py"
PINNED_NAMES = (
    "src/signalforge/runtime/storage_governance_v100.py",
    "tests/test_production_recovery_execution_v100.py",
)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _run_exact_production_pin_loop(root, manifest):
    """Execute the production function's source-pin loop against fixture files."""
    tree = ast.parse(QUALIFICATION.read_text(encoding="utf-8"))
    loop = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.For)
        and ast.unparse(node.target) == "(name, value)"
        and "accepted_infrastructure_source_pins" in ast.unparse(node.iter)
    )

    def require(condition, reason):
        if not condition:
            raise RuntimeError(reason)

    namespace = {
        "base": SimpleNamespace(ROOT=Path(root)),
        "gp": Path("fixture-package-manifest.json"),
        "read": lambda _path: manifest,
        "sha": _sha,
        "require": require,
    }
    exec(compile(ast.Module(body=[loop], type_ignores=[]), str(QUALIFICATION), "exec"), namespace)


class AcceptedOwnerPinFixtureTests(unittest.TestCase):
    def test_identical_fixture_sources_pass_the_unchanged_guard(self):
        pins = {name.replace("/", "\\"): _sha(ROOT / name) for name in PINNED_NAMES}
        _run_exact_production_pin_loop(ROOT, {"accepted_infrastructure_source_pins": pins})

    def test_changed_fixture_source_still_fails_with_exact_blocker(self):
        pins = {name.replace("/", "\\"): _sha(ROOT / name) for name in PINNED_NAMES}
        pins[PINNED_NAMES[0].replace("/", "\\")] = "0" * 64
        with self.assertRaisesRegex(
            RuntimeError,
            r"QUALIFIED_PRODUCTION_OWNER_CHANGED:src\\signalforge\\runtime\\storage_governance_v100\.py",
        ):
            _run_exact_production_pin_loop(ROOT, {"accepted_infrastructure_source_pins": pins})


if __name__ == "__main__":
    unittest.main(verbosity=2)
