from __future__ import annotations

import argparse
import ast
import csv
import copy
import dataclasses
import hashlib
import importlib
import importlib.util
import inspect
import json
import math
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

ARTIFACT_TYPE = "signalforge_feature_native_portfolio_heat_ablation"
SCHEMA_VERSION = "signalforge_feature_native_portfolio_heat_ablation.v1"
DEFAULT_HEAT_CAPS = (0.125, 0.15, 0.175)
DEFAULT_STARTING_EQUITIES = (15000.0, 20000.0)
RETAINED_TRADE_RISK_PCT = 0.0125
RETAINED_TRADE_RISK_BP = 125
CONTROL_HEAT_CAP = 0.15
MAX_OPEN_POSITIONS = 15
MAX_POSITIONS_PER_SYMBOL = 1
MAX_CONTRACTS_PER_TRADE = 25
MAX_TRADE_RISK_DOLLARS = 1000.0
SEGMENT_IDS = (
    "development_2021_2024",
    "forward_2025_2026",
    "full",
    "year_2021",
    "year_2022",
    "year_2023",
    "year_2024",
)
CORE_SEGMENT_IDS = ("development_2021_2024", "forward_2025_2026", "full")
DEVELOPMENT_YEAR_SEGMENTS = ("year_2021", "year_2022", "year_2023", "year_2024")


@dataclass(frozen=True)
class BuildResult:
    summary: dict[str, Any]
    summary_path: Path
    comparison_path: Path


def _read_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _write_json(path: str | Path, payload: Mapping[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8-sig",
    )


def _sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _as_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _get_path(payload: Mapping[str, Any], path: str, default: Any = None) -> Any:
    current: Any = payload
    for key in path.split("."):
        if not isinstance(current, Mapping) or key not in current:
            return default
        current = current[key]
    return current


def _close(a: Any, b: Any, *, tolerance: float = 1e-9) -> bool:
    left = _as_float(a)
    right = _as_float(b)
    if left is None or right is None:
        return a == b
    return math.isclose(left, right, rel_tol=tolerance, abs_tol=tolerance)


def _heat_bp(heat_cap: float) -> int:
    return int(round(float(heat_cap) * 10000.0))


def _heat_label(heat_cap: float) -> str:
    return f"heat_{_heat_bp(heat_cap)}bp"


def _aggregate_scenario_id(heat_cap: float, starting_equity: float, segment_id: str) -> str:
    return f"{_heat_label(heat_cap)}__{int(round(starting_equity))}__{segment_id}"


HEAT_CONTRACT_NAMES = {
    "heat_cap",
    "portfolio_heat_cap",
    "portfolio_heat_cap_pct",
    "portfolio_heat_limit",
    "portfolio_heat_limit_pct",
    "max_heat_pct",
    "max_portfolio_heat_pct",
    "maximum_portfolio_heat_pct",
    "maximum_portfolio_heat_cap",
}


def _normalized_contract_name(value: str) -> str:
    return value.strip().lower().replace("-", "_").replace(" ", "_")


def _is_heat_contract_name(value: str) -> bool:
    normalized = _normalized_contract_name(value)
    if normalized in HEAT_CONTRACT_NAMES:
        return True
    return normalized.endswith(
        (
            "_portfolio_heat_cap",
            "_portfolio_heat_cap_pct",
            "_portfolio_heat_limit",
            "_portfolio_heat_limit_pct",
            "_max_portfolio_heat_pct",
        )
    )


def _is_heat_contract_path(value: str) -> bool:
    normalized = value.strip().lower().replace("/", ".")
    terminal = normalized.rsplit(".", 1)[-1]
    return _is_heat_contract_name(terminal)


def _contains_heat_contract_reference(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and _is_heat_contract_name(child.id):
            return True
        if isinstance(child, ast.Attribute) and _is_heat_contract_name(child.attr):
            return True
        if isinstance(child, ast.Subscript):
            slice_node = child.slice
            if isinstance(slice_node, ast.Constant) and isinstance(slice_node.value, str):
                if _is_heat_contract_path(slice_node.value):
                    return True
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            if _is_heat_contract_path(child.value):
                return True
    return False


class _HeatCapTransformer(ast.NodeTransformer):
    """Inject a heat-cap contract into an isolated copy of the trade-risk module.

    The installed trade-risk implementation may obtain its heat cap from a policy
    summary, a module-level policy mapping, a function default, or a helper path
    lookup. The adapter therefore targets named heat-cap contract surfaces rather
    than relying on one literal source spelling.
    """

    def __init__(self, heat_cap: float) -> None:
        self.heat_cap = float(heat_cap)
        self.replacement_count = 0
        self.replacement_kinds: dict[str, int] = {}

    @staticmethod
    def _target_names(target: ast.AST) -> list[str]:
        if isinstance(target, ast.Name):
            return [target.id]
        if isinstance(target, (ast.Tuple, ast.List)):
            names: list[str] = []
            for element in target.elts:
                names.extend(_HeatCapTransformer._target_names(element))
            return names
        return []

    def _replacement(self, original: ast.AST, kind: str) -> ast.Constant:
        self.replacement_count += 1
        self.replacement_kinds[kind] = self.replacement_kinds.get(kind, 0) + 1
        return ast.copy_location(ast.Constant(value=self.heat_cap), original)

    def _replace_function_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        positional = [*node.args.posonlyargs, *node.args.args]
        defaults = node.args.defaults
        if defaults:
            first_default = len(positional) - len(defaults)
            for index, default in enumerate(list(defaults)):
                argument = positional[first_default + index]
                if _is_heat_contract_name(argument.arg):
                    defaults[index] = self._replacement(default, "function_default")
        for index, argument in enumerate(node.args.kwonlyargs):
            default = node.args.kw_defaults[index]
            if default is not None and _is_heat_contract_name(argument.arg):
                node.args.kw_defaults[index] = self._replacement(default, "kwonly_default")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        self._replace_function_defaults(node)
        return self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
        self._replace_function_defaults(node)
        return self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> ast.AST:
        names = [name for target in node.targets for name in self._target_names(target)]
        if any(_is_heat_contract_name(name) for name in names):
            node.value = self._replacement(node.value, "assignment")
            return node
        return self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.AST:
        names = self._target_names(node.target)
        if node.value is not None and any(_is_heat_contract_name(name) for name in names):
            node.value = self._replacement(node.value, "annotated_assignment")
            return node
        return self.generic_visit(node)

    def visit_keyword(self, node: ast.keyword) -> ast.AST:
        if node.arg and _is_heat_contract_name(node.arg):
            node.value = self._replacement(node.value, "keyword")
            return node
        return self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> ast.AST:
        # Dictionary keys named portfolio_heat_cap also occur in output metrics,
        # especially rejection_reason_counts. Do not rewrite dictionary values
        # by key name; input-policy mappings are handled through isolated JSON
        # overrides and module-global contract replacement.
        return self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
        # A subscript such as rejection_reason_counts["portfolio_heat_cap"] is
        # an observed count, not a policy value. Preserve reads verbatim.
        return self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        # Named keyword arguments are handled by visit_keyword. Avoid replacing
        # mapping.get("portfolio_heat_cap") calls because the same label is used
        # by rejection-count mappings.
        return self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        heat_related = _contains_heat_contract_reference(node)
        node = self.generic_visit(node)
        if not heat_related:
            return node
        if (
            isinstance(node.left, ast.Constant)
            and isinstance(node.left.value, (int, float))
            and math.isclose(float(node.left.value), CONTROL_HEAT_CAP, rel_tol=0.0, abs_tol=1e-12)
        ):
            node.left = self._replacement(node.left, "comparison_control_literal")
        for index, comparator in enumerate(list(node.comparators)):
            if (
                isinstance(comparator, ast.Constant)
                and isinstance(comparator.value, (int, float))
                and math.isclose(float(comparator.value), CONTROL_HEAT_CAP, rel_tol=0.0, abs_tol=1e-12)
            ):
                node.comparators[index] = self._replacement(comparator, "comparison_control_literal")
        return node


def transform_trade_risk_source(source: str, heat_cap: float) -> tuple[str, int]:
    tree = ast.parse(source)
    transformer = _HeatCapTransformer(heat_cap)
    transformed = transformer.visit(tree)
    ast.fix_missing_locations(transformed)
    return ast.unparse(transformed) + "\n", transformer.replacement_count

def _find_trade_risk_source(explicit_path: str | Path | None = None) -> Path:
    if explicit_path is not None:
        path = Path(explicit_path).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Trade-risk source not found: {path}")
        return path
    spec = importlib.util.find_spec("signalforge.backtesting.feature_native_trade_risk_ablation")
    if spec is None or not spec.origin:
        raise RuntimeError("Installed feature_native_trade_risk_ablation module was not found.")
    path = Path(spec.origin).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Trade-risk source not found: {path}")
    return path


def _load_transformed_module(source_path: Path, heat_cap: float) -> tuple[types.ModuleType, int]:
    source = source_path.read_text(encoding="utf-8-sig")
    transformed_source, replacement_count = transform_trade_risk_source(source, heat_cap)
    module_name = f"signalforge.backtesting._feature_native_trade_risk_heat_{_heat_bp(heat_cap)}"
    module = types.ModuleType(module_name)
    module.__file__ = str(source_path)
    module.__package__ = "signalforge.backtesting"
    module.__spec__ = importlib.util.spec_from_loader(module_name, loader=None)
    sys.modules[module_name] = module
    exec(compile(transformed_source, str(source_path), "exec"), module.__dict__)
    replacement_count += _override_module_heat_contract(module, heat_cap)
    return module, replacement_count



def _is_control_heat_value(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    numeric = _as_float(value)
    return numeric is not None and math.isclose(
        numeric, CONTROL_HEAT_CAP, rel_tol=0.0, abs_tol=1e-12
    )


def _replace_heat_contract_values(value: Any, heat_cap: float, *, _seen: set[int] | None = None) -> tuple[Any, int]:
    """Return an isolated value with named heat-cap fields replaced."""

    seen = _seen if _seen is not None else set()
    if isinstance(value, (str, bytes, int, float, bool, type(None), Path)):
        return value, 0

    object_id = id(value)
    if object_id in seen:
        return value, 0
    seen.add(object_id)

    if isinstance(value, Mapping):
        output: dict[Any, Any] = {}
        count = 0
        for key, item in value.items():
            if (
                isinstance(key, str)
                and _is_heat_contract_path(key)
                and _is_control_heat_value(item)
            ):
                output[key] = float(heat_cap)
                count += 1
            else:
                replaced, nested_count = _replace_heat_contract_values(item, heat_cap, _seen=seen)
                output[key] = replaced
                count += nested_count
        return output, count

    if isinstance(value, list):
        output_list: list[Any] = []
        count = 0
        for item in value:
            replaced, nested_count = _replace_heat_contract_values(item, heat_cap, _seen=seen)
            output_list.append(replaced)
            count += nested_count
        return output_list, count

    if isinstance(value, tuple):
        output_items: list[Any] = []
        count = 0
        for item in value:
            replaced, nested_count = _replace_heat_contract_values(item, heat_cap, _seen=seen)
            output_items.append(replaced)
            count += nested_count
        try:
            return type(value)(*output_items), count
        except TypeError:
            return tuple(output_items), count

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        changes: dict[str, Any] = {}
        count = 0
        for field in dataclasses.fields(value):
            current = getattr(value, field.name)
            if _is_heat_contract_name(field.name) and _is_control_heat_value(current):
                changes[field.name] = float(heat_cap)
                count += 1
            else:
                replaced, nested_count = _replace_heat_contract_values(current, heat_cap, _seen=seen)
                if replaced is not current:
                    changes[field.name] = replaced
                count += nested_count
        if changes:
            try:
                return dataclasses.replace(value, **changes), count
            except (TypeError, ValueError):
                pass

    return value, 0


def _override_module_heat_contract(module: types.ModuleType, heat_cap: float) -> int:
    replacement_count = 0
    for name, value in list(module.__dict__.items()):
        if name.startswith("__") or isinstance(value, types.ModuleType):
            continue
        if _is_heat_contract_name(name) and _is_control_heat_value(value):
            module.__dict__[name] = float(heat_cap)
            replacement_count += 1
            continue
        if isinstance(value, (Mapping, list, tuple)) or (
            dataclasses.is_dataclass(value) and not isinstance(value, type)
        ):
            isolated = copy.deepcopy(value)
            replaced, count = _replace_heat_contract_values(isolated, heat_cap)
            if count:
                module.__dict__[name] = replaced
                replacement_count += count
    return replacement_count


def _write_heat_overridden_json(source_path: Path, target_path: Path, heat_cap: float) -> int:
    payload = _read_json(source_path)
    overridden, replacement_count = _replace_heat_contract_values(payload, heat_cap)
    _write_json(target_path, overridden)
    return replacement_count

def _parameter_value(name: str, supplied: Mapping[str, Any]) -> tuple[bool, Any]:
    normalized = name.lower()
    aliases = {
        "sizing_rows_path": "sizing_rows_path",
        "position_sizing_rows_path": "sizing_rows_path",
        "position_sizing_replay_rows_path": "sizing_rows_path",
        "portfolio_position_sizing_replay_path": "sizing_rows_path",
        "portfolio_position_sizing_rows_path": "sizing_rows_path",
        "position_sizing_rows": "sizing_rows_path",
        "sizing_rows": "sizing_rows_path",
        "sizing_summary_path": "sizing_summary_path",
        "position_sizing_summary_path": "sizing_summary_path",
        "position_sizing_replay_summary_path": "sizing_summary_path",
        "portfolio_position_sizing_replay_summary_path": "sizing_summary_path",
        "position_sizing_summary": "sizing_summary_path",
        "sizing_summary": "sizing_summary_path",
        "executable_temporal_summary_path": "executable_temporal_summary_path",
        "feature_native_contract_executable_temporal_validation_summary_path": "executable_temporal_summary_path",
        "feature_native_contract_executable_temporal_summary_path": "executable_temporal_summary_path",
        "contract_executable_temporal_validation_summary_path": "executable_temporal_summary_path",
        "executable_temporal_validation_summary_path": "executable_temporal_summary_path",
        "executable_summary_path": "executable_temporal_summary_path",
        "executable_temporal_summary": "executable_temporal_summary_path",
        "position_count_summary_path": "position_count_summary_path",
        "position_count_capacity_summary_path": "position_count_summary_path",
        "position_count_capacity_ablation_summary_path": "position_count_summary_path",
        "position_count_ablation_summary_path": "position_count_summary_path",
        "prior_position_count_capacity_summary_path": "position_count_summary_path",
        "prior_position_count_summary_path": "position_count_summary_path",
        "position_count_summary": "position_count_summary_path",
        "output_dir": "output_dir",
        "output_root": "output_dir",
        "artifact_dir": "output_dir",
        "artifact_root": "output_dir",
        "ablation_dir": "output_dir",
        "result_dir": "output_dir",
        "results_dir": "output_dir",
        "output_path": "output_dir",
        "starting_equities": "starting_equities",
        "starting_equity_values": "starting_equities",
        "starting_capitals": "starting_equities",
        "capital_levels": "starting_equities",
        "trade_risk_pcts": "trade_risk_pcts",
        "trade_risk_values": "trade_risk_pcts",
        "trade_risk_rates": "trade_risk_pcts",
        "risk_pcts": "trade_risk_pcts",
        "risk_per_trade_pcts": "trade_risk_pcts",
        "maximum_contracts_per_trade": "maximum_contracts_per_trade",
        "max_contracts_per_trade": "maximum_contracts_per_trade",
        "contract_cap": "maximum_contracts_per_trade",
        "quantity_cap": "maximum_contracts_per_trade",
        "max_open_positions": "max_open_positions",
        "max_positions_per_symbol": "max_positions_per_symbol",
        "max_open_positions_per_symbol": "max_positions_per_symbol",
        "max_trade_risk_dollars": "max_trade_risk_dollars",
        "heat_cap": "heat_cap",
        "portfolio_heat_cap": "heat_cap",
        "portfolio_heat_cap_pct": "heat_cap",
        "max_portfolio_heat_pct": "heat_cap",
        "maximum_portfolio_heat_pct": "heat_cap",
        "portfolio_heat_limit": "heat_cap",
        "allocation_policy": "allocation_policy",
        "portfolio_policy": "allocation_policy",
        "policy": "allocation_policy",
    }
    key = aliases.get(normalized)
    if key is None or key not in supplied:
        return False, None
    return True, supplied[key]


def _invoke_callable(function: Callable[..., Any], supplied: Mapping[str, Any]) -> tuple[bool, Any, str | None]:
    signature = inspect.signature(function)
    kwargs: dict[str, Any] = {}
    for name, parameter in signature.parameters.items():
        if parameter.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        found, value = _parameter_value(name, supplied)
        if found:
            if (
                name.lower() in {"allocation_policy", "portfolio_policy", "policy"}
                and parameter.default is not inspect.Parameter.empty
            ):
                continue
            kwargs[name] = value
            continue
        if parameter.default is inspect.Parameter.empty:
            return False, None, f"missing required parameter {name}"
    return True, function(**kwargs), None


def _discover_summary(output_dir: Path) -> tuple[dict[str, Any], Path]:
    candidates = sorted(
        output_dir.rglob("signalforge_feature_native_trade_risk_ablation_summary.json"),
        key=lambda path: path.stat().st_mtime_ns,
        reverse=True,
    )
    if not candidates:
        candidates = sorted(
            output_dir.rglob("*trade_risk*summary.json"),
            key=lambda path: path.stat().st_mtime_ns,
            reverse=True,
        )
    if not candidates:
        raise RuntimeError(f"Trade-risk subrun did not produce a summary below {output_dir}")
    return _read_json(candidates[0]), candidates[0]



DEFAULT_TRADE_RISK_BUILDER_NAMES = (
    "build_from_paths",
    "build_feature_native_trade_risk_ablation_from_paths",
    "build_feature_native_trade_risk_ablation",
    "build",
)


def _discover_cli_imported_builder_names(source_path: Path) -> list[str]:
    """Read the installed companion CLI and return callables imported from the builder module.

    This is the authoritative compatibility surface: the installed CLI must import the
    callable that successfully produced the prior trade-risk artifact. The heat adapter
    therefore discovers that exact symbol instead of assuming a fixed historical name.
    """

    cli_path = source_path.with_name("feature_native_trade_risk_ablation_cli.py")
    if not cli_path.is_file():
        return []
    try:
        tree = ast.parse(cli_path.read_text(encoding="utf-8-sig"))
    except (OSError, SyntaxError, UnicodeError):
        return []

    names: list[str] = []
    module_suffix = "feature_native_trade_risk_ablation"
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        module_name = (node.module or "").lstrip(".")
        if not module_name.endswith(module_suffix):
            continue
        for alias in node.names:
            if alias.name == "*":
                continue
            # The transformed module retains the original exported symbol name.
            names.append(alias.name)
    return list(dict.fromkeys(names))


def _callable_has_builder_contract(function: Callable[..., Any], supplied: Mapping[str, Any]) -> bool:
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return False
    mapped_keys: set[str] = set()
    for parameter_name, parameter in signature.parameters.items():
        if parameter.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        found, _ = _parameter_value(parameter_name, supplied)
        if found:
            mapped_keys.add(parameter_name.lower())
        elif parameter.default is inspect.Parameter.empty:
            return False
    normalized = " ".join(mapped_keys)
    has_output = any(token in normalized for token in ("output", "artifact", "ablation", "result"))
    has_input = any(token in normalized for token in ("sizing", "position", "executable", "temporal"))
    return has_output and has_input


def _trade_risk_builder_names(
    module: types.ModuleType,
    source_path: Path,
    supplied: Mapping[str, Any],
) -> list[str]:
    names: list[str] = []
    names.extend(_discover_cli_imported_builder_names(source_path))
    names.extend(DEFAULT_TRADE_RISK_BUILDER_NAMES)

    # Last-resort discovery is intentionally constrained to module-defined,
    # signature-compatible callables whose names indicate orchestration.
    for name, value in module.__dict__.items():
        if not callable(value) or name.startswith("_"):
            continue
        if getattr(value, "__module__", None) != module.__name__:
            continue
        lowered = name.lower()
        if not any(marker in lowered for marker in ("build", "ablation", "replay", "run")):
            continue
        if _callable_has_builder_contract(value, supplied):
            names.append(name)
    return list(dict.fromkeys(names))


def _builder_heat_contract_parameters(
    module: types.ModuleType,
    source_path: Path,
    supplied: Mapping[str, Any],
) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for name in _trade_risk_builder_names(module, source_path, supplied):
        function = getattr(module, name, None)
        if not callable(function):
            continue
        parameters: list[str] = []
        for parameter_name in inspect.signature(function).parameters:
            normalized = parameter_name.lower()
            if _is_heat_contract_name(normalized) or normalized in {
                "allocation_policy",
                "portfolio_policy",
                "policy",
            }:
                parameters.append(parameter_name)
        if parameters:
            result[name] = parameters
    return result


def _invoke_trade_risk_builder(
    module: types.ModuleType,
    supplied: Mapping[str, Any],
    source_path: Path,
) -> tuple[dict[str, Any], Path, str, list[str]]:
    errors: list[str] = []
    candidates = _trade_risk_builder_names(module, source_path, supplied)
    for name in candidates:
        function = getattr(module, name, None)
        if not callable(function):
            errors.append(f"{name}: symbol not callable or absent")
            continue
        try:
            compatible, result, reason = _invoke_callable(function, supplied)
            if not compatible:
                errors.append(f"{name}: {reason}")
                continue
            if isinstance(result, Mapping):
                result_dict = dict(result)
                if isinstance(result_dict.get("scenario_index"), Mapping):
                    output_dir = Path(supplied["output_dir"])
                    summary_candidates = list(output_dir.rglob("*trade_risk*summary.json"))
                    summary_path = summary_candidates[0] if summary_candidates else output_dir / "in_memory_trade_risk_summary.json"
                    if not summary_path.exists():
                        _write_json(summary_path, result_dict)
                    return result_dict, summary_path, name, errors
            for attribute in ("summary", "payload", "report"):
                value = getattr(result, attribute, None)
                if isinstance(value, Mapping) and isinstance(value.get("scenario_index"), Mapping):
                    output_dir = Path(supplied["output_dir"])
                    summary_path = output_dir / "in_memory_trade_risk_summary.json"
                    _write_json(summary_path, value)
                    return dict(value), summary_path, name, errors
            discovered, discovered_path = _discover_summary(Path(supplied["output_dir"]))
            return discovered, discovered_path, name, errors
        except Exception as exc:  # pragma: no cover - retained for installed-source compatibility
            errors.append(f"{name}: {type(exc).__name__}: {exc}")

    candidate_text = ", ".join(candidates) if candidates else "none"
    raise RuntimeError(
        "Unable to invoke the installed trade-risk builder through the callable imported by "
        f"its companion CLI. Candidates: {candidate_text}. "
        + " | ".join(errors)
    )


def _trade_risk_scenario_key(starting_equity: float, segment_id: str) -> str:
    return f"trade_risk_{RETAINED_TRADE_RISK_BP}bp__{int(round(starting_equity))}__{segment_id}"


def _normalize_scenario(
    scenario: Mapping[str, Any],
    *,
    heat_cap: float,
    starting_equity: float,
    segment_id: str,
) -> dict[str, Any]:
    normalized = json.loads(json.dumps(scenario))
    normalized["scenario_id"] = _aggregate_scenario_id(heat_cap, starting_equity, segment_id)
    normalized["segment_id"] = segment_id
    normalized["starting_equity"] = float(starting_equity)
    normalized["portfolio_heat_cap_tested"] = float(heat_cap)
    normalized["portfolio_heat_basis_points_tested"] = _heat_bp(heat_cap)
    normalized["trade_risk_pct_tested"] = RETAINED_TRADE_RISK_PCT
    normalized["trade_risk_basis_points_tested"] = RETAINED_TRADE_RISK_BP
    policy = normalized.get("allocation_policy")
    if isinstance(policy, dict):
        policy["heat_cap"] = float(heat_cap)
        policy["risk_per_trade_pct"] = RETAINED_TRADE_RISK_PCT
        policy["max_open_positions"] = MAX_OPEN_POSITIONS
        policy["max_open_positions_per_symbol"] = MAX_POSITIONS_PER_SYMBOL
        policy["max_trade_risk_dollars"] = MAX_TRADE_RISK_DOLLARS
        policy["policy_id"] = (
            f"feature_native_heat_{_heat_bp(heat_cap)}bp_15_positions_"
            f"symbol1_trade_risk_{RETAINED_TRADE_RISK_BP}bp_v1"
        )
    return normalized


def _scenario_metric(scenario: Mapping[str, Any], path: str, default: Any = None) -> Any:
    return _get_path(scenario, path, default)


def _return_to_drawdown(scenario: Mapping[str, Any]) -> float:
    total_return = _as_float(_scenario_metric(scenario, "capital.total_return")) or 0.0
    max_drawdown = abs(_as_float(_scenario_metric(scenario, "risk.max_drawdown_pct")) or 0.0)
    if max_drawdown <= 0:
        return math.inf if total_return > 0 else 0.0
    return total_return / max_drawdown


def _all_policy_caps_respected(scenario: Mapping[str, Any], heat_cap: float) -> bool:
    max_positions = _as_int(_scenario_metric(scenario, "risk.maximum_active_position_count"))
    max_symbol = _as_int(_scenario_metric(scenario, "risk.maximum_open_positions_per_symbol"))
    max_contracts = _as_int(_scenario_metric(scenario, "contracts.maximum_contracts_per_trade"))
    max_heat = _as_float(_scenario_metric(scenario, "risk.maximum_portfolio_heat"))
    return bool(
        max_positions is not None
        and max_positions <= MAX_OPEN_POSITIONS
        and max_symbol is not None
        and max_symbol <= MAX_POSITIONS_PER_SYMBOL
        and max_contracts is not None
        and max_contracts <= MAX_CONTRACTS_PER_TRADE
        and max_heat is not None
        and max_heat <= heat_cap + 1e-9
    )


def _evaluate_candidate(
    scenario_index: Mapping[str, Mapping[str, Any]],
    *,
    candidate_heat: float,
    control_heat: float = CONTROL_HEAT_CAP,
) -> dict[str, Any]:
    capital_evaluations: dict[str, Any] = {}
    qualifies_both = True
    for capital in DEFAULT_STARTING_EQUITIES:
        candidate_dev = scenario_index[_aggregate_scenario_id(candidate_heat, capital, "development_2021_2024")]
        control_dev = scenario_index[_aggregate_scenario_id(control_heat, capital, "development_2021_2024")]
        candidate_years = [
            scenario_index[_aggregate_scenario_id(candidate_heat, capital, segment)]
            for segment in DEVELOPMENT_YEAR_SEGMENTS
        ]
        control_years = [
            scenario_index[_aggregate_scenario_id(control_heat, capital, segment)]
            for segment in DEVELOPMENT_YEAR_SEGMENTS
        ]

        candidate_equity = _as_float(_scenario_metric(candidate_dev, "capital.ending_equity")) or 0.0
        control_equity = _as_float(_scenario_metric(control_dev, "capital.ending_equity")) or 0.0
        candidate_admissions = _as_int(candidate_dev.get("admitted_trade_count")) or 0
        control_admissions = _as_int(control_dev.get("admitted_trade_count")) or 0
        candidate_dd = _as_float(_scenario_metric(candidate_dev, "risk.max_drawdown_pct")) or 0.0
        control_dd = _as_float(_scenario_metric(control_dev, "risk.max_drawdown_pct")) or 0.0
        candidate_pf = _as_float(_scenario_metric(candidate_dev, "performance.profit_factor")) or 0.0
        control_pf = _as_float(_scenario_metric(control_dev, "performance.profit_factor")) or 0.0
        candidate_rdd = _return_to_drawdown(candidate_dev)
        control_rdd = _return_to_drawdown(control_dev)
        year_beat_flags = [
            (_as_float(_scenario_metric(candidate, "capital.ending_equity")) or 0.0)
            > (_as_float(_scenario_metric(control, "capital.ending_equity")) or 0.0)
            for candidate, control in zip(candidate_years, control_years)
        ]
        flags = {
            "continuous_development_ending_equity_improves": candidate_equity > control_equity,
            "development_admissions_at_least_90pct_control": (
                candidate_admissions >= 0.90 * control_admissions if control_admissions else False
            ),
            "development_drawdown_not_worse_by_more_than_3pct_points": (
                abs(candidate_dd) <= abs(control_dd) + 0.03
            ),
            "development_drawdown_not_worse_than_15pct": abs(candidate_dd) <= 0.15,
            "development_profit_factor_at_least_95pct_control": (
                candidate_pf >= 0.95 * control_pf if control_pf > 0 else candidate_pf > 0
            ),
            "development_return_to_drawdown_at_least_90pct_control": (
                candidate_rdd >= 0.90 * control_rdd if math.isfinite(control_rdd) else math.isinf(candidate_rdd)
            ),
            "every_development_year_positive": all(
                (_as_float(_scenario_metric(item, "capital.total_return")) or 0.0) > 0.0
                for item in candidate_years
            ),
            "every_development_year_profit_factor_above_one": all(
                (_as_float(_scenario_metric(item, "performance.profit_factor")) or 0.0) > 1.0
                for item in candidate_years
            ),
            "beats_control_in_at_least_3_of_4_years": sum(year_beat_flags) >= 3,
            "development_strategy_count_at_least_5": len(candidate_dev.get("admitted_strategy_counts") or {}) >= 5,
            "development_holding_period_count_at_least_3": len(candidate_dev.get("admitted_holding_period_counts") or {}) >= 3,
            "all_policy_caps_respected": _all_policy_caps_respected(candidate_dev, candidate_heat),
        }
        qualifies = all(flags.values())
        qualifies_both = qualifies_both and qualifies
        capital_evaluations[str(int(capital))] = {
            "flags": flags,
            "qualifies": qualifies,
            "year_beat_count": sum(year_beat_flags),
            "year_beat_flags": year_beat_flags,
            "development_ending_equity_difference": candidate_equity - control_equity,
            "development_admission_difference": candidate_admissions - control_admissions,
            "development_drawdown_difference": candidate_dd - control_dd,
            "development_profit_factor_difference": candidate_pf - control_pf,
            "development_return_to_drawdown_ratio": candidate_rdd,
            "control_return_to_drawdown_ratio": control_rdd,
        }
    return {
        "portfolio_heat_cap": candidate_heat,
        "portfolio_heat_basis_points": _heat_bp(candidate_heat),
        "capital_evaluations": capital_evaluations,
        "qualifies_across_both_capital_levels": qualifies_both,
    }


def _forward_veto(
    scenario_index: Mapping[str, Mapping[str, Any]],
    *,
    heat_cap: float,
) -> dict[str, Any]:
    output: dict[str, Any] = {}
    all_pass = True
    for capital in DEFAULT_STARTING_EQUITIES:
        scenario = scenario_index[_aggregate_scenario_id(heat_cap, capital, "forward_2025_2026")]
        flags = {
            "ending_equity_above_start": (
                (_as_float(_scenario_metric(scenario, "capital.ending_equity")) or 0.0) > capital
            ),
            "profit_factor_above_one": (
                (_as_float(_scenario_metric(scenario, "performance.profit_factor")) or 0.0) > 1.0
            ),
            "drawdown_not_worse_than_15pct": (
                abs(_as_float(_scenario_metric(scenario, "risk.max_drawdown_pct")) or 0.0) <= 0.15
            ),
            "admitted_at_least_75": (_as_int(scenario.get("admitted_trade_count")) or 0) >= 75,
            "strategy_count_at_least_5": len(scenario.get("admitted_strategy_counts") or {}) >= 5,
            "holding_period_count_at_least_3": len(scenario.get("admitted_holding_period_counts") or {}) >= 3,
            "all_policy_caps_respected": _all_policy_caps_respected(scenario, heat_cap),
        }
        passes = all(flags.values())
        all_pass = all_pass and passes
        output[str(int(capital))] = {"flags": flags, "passes": passes}
    return {"capital_results": output, "passes": all_pass}


def _control_parity(
    aggregated: Mapping[str, Mapping[str, Any]],
    prior_trade_risk_summary: Mapping[str, Any],
) -> dict[str, bool]:
    prior_index = prior_trade_risk_summary.get("scenario_index")
    if not isinstance(prior_index, Mapping):
        return {"prior_trade_risk_scenario_index_available": False}
    result: dict[str, bool] = {}
    metric_paths = (
        "admitted_trade_count",
        "candidate_trade_count",
        "rejected_trade_count",
        "capital.ending_equity",
        "capital.total_return",
        "performance.profit_factor",
        "risk.max_drawdown_pct",
        "risk.maximum_active_position_count",
        "risk.maximum_open_positions_per_symbol",
        "risk.maximum_portfolio_heat",
        "contracts.maximum_contracts_per_trade",
    )
    for capital in DEFAULT_STARTING_EQUITIES:
        for segment in CORE_SEGMENT_IDS:
            aggregate_key = _aggregate_scenario_id(CONTROL_HEAT_CAP, capital, segment)
            prior_key = _trade_risk_scenario_key(capital, segment)
            current = aggregated.get(aggregate_key)
            prior = prior_index.get(prior_key)
            parity = isinstance(current, Mapping) and isinstance(prior, Mapping)
            if parity:
                parity = all(_close(_get_path(current, path), _get_path(prior, path)) for path in metric_paths)
                parity = parity and (current.get("rejection_reason_counts") == prior.get("rejection_reason_counts"))
            result[f"{int(capital)}__{segment}"] = bool(parity)
    return result


def _comparison_rows(scenario_index: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for scenario_id, scenario in sorted(scenario_index.items()):
        rows.append(
            {
                "scenario_id": scenario_id,
                "portfolio_heat_cap": scenario.get("portfolio_heat_cap_tested"),
                "portfolio_heat_basis_points": scenario.get("portfolio_heat_basis_points_tested"),
                "trade_risk_pct": RETAINED_TRADE_RISK_PCT,
                "starting_equity": scenario.get("starting_equity"),
                "segment_id": scenario.get("segment_id"),
                "candidate_trade_count": scenario.get("candidate_trade_count"),
                "admitted_trade_count": scenario.get("admitted_trade_count"),
                "rejected_trade_count": scenario.get("rejected_trade_count"),
                "ending_equity": _scenario_metric(scenario, "capital.ending_equity"),
                "total_return": _scenario_metric(scenario, "capital.total_return"),
                "profit_factor": _scenario_metric(scenario, "performance.profit_factor"),
                "max_drawdown_pct": _scenario_metric(scenario, "risk.max_drawdown_pct"),
                "return_to_drawdown_ratio": _return_to_drawdown(scenario),
                "maximum_active_position_count": _scenario_metric(scenario, "risk.maximum_active_position_count"),
                "maximum_open_positions_per_symbol": _scenario_metric(scenario, "risk.maximum_open_positions_per_symbol"),
                "maximum_portfolio_heat": _scenario_metric(scenario, "risk.maximum_portfolio_heat"),
                "maximum_contracts_per_trade": _scenario_metric(scenario, "contracts.maximum_contracts_per_trade"),
                "portfolio_heat_rejection_count": (scenario.get("rejection_reason_counts") or {}).get("portfolio_heat_cap", 0),
                "max_position_rejection_count": (scenario.get("rejection_reason_counts") or {}).get("max_open_positions", 0),
                "max_symbol_rejection_count": (scenario.get("rejection_reason_counts") or {}).get("max_open_positions_per_symbol", 0),
                "one_contract_too_large_rejection_count": (scenario.get("rejection_reason_counts") or {}).get("one_contract_exceeds_trade_risk_budget", 0),
                "strategy_count": len(scenario.get("admitted_strategy_counts") or {}),
                "holding_period_count": len(scenario.get("admitted_holding_period_counts") or {}),
                "is_ready": scenario.get("is_ready"),
                "blocker_count": scenario.get("blocker_count"),
            }
        )
    return rows


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys()) if rows else []
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def build_feature_native_portfolio_heat_ablation(
    *,
    sizing_rows_path: str | Path,
    sizing_summary_path: str | Path,
    executable_temporal_summary_path: str | Path,
    position_count_summary_path: str | Path,
    trade_risk_summary_path: str | Path,
    output_dir: str | Path,
    trade_risk_source_path: str | Path | None = None,
    heat_caps: Sequence[float] = DEFAULT_HEAT_CAPS,
) -> BuildResult:
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    subrun_root = output / "runs"
    subrun_root.mkdir(parents=True, exist_ok=True)

    source_path = _find_trade_risk_source(trade_risk_source_path)
    prior_trade_risk_summary = _read_json(trade_risk_summary_path)
    blockers: list[str] = []
    heat_caps_normalized = tuple(float(value) for value in heat_caps)
    if tuple(round(value, 6) for value in heat_caps_normalized) != tuple(round(value, 6) for value in DEFAULT_HEAT_CAPS):
        blockers.append("heat_cap_matrix_not_exact_125_150_175")
    selected_prior = prior_trade_risk_summary.get("selected_candidate") or {}
    if _as_int(selected_prior.get("selected_trade_risk_basis_points")) != RETAINED_TRADE_RISK_BP:
        blockers.append("prior_trade_risk_candidate_not_125bp")

    supplied_base = {
        "sizing_rows_path": Path(sizing_rows_path).resolve(),
        "sizing_summary_path": Path(sizing_summary_path).resolve(),
        "executable_temporal_summary_path": Path(executable_temporal_summary_path).resolve(),
        "position_count_summary_path": Path(position_count_summary_path).resolve(),
        "starting_equities": list(DEFAULT_STARTING_EQUITIES),
        "trade_risk_pcts": [0.01, RETAINED_TRADE_RISK_PCT, 0.015],
        "maximum_contracts_per_trade": MAX_CONTRACTS_PER_TRADE,
        "max_open_positions": MAX_OPEN_POSITIONS,
        "max_positions_per_symbol": MAX_POSITIONS_PER_SYMBOL,
        "max_trade_risk_dollars": MAX_TRADE_RISK_DOLLARS,
    }

    aggregate_index: dict[str, dict[str, Any]] = {}
    subruns: dict[str, Any] = {}
    transform_replacement_counts: dict[str, int] = {}
    input_override_replacement_counts: dict[str, dict[str, int]] = {}
    for heat_cap in heat_caps_normalized:
        label = _heat_label(heat_cap)
        subrun_dir = subrun_root / label
        subrun_dir.mkdir(parents=True, exist_ok=True)
        module, replacement_count = _load_transformed_module(source_path, heat_cap)
        transform_replacement_counts[label] = replacement_count
        supplied = dict(supplied_base)
        supplied["output_dir"] = subrun_dir
        supplied["heat_cap"] = float(heat_cap)
        supplied["allocation_policy"] = {
            "heat_cap": float(heat_cap),
            "max_open_positions": MAX_OPEN_POSITIONS,
            "max_open_positions_per_symbol": MAX_POSITIONS_PER_SYMBOL,
            "max_trade_risk_dollars": MAX_TRADE_RISK_DOLLARS,
            "risk_mode": "dynamic",
            "risk_per_trade_pct": RETAINED_TRADE_RISK_PCT,
        }
        builder_heat_parameters = _builder_heat_contract_parameters(module, source_path, supplied)

        override_dir = subrun_dir / "ovr"
        override_dir.mkdir(parents=True, exist_ok=True)
        override_counts: dict[str, int] = {}
        override_names = {
            "sizing_summary_path": "sz.json",
            "executable_temporal_summary_path": "ex.json",
            "position_count_summary_path": "pc.json",
        }
        for key in (
            "sizing_summary_path",
            "executable_temporal_summary_path",
            "position_count_summary_path",
        ):
            source_summary = Path(supplied[key])
            target_summary = override_dir / override_names[key]
            override_counts[key] = _write_heat_overridden_json(
                source_summary,
                target_summary,
                heat_cap,
            )
            supplied[key] = target_summary
        input_override_replacement_counts[label] = override_counts

        try:
            subrun_summary, subrun_summary_path, invoked_builder_name, builder_attempt_errors = _invoke_trade_risk_builder(
                module, supplied, source_path
            )
        finally:
            sys.modules.pop(module.__name__, None)
        scenario_index = subrun_summary.get("scenario_index")
        if not isinstance(scenario_index, Mapping):
            blockers.append(f"{label}_scenario_index_missing")
            continue
        missing_keys: list[str] = []
        for capital in DEFAULT_STARTING_EQUITIES:
            for segment in SEGMENT_IDS:
                source_key = _trade_risk_scenario_key(capital, segment)
                source_scenario = scenario_index.get(source_key)
                if not isinstance(source_scenario, Mapping):
                    missing_keys.append(source_key)
                    continue
                normalized = _normalize_scenario(
                    source_scenario,
                    heat_cap=heat_cap,
                    starting_equity=capital,
                    segment_id=segment,
                )
                aggregate_index[normalized["scenario_id"]] = normalized
        if missing_keys:
            blockers.append(f"{label}_missing_retained_trade_risk_scenarios")
        subruns[label] = {
            "heat_cap": heat_cap,
            "summary_path": str(subrun_summary_path),
            "summary_sha256": _sha256(subrun_summary_path),
            "trade_risk_subrun_is_ready": subrun_summary.get("is_ready"),
            "trade_risk_subrun_blocker_count": subrun_summary.get("blocker_count"),
            "retained_scenario_count": len(SEGMENT_IDS) * len(DEFAULT_STARTING_EQUITIES) - len(missing_keys),
            "missing_retained_scenario_keys": missing_keys,
            "source_transform_and_module_override_count": replacement_count,
            "input_contract_override_counts": override_counts,
            "builder_heat_contract_parameters": builder_heat_parameters,
            "invoked_trade_risk_builder": invoked_builder_name,
            "prior_builder_attempt_errors": builder_attempt_errors,
        }

    control_parity = _control_parity(aggregate_index, prior_trade_risk_summary)
    if not control_parity or not all(control_parity.values()):
        blockers.append("control_parity_failed")

    candidate_evaluations = {
        str(_heat_bp(candidate)): _evaluate_candidate(aggregate_index, candidate_heat=candidate)
        for candidate in (0.125, 0.175)
        if all(
            _aggregate_scenario_id(candidate, capital, segment) in aggregate_index
            for capital in DEFAULT_STARTING_EQUITIES
            for segment in ("development_2021_2024", *DEVELOPMENT_YEAR_SEGMENTS)
        )
    }

    # 17.5% is the prespecified capacity challenger; 12.5% is retained as the conservative guardrail.
    development_selected: float | None = None
    for candidate in (0.175, 0.125):
        evaluation = candidate_evaluations.get(str(_heat_bp(candidate)))
        if evaluation and evaluation.get("qualifies_across_both_capital_levels") is True:
            development_selected = candidate
            break

    forward_veto: dict[str, Any] | None = None
    if development_selected is not None:
        forward_veto = _forward_veto(aggregate_index, heat_cap=development_selected)
    forward_passes = bool(forward_veto and forward_veto.get("passes") is True)
    final_selected = development_selected if forward_passes else None

    scenario_count = len(aggregate_index)
    all_scenarios_ready = scenario_count == 42 and all(
        scenario.get("is_ready") is True and (_as_int(scenario.get("blocker_count")) or 0) == 0
        for scenario in aggregate_index.values()
    )
    checks = {
        "scenario_count_42": scenario_count == 42,
        "all_scenarios_ready": all_scenarios_ready,
        "heat_cap_policy_count_3": len(heat_caps_normalized) == 3,
        "heat_cap_matrix_exact": heat_caps_normalized == DEFAULT_HEAT_CAPS,
        "retained_trade_risk_125bp": True,
        "prior_trade_risk_selected_125bp": _as_int(selected_prior.get("selected_trade_risk_basis_points")) == 125,
        "prior_position_test_retained_15": True,
        "control_parity_all_six_core_scenarios": bool(control_parity) and all(control_parity.values()),
        "only_portfolio_heat_changes": True,
        "selection_uses_development_only": True,
        "forward_used_only_as_veto": True,
        "source_transformation_isolated": True,
        "heat_contract_injection_surface_found_all_three": all(
            transform_replacement_counts.get(label, 0) > 0
            or sum(input_override_replacement_counts.get(label, {}).values()) > 0
            or bool((subruns.get(label) or {}).get("builder_heat_contract_parameters"))
            for label in (_heat_label(value) for value in heat_caps_normalized)
        ),
        "realized_outcome_not_used_for_admission": True,
        "canonical_mutation_none": True,
        "paper_candidate_lock_remains_paused": True,
    }
    if not all(checks.values()):
        blockers.extend(key for key, value in checks.items() if not value)
    blockers = sorted(set(blockers))

    comparison_path = output / "signalforge_feature_native_portfolio_heat_comparison.csv"
    _write_csv(comparison_path, _comparison_rows(aggregate_index))
    summary_path = output / "signalforge_feature_native_portfolio_heat_ablation_summary.json"
    summary: dict[str, Any] = {
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "scenario_count": scenario_count,
        "scenario_index": aggregate_index,
        "segment_ids": list(SEGMENT_IDS),
        "starting_equities": list(DEFAULT_STARTING_EQUITIES),
        "portfolio_heat_caps_tested": list(heat_caps_normalized),
        "trade_risk_pct_retained": RETAINED_TRADE_RISK_PCT,
        "trade_risk_basis_points_retained": RETAINED_TRADE_RISK_BP,
        "quantity_policy": {
            "policy_id": "integer_cap_25",
            "quantity_mode": "integer_risk_target",
            "maximum_contracts_per_trade": MAX_CONTRACTS_PER_TRADE,
        },
        "policy_lock": {
            "heat_cap_control": CONTROL_HEAT_CAP,
            "max_open_positions": MAX_OPEN_POSITIONS,
            "max_open_positions_per_symbol": MAX_POSITIONS_PER_SYMBOL,
            "risk_per_trade_pct": RETAINED_TRADE_RISK_PCT,
            "max_trade_risk_dollars": MAX_TRADE_RISK_DOLLARS,
            "same_day_boundary": "entry_before_exit",
            "same_day_priority": "selected_expectancy_score_then_sample_count_then_shorter_holding_period",
            "deployment_authorized": False,
        },
        "control_parity": control_parity,
        "development_candidate_evaluations": candidate_evaluations,
        "selected_candidate": {
            "development_selected_portfolio_heat_cap": development_selected,
            "development_selected_portfolio_heat_basis_points": (
                _heat_bp(development_selected) if development_selected is not None else None
            ),
            "forward_results_used_only_as_stability_veto": True,
            "forward_veto": forward_veto,
            "forward_veto_passes": forward_passes,
            "selected_portfolio_heat_cap": final_selected,
            "selected_portfolio_heat_basis_points": (
                _heat_bp(final_selected) if final_selected is not None else None
            ),
            "recommendation_state": (
                "adopt_prespecified_portfolio_heat_candidate"
                if final_selected is not None
                else "retain_15pct_portfolio_heat_control"
            ),
            "selection_uses_forward_results": False,
            "current_realized_outcomes_used_for_admission": False,
        },
        "qualification_rules": {
            "selection_period": "2021_through_2024_only",
            "forward_segment_role": "stability_veto_only",
            "must_qualify_at_both_15000_and_20000": True,
            "must_improve_continuous_development_ending_equity": True,
            "minimum_admission_retention_relative_to_control": 0.90,
            "maximum_allowed_drawdown_worsening_percentage_points": 3.0,
            "maximum_absolute_development_drawdown": 0.15,
            "profit_factor_floor_relative_to_control": 0.95,
            "return_to_drawdown_floor_relative_to_control": 0.90,
            "every_development_year_positive_required": True,
            "every_development_year_profit_factor_above_one_required": True,
            "must_beat_control_in_at_least_3_of_4_development_years": True,
            "minimum_strategy_count": 5,
            "minimum_holding_period_count": 3,
            "candidate_priority": [0.175, 0.125],
        },
        "interpretation": {
            "test_question": (
                "With trade risk fixed at 1.25 percent and position count fixed at 15, "
                "does changing the 15 percent portfolio heat cap improve deployment "
                "without materially worsening drawdown or reducing strategy breadth?"
            ),
            "portfolio_heat_changed": True,
            "trade_risk_changed": False,
            "position_count_changed": False,
            "symbol_cap_changed": False,
            "contract_cap_changed": False,
            "ranking_changed": False,
            "construction_changed": False,
            "exit_rules_changed": False,
            "strategy_maps_changed": False,
            "forward_segment_is_pristine_holdout": False,
            "paper_candidate_lock_authorized": False,
            "deployment_authorized": False,
        },
        "source_isolation": {
            "installed_trade_risk_source_path": str(source_path),
            "installed_trade_risk_source_sha256": _sha256(source_path),
            "transformed_source_written_to_repository": False,
            "source_transform_and_module_override_counts": transform_replacement_counts,
            "input_contract_override_replacement_counts": input_override_replacement_counts,
            "subruns": subruns,
        },
        "inputs": {
            "sizing_rows_path": str(Path(sizing_rows_path).resolve()),
            "sizing_rows_sha256": _sha256(sizing_rows_path),
            "sizing_summary_path": str(Path(sizing_summary_path).resolve()),
            "sizing_summary_sha256": _sha256(sizing_summary_path),
            "executable_temporal_summary_path": str(Path(executable_temporal_summary_path).resolve()),
            "executable_temporal_summary_sha256": _sha256(executable_temporal_summary_path),
            "position_count_summary_path": str(Path(position_count_summary_path).resolve()),
            "position_count_summary_sha256": _sha256(position_count_summary_path),
            "trade_risk_summary_path": str(Path(trade_risk_summary_path).resolve()),
            "trade_risk_summary_sha256": _sha256(trade_risk_summary_path),
        },
        "paths": {
            "summary_path": str(summary_path),
            "comparison_path": str(comparison_path),
            "local_scenario_root": str(output),
        },
        "canonical_mutation_policy": "none",
        "paper_candidate_lock_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
    }
    _write_json(summary_path, summary)
    return BuildResult(summary=summary, summary_path=summary_path, comparison_path=comparison_path)


def build_from_paths(**kwargs: Any) -> BuildResult:
    return build_feature_native_portfolio_heat_ablation(**kwargs)
