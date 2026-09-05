
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.419"

V1418_REL = Path(
    "artifacts/current_run/"
    "06_stage05_104940_reduction_predicate_reconciliation_v1418/"
    "stage05_104940_reduction_predicate_reconciliation_result_v1418.json"
)
SUMMARY_REL = Path(
    "artifacts/current_run/05_construction/preflight/"
    "construction_preflight_summary.json"
)
RUNNER_REL = Path(
    "tools/workflow/construction/"
    "run_stage05_construction_preflight_v1073.py"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "06_stage05_adapter_contracts_producer_trace_v1419"
)

RAW_COUNT = 168416
ADAPTED_COUNT = 104940

STRATEGY_TERMS = (
    "strategy_family_eligibility",
    "strategy_family_bias",
    "allowed_family_ids",
    "candidate_strategies",
    "eligible_strategy",
    "strategy_eligibility",
    "select_strategy_family",
    "strategy_family_selector",
)

FILTER_TERMS = (
    "dte_filter",
    "liquidity_filter",
    "opportunity_filter",
    "expectancy_filter",
    "filter_logic",
)

CAPABILITY_TERMS = (
    "bid", "ask", "mid", "mark", "quote",
    "iv", "implied_vol", "delta", "gamma",
    "theta", "vega", "open_interest", "oi",
    "volume", "expiration", "strike", "right",
    "contract_id", "unique", "duplicate",
)

MAX_SLICE_STATEMENTS = 250
MAX_RESOLVED_SOURCES = 100


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def source_segment(lines: list[str], node: ast.AST) -> str:
    start = getattr(node, "lineno", None)
    end = getattr(node, "end_lineno", start)
    if start is None:
        return ""
    return "\n".join(lines[start - 1:end])


def names_loaded(node: ast.AST) -> set[str]:
    return {
        child.id
        for child in ast.walk(node)
        if isinstance(child, ast.Name)
        and isinstance(child.ctx, ast.Load)
    }


def names_written(node: ast.AST) -> set[str]:
    out = set()

    for child in ast.walk(node):
        if isinstance(child, ast.Name) and isinstance(
            child.ctx,
            (ast.Store, ast.Del),
        ):
            out.add(child.id)

    return out


def call_names(node: ast.AST) -> list[str]:
    out = []

    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue

        if isinstance(child.func, ast.Name):
            out.append(child.func.id)
        elif isinstance(child.func, ast.Attribute):
            parts = []
            cur = child.func

            while isinstance(cur, ast.Attribute):
                parts.append(cur.attr)
                cur = cur.value

            if isinstance(cur, ast.Name):
                parts.append(cur.id)

            out.append(".".join(reversed(parts)))

    return sorted(set(out))


def find_main(tree: ast.Module) -> ast.FunctionDef:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "main":
            return node
    raise RuntimeError("main() not found in v1073 runner")


def flatten_statements(node: ast.AST) -> list[ast.stmt]:
    out = []

    for child in ast.walk(node):
        if isinstance(child, ast.stmt):
            out.append(child)

    return sorted(
        out,
        key=lambda x: (
            getattr(x, "lineno", 10**9),
            getattr(x, "end_lineno", 10**9),
        ),
    )


def dependency_slice(
    main_node: ast.FunctionDef,
    lines: list[str],
) -> dict[str, Any]:
    statements = flatten_statements(main_node)

    adapter_writes = [
        stmt
        for stmt in statements
        if "adapter_contracts" in names_written(stmt)
    ]

    if not adapter_writes:
        return {
            "adapter_write_count": 0,
            "adapter_writes": [],
            "dependency_names": [],
            "slice_statements": [],
            "call_names": [],
        }

    dependencies = {"adapter_contracts"}
    selected = set()

    # Backward fixed-point over statements before/equal to last adapter write.
    max_line = max(
        getattr(stmt, "end_lineno", getattr(stmt, "lineno", 0))
        for stmt in adapter_writes
    )

    changed = True
    while changed:
        changed = False

        for idx in range(len(statements) - 1, -1, -1):
            stmt = statements[idx]
            line = getattr(stmt, "lineno", 0)

            if line > max_line:
                continue

            written = names_written(stmt)

            if not (written & dependencies):
                continue

            if idx not in selected:
                selected.add(idx)
                changed = True

            loaded = names_loaded(stmt)
            new = loaded - dependencies

            if new:
                dependencies.update(new)
                changed = True

            if len(selected) >= MAX_SLICE_STATEMENTS:
                changed = False
                break

    slice_nodes = [
        statements[idx]
        for idx in sorted(selected)
    ]

    slice_records = []

    for stmt in slice_nodes:
        snippet = source_segment(lines, stmt)
        low = snippet.lower()

        slice_records.append({
            "line": getattr(stmt, "lineno", None),
            "end_line": getattr(stmt, "end_lineno", None),
            "node_type": type(stmt).__name__,
            "writes": sorted(names_written(stmt)),
            "loads": sorted(names_loaded(stmt)),
            "calls": call_names(stmt),
            "strategy_terms": sorted({
                term for term in STRATEGY_TERMS if term in low
            }),
            "filter_terms": sorted({
                term for term in FILTER_TERMS if term in low
            }),
            "capability_terms": sorted({
                term for term in CAPABILITY_TERMS if term in low
            }),
            "snippet": snippet,
        })

    all_calls = sorted({
        call
        for rec in slice_records
        for call in rec["calls"]
    })

    return {
        "adapter_write_count": len(adapter_writes),
        "adapter_writes": [
            {
                "line": getattr(stmt, "lineno", None),
                "end_line": getattr(stmt, "end_lineno", None),
                "snippet": source_segment(lines, stmt),
                "loads": sorted(names_loaded(stmt)),
                "calls": call_names(stmt),
            }
            for stmt in adapter_writes
        ],
        "dependency_names": sorted(dependencies),
        "slice_statement_count": len(slice_records),
        "slice_statements": slice_records,
        "call_names": all_calls,
    }


def import_map(tree: ast.Module) -> dict[str, dict[str, str]]:
    out = {}

    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""

            for alias in node.names:
                local = alias.asname or alias.name
                out[local] = {
                    "kind": "from",
                    "module": module,
                    "symbol": alias.name,
                }

        elif isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                out[local] = {
                    "kind": "import",
                    "module": alias.name,
                    "symbol": "",
                }

    return out


def module_to_path(repo: Path, module: str) -> Path | None:
    if not module.startswith("signalforge"):
        return None

    rel = Path(*module.split("."))
    candidates = [
        repo / "src" / (str(rel) + ".py"),
        repo / "src" / rel / "__init__.py",
    ]

    for path in candidates:
        if path.is_file():
            return path

    return None


def resolve_call_sources(
    repo: Path,
    runner_tree: ast.Module,
    call_list: list[str],
) -> list[dict[str, Any]]:
    imports = import_map(runner_tree)
    resolved = []

    for call in call_list:
        root = call.split(".")[0]

        if root not in imports:
            continue

        spec = imports[root]
        source_path = module_to_path(
            repo,
            spec["module"],
        )

        if source_path is None:
            continue

        rec = {
            "call": call,
            "import": spec,
            "source_path": str(source_path.resolve()),
            "source_sha256": sha256_file(source_path),
            "definitions": [],
        }

        try:
            text = source_path.read_text(
                encoding="utf-8-sig",
                errors="strict",
            )
            lines = text.splitlines()
            tree = ast.parse(text, filename=str(source_path))
        except Exception as exc:
            rec["error"] = str(exc)
            resolved.append(rec)
            continue

        leaf = call.split(".")[-1]
        import_symbol = spec["symbol"]

        target_names = {
            leaf,
            import_symbol,
        } - {""}

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name not in target_names:
                    continue

                snippet = source_segment(lines, node)
                low = snippet.lower()

                rec["definitions"].append({
                    "kind": "function",
                    "name": node.name,
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "strategy_terms": sorted({
                        term for term in STRATEGY_TERMS if term in low
                    }),
                    "filter_terms": sorted({
                        term for term in FILTER_TERMS if term in low
                    }),
                    "capability_terms": sorted({
                        term for term in CAPABILITY_TERMS if term in low
                    }),
                    "snippet": snippet,
                })

            elif isinstance(node, ast.ClassDef):
                for child in node.body:
                    if not isinstance(
                        child,
                        (ast.FunctionDef, ast.AsyncFunctionDef),
                    ):
                        continue
                    if child.name != leaf:
                        continue

                    snippet = source_segment(lines, child)
                    low = snippet.lower()

                    rec["definitions"].append({
                        "kind": "method",
                        "class": node.name,
                        "name": child.name,
                        "line": child.lineno,
                        "end_line": getattr(child, "end_lineno", child.lineno),
                        "strategy_terms": sorted({
                            term for term in STRATEGY_TERMS if term in low
                        }),
                        "filter_terms": sorted({
                            term for term in FILTER_TERMS if term in low
                        }),
                        "capability_terms": sorted({
                            term for term in CAPABILITY_TERMS if term in low
                        }),
                        "snippet": snippet,
                    })

        resolved.append(rec)

        if len(resolved) >= MAX_RESOLVED_SOURCES:
            break

    return resolved


def find_summary_count_maps(obj: Any) -> list[dict[str, Any]]:
    found = []

    def walk(value: Any, path: tuple[str, ...] = ()):
        if isinstance(value, dict):
            numeric = {
                k: v
                for k, v in value.items()
                if isinstance(v, (int, float))
                and not isinstance(v, bool)
            }

            if numeric:
                total = sum(float(v) for v in numeric.values())

                if int(total) in (RAW_COUNT, ADAPTED_COUNT):
                    found.append({
                        "json_path": ".".join(path),
                        "entry_count": len(numeric),
                        "sum": total,
                        "sample": dict(list(numeric.items())[:30]),
                    })

            for key, child in value.items():
                walk(child, path + (str(key),))

        elif isinstance(value, list):
            for idx, child in enumerate(value):
                walk(child, path + (str(idx),))

    walk(obj)
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1418_path = repo / V1418_REL
    summary_path = repo / SUMMARY_REL
    runner_path = repo / RUNNER_REL

    for label, path in (
        ("v1418 result", v1418_path),
        ("Stage05 preflight summary", summary_path),
        ("v1073 preflight runner", runner_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1418 = read_json(v1418_path)
    summary = read_json(summary_path)

    blockers = []

    if v1418.get("is_ready") is not True:
        blockers.append("v1418_not_ready")
    if v1418.get("decision") != (
        "STAGE05_104940_REDUCTION_OWNER_AND_PREDICATE_CONTEXT_RECONCILED"
    ):
        blockers.append("v1418_decision_mismatch")
    if v1418.get("raw_v1120_contracts") != RAW_COUNT:
        blockers.append("v1418_raw_count_mismatch")
    if v1418.get("adapted_stage05_contracts") != ADAPTED_COUNT:
        blockers.append("v1418_adapted_count_mismatch")

    adapter_contract = (
        summary.get("option_chain_adapter_contract")
        if isinstance(summary, dict)
        else None
    )

    if not isinstance(adapter_contract, dict):
        blockers.append("preflight_option_chain_adapter_contract_missing")
    else:
        for key in (
            "dte_filter_used",
            "expectancy_filter_used",
            "filter_logic_used",
            "liquidity_filter_used",
            "opportunity_filter_used",
        ):
            if adapter_contract.get(key) is not False:
                blockers.append(
                    f"adapter_contract_{key}_not_false:"
                    f"{adapter_contract.get(key)}"
                )

    if blockers:
        raise RuntimeError(
            "v1419 preflight blocked: " + "; ".join(blockers)
        )

    text = runner_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    lines = text.splitlines()
    tree = ast.parse(text, filename=str(runner_path))
    main_node = find_main(tree)

    trace = dependency_slice(main_node, lines)

    blockers = []

    if trace["adapter_write_count"] == 0:
        blockers.append("adapter_contracts_write_not_found")

    resolved = resolve_call_sources(
        repo,
        tree,
        trace["call_names"],
    )

    local_defs = []

    for node in tree.body:
        if not isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef),
        ):
            continue

        name = getattr(node, "name", "")
        wanted = any(
            name == call.split(".")[-1]
            for call in trace["call_names"]
        )

        if not wanted:
            continue

        snippet = source_segment(lines, node)
        low = snippet.lower()

        local_defs.append({
            "name": name,
            "kind": type(node).__name__,
            "line": getattr(node, "lineno", None),
            "end_line": getattr(node, "end_lineno", None),
            "strategy_terms": sorted({
                term for term in STRATEGY_TERMS if term in low
            }),
            "filter_terms": sorted({
                term for term in FILTER_TERMS if term in low
            }),
            "capability_terms": sorted({
                term for term in CAPABILITY_TERMS if term in low
            }),
            "snippet": snippet,
        })

    slice_strategy_hits = sorted({
        term
        for rec in trace["slice_statements"]
        for term in rec["strategy_terms"]
    })

    slice_filter_hits = sorted({
        term
        for rec in trace["slice_statements"]
        for term in rec["filter_terms"]
    })

    slice_capability_hits = sorted({
        term
        for rec in trace["slice_statements"]
        for term in rec["capability_terms"]
    })

    resolved_strategy_hits = sorted({
        term
        for rec in resolved
        for definition in rec.get("definitions", [])
        for term in definition.get("strategy_terms", [])
    })

    resolved_filter_hits = sorted({
        term
        for rec in resolved
        for definition in rec.get("definitions", [])
        for term in definition.get("filter_terms", [])
    })

    resolved_capability_hits = sorted({
        term
        for rec in resolved
        for definition in rec.get("definitions", [])
        for term in definition.get("capability_terms", [])
    })

    count_maps = find_summary_count_maps(summary)

    # Interpretation is intentionally conservative.
    strategy_neutrality_supported = (
        not slice_strategy_hits
        and not resolved_strategy_hits
        and all(
            adapter_contract.get(key) is False
            for key in (
                "dte_filter_used",
                "expectancy_filter_used",
                "filter_logic_used",
                "liquidity_filter_used",
                "opportunity_filter_used",
            )
        )
    )

    adapter_reproduction_ready = (
        trace["adapter_write_count"] > 0
        and bool(trace["call_names"])
        and (
            bool(local_defs)
            or any(rec.get("definitions") for rec in resolved)
        )
    )

    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "artifact_type":
            "signalforge_stage05_adapter_contracts_producer_trace",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "STAGE05_ADAPTER_CONTRACTS_PRODUCER_DATAFLOW_TRACED"
            if ready
            else "STAGE05_ADAPTER_CONTRACTS_PRODUCER_TRACE_BLOCKED"
        ),
        "counts": {
            "accepted_chain_contracts": RAW_COUNT,
            "stage05_adapter_contracts": ADAPTED_COUNT,
            "difference": RAW_COUNT - ADAPTED_COUNT,
        },
        "preflight_option_chain_adapter_contract":
            adapter_contract,
        "runner": {
            "path": str(runner_path.resolve()),
            "sha256": sha256_file(runner_path),
        },
        "adapter_contracts_dataflow":
            trace,
        "local_call_definitions":
            local_defs,
        "resolved_imported_call_sources":
            resolved,
        "semantic_classification": {
            "slice_strategy_terms":
                slice_strategy_hits,
            "slice_filter_terms":
                slice_filter_hits,
            "slice_capability_terms":
                slice_capability_hits,
            "resolved_strategy_terms":
                resolved_strategy_hits,
            "resolved_filter_terms":
                resolved_filter_hits,
            "resolved_capability_terms":
                resolved_capability_hits,
            "strategy_neutrality_supported":
                strategy_neutrality_supported,
            "strategy_neutrality_accepted":
                False,
            "adapter_reuse_authorized":
                False,
        },
        "reproduction_readiness": {
            "adapter_producer_call_chain_resolved":
                adapter_reproduction_ready,
            "summary_numeric_maps_summing_to_168416_or_104940":
                count_maps,
            "adapter_replay_executed":
                False,
        },
        "execution_state": {
            "contract_universe_binding_promoted":
                False,
            "search_caps_bound":
                False,
            "structure_enumeration":
                False,
            "candidate_generation":
                False,
            "workflow_mutation":
                False,
        },
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "REPLAY_RESOLVED_STAGE05_ADAPTER_ONLY_AND_ATTRIBUTE_63476_NONADAPTED_ROWS"
            if ready and adapter_reproduction_ready
            else (
                "RECONCILE_UNRESOLVED_ADAPTER_CALL_CHAIN"
                if ready
                else "RECONCILE_ONLY_REPORTED_V1419_BLOCKERS"
            )
        ),
    }

    manifest_path = (
        out_dir
        / "stage05_adapter_contracts_producer_trace_v1419.json"
    )
    write_json(manifest_path, manifest)

    result = {
        "artifact_type":
            "signalforge_stage05_adapter_contracts_producer_trace_result",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": manifest["decision"],
        "accepted_chain_contracts": RAW_COUNT,
        "stage05_adapter_contracts": ADAPTED_COUNT,
        "nonadapted_contract_count": RAW_COUNT - ADAPTED_COUNT,
        "adapter_write_count": trace["adapter_write_count"],
        "dependency_name_count": len(trace["dependency_names"]),
        "slice_statement_count": trace["slice_statement_count"],
        "adapter_call_count": len(trace["call_names"]),
        "local_call_definition_count": len(local_defs),
        "resolved_imported_source_count": len(resolved),
        "slice_strategy_term_count": len(slice_strategy_hits),
        "slice_filter_term_count": len(slice_filter_hits),
        "slice_capability_term_count": len(slice_capability_hits),
        "resolved_strategy_term_count": len(resolved_strategy_hits),
        "resolved_filter_term_count": len(resolved_filter_hits),
        "resolved_capability_term_count": len(resolved_capability_hits),
        "strategy_neutrality_supported":
            strategy_neutrality_supported,
        "strategy_neutrality_accepted": False,
        "adapter_reproduction_ready":
            adapter_reproduction_ready,
        "adapter_replay_executed": False,
        "contract_universe_binding_promoted": False,
        "search_caps_bound": False,
        "structure_enumeration": False,
        "candidate_generation": False,
        "workflow_mutation": False,
        "manifest": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": manifest["next_gate"],
    }

    result_path = (
        out_dir
        / "stage05_adapter_contracts_producer_trace_result_v1419.json"
    )
    write_json(result_path, result)

    print("--- Stage05 adapter_contracts producer trace v1.0.419 ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"accepted_chain_contracts:         {RAW_COUNT}")
    print(f"stage05_adapter_contracts:        {ADAPTED_COUNT}")
    print(f"nonadapted_contract_count:        {RAW_COUNT - ADAPTED_COUNT}")
    print(f"adapter_write_count:              {trace['adapter_write_count']}")
    print(f"dependency_name_count:            {len(trace['dependency_names'])}")
    print(f"slice_statement_count:            {trace['slice_statement_count']}")
    print(f"adapter_call_count:               {len(trace['call_names'])}")
    print(f"local_call_definition_count:      {len(local_defs)}")
    print(f"resolved_imported_source_count:   {len(resolved)}")
    print(f"slice_strategy_term_count:        {len(slice_strategy_hits)}")
    print(f"slice_filter_term_count:          {len(slice_filter_hits)}")
    print(f"slice_capability_term_count:      {len(slice_capability_hits)}")
    print(f"resolved_strategy_term_count:     {len(resolved_strategy_hits)}")
    print(f"resolved_filter_term_count:       {len(resolved_filter_hits)}")
    print(f"resolved_capability_term_count:   {len(resolved_capability_hits)}")
    print(
        f"strategy_neutrality_supported:    "
        f"{strategy_neutrality_supported}"
    )
    print("strategy_neutrality_accepted:     False")
    print(
        f"adapter_reproduction_ready:       "
        f"{adapter_reproduction_ready}"
    )
    print("adapter_replay_executed:          False")
    print("contract_universe_binding_promoted:False")
    print("search_caps_bound:                False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    print()
    print("--- adapter_contracts writes ---")
    for rec in trace["adapter_writes"]:
        print(
            f"\nlines {rec['line']}-{rec['end_line']} "
            f"calls={rec['calls']} loads={rec['loads']}"
        )
        print(rec["snippet"])

    print()
    print("--- adapter_contracts backward dataflow slice ---")
    for rec in trace["slice_statements"]:
        print(
            f"\nlines {rec['line']}-{rec['end_line']} "
            f"type={rec['node_type']} "
            f"writes={rec['writes']} "
            f"calls={rec['calls']}"
        )
        print(rec["snippet"])

    print()
    print("--- resolved adapter call definitions ---")
    for rec in local_defs:
        print(
            f"\nLOCAL {rec['kind']} {rec['name']} "
            f"lines={rec['line']}-{rec['end_line']}"
        )
        print(rec["snippet"])

    for rec in resolved:
        print(
            f"\nIMPORTED call={rec['call']} "
            f"source={rec['source_path']}"
        )
        for definition in rec.get("definitions", []):
            print(
                f"  {definition['kind']} "
                f"{definition.get('class', '')} "
                f"{definition['name']} "
                f"lines={definition['line']}-{definition['end_line']}"
            )
            print(definition["snippet"])

    print()
    print("--- option_chain_adapter_contract ---")
    print(json.dumps(adapter_contract, indent=2, sort_keys=True))

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"manifest:                          {manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
