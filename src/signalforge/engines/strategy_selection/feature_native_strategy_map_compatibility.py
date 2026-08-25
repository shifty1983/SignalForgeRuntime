from __future__ import annotations

"""Compatibility and granular-contract materialization for the canonical
concrete-strategy eligibility engine.

B4P v1.0.4 keeps the already-resolved legacy evaluator/registry bridge from
v1.0.1 and the strategy-keyed registry resolution from v1.0.3, then fixes
criterion-helper parameter lineage. Constant-driven comprehensions are expanded
with bound loop targets, and safe scalar coercions preserve constant domain /
feature-key values as they flow through helpers such as ``_clean_text`` into
``_feature(row, domain, feature_key)``.  It still does not treat a whole ``feature_context`` parameter as proof of
an executable granular contract.  Instead, it statically follows reads from
that context through the selected evaluator, same-module helpers, aliases,
strategy-specific registry entries, and constant-driven loops.  Only leaf
feature paths may satisfy execution readiness.

The module is deliberately fail closed:
* identity/join fields are context only;
* data-quality/data-gate fields are gates, not strategy predicates;
* undecomposed regime/asset/option summary states cannot satisfy the granular
  contract;
* unresolved dynamic feature keys block execution readiness;
* zero materialized granular features block execution readiness.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import ast
import importlib
import inspect
import math
import re
import textwrap
from typing import Any, Callable

MAP_MODULE = "signalforge.engines.strategy_selection.feature_native_strategy_maps"

CONCRETE_STRATEGIES: tuple[str, ...] = (
    "long_call",
    "long_put",
    "bull_call_debit_spread",
    "bear_put_debit_spread",
    "put_credit_spread",
    "call_credit_spread",
    "iron_condor",
    "iron_butterfly",
    "calendar_spread",
    "diagonal_spread",
)

IDENTITY_FIELDS = {
    "symbol", "underlying", "underlying_symbol", "date", "decision_date",
    "source_date", "quote_date", "sequence", "row_id", "trade_key",
    "strategy", "strategy_family", "strategy_id", "candidate_strategy",
    "contract_id", "option_symbol", "leg_selection_id", "ticker", "root",
}

SUMMARY_STATE_FIELDS = {
    "regime", "regime_state", "asset_behavior", "asset_behavior_state",
    "option_behavior", "option_behavior_state", "market_regime",
    "market_regime_state", "behavior_state",
}

SUMMARY_STATE_PREFIXES = (
    "regime.state", "asset_behavior.state", "option_behavior.state",
    "market_regime.state",
)

DATA_GATE_FIELDS = {
    "point_in_time_valid", "option_features_sufficient", "exact_option_chain_present",
    "data_gate_state", "availability_state", "feature_quality_state",
}

DATA_GATE_PREFIXES = (
    "data_quality.", "availability.", "option_data.exact_option_chain_present",
    "quality.", "provenance.", "control.rich_option_ready",
    "lineage.rich_option_exact_chain_available",
)

NON_ELIGIBILITY_FIELDS = {
    "source", "source_path", "source_file", "artifact", "artifact_path",
    "created_at", "timestamp", "run_id", "version", "schema_version",
    "strategy_name", "family", "family_name", "candidate_id",
}

DERIVED_INTERMEDIATE_FIELDS = {
    "risk_environment",
    "premium_profile",
    "spread_state",
    "gamma_concentration",
    "gamma_concentration_state",
    "momentum_neutrality",
    "volatility_risk_premium_state",
    "front_back_iv_spread",
    "premium_bias",
    "strategy_environment_bias",
}

WHOLE_CONTEXT_PARAMETERS = {
    "feature_context", "context", "features", "feature_map", "feature_row",
    "alignment", "alignment_row", "alignment_source", "row", "record", "source",
    "snapshot", "feature_snapshot", "feature_bundle", "feature_inputs",
}

STRATEGY_PARAMETERS = {
    "strategy", "strategy_family", "strategy_id", "candidate_strategy",
}

_STATUS_KEYS = (
    "eligibility_state", "eligibility_status", "status", "strategy_status",
    "strategy_family_status", "map_status", "state",
)
_SCORE_KEYS = ("map_score", "score", "strategy_score", "eligibility_score", "support_score")
_REASON_KEYS = ("reason_codes", "reasons", "reason", "blocked_reasons")
_MATCH_KEYS = ("matched_predicates", "matched_rules", "support_evidence", "supports")
_FAIL_KEYS = ("failed_predicates", "failed_rules", "blocking_evidence", "failures")
_HOLDING_KEYS = ("allowed_holding_period_days", "holding_period_days", "holding_periods", "horizons")
_CONSTRUCTION_KEYS = ("construction_requirements", "construction", "structure_requirements", "requirements")


class LegacyMapBridgeError(RuntimeError):
    pass


@dataclass(frozen=True)
class EvaluatorCandidate:
    function_name: str
    mode: str
    score: int
    family_literal_coverage: int
    required_parameters: tuple[str, ...]
    optional_parameters: tuple[str, ...]
    strategy_parameter: str | None
    context_parameter: str | None


@dataclass(frozen=True)
class FeatureAccess:
    strategy: str
    feature_path: str
    source_function: str
    source_line: int
    access_kind: str
    role: str
    derived_via: tuple[str, ...] = ()


@dataclass(frozen=True)
class StrategyFeatureContract:
    strategy: str
    required_granular_features: tuple[str, ...]
    identity_paths: tuple[str, ...]
    summary_state_paths: tuple[str, ...]
    data_gate_paths: tuple[str, ...]
    non_eligibility_paths: tuple[str, ...]
    unresolved_dynamic_accesses: tuple[str, ...]
    derived_intermediates: tuple[str, ...]
    feature_accesses: tuple[FeatureAccess, ...]


@dataclass(frozen=True)
class BridgeResolution:
    mode: str
    evaluator_name: str | None
    strategy_parameter: str | None
    context_parameter: str | None
    registry_name: str | None
    holding_period_callable: str | None
    evaluator_score: int
    family_literal_coverage: int
    required_granular_features: tuple[str, ...]
    derived_intermediates: tuple[str, ...]
    unresolved_intermediates: tuple[str, ...]
    summary_state_inputs: tuple[str, ...]
    identity_inputs: tuple[str, ...]
    ambiguous: bool
    diagnostics: tuple[str, ...]
    strategy_contracts: tuple[StrategyFeatureContract, ...] = ()
    unresolved_dynamic_feature_accesses: tuple[str, ...] = ()


@dataclass
class _Origin:
    kind: str
    path: str = ""
    value: Any = None
    derived_via: tuple[str, ...] = ()

    def child(self, key: str) -> "_Origin":
        path = f"{self.path}.{key}" if self.path else key
        return _Origin(self.kind, path=path, derived_via=self.derived_via)


@dataclass
class _TraceState:
    module: Any
    source_text: str
    function_nodes: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
    strategy: str
    accesses: list[FeatureAccess] = field(default_factory=list)
    unresolved: set[str] = field(default_factory=set)
    derived: set[str] = field(default_factory=set)
    call_stack: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# General bridge discovery retained from v1.0.1
# ---------------------------------------------------------------------------

def _module(module: Any | None = None) -> Any:
    return module if module is not None else importlib.import_module(MAP_MODULE)


def _source(fn: Callable[..., Any]) -> str:
    try:
        return textwrap.dedent(inspect.getsource(fn))
    except Exception:
        return ""


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _family_literal_coverage(text: str) -> int:
    return sum(1 for family in CONCRETE_STRATEGIES if family in text)


def _function_return_shape(fn: Callable[..., Any]) -> tuple[bool, bool]:
    text = _source(fn)
    if not text:
        return False, False
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False, False
    has_mapping = False
    keys: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            has_mapping = True
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    keys.add(key.value)
    return has_mapping, set(CONCRETE_STRATEGIES).issubset(keys)


def _signature_fields(fn: Callable[..., Any]) -> tuple[list[str], list[str], str | None, str | None]:
    required: list[str] = []
    optional: list[str] = []
    strategy_parameter = None
    context_parameter = None
    try:
        parameters = inspect.signature(fn).parameters.items()
    except (TypeError, ValueError):
        return required, optional, strategy_parameter, context_parameter
    for name, p in parameters:
        if name in {"self", "cls"} or p.kind in {inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD}:
            continue
        if name in STRATEGY_PARAMETERS:
            strategy_parameter = strategy_parameter or name
        if name in WHOLE_CONTEXT_PARAMETERS:
            context_parameter = context_parameter or name
        if p.default is inspect._empty:
            required.append(name)
        else:
            optional.append(name)
    return required, optional, strategy_parameter, context_parameter


def _evaluator_candidates(module: Any) -> list[EvaluatorCandidate]:
    out: list[EvaluatorCandidate] = []
    for name, value in vars(module).items():
        if not callable(value) or getattr(value, "__module__", None) != module.__name__:
            continue
        text = _source(value)
        coverage = _family_literal_coverage(text)
        required, optional, strategy_parameter, context_parameter = _signature_fields(value)
        has_mapping_return, family_keyed_return = _function_return_shape(value)
        n = _normalize(name)
        score = 0
        if any(token in n for token in ("concretestrategy", "strategymap", "featuremap")):
            score += 500
        if any(token in n for token in ("evaluate", "build", "score", "map", "eligib", "candidate")):
            score += 250
        score += coverage * 50
        if strategy_parameter:
            score += 450
        if context_parameter:
            score += 300
        if family_keyed_return:
            score += 800
        elif has_mapping_return:
            score += 100
        if coverage == 0 and not strategy_parameter and not context_parameter:
            continue
        mode = "single_strategy_evaluator" if strategy_parameter else "all_strategy_evaluator"
        out.append(EvaluatorCandidate(
            function_name=name,
            mode=mode,
            score=score,
            family_literal_coverage=coverage,
            required_parameters=tuple(required),
            optional_parameters=tuple(optional),
            strategy_parameter=strategy_parameter,
            context_parameter=context_parameter,
        ))
    out.sort(key=lambda row: (-row.score, row.function_name))
    return out


def _registry_candidates(module: Any) -> list[tuple[str, Mapping[str, Any], int]]:
    rows: list[tuple[str, Mapping[str, Any], int]] = []
    target = set(CONCRETE_STRATEGIES)
    for name, value in vars(module).items():
        if name.startswith("__") or not isinstance(value, Mapping):
            continue
        keys = {str(k) for k in value.keys()}
        coverage = len(target & keys)
        if coverage:
            rows.append((name, value, coverage))
    rows.sort(key=lambda row: (-row[2], row[0]))
    return rows


def _holding_callable(module: Any) -> str | None:
    candidates: list[tuple[int, str]] = []
    for name, value in vars(module).items():
        if not callable(value) or getattr(value, "__module__", None) != module.__name__:
            continue
        n = _normalize(name)
        score = 0
        if "holding" in n:
            score += 400
        if "period" in n or "horizon" in n:
            score += 300
        if "concrete" in n and "strategy" in n:
            score += 200
        if score:
            candidates.append((score, name))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return candidates[0][1] if candidates else None


def _helper_candidates(module: Any, field_name: str) -> list[tuple[int, str, Callable[..., Any]]]:
    f = _normalize(field_name)
    rows: list[tuple[int, str, Callable[..., Any]]] = []
    for name, value in vars(module).items():
        if not callable(value) or getattr(value, "__module__", None) != module.__name__:
            continue
        n = _normalize(name)
        score = 0
        if n == f:
            score += 1000
        for prefix in ("derive", "build", "compute", "classify", "resolve", "get"):
            if n == prefix + f:
                score += 950
        if f in n:
            score += 500
        if score:
            rows.append((score, name, value))
    rows.sort(key=lambda row: (-row[0], row[1]))
    return rows


def _flatten(mapping: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, list[str]]]:
    exact: dict[str, Any] = {}
    leaves: dict[str, list[str]] = {}

    def visit(value: Any, prefix: str) -> None:
        if isinstance(value, Mapping):
            for key, child in value.items():
                key = str(key)
                path = f"{prefix}.{key}" if prefix else key
                visit(child, path)
            return
        exact[prefix] = value
        leaf = prefix.split(".")[-1]
        leaves.setdefault(leaf, []).append(prefix)

    visit(mapping, "")
    return exact, leaves


def _lookup(context: Mapping[str, Any], name: str) -> tuple[bool, Any, str | None]:
    if name in context:
        return True, context[name], name
    exact, leaves = _flatten(context)
    if name in exact:
        return True, exact[name], name
    dotted = name.replace("__", ".")
    if dotted in exact:
        return True, exact[dotted], dotted
    paths = leaves.get(name, [])
    if len(paths) == 1:
        return True, exact[paths[0]], paths[0]
    return False, None, None


def _lookup_path(context: Mapping[str, Any], path: str) -> tuple[bool, Any]:
    if path in context:
        return True, context[path]
    current: Any = context
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


# ---------------------------------------------------------------------------
# Static leaf-feature materializer
# ---------------------------------------------------------------------------

def _safe_module_source(module: Any) -> str:
    source_file = getattr(module, "__file__", None)
    if not source_file:
        return ""
    try:
        return open(source_file, "r", encoding="utf-8").read()
    except OSError:
        return ""


def _function_nodes(source_text: str) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return {}
    out: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = node
    return out


def _const_origin(value: Any) -> _Origin:
    return _Origin("const", value=value)


def _unknown_origin() -> _Origin:
    return _Origin("unknown")


def _origin_value(origin: _Origin) -> Any:
    return origin.value if origin.kind == "const" else None


def _literal(node: ast.AST, env: dict[str, _Origin], module: Any, strategy: str) -> tuple[bool, Any]:
    origin = _eval_expr(node, env, None, module, strategy, collect=False)
    if origin.kind == "const":
        return True, origin.value
    if origin.kind == "strategy":
        return True, strategy
    return False, None


def _module_constant(module: Any, name: str) -> _Origin:
    if not hasattr(module, name):
        return _unknown_origin()
    value = getattr(module, name)
    if isinstance(value, (str, int, float, bool, type(None), tuple, list, set, frozenset, Mapping)):
        return _const_origin(value)
    if callable(value) and getattr(value, "__module__", None) == module.__name__:
        return _Origin("callable", value=name)
    return _unknown_origin()


def _classify_path(path: str) -> str:
    path = path.strip(".")
    leaf = path.split(".")[-1] if path else ""
    root = path.split(".")[0] if path else ""
    if leaf in IDENTITY_FIELDS or root in IDENTITY_FIELDS:
        return "identity"
    if leaf in DATA_GATE_FIELDS or any(path.startswith(prefix) for prefix in DATA_GATE_PREFIXES):
        return "data_gate"
    if path in SUMMARY_STATE_FIELDS or leaf in {"regime_state", "asset_behavior_state", "option_behavior_state", "market_regime_state", "behavior_state"} or path in SUMMARY_STATE_PREFIXES:
        return "summary_state"
    if leaf in NON_ELIGIBILITY_FIELDS or root in NON_ELIGIBILITY_FIELDS:
        return "non_eligibility"
    return "granular"


def _record_access(state: _TraceState | None, origin: _Origin, node: ast.AST, access_kind: str, role: str) -> None:
    if state is None or origin.kind != "context" or not origin.path:
        return
    state.accesses.append(FeatureAccess(
        strategy=state.strategy,
        feature_path=origin.path,
        source_function=state.call_stack[-1] if state.call_stack else "<module>",
        source_line=int(getattr(node, "lineno", 0) or 0),
        access_kind=access_kind,
        role=role,
        derived_via=origin.derived_via,
    ))


def _resolve_subscript_value(base: _Origin, key: _Origin, state: _TraceState | None, node: ast.AST, role: str) -> _Origin:
    if base.kind == "context":
        if key.kind == "const" and isinstance(key.value, (str, int)):
            out = base.child(str(key.value))
            _record_access(state, out, node, "subscript", role)
            return out
        if state is not None:
            state.unresolved.add(f"dynamic_context_subscript:{state.call_stack[-1] if state.call_stack else '<module>'}:{getattr(node, 'lineno', 0)}")
        return _unknown_origin()
    if base.kind == "const" and key.kind in {"const", "strategy"}:
        key_value = key.value if key.kind == "const" else (state.strategy if state else None)
        try:
            if isinstance(base.value, Mapping):
                return _const_origin(base.value[key_value])
            if isinstance(base.value, (list, tuple)) and isinstance(key_value, int):
                return _const_origin(base.value[key_value])
        except Exception:
            return _unknown_origin()
    return _unknown_origin()


def _eval_expr(
    node: ast.AST | None,
    env: dict[str, _Origin],
    state: _TraceState | None,
    module: Any,
    strategy: str,
    *,
    collect: bool = True,
    role: str = "value",
) -> _Origin:
    if node is None:
        return _const_origin(None)
    if isinstance(node, ast.Constant):
        return _const_origin(node.value)
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        if node.id in STRATEGY_PARAMETERS:
            return _Origin("strategy", value=strategy)
        return _module_constant(module, node.id)
    if isinstance(node, ast.Attribute):
        base = _eval_expr(node.value, env, state, module, strategy, collect=collect, role=role)
        if base.kind == "context":
            out = base.child(node.attr)
            if collect:
                _record_access(state, out, node, "attribute", role)
            return out
        if base.kind == "const":
            try:
                return _const_origin(getattr(base.value, node.attr))
            except Exception:
                return _unknown_origin()
        return _unknown_origin()
    if isinstance(node, ast.Subscript):
        base = _eval_expr(node.value, env, state, module, strategy, collect=collect, role=role)
        key = _eval_expr(node.slice, env, state, module, strategy, collect=False, role=role)
        return _resolve_subscript_value(base, key, state if collect else None, node, role)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        values = [_eval_expr(elt, env, state, module, strategy, collect=collect, role=role) for elt in node.elts]
        if all(v.kind == "const" for v in values):
            seq = [v.value for v in values]
            if isinstance(node, ast.Tuple):
                return _const_origin(tuple(seq))
            if isinstance(node, ast.Set):
                try:
                    return _const_origin(set(seq))
                except Exception:
                    return _unknown_origin()
            return _const_origin(seq)
        return _Origin("sequence", value=values)
    if isinstance(node, ast.Dict):
        result: dict[Any, Any] = {}
        for key_node, value_node in zip(node.keys, node.values):
            if key_node is None:
                return _unknown_origin()
            key = _eval_expr(key_node, env, state, module, strategy, collect=False)
            value = _eval_expr(value_node, env, state, module, strategy, collect=collect, role=role)
            if key.kind != "const" or value.kind != "const":
                return _unknown_origin()
            result[key.value] = value.value
        return _const_origin(result)
    if isinstance(node, ast.IfExp):
        truth = _strategy_truth(node.test, env, module, strategy)
        _eval_expr(node.test, env, state, module, strategy, collect=collect, role="predicate")
        if truth is True:
            return _eval_expr(node.body, env, state, module, strategy, collect=collect, role=role)
        if truth is False:
            return _eval_expr(node.orelse, env, state, module, strategy, collect=collect, role=role)
        left = _eval_expr(node.body, env, state, module, strategy, collect=collect, role=role)
        right = _eval_expr(node.orelse, env, state, module, strategy, collect=collect, role=role)
        if left.kind == right.kind == "const" and left.value == right.value:
            return left
        return _unknown_origin()
    if isinstance(node, ast.BoolOp):
        for value in node.values:
            _eval_expr(value, env, state, module, strategy, collect=collect, role="predicate")
        return _unknown_origin()
    if isinstance(node, ast.Compare):
        _eval_expr(node.left, env, state, module, strategy, collect=collect, role="predicate")
        for comparator in node.comparators:
            _eval_expr(comparator, env, state, module, strategy, collect=collect, role="predicate")
        truth = _strategy_truth(node, env, module, strategy)
        return _const_origin(truth) if truth is not None else _unknown_origin()
    if isinstance(node, ast.UnaryOp):
        _eval_expr(node.operand, env, state, module, strategy, collect=collect, role=role)
        return _unknown_origin()
    if isinstance(node, ast.BinOp):
        left = _eval_expr(node.left, env, state, module, strategy, collect=collect, role=role)
        right = _eval_expr(node.right, env, state, module, strategy, collect=collect, role=role)
        if left.kind == "const" and right.kind == "const":
            try:
                return _const_origin(eval(compile(ast.Expression(node), "<b4p-static>", "eval"), {}, {}))
            except Exception:
                pass
        return _unknown_origin()
    if isinstance(node, ast.Call):
        # mapping.get(key[, default])
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            base = _eval_expr(node.func.value, env, state, module, strategy, collect=collect, role=role)
            key = _eval_expr(node.args[0], env, state, module, strategy, collect=False) if node.args else _unknown_origin()
            if base.kind == "context":
                if key.kind == "const" and isinstance(key.value, (str, int)):
                    out = base.child(str(key.value))
                    if collect:
                        _record_access(state, out, node, "get", role)
                    return out
                if state is not None and collect:
                    state.unresolved.add(f"dynamic_context_get:{state.call_stack[-1] if state.call_stack else '<module>'}:{getattr(node, 'lineno', 0)}")
                return _unknown_origin()
            if base.kind == "const" and isinstance(base.value, Mapping) and key.kind in {"const", "strategy"}:
                # B4P v1.0.3: registry lookups such as STRATEGY_MAPS.get(strategy)
                # are deterministic for the per-strategy symbolic slice.  v1.0.2
                # handled strategy-origin keys for subscripts but not Mapping.get(),
                # which caused the registry entry to become unknown and every later
                # ``feature_context.get(_feature)`` loop key to be reported dynamic.
                key_value = key.value if key.kind == "const" else strategy
                default = None
                if len(node.args) >= 2:
                    d = _eval_expr(node.args[1], env, state, module, strategy, collect=False)
                    default = d.value if d.kind == "const" else None
                return _const_origin(base.value.get(key_value, default))
        # Safe constant method evaluation used by registry-driven feature paths
        # such as ``root, leaf = path.split(".", 1)``.
        if isinstance(node.func, ast.Attribute):
            base_const = _eval_expr(node.func.value, env, state, module, strategy, collect=False)
            safe_methods = {"split", "rsplit", "replace", "lower", "upper", "strip", "lstrip", "rstrip", "startswith", "endswith", "items", "keys", "values"}
            if base_const.kind == "const" and node.func.attr in safe_methods:
                arg_values = []
                kw_values = {}
                ok = True
                for arg in node.args:
                    value = _eval_expr(arg, env, state, module, strategy, collect=False)
                    if value.kind != "const":
                        ok = False
                        break
                    arg_values.append(value.value)
                if ok:
                    for kw in node.keywords:
                        if kw.arg is None:
                            ok = False
                            break
                        value = _eval_expr(kw.value, env, state, module, strategy, collect=False)
                        if value.kind != "const":
                            ok = False
                            break
                        kw_values[kw.arg] = value.value
                if ok:
                    try:
                        result = getattr(base_const.value, node.func.attr)(*arg_values, **kw_values)
                        if node.func.attr in {"items", "keys", "values"}:
                            result = list(result)
                        return _const_origin(result)
                    except Exception:
                        pass
        # Safe scalar builtins.  These are important for helper chains such as
        # ``_clean_text(criterion.get("domain"))`` where ``_clean_text`` wraps
        # the constant in ``str(...).strip()``.  Losing that constant makes the
        # later ``_feature(row, domain, feature_key)`` access look dynamic.
        if isinstance(node.func, ast.Name) and node.func.id in {"str", "int", "float", "bool", "len"}:
            if len(node.args) == 1 and not node.keywords:
                arg = _eval_expr(node.args[0], env, state, module, strategy, collect=collect, role=role)
                if arg.kind == "const":
                    try:
                        fn = {"str": str, "int": int, "float": float, "bool": bool, "len": len}[node.func.id]
                        return _const_origin(fn(arg.value))
                    except Exception:
                        return _unknown_origin()

        # getattr(const, const)
        if isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) >= 2:
            base = _eval_expr(node.args[0], env, state, module, strategy, collect=False)
            name = _eval_expr(node.args[1], env, state, module, strategy, collect=False)
            if base.kind == "const" and name.kind == "const":
                try:
                    return _const_origin(getattr(base.value, str(name.value)))
                except Exception:
                    return _unknown_origin()
        # Same-module helper call.
        helper_name: str | None = None
        if isinstance(node.func, ast.Name):
            helper_name = node.func.id
        if helper_name and state is not None and helper_name in state.function_nodes:
            arg_origins = [_eval_expr(arg, env, state, module, strategy, collect=collect, role=role) for arg in node.args]
            kw_origins = {
                kw.arg: _eval_expr(kw.value, env, state, module, strategy, collect=collect, role=role)
                for kw in node.keywords if kw.arg is not None
            }
            return _trace_helper_call(state, helper_name, arg_origins, kw_origins)
        # Calls through a callable resolved from a registry/global.
        callee = _eval_expr(node.func, env, state, module, strategy, collect=False)
        if callee.kind == "callable" and state is not None and str(callee.value) in state.function_nodes:
            arg_origins = [_eval_expr(arg, env, state, module, strategy, collect=collect, role=role) for arg in node.args]
            kw_origins = {
                kw.arg: _eval_expr(kw.value, env, state, module, strategy, collect=collect, role=role)
                for kw in node.keywords if kw.arg is not None
            }
            return _trace_helper_call(state, str(callee.value), arg_origins, kw_origins)
        # Generic call: still inspect arguments for feature reads.
        _eval_expr(node.func, env, state, module, strategy, collect=False)
        for arg in node.args:
            _eval_expr(arg, env, state, module, strategy, collect=collect, role=role)
        for kw in node.keywords:
            _eval_expr(kw.value, env, state, module, strategy, collect=collect, role=role)
        return _unknown_origin()
    if isinstance(node, ast.Lambda):
        return _unknown_origin()
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
        # B4P v1.0.4: expand constant-driven comprehensions while binding each
        # generator target.  The production map evaluator scores declarative
        # criterion dictionaries through helper calls.  Without target binding,
        # ``criterion.get("domain")`` / ``criterion.get("feature_key")`` become
        # unknown and the nested ``_feature`` context reads are falsely reported
        # as dynamic.
        results: list[_Origin] = []

        def walk_generator(index: int, comp_env: dict[str, _Origin]) -> None:
            if index >= len(node.generators):
                if isinstance(node, ast.DictComp):
                    key_origin = _eval_expr(node.key, comp_env, state, module, strategy, collect=collect, role=role)
                    value_origin = _eval_expr(node.value, comp_env, state, module, strategy, collect=collect, role=role)
                    if key_origin.kind == "const" and value_origin.kind == "const":
                        results.append(_const_origin((key_origin.value, value_origin.value)))
                    else:
                        results.append(_unknown_origin())
                else:
                    results.append(_eval_expr(node.elt, comp_env, state, module, strategy, collect=collect, role=role))
                return

            generator = node.generators[index]
            iterable = _eval_expr(generator.iter, comp_env, state, module, strategy, collect=collect, role="loop_source")
            items = _iter_const(iterable)
            if items is None or len(items) > 256:
                child_env = dict(comp_env)
                _assign_target(generator.target, _unknown_origin(), child_env)
                for cond in generator.ifs:
                    _eval_expr(cond, child_env, state, module, strategy, collect=collect, role="predicate")
                walk_generator(index + 1, child_env)
                return

            for item in items:
                child_env = dict(comp_env)
                _assign_target(generator.target, item, child_env)
                include = True
                for cond in generator.ifs:
                    _eval_expr(cond, child_env, state, module, strategy, collect=collect, role="predicate")
                    truth = _strategy_truth(cond, child_env, module, strategy)
                    if truth is False:
                        include = False
                        break
                if include:
                    walk_generator(index + 1, child_env)

        walk_generator(0, dict(env))
        if isinstance(node, ast.DictComp):
            if results and all(r.kind == "const" and isinstance(r.value, tuple) and len(r.value) == 2 for r in results):
                try:
                    return _const_origin(dict(r.value for r in results))
                except Exception:
                    return _unknown_origin()
            return _unknown_origin()
        if results and all(r.kind == "const" for r in results):
            values = [r.value for r in results]
            if isinstance(node, ast.SetComp):
                try:
                    return _const_origin(set(values))
                except Exception:
                    return _unknown_origin()
            return _const_origin(values)
        return _Origin("sequence", value=results) if results else _unknown_origin()
    return _unknown_origin()


def _assign_target(target: ast.AST, origin: _Origin, env: dict[str, _Origin]) -> None:
    if isinstance(target, ast.Name):
        env[target.id] = origin
    elif isinstance(target, (ast.Tuple, ast.List)) and origin.kind == "sequence" and isinstance(origin.value, list):
        for target_item, child in zip(target.elts, origin.value):
            _assign_target(target_item, child if isinstance(child, _Origin) else _unknown_origin(), env)
    elif isinstance(target, (ast.Tuple, ast.List)) and origin.kind == "const" and isinstance(origin.value, (tuple, list)):
        for target_item, child in zip(target.elts, origin.value):
            _assign_target(target_item, _const_origin(child), env)


def _strategy_truth(node: ast.AST, env: dict[str, _Origin], module: Any, strategy: str) -> bool | None:
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        left = _eval_expr(node.left, env, None, module, strategy, collect=False)
        right = _eval_expr(node.comparators[0], env, None, module, strategy, collect=False)
        left_value = strategy if left.kind == "strategy" else _origin_value(left)
        right_value = strategy if right.kind == "strategy" else _origin_value(right)
        if left.kind not in {"strategy", "const"} or right.kind not in {"strategy", "const"}:
            return None
        op = node.ops[0]
        try:
            if isinstance(op, ast.Eq):
                return left_value == right_value
            if isinstance(op, ast.NotEq):
                return left_value != right_value
            if isinstance(op, ast.In):
                return left_value in right_value
            if isinstance(op, ast.NotIn):
                return left_value not in right_value
            if isinstance(op, ast.Is):
                return left_value is right_value
            if isinstance(op, ast.IsNot):
                return left_value is not right_value
        except Exception:
            return None
    if isinstance(node, ast.BoolOp):
        truths = [_strategy_truth(value, env, module, strategy) for value in node.values]
        if isinstance(node.op, ast.And):
            if False in truths:
                return False
            if all(value is True for value in truths):
                return True
        if isinstance(node.op, ast.Or):
            if True in truths:
                return True
            if all(value is False for value in truths):
                return False
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        truth = _strategy_truth(node.operand, env, module, strategy)
        return None if truth is None else not truth
    return None


def _iter_const(origin: _Origin) -> list[_Origin] | None:
    if origin.kind == "const" and isinstance(origin.value, Mapping):
        return [_const_origin(k) for k in origin.value.keys()]
    if origin.kind == "const" and isinstance(origin.value, (list, tuple, set, frozenset, range)):
        return [_const_origin(v) for v in origin.value]
    if origin.kind == "sequence" and isinstance(origin.value, list):
        return [v if isinstance(v, _Origin) else _const_origin(v) for v in origin.value]
    return None


def _trace_statements(state: _TraceState, statements: list[ast.stmt], env: dict[str, _Origin]) -> list[_Origin]:
    returns: list[_Origin] = []
    module = state.module
    strategy = state.strategy
    for stmt in statements:
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            value_node = stmt.value
            origin = _eval_expr(value_node, env, state, module, strategy, role="assignment")
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for target in targets:
                _assign_target(target, origin, env)
        elif isinstance(stmt, ast.AugAssign):
            _eval_expr(stmt.value, env, state, module, strategy, role="score")
            _eval_expr(stmt.target, env, state, module, strategy, role="score")
        elif isinstance(stmt, ast.Expr):
            _eval_expr(stmt.value, env, state, module, strategy, role="expression")
        elif isinstance(stmt, ast.Return):
            returns.append(_eval_expr(stmt.value, env, state, module, strategy, role="output"))
        elif isinstance(stmt, ast.If):
            _eval_expr(stmt.test, env, state, module, strategy, role="predicate")
            truth = _strategy_truth(stmt.test, env, module, strategy)
            if truth is True:
                returns.extend(_trace_statements(state, stmt.body, dict(env)))
            elif truth is False:
                returns.extend(_trace_statements(state, stmt.orelse, dict(env)))
            else:
                returns.extend(_trace_statements(state, stmt.body, dict(env)))
                returns.extend(_trace_statements(state, stmt.orelse, dict(env)))
        elif isinstance(stmt, (ast.For, ast.AsyncFor)):
            iterable = _eval_expr(stmt.iter, env, state, module, strategy, role="loop_source")
            items = _iter_const(iterable)
            if items is not None and len(items) <= 256:
                selected_items = items
                # When an all-strategy evaluator loops over the concrete
                # strategy registry, slice the loop to the requested strategy
                # so each contract remains family-specific rather than a union
                # of all ten branches.
                if isinstance(stmt.target, ast.Name) and stmt.target.id in STRATEGY_PARAMETERS:
                    matched = [item for item in items if item.kind == "const" and item.value == state.strategy]
                    if matched:
                        selected_items = matched
                elif isinstance(stmt.target, (ast.Tuple, ast.List)) and stmt.target.elts:
                    first = stmt.target.elts[0]
                    if isinstance(first, ast.Name) and first.id in STRATEGY_PARAMETERS:
                        matched = []
                        for item in items:
                            if item.kind == "const" and isinstance(item.value, (tuple, list)) and item.value and item.value[0] == state.strategy:
                                matched.append(item)
                        if matched:
                            selected_items = matched
                for item in selected_items:
                    child_env = dict(env)
                    _assign_target(stmt.target, item, child_env)
                    returns.extend(_trace_statements(state, stmt.body, child_env))
            else:
                child_env = dict(env)
                _assign_target(stmt.target, _unknown_origin(), child_env)
                returns.extend(_trace_statements(state, stmt.body, child_env))
            returns.extend(_trace_statements(state, stmt.orelse, dict(env)))
        elif isinstance(stmt, ast.While):
            _eval_expr(stmt.test, env, state, module, strategy, role="predicate")
            returns.extend(_trace_statements(state, stmt.body, dict(env)))
            returns.extend(_trace_statements(state, stmt.orelse, dict(env)))
        elif isinstance(stmt, ast.Try):
            returns.extend(_trace_statements(state, stmt.body, dict(env)))
            for handler in stmt.handlers:
                returns.extend(_trace_statements(state, handler.body, dict(env)))
            returns.extend(_trace_statements(state, stmt.orelse, dict(env)))
            returns.extend(_trace_statements(state, stmt.finalbody, dict(env)))
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                _eval_expr(item.context_expr, env, state, module, strategy, role="context_manager")
            returns.extend(_trace_statements(state, stmt.body, dict(env)))
        elif isinstance(stmt, ast.Assert):
            _eval_expr(stmt.test, env, state, module, strategy, role="predicate")
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom, ast.Pass, ast.Break, ast.Continue)):
            continue
        else:
            for child in ast.iter_child_nodes(stmt):
                if isinstance(child, ast.expr):
                    _eval_expr(child, env, state, module, strategy, role="expression")
    return returns


def _trace_helper_call(
    state: _TraceState,
    function_name: str,
    positional: list[_Origin],
    keywords: dict[str, _Origin],
) -> _Origin:
    if function_name in state.call_stack:
        state.unresolved.add(f"recursive_helper:{function_name}")
        return _unknown_origin()
    node = state.function_nodes.get(function_name)
    if node is None:
        return _unknown_origin()
    env: dict[str, _Origin] = {}
    args = list(node.args.posonlyargs) + list(node.args.args)
    defaults = [None] * (len(args) - len(node.args.defaults)) + list(node.args.defaults)
    for index, arg in enumerate(args):
        if index < len(positional):
            env[arg.arg] = positional[index]
        elif arg.arg in keywords:
            env[arg.arg] = keywords[arg.arg]
        elif defaults[index] is not None:
            env[arg.arg] = _eval_expr(defaults[index], {}, state, state.module, state.strategy, collect=False)
        elif arg.arg in STRATEGY_PARAMETERS:
            env[arg.arg] = _Origin("strategy", value=state.strategy)
        else:
            env[arg.arg] = _unknown_origin()
    if node.args.vararg:
        env[node.args.vararg.arg] = _Origin("sequence", value=positional[len(args):])
    old_stack = list(state.call_stack)
    state.call_stack.append(function_name)
    # Record meaningful derived helper names, not generic coercion helpers.
    normalized = _normalize(function_name)
    if any(token in normalized for token in ("derive", "classify", "compute", "resolve", "profile", "environment", "state")):
        state.derived.add(function_name)
    returns = _trace_statements(state, node.body, env)
    state.call_stack = old_stack
    concrete_returns = [r for r in returns if r.kind in {"context", "const", "strategy", "callable", "sequence"}]
    if concrete_returns:
        first = concrete_returns[0]
        if all(r.kind == first.kind and r.path == first.path and r.value == first.value for r in concrete_returns[1:]):
            if first.kind == "context":
                return _Origin("context", path=first.path, derived_via=first.derived_via + (function_name,))
            return first
    return _unknown_origin()


def _initial_env_for_function(module: Any, node: ast.FunctionDef | ast.AsyncFunctionDef, strategy: str) -> dict[str, _Origin]:
    env: dict[str, _Origin] = {}
    all_args = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
    for arg in all_args:
        if arg.arg in STRATEGY_PARAMETERS:
            env[arg.arg] = _Origin("strategy", value=strategy)
        elif arg.arg in WHOLE_CONTEXT_PARAMETERS:
            env[arg.arg] = _Origin("context", path="")
        else:
            env[arg.arg] = _unknown_origin()
    return env


def _trace_function_for_strategy(
    module: Any,
    source_text: str,
    function_nodes: dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
    function_name: str,
    strategy: str,
) -> _TraceState:
    state = _TraceState(
        module=module,
        source_text=source_text,
        function_nodes=function_nodes,
        strategy=strategy,
        call_stack=[function_name],
    )
    node = function_nodes.get(function_name)
    if node is None:
        state.unresolved.add(f"missing_function_ast:{function_name}")
        return state
    env = _initial_env_for_function(module, node, strategy)
    _trace_statements(state, node.body, env)
    return state


def _registry_entry_callable_name(module: Any, registry_name: str | None, strategy: str) -> str | None:
    if not registry_name:
        return None
    registry = getattr(module, registry_name, None)
    if not isinstance(registry, Mapping):
        return None
    entry = registry.get(strategy)
    if callable(entry) and getattr(entry, "__module__", None) == module.__name__:
        return getattr(entry, "__name__", None)
    if isinstance(entry, str) and callable(getattr(module, entry, None)):
        return entry
    if isinstance(entry, Mapping):
        callback = entry.get("evaluator") or entry.get("callable") or entry.get("function")
        if callable(callback) and getattr(callback, "__module__", None) == module.__name__:
            return getattr(callback, "__name__", None)
        if isinstance(callback, str) and callable(getattr(module, callback, None)):
            return callback
    return None


def _leaf_minimize(paths: set[str]) -> set[str]:
    clean = {p.strip(".") for p in paths if p and p.strip(".")}
    result: set[str] = set()
    for path in clean:
        if any(other != path and other.startswith(path + ".") for other in clean):
            continue
        result.add(path)
    return result


def materialize_granular_feature_contract(
    module: Any | None = None,
    *,
    evaluator_name: str | None = None,
    registry_name: str | None = None,
) -> tuple[StrategyFeatureContract, ...]:
    module = _module(module)
    source_text = _safe_module_source(module)
    function_nodes = _function_nodes(source_text)
    if evaluator_name is None:
        candidates = _evaluator_candidates(module)
        evaluator_name = candidates[0].function_name if candidates else None
    if registry_name is None:
        registries = _registry_candidates(module)
        registry_name = registries[0][0] if registries and registries[0][2] == len(CONCRETE_STRATEGIES) else None

    contracts: list[StrategyFeatureContract] = []
    for strategy in CONCRETE_STRATEGIES:
        states: list[_TraceState] = []
        if evaluator_name:
            states.append(_trace_function_for_strategy(module, source_text, function_nodes, evaluator_name, strategy))
        registry_callable = _registry_entry_callable_name(module, registry_name, strategy)
        if registry_callable and registry_callable != evaluator_name:
            states.append(_trace_function_for_strategy(module, source_text, function_nodes, registry_callable, strategy))

        accesses: list[FeatureAccess] = []
        unresolved: set[str] = set()
        derived: set[str] = set()
        for state in states:
            accesses.extend(state.accesses)
            unresolved |= state.unresolved
            derived |= state.derived

        all_paths = _leaf_minimize({a.feature_path for a in accesses})
        identity = {p for p in all_paths if _classify_path(p) == "identity"}
        summary = {p for p in all_paths if _classify_path(p) == "summary_state"}
        data_gate = {p for p in all_paths if _classify_path(p) == "data_gate"}
        non_elig = {p for p in all_paths if _classify_path(p) == "non_eligibility"}
        granular = all_paths - identity - summary - data_gate - non_elig

        # Keep only accesses for leaf-minimized paths so parent container reads
        # such as option_features do not become contract fields when a child
        # path such as option_features.iv_rank is observed.
        leaf_accesses = tuple(
            a for a in accesses
            if a.feature_path in all_paths
        )
        contracts.append(StrategyFeatureContract(
            strategy=strategy,
            required_granular_features=tuple(sorted(granular)),
            identity_paths=tuple(sorted(identity)),
            summary_state_paths=tuple(sorted(summary)),
            data_gate_paths=tuple(sorted(data_gate)),
            non_eligibility_paths=tuple(sorted(non_elig)),
            unresolved_dynamic_accesses=tuple(sorted(unresolved)),
            derived_intermediates=tuple(sorted(derived)),
            feature_accesses=leaf_accesses,
        ))
    return tuple(contracts)


# ---------------------------------------------------------------------------
# Bridge resolution with materialized leaf contract
# ---------------------------------------------------------------------------

def resolve_bridge(module: Any | None = None) -> BridgeResolution:
    module = _module(module)
    evaluators = _evaluator_candidates(module)
    registries = _registry_candidates(module)
    diagnostics: list[str] = []

    registry_name = registries[0][0] if registries and registries[0][2] == len(CONCRETE_STRATEGIES) else None
    evaluator: EvaluatorCandidate | None = evaluators[0] if evaluators else None
    ambiguous = False
    if evaluator and len(evaluators) > 1 and evaluators[1].score == evaluator.score:
        ambiguous = True
        diagnostics.append(f"ambiguous_evaluator:{evaluator.function_name}:{evaluators[1].function_name}")
    if evaluator is None:
        diagnostics.append("no_generic_strategy_map_evaluator_found")
    if registry_name is None:
        diagnostics.append("no_single_runtime_registry_contains_all_ten_concrete_strategies")

    strategy_contracts = materialize_granular_feature_contract(
        module,
        evaluator_name=evaluator.function_name if evaluator else None,
        registry_name=registry_name,
    )
    granular = set().union(*(set(c.required_granular_features) for c in strategy_contracts)) if strategy_contracts else set()
    derived = set().union(*(set(c.derived_intermediates) for c in strategy_contracts)) if strategy_contracts else set()
    summary = set().union(*(set(c.summary_state_paths) for c in strategy_contracts)) if strategy_contracts else set()
    identity = set().union(*(set(c.identity_paths) for c in strategy_contracts)) if strategy_contracts else set()
    dynamic = set().union(*(set(c.unresolved_dynamic_accesses) for c in strategy_contracts)) if strategy_contracts else set()

    zero_feature_strategies = [c.strategy for c in strategy_contracts if not c.required_granular_features]
    if zero_feature_strategies:
        diagnostics.append("strategies_without_materialized_granular_features:" + ",".join(zero_feature_strategies))
    if dynamic:
        diagnostics.append("unresolved_dynamic_feature_accesses_present")

    mode = evaluator.mode if evaluator else ("declarative_registry_only" if registry_name else "unresolved")
    return BridgeResolution(
        mode=mode,
        evaluator_name=evaluator.function_name if evaluator else None,
        strategy_parameter=evaluator.strategy_parameter if evaluator else None,
        context_parameter=evaluator.context_parameter if evaluator else None,
        registry_name=registry_name,
        holding_period_callable=_holding_callable(module),
        evaluator_score=evaluator.score if evaluator else 0,
        family_literal_coverage=evaluator.family_literal_coverage if evaluator else 0,
        required_granular_features=tuple(sorted(granular)),
        derived_intermediates=tuple(sorted(derived)),
        unresolved_intermediates=tuple(sorted(dynamic)),
        summary_state_inputs=tuple(sorted(summary)),
        identity_inputs=tuple(sorted(identity)),
        ambiguous=ambiguous,
        diagnostics=tuple(diagnostics),
        strategy_contracts=strategy_contracts,
        unresolved_dynamic_feature_accesses=tuple(sorted(dynamic)),
    )


# ---------------------------------------------------------------------------
# Runtime execution bridge
# ---------------------------------------------------------------------------

def _bind_callable(
    module: Any,
    fn: Callable[..., Any],
    context: Mapping[str, Any],
    *,
    strategy: str | None,
    lineage: list[dict[str, Any]],
    stack: tuple[str, ...] = (),
) -> tuple[dict[str, Any], list[str]]:
    kwargs: dict[str, Any] = {}
    missing: list[str] = []
    try:
        parameters = inspect.signature(fn).parameters.items()
    except (TypeError, ValueError):
        return kwargs, ["uninspectable_callable_signature"]
    for name, p in parameters:
        if name in {"self", "cls"} or p.kind in {inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD}:
            continue
        if name in STRATEGY_PARAMETERS:
            if strategy is not None:
                kwargs[name] = strategy
                lineage.append({"parameter": name, "source": "canonical_strategy_identity", "path": name, "value_type": type(strategy).__name__})
            elif p.default is inspect._empty:
                missing.append(name)
            continue
        if name in WHOLE_CONTEXT_PARAMETERS:
            kwargs[name] = context
            lineage.append({"parameter": name, "source": "whole_granular_feature_context", "path": "*", "value_type": "Mapping"})
            continue
        if name in IDENTITY_FIELDS:
            raise LegacyMapBridgeError(f"identity field {name} cannot be bound as an eligibility predicate")
        present, value, path = _lookup(context, name)
        if present:
            if name in SUMMARY_STATE_FIELDS:
                raise LegacyMapBridgeError(
                    f"summary state {name} is present in caller context but cannot be used as an authoritative eligibility input"
                )
            kwargs[name] = value
            lineage.append({"parameter": name, "source": "granular_feature_context", "path": path, "value_type": type(value).__name__})
            continue
        if name in DERIVED_INTERMEDIATE_FIELDS or name in SUMMARY_STATE_FIELDS:
            helpers = _helper_candidates(module, name)
            helper = helpers[0][2] if helpers else None
            helper_name = helpers[0][1] if helpers else None
            if helper is not None and helper_name not in stack:
                helper_kwargs, helper_missing = _bind_callable(
                    module, helper, context, strategy=strategy, lineage=lineage, stack=stack + (helper_name,)
                )
                if not helper_missing:
                    value = helper(**helper_kwargs)
                    kwargs[name] = value
                    lineage.append({"parameter": name, "source": f"derived_by:{helper_name}", "path": name, "value_type": type(value).__name__})
                    continue
        if p.default is inspect._empty:
            missing.append(name)
    return kwargs, missing


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return list(value)
    return [value]


def _extract_first(mapping: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in mapping and mapping.get(key) is not None:
            return mapping.get(key)
    return None


def normalize_strategy_result(strategy: str, raw: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "strategy": strategy,
        "eligibility_state": "review_required",
        "map_score": None,
        "support_evidence": [],
        "matched_predicates": [],
        "failed_predicates": [],
        "allowed_holding_period_days": [],
        "construction_requirements": {},
        "reason_codes": [],
        "raw_map_result": raw,
    }
    if isinstance(raw, Mapping):
        status = _extract_first(raw, _STATUS_KEYS)
        if status is not None:
            result["eligibility_state"] = str(status)
        score = _extract_first(raw, _SCORE_KEYS)
        if isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(float(score)):
            result["map_score"] = float(score)
        result["reason_codes"] = [str(x) for x in _as_list(_extract_first(raw, _REASON_KEYS))]
        result["matched_predicates"] = [str(x) for x in _as_list(_extract_first(raw, _MATCH_KEYS))]
        result["failed_predicates"] = [str(x) for x in _as_list(_extract_first(raw, _FAIL_KEYS))]
        holding = _extract_first(raw, _HOLDING_KEYS)
        if holding is not None:
            result["allowed_holding_period_days"] = [int(x) for x in _as_list(holding) if isinstance(x, (int, float))]
        construction = _extract_first(raw, _CONSTRUCTION_KEYS)
        if isinstance(construction, Mapping):
            result["construction_requirements"] = dict(construction)
    elif isinstance(raw, bool):
        result["eligibility_state"] = "allowed" if raw else "blocked"
        if not raw:
            result["reason_codes"] = ["legacy_map_boolean_block"]
    elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
        result["eligibility_state"] = "allowed"
        result["map_score"] = float(raw)
    elif isinstance(raw, str):
        result["eligibility_state"] = raw
    return result


def _registry_strategy_value(module: Any, registry_name: str, strategy: str) -> Any:
    registry = getattr(module, registry_name)
    return registry.get(strategy) if isinstance(registry, Mapping) else None


def _call_holding_periods(module: Any, callable_name: str | None, strategy: str, raw: Any) -> list[int]:
    if not callable_name:
        return []
    fn = getattr(module, callable_name, None)
    if not callable(fn):
        return []
    kwargs: dict[str, Any] = {}
    missing: list[str] = []
    try:
        parameters = inspect.signature(fn).parameters.items()
    except (TypeError, ValueError):
        return []
    for name, p in parameters:
        if name in STRATEGY_PARAMETERS:
            kwargs[name] = strategy
        elif name in {"map_result", "strategy_map", "strategy_spec", "spec"}:
            kwargs[name] = raw
        elif p.default is inspect._empty:
            missing.append(name)
    if missing:
        return []
    try:
        value = fn(**kwargs)
    except Exception:
        return []
    return [int(x) for x in _as_list(value) if isinstance(x, (int, float))]


def _strategy_contract(resolution: BridgeResolution, strategy: str) -> StrategyFeatureContract | None:
    for contract in resolution.strategy_contracts:
        if contract.strategy == strategy:
            return contract
    return None


def evaluate_legacy_strategy_map(
    feature_context: Mapping[str, Any],
    strategy: str,
    *,
    module: Any | None = None,
) -> dict[str, Any]:
    if strategy not in CONCRETE_STRATEGIES:
        raise ValueError(f"unsupported concrete strategy: {strategy}")
    module = _module(module)
    resolution = resolve_bridge(module)
    if resolution.ambiguous:
        raise LegacyMapBridgeError("ambiguous legacy strategy-map evaluator")
    if resolution.identity_inputs:
        raise LegacyMapBridgeError("legacy evaluator uses prohibited identity inputs: " + ", ".join(resolution.identity_inputs))
    if resolution.summary_state_inputs:
        raise LegacyMapBridgeError("legacy evaluator reads prohibited summary-state inputs: " + ", ".join(resolution.summary_state_inputs))
    if resolution.unresolved_dynamic_feature_accesses:
        raise LegacyMapBridgeError("legacy evaluator has unresolved dynamic feature accesses: " + ", ".join(resolution.unresolved_dynamic_feature_accesses))
    contract = _strategy_contract(resolution, strategy)
    if contract is None or not contract.required_granular_features:
        raise LegacyMapBridgeError(f"strategy {strategy} has no materialized granular feature contract")

    missing_paths = [path for path in contract.required_granular_features if not _lookup_path(feature_context, path)[0]]
    if missing_paths:
        return {
            "strategy": strategy,
            "eligibility_state": "not_evaluable",
            "map_score": None,
            "support_evidence": [],
            "matched_predicates": [],
            "failed_predicates": [],
            "required_granular_features": list(contract.required_granular_features),
            "missing_required_granular_features": missing_paths,
            "data_gate_state": "feature_input_incomplete",
            "allowed_holding_period_days": [],
            "construction_requirements": {},
            "reason_codes": ["missing_required_granular_features"] + missing_paths,
            "feature_binding_lineage": [],
            "legacy_bridge_mode": resolution.mode,
            "legacy_evaluator": resolution.evaluator_name,
        }

    lineage: list[dict[str, Any]] = [
        {"parameter": "feature_context", "source": "materialized_granular_feature_contract", "path": path, "value_type": type(_lookup_path(feature_context, path)[1]).__name__}
        for path in contract.required_granular_features
    ]
    raw: Any = None
    missing: list[str] = []
    if resolution.evaluator_name:
        fn = getattr(module, resolution.evaluator_name)
        kwargs, missing = _bind_callable(module, fn, feature_context, strategy=strategy, lineage=lineage)
        if not missing:
            output = fn(**kwargs)
            if resolution.mode == "all_strategy_evaluator":
                if isinstance(output, Mapping) and strategy in output:
                    raw = output[strategy]
                else:
                    raise LegacyMapBridgeError(
                        f"all-strategy evaluator {resolution.evaluator_name} did not return key {strategy}"
                    )
            else:
                raw = output
    elif resolution.registry_name:
        raw = _registry_strategy_value(module, resolution.registry_name, strategy)
        if callable(raw):
            kwargs, missing = _bind_callable(module, raw, feature_context, strategy=strategy, lineage=lineage)
            if not missing:
                raw = raw(**kwargs)
        elif isinstance(raw, str) and callable(getattr(module, raw, None)):
            fn = getattr(module, raw)
            kwargs, missing = _bind_callable(module, fn, feature_context, strategy=strategy, lineage=lineage)
            if not missing:
                raw = fn(**kwargs)
        elif isinstance(raw, Mapping):
            callback = raw.get("evaluator") or raw.get("callable") or raw.get("function")
            if callable(callback):
                kwargs, missing = _bind_callable(module, callback, feature_context, strategy=strategy, lineage=lineage)
                if not missing:
                    raw = callback(**kwargs)
            elif isinstance(callback, str) and callable(getattr(module, callback, None)):
                fn = getattr(module, callback)
                kwargs, missing = _bind_callable(module, fn, feature_context, strategy=strategy, lineage=lineage)
                if not missing:
                    raw = fn(**kwargs)
            else:
                raise LegacyMapBridgeError(
                    f"registry entry for {strategy} is declarative but has no explicit executable evaluator; rule semantics will not be invented"
                )
        else:
            raise LegacyMapBridgeError(f"registry entry for {strategy} is not executable")
    else:
        raise LegacyMapBridgeError("no executable legacy strategy-map bridge resolved")

    if missing:
        return {
            "strategy": strategy,
            "eligibility_state": "not_evaluable",
            "map_score": None,
            "support_evidence": [],
            "matched_predicates": [],
            "failed_predicates": [],
            "required_granular_features": list(contract.required_granular_features),
            "data_gate_state": "feature_input_incomplete",
            "allowed_holding_period_days": [],
            "construction_requirements": {},
            "reason_codes": ["missing_required_callable_parameters"] + sorted(set(missing)),
            "feature_binding_lineage": lineage,
            "legacy_bridge_mode": resolution.mode,
            "legacy_evaluator": resolution.evaluator_name,
        }

    result = normalize_strategy_result(strategy, raw)
    result["required_granular_features"] = list(contract.required_granular_features)
    result["data_gate_state"] = "passed"
    result["feature_binding_lineage"] = lineage
    result["legacy_bridge_mode"] = resolution.mode
    result["legacy_evaluator"] = resolution.evaluator_name
    if not result["allowed_holding_period_days"]:
        result["allowed_holding_period_days"] = _call_holding_periods(
            module, resolution.holding_period_callable, strategy, raw
        )
    return result


def describe_legacy_map_bridge(module: Any | None = None) -> dict[str, Any]:
    module = _module(module)
    resolution = resolve_bridge(module)
    source_file = getattr(module, "__file__", None)
    source_text = _safe_module_source(module)
    source_strategy_coverage = [family for family in CONCRETE_STRATEGIES if family in source_text]
    registries = _registry_candidates(module)
    evaluators = _evaluator_candidates(module)
    strategy_rows = []
    access_rows = []
    for contract in resolution.strategy_contracts:
        strategy_rows.append({
            "strategy": contract.strategy,
            "required_granular_features": list(contract.required_granular_features),
            "required_granular_feature_count": len(contract.required_granular_features),
            "identity_paths": list(contract.identity_paths),
            "summary_state_paths": list(contract.summary_state_paths),
            "data_gate_paths": list(contract.data_gate_paths),
            "non_eligibility_paths": list(contract.non_eligibility_paths),
            "unresolved_dynamic_accesses": list(contract.unresolved_dynamic_accesses),
            "derived_intermediates": list(contract.derived_intermediates),
        })
        for access in contract.feature_accesses:
            access_rows.append({
                "strategy": access.strategy,
                "feature_path": access.feature_path,
                "classification": _classify_path(access.feature_path),
                "source_function": access.source_function,
                "source_line": access.source_line,
                "access_kind": access.access_kind,
                "role": access.role,
                "derived_via": list(access.derived_via),
            })
    every_strategy_has_granular = bool(strategy_rows) and all(row["required_granular_feature_count"] > 0 for row in strategy_rows)
    executable = bool(
        not resolution.ambiguous
        and resolution.evaluator_name
        and resolution.required_granular_features
        and every_strategy_has_granular
        and not resolution.identity_inputs
        and not resolution.summary_state_inputs
        and not resolution.unresolved_dynamic_feature_accesses
    )
    return {
        "map_module": MAP_MODULE,
        "map_module_file": source_file,
        "concrete_strategy_count": len(CONCRETE_STRATEGIES),
        "source_concrete_strategy_literal_count": len(source_strategy_coverage),
        "source_concrete_strategy_literals": source_strategy_coverage,
        "bridge_mode": resolution.mode,
        "evaluator_name": resolution.evaluator_name,
        "strategy_parameter": resolution.strategy_parameter,
        "context_parameter": resolution.context_parameter,
        "registry_name": resolution.registry_name,
        "holding_period_callable": resolution.holding_period_callable,
        "evaluator_score": resolution.evaluator_score,
        "evaluator_family_literal_coverage": resolution.family_literal_coverage,
        "required_granular_feature_count": len(resolution.required_granular_features),
        "required_granular_features": list(resolution.required_granular_features),
        "strategy_feature_contracts": strategy_rows,
        "feature_access_lineage": access_rows,
        "strategy_with_granular_feature_count": sum(1 for row in strategy_rows if row["required_granular_feature_count"] > 0),
        "strategy_without_granular_feature_count": sum(1 for row in strategy_rows if row["required_granular_feature_count"] == 0),
        "derived_intermediate_count": len(resolution.derived_intermediates),
        "derived_intermediates": list(resolution.derived_intermediates),
        "unresolved_intermediate_count": len(resolution.unresolved_intermediates),
        "unresolved_intermediates": list(resolution.unresolved_intermediates),
        "unresolved_dynamic_feature_access_count": len(resolution.unresolved_dynamic_feature_accesses),
        "unresolved_dynamic_feature_accesses": list(resolution.unresolved_dynamic_feature_accesses),
        "summary_state_input_count": len(resolution.summary_state_inputs),
        "summary_state_inputs": list(resolution.summary_state_inputs),
        "identity_input_count": len(resolution.identity_inputs),
        "identity_inputs": list(resolution.identity_inputs),
        "ambiguous_evaluator": resolution.ambiguous,
        "diagnostics": list(resolution.diagnostics),
        "registry_candidates": [
            {"name": name, "strategy_key_coverage": coverage}
            for name, _, coverage in registries[:20]
        ],
        "evaluator_candidates": [
            {
                "function_name": row.function_name,
                "mode": row.mode,
                "score": row.score,
                "family_literal_coverage": row.family_literal_coverage,
                "required_parameters": list(row.required_parameters),
                "optional_parameters": list(row.optional_parameters),
                "strategy_parameter": row.strategy_parameter,
                "context_parameter": row.context_parameter,
            }
            for row in evaluators[:20]
        ],
        "granular_feature_contract_materialized": bool(resolution.required_granular_features),
        "every_strategy_has_materialized_granular_feature_dependency": every_strategy_has_granular,
        "executable_bridge_ready": executable,
    }


__all__ = [
    "CONCRETE_STRATEGIES",
    "IDENTITY_FIELDS",
    "SUMMARY_STATE_FIELDS",
    "DERIVED_INTERMEDIATE_FIELDS",
    "LegacyMapBridgeError",
    "describe_legacy_map_bridge",
    "evaluate_legacy_strategy_map",
    "materialize_granular_feature_contract",
    "resolve_bridge",
]
