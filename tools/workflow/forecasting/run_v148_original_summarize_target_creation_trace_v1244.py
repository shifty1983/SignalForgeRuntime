
from __future__ import annotations

import argparse
import ast
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.244"

V1243_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_cursor_boundary_residual_trace_v1243/"
    "v148_cursor_eligible_row_residual_trace_evidence_v1243.json"
)
V1243_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_cursor_boundary_residual_trace_v1243/"
    "v148_cursor_eligible_row_residual_trace_summary_v1243.json"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_original_summarize_target_creation_trace_v1244"
)

CLASS_NAME = "ChronologySafeForecastHistoryStore"
METHOD_NAME = "_summarize"

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def source_segment(source: str, node: ast.AST) -> str:
    try:
        return ast.get_source_segment(source, node) or ast.unparse(node)
    except Exception:
        return ""


def find_class(tree: ast.Module, name: str) -> ast.ClassDef | None:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    return None


def find_method(cls: ast.ClassDef, name: str) -> ast.FunctionDef | None:
    for node in cls.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    return None


def module_assignments(tree: ast.Module, source: str) -> dict[str, dict[str, Any]]:
    out = {}

    for node in tree.body:
        names = []
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name):
                names.append(node.target.id)

        for name in names:
            out[name] = {
                "line": getattr(node, "lineno", None),
                "source": source_segment(source, node),
            }

    return out


def class_assignments(cls: ast.ClassDef, source: str) -> dict[str, dict[str, Any]]:
    out = {}

    for node in cls.body:
        names = []
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name):
                names.append(node.target.id)

        for name in names:
            out[name] = {
                "line": getattr(node, "lineno", None),
                "source": source_segment(source, node),
            }

    return out


def module_functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def method_inventory(method: ast.FunctionDef, source: str) -> dict[str, Any]:
    loaded_names = set()
    calls = []
    loops = []
    dict_nodes = []
    comprehensions = []
    returns = []
    branches = []
    assignments = []

    for node in ast.walk(method):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            loaded_names.add(node.id)

        if isinstance(node, ast.Call):
            calls.append({
                "line": node.lineno,
                "source": source_segment(source, node)[:5000],
            })

        if isinstance(node, (ast.For, ast.While)):
            loops.append({
                "line": node.lineno,
                "source": source_segment(source, node)[:8000],
            })

        if isinstance(node, ast.Dict):
            dict_nodes.append({
                "line": getattr(node, "lineno", None),
                "source": source_segment(source, node)[:5000],
            })

        if isinstance(
            node,
            (ast.DictComp, ast.ListComp, ast.SetComp, ast.GeneratorExp),
        ):
            comprehensions.append({
                "line": node.lineno,
                "kind": type(node).__name__,
                "source": source_segment(source, node)[:8000],
            })

        if isinstance(node, ast.Return):
            returns.append({
                "line": node.lineno,
                "source": source_segment(source, node)[:5000],
            })

        if isinstance(node, (ast.If, ast.IfExp)):
            branches.append({
                "line": node.lineno,
                "source": source_segment(source, node)[:8000],
            })

        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            assignments.append({
                "line": getattr(node, "lineno", None),
                "source": source_segment(source, node)[:8000],
            })

    return {
        "loaded_names": sorted(loaded_names),
        "calls": calls,
        "loops": loops,
        "dict_nodes": dict_nodes,
        "comprehensions": comprehensions,
        "returns": returns,
        "branches": branches,
        "assignments": assignments,
    }


def referenced_contracts(
    inventory: dict[str, Any],
    module_consts: dict[str, dict[str, Any]],
    class_consts: dict[str, dict[str, Any]],
    funcs: dict[str, ast.FunctionDef],
    source: str,
) -> dict[str, Any]:
    loaded = set(inventory["loaded_names"])

    referenced_module_constants = {
        name: rec
        for name, rec in module_consts.items()
        if name in loaded
    }

    referenced_class_constants = {
        name: rec
        for name, rec in class_consts.items()
        if name in loaded
    }

    called_names = set()
    for call in inventory["calls"]:
        text = call["source"]
        head = text.split("(", 1)[0].strip()
        if "." not in head and head.isidentifier():
            called_names.add(head)

    helper_sources = {}
    for name in sorted(called_names):
        if name in funcs:
            node = funcs[name]
            helper_sources[name] = {
                "line": node.lineno,
                "end_line": getattr(node, "end_lineno", node.lineno),
                "source": source_segment(source, node),
            }

    return {
        "module_constants": referenced_module_constants,
        "class_constants": referenced_class_constants,
        "helper_functions": helper_sources,
    }


def classify_target_creation(
    method_source: str,
    inventory: dict[str, Any],
    contracts: dict[str, Any],
) -> dict[str, Any]:
    lower = method_source.lower()

    seeded_target_universe = False
    target_mapping = False
    default_summary_creation = False
    direct_row_value_only = False

    seed_signals = []
    mapping_signals = []
    default_signals = []

    for name, rec in contracts["module_constants"].items():
        lname = name.lower()
        src = rec["source"].lower()

        if any(tok in lname for tok in ("target", "forecast", "field")):
            if any(ch in src for ch in ("[", "{", "(")):
                seeded_target_universe = True
                seed_signals.append({
                    "name": name,
                    "source": rec["source"],
                })

        if any(tok in lname for tok in ("map", "mapping", "target")):
            if "{" in src and ":" in src:
                target_mapping = True
                mapping_signals.append({
                    "name": name,
                    "source": rec["source"],
                })

    for name, rec in contracts["class_constants"].items():
        lname = name.lower()
        src = rec["source"].lower()

        if any(tok in lname for tok in ("target", "forecast", "field")):
            seeded_target_universe = True
            seed_signals.append({
                "name": name,
                "source": rec["source"],
            })

        if "{" in src and ":" in src:
            target_mapping = True
            mapping_signals.append({
                "name": name,
                "source": rec["source"],
            })

    for rec in inventory["assignments"] + inventory["comprehensions"]:
        src = rec["source"]
        lsrc = src.lower()

        if any(
            phrase in lsrc
            for phrase in (
                "for target in",
                "for field in",
                "for name in",
            )
        ):
            seeded_target_universe = True
            seed_signals.append({
                "line": rec.get("line"),
                "source": src,
            })

        if any(
            phrase in lsrc
            for phrase in (
                "target_map",
                "mapping.get",
                ".get(target",
                ".get(field",
            )
        ):
            target_mapping = True
            mapping_signals.append({
                "line": rec.get("line"),
                "source": src,
            })

        if any(
            phrase in lsrc
            for phrase in (
                "n=0",
                "'n': 0",
                '"n": 0',
                "mean=0",
                "'mean': 0",
                '"mean": 0',
                "targetsummary(",
            )
        ):
            default_summary_creation = True
            default_signals.append({
                "line": rec.get("line"),
                "source": src,
            })

    direct_row_value_only = (
        "row.values.items()" in method_source
        and not seeded_target_universe
        and not target_mapping
    )

    if target_mapping and seeded_target_universe:
        classification = "seeded_target_universe_with_mapping"
    elif seeded_target_universe:
        classification = "seeded_target_universe"
    elif target_mapping:
        classification = "target_name_mapping_or_aliasing"
    elif default_summary_creation:
        classification = "default_summary_creation"
    elif direct_row_value_only:
        classification = "direct_row_value_keys_only"
    else:
        classification = "requires_exact_source_review"

    return {
        "classification": classification,
        "seeded_target_universe": seeded_target_universe,
        "target_mapping": target_mapping,
        "default_summary_creation": default_summary_creation,
        "direct_row_value_only": direct_row_value_only,
        "seed_signals": seed_signals,
        "mapping_signals": mapping_signals,
        "default_signals": default_signals,
    }


def residual_target_union(ev1243: dict[str, Any]) -> list[str]:
    targets = set()

    for rec in ev1243.get("results") or []:
        for target in rec.get("reported_missing_targets") or []:
            targets.add(str(target))

    return sorted(targets)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1243_evidence": repo / V1243_EVIDENCE_REL,
        "v1243_summary": repo / V1243_SUMMARY_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1243 = read_json(required["v1243_summary"])
    ev1243 = read_json(required["v1243_evidence"])

    if s1243.get("decision") != "V148_CURSOR_ELIGIBLE_ROW_TRACE_BLOCKED":
        raise RuntimeError("v1.0.243 is not in expected blocked state")

    if (
        s1243.get("root_class")
        != "reported_original_target_has_no_nonnull_value_in_eligible_prefix"
    ):
        raise RuntimeError(
            "v1.0.243 did not bind the anomalous target-creation condition"
        )

    print("--- v1.4.8 original summarize target-creation trace v1.0.244 ---")
    print("Forecast replay:              NO")
    print("history read:                 NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print()

    source = required["core"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source)

    cls = find_class(tree, CLASS_NAME)
    if cls is None:
        raise RuntimeError(f"{CLASS_NAME} class not found")

    method = find_method(cls, METHOD_NAME)
    if method is None:
        raise RuntimeError(f"{CLASS_NAME}.{METHOD_NAME} not found")

    module_consts = module_assignments(tree, source)
    class_consts = class_assignments(cls, source)
    funcs = module_functions(tree)

    inventory = method_inventory(method, source)
    contracts = referenced_contracts(
        inventory,
        module_consts,
        class_consts,
        funcs,
        source,
    )

    method_source = source_segment(source, method)
    target_creation = classify_target_creation(
        method_source,
        inventory,
        contracts,
    )

    missing_targets = residual_target_union(ev1243)

    print("--- accepted _summarize implementation ---")
    print(method_source)
    print()

    print("--- referenced target/field contracts ---")
    print(
        json.dumps(
            contracts,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )
    print()

    print("--- target-creation classification ---")
    print(
        json.dumps(
            target_creation,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )
    print()

    print("--- anomalous original-only targets ---")
    print(json.dumps(missing_targets, indent=2))
    print()

    # Search the exact residual target names in method + referenced contracts.
    target_references = {}
    searchable_chunks = {
        "_summarize": method_source,
    }

    for name, rec in contracts["module_constants"].items():
        searchable_chunks[f"module:{name}"] = rec["source"]

    for name, rec in contracts["class_constants"].items():
        searchable_chunks[f"class:{name}"] = rec["source"]

    for name, rec in contracts["helper_functions"].items():
        searchable_chunks[f"helper:{name}"] = rec["source"]

    for target in missing_targets:
        hits = []
        for label, text in searchable_chunks.items():
            if target in text:
                hits.append({
                    "location": label,
                    "source": text,
                })
        target_references[target] = hits

    blockers = []
    warnings = []

    if not missing_targets:
        blockers.append("no_anomalous_targets_recovered_from_v1243")

    if target_creation["classification"] == "requires_exact_source_review":
        blockers.append(
            "target_creation_rule_not_statically_classified"
        )

    if target_creation["classification"] == "direct_row_value_keys_only":
        blockers.append(
            "accepted_summarize_appears_row_value_only_but_v1243_proved_otherwise"
        )

    if (
        target_creation["target_mapping"]
        or target_creation["seeded_target_universe"]
        or target_creation["default_summary_creation"]
    ):
        decision = (
            "V148_ORIGINAL_SUMMARIZE_TARGET_CREATION_RULE_BOUND"
        )
        next_gate = (
            "BUILD_CORRECTED_ROLLING_SUMMARY_WITH_EXACT_TARGET_CREATION_CONTRACT"
        )
    else:
        decision = (
            "V148_ORIGINAL_SUMMARIZE_TARGET_CREATION_TRACE_BLOCKED"
        )
        next_gate = (
            "INSPECT_ONLY_REFERENCED_SUMMARIZE_HELPER_OR_CONSTANT"
        )

    ready = not blockers and decision.endswith("_BOUND")

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_original_summarize_target_creation_trace_evidence"
        ),
        "runtime_version": VERSION,
        "anomalous_original_only_targets": missing_targets,
        "summarize_method": {
            "class": CLASS_NAME,
            "method": METHOD_NAME,
            "line": method.lineno,
            "end_line": getattr(method, "end_lineno", method.lineno),
            "source": method_source,
        },
        "method_inventory": inventory,
        "referenced_contracts": contracts,
        "target_creation": target_creation,
        "target_references": target_references,
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_original_summarize_target_creation_trace_evidence_v1244.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_original_summarize_target_creation_trace_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_creation_classification": target_creation["classification"],
        "seeded_target_universe": target_creation["seeded_target_universe"],
        "target_mapping": target_creation["target_mapping"],
        "default_summary_creation": target_creation["default_summary_creation"],
        "anomalous_target_count": len(missing_targets),
        "anomalous_targets": missing_targets,
        "full_history_materialization_authorized": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_original_summarize_target_creation_trace_summary_v1244.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"target_creation_class:        "
        f"{target_creation['classification']}"
    )
    print(
        f"seeded_target_universe:       "
        f"{target_creation['seeded_target_universe']}"
    )
    print(
        f"target_mapping:               "
        f"{target_creation['target_mapping']}"
    )
    print(
        f"default_summary_creation:     "
        f"{target_creation['default_summary_creation']}"
    )
    print(f"anomalous_target_count:       {len(missing_targets)}")
    print(f"anomalous_targets:            {missing_targets}")
    print("Forecast replay used:         False")
    print("history read used:            False")
    print("full_history_authorized:      False")
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
