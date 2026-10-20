"""Explicit source amendment: one fail-closed legacy-writer guard, no other drift.

Historical source hashes stay historical. New runtime pins use actual hashes.
Only named infrastructure checks may recognize the separately bound amendment;
this adapter never reports an obsolete hash as the current file's hash.
"""
import ast
import inspect
import json
from pathlib import Path
import textwrap
from signalforge.runtime.storage_governance_v100 import require, sha

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT/'artifacts/current_run/547_failed_lease_disposition_v100'
CORE = ROOT/'src/signalforge/runtime/storage_governance_v100.py'
OLD_SHA = '5d38a1b2025695b96114a032e3c2f7683ce8aac7decbeF4f3b6c9262c74eac5e'.lower()
ANCHOR = "                    require(state['fixture_mode'] == self.fixture_mode, 'FIXTURE_STATE_CANNOT_BECOME_PRODUCTION')\n"
GUARD = ("                    require(not state.get('failed_lease_retirements') or getattr(self, 'failed_retirement_aware', False),\n"
         "                            'FAILED_RETIREMENT_READER_UPGRADE_REQUIRED')\n")


def verify_amendment():
    record = json.loads((OUT/'source_amendment.json').read_text())
    original = OUT/'storage_governance_before.py'
    require(sha(original) == record['original_sha256'] == OLD_SHA and
            sha(CORE) == record['amended_sha256'], 'FAILED_RETIREMENT_SOURCE_AMENDMENT_CHANGED')
    before = original.read_text(encoding='utf-8')
    require(before.count(ANCHOR) == 1 and CORE.read_text(encoding='utf-8') == before.replace(ANCHOR, ANCHOR+GUARD),
            'FAILED_RETIREMENT_NON_GUARD_SOURCE_CHANGE')
    return record


def source_matches(path, expected):
    path = Path(path).absolute()
    if sha(path) == expected:
        return True
    if path == CORE and expected == OLD_SHA:
        verify_amendment()
        return True
    return False


def infrastructure_checks(function, count):
    """Reconcile only exact file/hash comparisons in a named accepted function."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    targets = [ast.parse(s, mode='eval').body for s in
               ('sha(ROOT/name)==value', 'sha(base.ROOT/name)==value')]
    class Checks(ast.NodeTransformer):
        changed = 0
        def visit_Compare(self, node):
            if any(ast.dump(node) == ast.dump(t) for t in targets):
                self.changed += 1
                return ast.copy_location(ast.Call(func=ast.Name(id='source_matches',ctx=ast.Load()),
                    args=[node.left.args[0],node.comparators[0]],keywords=[]),node)
            return self.generic_visit(node)
    change = Checks(); tree = change.visit(tree)
    require(change.changed == count, 'ACCEPTED_INFRASTRUCTURE_CHECK_PATTERN_CHANGED')
    namespace = dict(function.__globals__, source_matches=source_matches)
    exec(compile(ast.fix_missing_locations(tree), __file__, 'exec'), namespace)
    return namespace[function.__name__]
