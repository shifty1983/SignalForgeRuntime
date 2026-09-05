from __future__ import annotations

import argparse
import ast
import datetime as dt
import inspect
import json
import os
from pathlib import Path
from typing import Any


SIZING_REL = Path(
    "src/signalforge/backtesting/all_rule_compliant_structure_universe_sizing.py"
)
MATERIAL_REL = Path(
    "src/signalforge/backtesting/all_rule_compliant_structure_universe_materialization.py"
)
UNIVERSE_REL = Path(
    "src/signalforge/engines/strategy_selection/all_rule_compliant_structure_universe.py"
)
CANDIDATE_REL = Path(
    "artifacts/current_run/04_strategy_family_eligibility/"
    "signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
)

TARGET_CALLS = {
    "summarize_candidate_structures",
    "iter_candidate_structures",
    "discover_construction_source",
}


def read_jsonl_first(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                obj = json.loads(line)
                if isinstance(obj, dict):
                    return obj
    raise RuntimeError(f"no JSON object rows in {path}")


def parse(path: Path):
    if not path.is_file():
        raise RuntimeError(f"required source missing: {path}")
    source = path.read_text(encoding="utf-8", errors="ignore")
    return source, ast.parse(source)


def src(source: str, node: ast.AST | None) -> str:
    return ast.get_source_segment(source, node) if node is not None else ""


def call_records(source: str, tree: ast.Module) -> list[dict[str, Any]]:
    rows = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            name = node.func.attr
        else:
            continue
        if name not in TARGET_CALLS:
            continue

        rows.append({
            "call": name,
            "lineno": getattr(node, "lineno", None),
            "args": [src(source, a) for a in node.args],
            "keywords": {
                kw.arg if kw.arg is not None else "**": src(source, kw.value)
                for kw in node.keywords
            },
            "source": src(source, node),
        })
    return rows


def variable_assignments(source: str, tree: ast.Module) -> list[dict[str, Any]]:
    rows = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        text = src(source, node)
        low = (text or "").lower()
        if any(token in low for token in (
            "strategy_map",
            "construction_source",
            "leg_selection",
            "max_spread_pct",
            "exit_buffer_days",
            "entry_rules",
        )):
            rows.append({
                "lineno": getattr(node, "lineno", None),
                "source": text,
            })
    return rows


def function_source(source: str, tree: ast.Module, name: str) -> str | None:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return src(source, node)
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    sources = {}
    for label, rel in (
        ("sizing", SIZING_REL),
        ("materialization", MATERIAL_REL),
        ("universe", UNIVERSE_REL),
    ):
        path = repo / rel
        source, tree = parse(path)
        sources[label] = {
            "path": str(path),
            "calls": call_records(source, tree),
            "assignments": variable_assignments(source, tree),
            "discover_construction_source": function_source(
                source, tree, "discover_construction_source"
            ),
            "run_sizing": function_source(source, tree, "run_sizing"),
            "run_materialization": function_source(source, tree, "run_materialization"),
            "summarize_candidate_structures": function_source(
                source, tree, "summarize_candidate_structures"
            ),
            "iter_candidate_structures": function_source(
                source, tree, "iter_candidate_structures"
            ),
        }

    candidate_path = repo / CANDIDATE_REL
    candidate = read_jsonl_first(candidate_path) if candidate_path.is_file() else {}

    # Runtime signatures are useful because the historical producer may have
    # evolved while preserving filenames.
    src_path = str(repo / "src")
    if src_path not in os.sys.path:
        os.sys.path.insert(0, src_path)

    runtime = {}
    try:
        import signalforge.backtesting.all_rule_compliant_structure_universe_sizing as sizing
        import signalforge.engines.strategy_selection.all_rule_compliant_structure_universe as universe

        runtime["discover_construction_source_signature"] = str(
            inspect.signature(sizing.discover_construction_source)
        )
        runtime["summarize_candidate_structures_signature"] = str(
            inspect.signature(universe.summarize_candidate_structures)
        )
        runtime["iter_candidate_structures_signature"] = str(
            inspect.signature(universe.iter_candidate_structures)
        )

        # Call discover_construction_source only if every required parameter is
        # safely resolvable from the repository. This is read-only discovery.
        sig = inspect.signature(sizing.discover_construction_source)
        kwargs = {}
        can_call = True
        unresolved = []
        for name, param in sig.parameters.items():
            if name in {"repo", "repository_root", "root"}:
                kwargs[name] = repo
            elif param.default is not inspect._empty:
                continue
            else:
                can_call = False
                unresolved.append(name)

        runtime["discover_construction_source_callable_without_guessing"] = can_call
        runtime["discover_construction_source_unresolved_required"] = unresolved

        if can_call:
            result = sizing.discover_construction_source(**kwargs)
            runtime["discover_construction_source_result_type"] = type(result).__name__
            runtime["discover_construction_source_result_repr"] = repr(result)[:30000]

            if isinstance(result, dict):
                runtime["discover_construction_source_result_keys"] = sorted(result.keys())
                for key, value in result.items():
                    if "strategy" in str(key).lower() or "map" in str(key).lower():
                        runtime.setdefault("strategy_map_like_values", {})[str(key)] = repr(value)[:20000]
            elif isinstance(result, (tuple, list)):
                runtime["discover_construction_source_result_length"] = len(result)
                runtime["discover_construction_source_result_items"] = [
                    {
                        "index": i,
                        "type": type(v).__name__,
                        "repr": repr(v)[:10000],
                    }
                    for i, v in enumerate(result)
                ]
    except Exception as exc:
        runtime["runtime_error"] = f"{type(exc).__name__}: {exc}"

    strategy_map_candidate_fields = {
        k: v
        for k, v in candidate.items()
        if "strategy" in k.lower()
        or "execution" in k.lower()
        or "holding" in k.lower()
        or "policy" in k.lower()
        or "map" in k.lower()
    }

    report = {
        "audit": "signalforge_historical_strategy_map_contract_audit_v1_0_82",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "sources": sources,
        "runtime": runtime,
        "current_candidate_strategy_related_fields": strategy_map_candidate_fields,
        "recommended_next_action": (
            "Use the exact strategy_map object/path/variable supplied by historical "
            "run_sizing/run_materialization to replay summarize_candidate_structures. "
            "Do not synthesize a strategy_map from current Stage 04 fields."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_strategy_map_contract_audit_v1082_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_strategy_map_contract_audit_v1082.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")

    print("--- historical strategy-map contract audit v1.0.82 ---")
    print("mutation: none")
    print()

    for label in ("sizing", "materialization"):
        rec = sources[label]
        print(f"--- {label} calls ---")
        for call in rec["calls"]:
            print(f"line {call['lineno']}: {call['source']}")
        print()
        print(f"--- {label} strategy-map / construction assignments ---")
        if rec["assignments"]:
            for row in rec["assignments"]:
                print(f"line {row['lineno']}: {row['source']}")
        else:
            print("NONE")
        print()

    print("--- discover_construction_source source ---")
    print(sources["sizing"]["discover_construction_source"] or "ABSENT")
    print()

    print("--- runtime signatures ---")
    for key, value in runtime.items():
        if "signature" in key or "callable_without_guessing" in key or "unresolved_required" in key:
            print(f"{key}: {value}")

    if "discover_construction_source_result_type" in runtime:
        print()
        print("--- discover_construction_source runtime result ---")
        print(f"type: {runtime['discover_construction_source_result_type']}")
        print(runtime.get("discover_construction_source_result_repr", ""))

    print()
    print("--- current candidate strategy-related fields ---")
    for key in sorted(strategy_map_candidate_fields):
        value = strategy_map_candidate_fields[key]
        text = repr(value)
        if len(text) > 3000:
            text = text[:3000] + "..."
        print(f"{key}: {text}")

    print()
    print(f"full report: {out_path}")
    print("next action: bind v1.0.81 replay to the exact historical strategy_map source shown above.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
