
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.71"

V1069_REL = Path(
    "tools/workflow/construction/"
    "run_stage05_construction_preflight_v1069.py"
)
V1120_REL = Path(
    "tools/workflow/construction/"
    "run_exact_current_option_chain_materialization_v1120.py"
)
CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "05_stage05_current_chain_consumer_binding_v1071"
)


def function_source(text: str, name: str) -> dict[str, Any] | None:
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return {
                "name": name,
                "lineno": node.lineno,
                "end_lineno": getattr(node, "end_lineno", None),
                "signature": ast.unparse(node.args),
                "source": ast.get_source_segment(text, node) or "",
            }
    return None


def module_functions(text: str) -> list[str]:
    tree = ast.parse(text)
    return [
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def names_used_in_function(text: str, name: str) -> dict[str, Any]:
    tree = ast.parse(text)
    target = None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            target = node
            break

    if target is None:
        return {}

    attrs = []
    calls = []
    names = []

    for node in ast.walk(target):
        if isinstance(node, ast.Attribute):
            try:
                attrs.append(ast.unparse(node))
            except Exception:
                pass
        elif isinstance(node, ast.Call):
            try:
                calls.append(ast.unparse(node.func))
            except Exception:
                pass
        elif isinstance(node, ast.Name):
            names.append(node.id)

    return {
        "attributes": sorted(set(attrs)),
        "calls": sorted(set(calls)),
        "names": sorted(set(names)),
    }


def chain_schema(path: Path, max_rows: int = 5000) -> dict[str, Any]:
    keys = set()
    rows = 0
    symbols = set()
    expirations = set()

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if not isinstance(row, dict):
                continue

            rows += 1
            keys.update(row.keys())

            symbol = (
                row.get("symbol")
                or row.get("underlying_symbol")
                or row.get("ticker")
            )
            if symbol:
                symbols.add(str(symbol))

            exp = row.get("expiration")
            if exp:
                expirations.add(str(exp))

            if rows >= max_rows:
                break

    return {
        "sample_rows": rows,
        "keys": sorted(keys),
        "sample_symbol_count": len(symbols),
        "sample_expiration_count": len(expirations),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1069 = repo / V1069_REL
    v1120 = repo / V1120_REL
    chain = repo / CURRENT_CHAIN_REL

    for label, path in (
        ("v1069 runner", v1069),
        ("v1120 producer", v1120),
        ("accepted current chain", chain),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    text1069 = v1069.read_text(encoding="utf-8-sig", errors="ignore")
    text1120 = v1120.read_text(encoding="utf-8-sig", errors="ignore")

    load_helpers = function_source(text1069, "load_stage04_helpers")
    worker = function_source(text1069, "worker")
    main_fn = function_source(text1069, "main")

    funcs1120 = module_functions(text1120)
    merge1120 = function_source(text1120, "merge_symbol")

    worker_usage = names_used_in_function(text1069, "worker")
    helper_usage = names_used_in_function(text1069, "load_stage04_helpers")

    schema = chain_schema(chain)

    exact_needed = sorted(
        {
            token
            for token in (
                "read_zst_date_rows",
                "canonical_chain_rows",
                "merge_symbol",
            )
            if token in text1069
        }
    )

    available1120 = sorted(
        set(exact_needed) & set(funcs1120)
    )

    evidence = {
        "artifact_type": "signalforge_stage05_current_chain_consumer_binding",
        "runtime_version": VERSION,
        "v1069_runner": str(v1069),
        "v1120_producer": str(v1120),
        "accepted_current_chain": str(chain),
        "v1069_load_stage04_helpers": load_helpers,
        "v1069_worker": worker,
        "v1069_main": main_fn,
        "v1069_worker_usage": worker_usage,
        "v1069_helper_usage": helper_usage,
        "v1069_exact_stage04_helper_names": exact_needed,
        "v1120_functions": funcs1120,
        "v1120_exact_available_helpers": available1120,
        "v1120_merge_symbol": merge1120,
        "accepted_current_chain_schema": schema,
    }

    blockers = []
    if load_helpers is None:
        blockers.append("v1069_load_stage04_helpers_not_found")
    if worker is None:
        blockers.append("v1069_worker_not_found")
    if merge1120 is None:
        blockers.append("v1120_merge_symbol_not_found")

    ready = not blockers

    # This gate does not authorize a patch by itself. It binds the exact consumer
    # shape so the next repair can replace only stale Stage04-helper coupling.
    decision = (
        "STAGE05_CURRENT_CHAIN_CONSUMER_DEPENDENCY_BOUND"
        if ready
        else "STAGE05_CURRENT_CHAIN_CONSUMER_BINDING_BLOCKED"
    )

    summary = {
        "artifact_type": "signalforge_stage05_current_chain_consumer_binding_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "stage04_mutation_required": False,
        "registry_mutation_required": False,
        "tracker_mutation_required": False,
        "accepted_current_chain_present": True,
        "accepted_current_chain_sample_keys": schema["keys"],
        "v1069_required_stale_helpers": exact_needed,
        "v1120_matching_functions": available1120,
        "worker_calls": worker_usage.get("calls", []),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "REPLACE_ONLY_STALE_STAGE04_HELPER_COUPLING_IN_STAGE05"
            if ready
            else "RECONCILE_ONLY_REPORTED_BINDING_BLOCKER"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    summary_path = (
        out_dir / "stage05_current_chain_consumer_binding_summary_v1071.json"
    )
    evidence_path = (
        out_dir / "stage05_current_chain_consumer_binding_evidence_v1071.json"
    )

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- Stage 05 current-chain consumer binding v1.0.71 ---")
    print(f"repository root:              {repo}")
    print(f"v1069 runner:                 {v1069}")
    print(f"accepted current chain:       {chain}")
    print(f"v1120 producer:               {v1120}")
    print("Stage 04 mutation:            none")
    print("registry mutation:            none")
    print("tracker mutation:             none")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"required stale helpers:       {exact_needed}")
    print(f"v1120 matching functions:     {available1120}")
    print(f"worker calls:                 {worker_usage.get('calls', [])}")
    print(f"accepted chain keys:          {schema['keys']}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {summary['next_gate']}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
