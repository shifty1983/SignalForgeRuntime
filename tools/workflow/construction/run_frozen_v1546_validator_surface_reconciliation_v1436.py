
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import inspect
import json
import re
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.436"

V1435_REL = Path(
    "artifacts/current_run/"
    "06_bounded_candidate_generator_core_workflow_closure_v1435/"
    "bounded_candidate_generator_core_workflow_closure_result_v1435.json"
)
CORE_GENERATOR_REL = Path(
    "src/signalforge/engines/construction/bounded_candidate_generator.py"
)
CORE_REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)
ENGINE_REL = Path(
    "src/signalforge/engines/construction/streaming_construction_v1546.py"
)
CONSTRUCTION_ROOT_REL = Path(
    "src/signalforge/engines/construction"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "06_frozen_v1546_validator_surface_reconciliation_v1436"
)

EXPECTED_OPERATORS = (
    "bear_call_credit_spread",
    "bear_put_debit_spread",
    "bull_call_debit_spread",
    "bull_put_credit_spread",
    "call_calendar",
    "long_call",
    "long_put",
    "long_straddle",
    "long_strangle",
    "put_calendar",
    "call_diagonal",
    "iron_butterfly",
    "iron_condor",
    "long_call_butterfly",
    "long_put_butterfly",
    "put_diagonal",
)

VALIDATOR_TERMS = (
    "valid",
    "validator",
    "validate",
    "rule",
    "compliant",
    "constraint",
    "admiss",
    "leg",
    "structure",
)

GENERATOR_TERMS = (
    "generate",
    "generator",
    "build",
    "construct",
    "candidate",
    "family",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def import_module(repo: Path, module_name: str, expected_path: Path):
    src_root = repo / "src"
    src_text = str(src_root)

    if src_text not in sys.path:
        sys.path.insert(0, src_text)

    importlib.invalidate_caches()

    if module_name in sys.modules:
        del sys.modules[module_name]

    module = importlib.import_module(module_name)

    loaded = Path(
        getattr(module, "__file__", "")
    ).resolve()

    if loaded != expected_path.resolve():
        raise RuntimeError(
            f"module path mismatch for {module_name}: "
            f"{loaded} != {expected_path.resolve()}"
        )

    return module


def callable_record(
    owner_name: str,
    name: str,
    value: Any,
) -> dict[str, Any]:
    try:
        signature = str(inspect.signature(value))
    except Exception:
        signature = None

    try:
        module = inspect.getmodule(value)
        module_name = getattr(module, "__name__", None)
        source_file = inspect.getsourcefile(value)
        source_lines, source_line = inspect.getsourcelines(value)
        source_excerpt = "".join(source_lines[:80])
    except Exception:
        module_name = None
        source_file = None
        source_line = None
        source_excerpt = None

    low = name.lower()
    return {
        "owner": owner_name,
        "name": name,
        "qualname": getattr(value, "__qualname__", None),
        "module": module_name,
        "signature": signature,
        "source_file": source_file,
        "source_line": source_line,
        "validator_name_hit": any(term in low for term in VALIDATOR_TERMS),
        "generator_name_hit": any(term in low for term in GENERATOR_TERMS),
        "source_excerpt": source_excerpt,
    }


def runtime_callable_inventory(engine: Any) -> list[dict[str, Any]]:
    out = []

    for name in dir(engine):
        if name.startswith("__"):
            continue

        try:
            value = getattr(engine, name)
        except Exception:
            continue

        if callable(value):
            out.append(
                callable_record(
                    type(engine).__name__,
                    name,
                    value,
                )
            )

    return sorted(
        out,
        key=lambda r: (
            not r["validator_name_hit"],
            not r["generator_name_hit"],
            r["name"],
        ),
    )


def ast_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = ast_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Call):
        return ast_name(node.func)
    return ""


def safe_literal(node: ast.AST) -> Any:
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def analyze_python_file(path: Path, repo: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    tree = ast.parse(text, filename=str(path))

    definitions = []
    imports = []
    calls = []
    operator_hits = {}

    for operator_id in EXPECTED_OPERATORS:
        lines = [
            idx
            for idx, line in enumerate(text.splitlines(), 1)
            if operator_id in line
        ]
        if lines:
            operator_hits[operator_id] = lines

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            low = node.name.lower()
            args = [
                arg.arg
                for arg in (
                    list(node.args.posonlyargs)
                    + list(node.args.args)
                    + list(node.args.kwonlyargs)
                )
            ]
            definitions.append({
                "name": node.name,
                "line": node.lineno,
                "args": args,
                "validator_name_hit":
                    any(term in low for term in VALIDATOR_TERMS),
                "generator_name_hit":
                    any(term in low for term in GENERATOR_TERMS),
            })

        elif isinstance(node, ast.ClassDef):
            definitions.append({
                "name": node.name,
                "line": node.lineno,
                "args": [],
                "validator_name_hit":
                    any(
                        term in node.name.lower()
                        for term in VALIDATOR_TERMS
                    ),
                "generator_name_hit":
                    any(
                        term in node.name.lower()
                        for term in GENERATOR_TERMS
                    ),
                "definition_type": "class",
            })

        elif isinstance(node, ast.ImportFrom):
            imports.append({
                "line": node.lineno,
                "module": node.module,
                "names": [
                    {
                        "name": alias.name,
                        "asname": alias.asname,
                    }
                    for alias in node.names
                ],
                "level": node.level,
            })

        elif isinstance(node, ast.Import):
            imports.append({
                "line": node.lineno,
                "module": None,
                "names": [
                    {
                        "name": alias.name,
                        "asname": alias.asname,
                    }
                    for alias in node.names
                ],
                "level": 0,
            })

        elif isinstance(node, ast.Call):
            call_name = ast_name(node.func)
            low = call_name.lower()

            if (
                any(term in low for term in VALIDATOR_TERMS)
                or any(term in low for term in GENERATOR_TERMS)
            ):
                calls.append({
                    "line": node.lineno,
                    "call": call_name,
                    "arg_count": len(node.args),
                    "keyword_names": [
                        kw.arg
                        for kw in node.keywords
                    ],
                })

    return {
        "path": str(path.resolve()),
        "relative_path": str(path.resolve().relative_to(repo)),
        "sha256": sha256_file(path),
        "definitions": definitions,
        "imports": imports,
        "interesting_calls": calls,
        "operator_literal_hits": operator_hits,
    }


def scan_construction_package(
    repo: Path,
    root: Path,
) -> list[dict[str, Any]]:
    records = []

    for path in sorted(root.rglob("*.py")):
        try:
            rec = analyze_python_file(
                path,
                repo,
            )
        except Exception as exc:
            rec = {
                "path": str(path.resolve()),
                "relative_path": str(
                    path.resolve().relative_to(repo)
                ),
                "analysis_error":
                    f"{type(exc).__name__}:{exc}",
            }

        records.append(rec)

    return records


def definition_candidates(
    package_scan: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out = []

    for file_record in package_scan:
        rel = file_record.get("relative_path")

        for definition in file_record.get("definitions", []):
            if (
                definition.get("validator_name_hit")
                or definition.get("generator_name_hit")
            ):
                out.append({
                    "relative_path": rel,
                    **definition,
                })

    return sorted(
        out,
        key=lambda r: (
            not r.get("validator_name_hit", False),
            not r.get("generator_name_hit", False),
            r.get("relative_path", ""),
            r.get("line", 0),
        ),
    )


def operator_source_map(
    package_scan: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    out = {
        operator_id: []
        for operator_id in EXPECTED_OPERATORS
    }

    for rec in package_scan:
        rel = rec.get("relative_path")
        for operator_id, lines in (
            rec.get("operator_literal_hits", {})
            .items()
        ):
            out[operator_id].append({
                "relative_path": rel,
                "lines": lines,
            })

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1435_path = repo / V1435_REL
    generator_path = repo / CORE_GENERATOR_REL
    registry_path = repo / CORE_REGISTRY_REL
    engine_path = repo / ENGINE_REL
    construction_root = repo / CONSTRUCTION_ROOT_REL

    for label, path in (
        ("v1435 generator-core closure", v1435_path),
        ("bounded candidate-generator core", generator_path),
        ("topology registry core", registry_path),
        ("frozen v1.5.46 Construction engine", engine_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    if not construction_root.is_dir():
        raise RuntimeError(
            f"Construction package root missing: {construction_root}"
        )

    v1435 = read_json(v1435_path)

    blockers = []

    if v1435.get("is_ready") is not True:
        blockers.append("v1435_not_ready")

    if v1435.get("decision") != (
        "FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_"
        "DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1435_decision_mismatch")

    if v1435.get(
        "bounded_candidate_generator_core_status"
    ) != "COMPLETE_ACCEPTED":
        blockers.append(
            "v1435_generator_core_not_complete_accepted"
        )

    if v1435.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        blockers.append(
            "v1435_rebuild_not_active_update"
        )

    if v1435.get(
        "frozen_v1546_validator_binding"
    ) is not False:
        blockers.append(
            "v1435_validator_binding_already_true"
        )

    if v1435.get(
        "live_candidate_generation_authorized"
    ) is not False:
        blockers.append(
            "v1435_live_generation_authorized"
        )

    if blockers:
        raise RuntimeError(
            "v1436 preflight blocked: "
            + "; ".join(blockers)
        )

    generator = import_module(
        repo,
        "signalforge.engines.construction.bounded_candidate_generator",
        generator_path,
    )
    registry = import_module(
        repo,
        "signalforge.engines.construction.search_topology_registry",
        registry_path,
    )
    engine_module = import_module(
        repo,
        "signalforge.engines.construction.streaming_construction_v1546",
        engine_path,
    )

    if tuple(generator.operator_ids()) != EXPECTED_OPERATORS:
        raise RuntimeError(
            "bounded generator operator set changed"
        )

    if tuple(registry.operator_ids()) != EXPECTED_OPERATORS:
        raise RuntimeError(
            "topology registry operator set changed"
        )

    generator_validation = tuple(
        generator.validate_core_contract()
    )
    registry_validation = tuple(
        registry.validate_registry()
    )

    if generator_validation:
        raise RuntimeError(
            "bounded generator self-validation blocked: "
            + "; ".join(generator_validation)
        )

    if registry_validation:
        raise RuntimeError(
            "topology registry self-validation blocked: "
            + "; ".join(registry_validation)
        )

    engine_cls = getattr(
        engine_module,
        "StreamingRuleCompliantConstructionEngine",
        None,
    )

    if engine_cls is None:
        raise RuntimeError(
            "StreamingRuleCompliantConstructionEngine missing"
        )

    engine = engine_cls()

    runtime_family_order = tuple(
        engine.family_execution_order()
    )

    runtime_inventory = runtime_callable_inventory(
        engine
    )

    package_scan = scan_construction_package(
        repo,
        construction_root,
    )

    definitions = definition_candidates(
        package_scan
    )

    op_source_map = operator_source_map(
        package_scan
    )

    validator_runtime_callables = [
        rec
        for rec in runtime_inventory
        if rec["validator_name_hit"]
    ]

    generator_runtime_callables = [
        rec
        for rec in runtime_inventory
        if rec["generator_name_hit"]
    ]

    validator_definitions = [
        rec
        for rec in definitions
        if rec.get("validator_name_hit")
    ]

    generator_definitions = [
        rec
        for rec in definitions
        if rec.get("generator_name_hit")
    ]

    engine_analysis = next(
        (
            rec
            for rec in package_scan
            if rec.get("relative_path")
            == str(ENGINE_REL)
        ),
        None,
    )

    if engine_analysis is None:
        blockers.append(
            "engine_source_missing_from_package_scan"
        )

    # Readiness here means the frozen validator surface is sufficiently
    # attributed to construct an exact adapter in the next gate. We do NOT
    # invoke guessed validators in this discovery stage.
    validator_surface_discovered = bool(
        validator_runtime_callables
        or validator_definitions
    )

    all_operator_source_provenance = all(
        op_source_map.get(operator_id)
        for operator_id in EXPECTED_OPERATORS
    )

    exact_family_order_matches = (
        tuple(
            family_id
            for family_id in runtime_family_order
            if family_id in EXPECTED_OPERATORS
        )
        == EXPECTED_OPERATORS
    )

    if not validator_surface_discovered:
        blockers.append(
            "no_validator_surface_discovered_in_runtime_or_source"
        )

    if not all_operator_source_provenance:
        missing = [
            op
            for op in EXPECTED_OPERATORS
            if not op_source_map.get(op)
        ]
        blockers.append(
            "operator_source_provenance_missing:"
            + ",".join(missing)
        )

    # We intentionally do not require the 20-family runtime order to equal
    # the 16 bounded registry because four unbounded families remain present
    # in the frozen engine.
    if not set(EXPECTED_OPERATORS).issubset(
        set(runtime_family_order)
    ):
        missing = sorted(
            set(EXPECTED_OPERATORS)
            - set(runtime_family_order)
        )
        blockers.append(
            "bounded_operators_missing_from_runtime_family_order:"
            + ",".join(missing)
        )

    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest = {
        "artifact_type":
            "signalforge_frozen_v1546_validator_surface_reconciliation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "FROZEN_V1546_VALIDATOR_SURFACE_ATTRIBUTED_READY_FOR_EXACT_GENERATOR_BINDING"
            if ready
            else "FROZEN_V1546_VALIDATOR_SURFACE_RECONCILIATION_BLOCKED"
        ),
        "authorities": {
            "v1435_generator_core_closure": {
                "path": str(v1435_path.resolve()),
                "sha256": sha256_file(v1435_path),
            },
            "bounded_candidate_generator": {
                "path": str(generator_path.resolve()),
                "sha256": sha256_file(generator_path),
            },
            "topology_registry": {
                "path": str(registry_path.resolve()),
                "sha256": sha256_file(registry_path),
            },
            "frozen_v1546_engine": {
                "path": str(engine_path.resolve()),
                "sha256": sha256_file(engine_path),
            },
        },
        "runtime_engine": {
            "class":
                "StreamingRuleCompliantConstructionEngine",
            "family_execution_order":
                list(runtime_family_order),
            "family_count":
                len(runtime_family_order),
            "bounded_operator_subset_count":
                len(
                    set(runtime_family_order)
                    & set(EXPECTED_OPERATORS)
                ),
            "runtime_callable_count":
                len(runtime_inventory),
            "validator_named_callable_count":
                len(validator_runtime_callables),
            "generator_named_callable_count":
                len(generator_runtime_callables),
            "runtime_callables":
                runtime_inventory,
        },
        "construction_package_scan": {
            "python_file_count":
                len(package_scan),
            "interesting_definition_count":
                len(definitions),
            "validator_definition_count":
                len(validator_definitions),
            "generator_definition_count":
                len(generator_definitions),
            "interesting_definitions":
                definitions,
            "files":
                package_scan,
        },
        "operator_source_provenance":
            op_source_map,
        "binding_readiness": {
            "validator_surface_discovered":
                validator_surface_discovered,
            "all_16_operator_source_provenance":
                all_operator_source_provenance,
            "all_16_operators_present_in_runtime_family_order":
                set(EXPECTED_OPERATORS).issubset(
                    set(runtime_family_order)
                ),
            "exact_bounded_subset_order_matches":
                exact_family_order_matches,
            "exact_adapter_installed":
                False,
            "synthetic_candidates_passed_frozen_validators":
                False,
        },
        "governance": {
            "validator_invocation_executed":
                False,
            "guessed_validator_adapter_installed":
                False,
            "live_current_universe_used":
                False,
            "live_candidate_generation":
                False,
            "workflow_mutation":
                False,
            "source_mutation":
                False,
            "strategy_family_eligibility_authority":
                False,
            "historical_expectancy_input":
                False,
        },
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "INSTALL_EXACT_V1546_VALIDATOR_ADAPTER_AND_RUN_SYNTHETIC_PARITY"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1436_BLOCKERS"
        ),
    }

    manifest_path = (
        out_dir
        / "frozen_v1546_validator_surface_reconciliation_v1436.json"
    )
    write_json(
        manifest_path,
        manifest,
    )

    result = {
        "artifact_type":
            "signalforge_frozen_v1546_validator_surface_reconciliation_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            manifest["decision"],
        "runtime_family_count":
            len(runtime_family_order),
        "bounded_operator_subset_count":
            len(
                set(runtime_family_order)
                & set(EXPECTED_OPERATORS)
            ),
        "runtime_callable_count":
            len(runtime_inventory),
        "validator_named_runtime_callable_count":
            len(validator_runtime_callables),
        "generator_named_runtime_callable_count":
            len(generator_runtime_callables),
        "construction_python_file_count":
            len(package_scan),
        "validator_definition_count":
            len(validator_definitions),
        "generator_definition_count":
            len(generator_definitions),
        "all_16_operator_source_provenance":
            all_operator_source_provenance,
        "all_16_operators_present_in_runtime_family_order":
            set(EXPECTED_OPERATORS).issubset(
                set(runtime_family_order)
            ),
        "validator_surface_discovered":
            validator_surface_discovered,
        "exact_validator_adapter_installed":
            False,
        "validator_invocation_executed":
            False,
        "synthetic_candidates_passed_frozen_validators":
            False,
        "live_current_universe_used":
            False,
        "live_candidate_generation":
            False,
        "source_mutation":
            False,
        "workflow_mutation":
            False,
        "manifest":
            str(manifest_path),
        "manifest_sha256":
            sha256_file(manifest_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            manifest["next_gate"],
    }

    result_path = (
        out_dir
        / "frozen_v1546_validator_surface_reconciliation_result_v1436.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- Frozen v1.5.46 validator-surface reconciliation "
        "v1.0.436 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"runtime_family_count:             "
        f"{len(runtime_family_order)}"
    )
    print(
        f"bounded_operator_subset_count:    "
        f"{result['bounded_operator_subset_count']}"
    )
    print(
        f"runtime_callable_count:           "
        f"{len(runtime_inventory)}"
    )
    print(
        "validator_named_runtime_callable_count:"
        f"{len(validator_runtime_callables)}"
    )
    print(
        "generator_named_runtime_callable_count:"
        f"{len(generator_runtime_callables)}"
    )
    print(
        f"construction_python_file_count:   "
        f"{len(package_scan)}"
    )
    print(
        f"validator_definition_count:       "
        f"{len(validator_definitions)}"
    )
    print(
        f"generator_definition_count:       "
        f"{len(generator_definitions)}"
    )
    print(
        "all_16_operator_source_provenance:"
        f"{all_operator_source_provenance}"
    )
    print(
        "all_16_operators_present_in_runtime_family_order:"
        f"{result['all_16_operators_present_in_runtime_family_order']}"
    )
    print(
        f"validator_surface_discovered:     "
        f"{validator_surface_discovered}"
    )
    print("exact_validator_adapter_installed:False")
    print("validator_invocation_executed:    False")
    print(
        "synthetic_candidates_passed_frozen_validators:False"
    )
    print("live_current_universe_used:       False")
    print("live_candidate_generation:        False")
    print("source_mutation:                  False")
    print("workflow_mutation:                False")
    print(
        f"blocker_count:                     "
        f"{len(blockers)}"
    )

    print()
    print("--- runtime validator/generator callable surface ---")
    for rec in runtime_inventory:
        if not (
            rec["validator_name_hit"]
            or rec["generator_name_hit"]
        ):
            continue

        print(
            f"{rec['name']}: "
            f"signature={rec['signature']} "
            f"module={rec['module']} "
            f"source={rec['source_file']}:{rec['source_line']} "
            f"validator_hit={rec['validator_name_hit']} "
            f"generator_hit={rec['generator_name_hit']}"
        )

    print()
    print("--- package validator/generator definitions ---")
    for rec in definitions:
        print(
            f"{rec['relative_path']}:{rec['line']} "
            f"{rec['name']}({','.join(rec.get('args') or [])}) "
            f"validator_hit={rec.get('validator_name_hit')} "
            f"generator_hit={rec.get('generator_name_hit')}"
        )

    print()
    print("--- operator source provenance ---")
    for operator_id in EXPECTED_OPERATORS:
        refs = op_source_map.get(operator_id) or []
        summary = "; ".join(
            f"{ref['relative_path']}:{ref['lines']}"
            for ref in refs
        )
        print(
            f"{operator_id}: {summary}"
        )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(
        f"manifest:                          "
        f"{manifest_path}"
    )
    print(
        f"next_gate:                         "
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                          "
        f"{result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
