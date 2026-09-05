
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.310"

V1306_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_call_chain_binding_v1306/"
    "v1291_surface_call_chain_binding_v1306.json"
)
V1309_REL = Path(
    "artifacts/current_run/"
    "04_v1291_external_alias_producer_binding_v1309/"
    "v1291_external_alias_producer_binding_v1309.json"
)
V1304_REL = Path(
    "artifacts/current_run/"
    "04_canonical_surface_minimum_replay_scope_binding_v1304/"
    "canonical_surface_minimum_replay_scope_binding_v1304.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_runner_to_surface_semantic_lineage_v1310"
)

ALIASES = (
    "skew_25delta_iv_30d",
    "atm_term_slope_annualized",
)
CANONICAL = (
    "skew_25delta",
    "atm_term_slope",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def seg(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def normalize_ast(node: ast.AST) -> str:
    clone = ast.fix_missing_locations(node)
    return ast.dump(
        clone,
        annotate_fields=True,
        include_attributes=False,
    )


def top_functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def calls_in_function(fn: ast.FunctionDef) -> list[str]:
    out = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            try:
                out.append(ast.unparse(node.func))
            except Exception:
                pass
    return sorted(set(out))


def imports(tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append(
                    {
                        "kind": "import",
                        "module": alias.name,
                        "name": None,
                        "asname": alias.asname,
                        "lineno": node.lineno,
                    }
                )
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                out.append(
                    {
                        "kind": "from",
                        "module": node.module or "",
                        "name": alias.name,
                        "asname": alias.asname,
                        "lineno": node.lineno,
                    }
                )
    return out


def string_literals(tree: ast.AST) -> set[str]:
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
    }


def relevant_literals(tree: ast.AST) -> list[str]:
    vals = []
    for s in string_literals(tree):
        low = s.lower()
        if any(
            token in low
            for token in (
                "skew",
                "term",
                "atm_iv",
                "surface",
                "delta",
                "30d",
                "60d",
            )
        ):
            vals.append(s)
    return sorted(vals)


def find_direct_refs(
    text: str,
    tree: ast.Module,
    target_path: Path,
) -> list[dict[str, Any]]:
    refs = []
    target_name = target_path.name
    target_stem = target_path.stem

    for node in ast.walk(tree):
        snippet = seg(text, node)
        if not snippet:
            continue

        low = snippet.lower()
        if (
            target_name.lower() in low
            or target_stem.lower() in low
        ):
            if isinstance(
                node,
                (
                    ast.Call,
                    ast.Assign,
                    ast.AnnAssign,
                    ast.Constant,
                    ast.Import,
                    ast.ImportFrom,
                ),
            ):
                refs.append(
                    {
                        "lineno": getattr(node, "lineno", None),
                        "type": type(node).__name__,
                        "source": snippet,
                    }
                )
    seen = set()
    out = []
    for rec in sorted(refs, key=lambda r: (r["lineno"] or 0, r["type"])):
        key = (rec["lineno"], rec["source"])
        if key in seen:
            continue
        seen.add(key)
        out.append(rec)
    return out


def function_similarity(
    a_name: str,
    a_fn: ast.FunctionDef,
    b_funcs: dict[str, ast.FunctionDef],
) -> list[dict[str, Any]]:
    a_dump = normalize_ast(a_fn)
    a_literals = string_literals(a_fn)
    a_calls = set(calls_in_function(a_fn))

    results = []
    for b_name, b_fn in b_funcs.items():
        b_dump = normalize_ast(b_fn)
        b_literals = string_literals(b_fn)
        b_calls = set(calls_in_function(b_fn))

        exact = a_dump == b_dump
        literal_inter = a_literals & b_literals
        literal_union = a_literals | b_literals
        literal_jaccard = (
            len(literal_inter) / len(literal_union)
            if literal_union else 0.0
        )

        call_inter = a_calls & b_calls
        call_union = a_calls | b_calls
        call_jaccard = (
            len(call_inter) / len(call_union)
            if call_union else 0.0
        )

        score = (
            (1000 if exact else 0)
            + 100 * literal_jaccard
            + 50 * call_jaccard
        )

        results.append(
            {
                "a_function": a_name,
                "b_function": b_name,
                "exact_ast": exact,
                "literal_jaccard": literal_jaccard,
                "call_jaccard": call_jaccard,
                "score": score,
                "shared_relevant_literals": sorted(
                    s
                    for s in literal_inter
                    if any(
                        token in s.lower()
                        for token in (
                            "skew",
                            "term",
                            "atm_iv",
                            "surface",
                            "delta",
                        )
                    )
                )[:50],
                "shared_calls": sorted(call_inter)[:50],
            }
        )

    results.sort(
        key=lambda r: (
            -r["score"],
            r["b_function"],
        )
    )
    return results


def field_assignment_sites(
    text: str,
    tree: ast.Module,
    fields: tuple[str, ...],
) -> list[dict[str, Any]]:
    out = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (
                ast.Assign,
                ast.AnnAssign,
                ast.Dict,
                ast.Return,
                ast.Call,
            ),
        ):
            continue

        snippet = seg(text, node)
        if not snippet:
            continue

        found = [field for field in fields if field in snippet]
        if not found:
            continue

        # Bind containing top-level function.
        owner = None
        for fn in tree.body:
            if not isinstance(fn, ast.FunctionDef):
                continue
            if (
                getattr(node, "lineno", 0) >= fn.lineno
                and getattr(node, "end_lineno", getattr(node, "lineno", 0))
                <= fn.end_lineno
            ):
                owner = fn.name
                break

        out.append(
            {
                "lineno": getattr(node, "lineno", None),
                "end_lineno": getattr(node, "end_lineno", None),
                "type": type(node).__name__,
                "fields": found,
                "owner_function": owner,
                "source": snippet,
            }
        )

    seen = set()
    dedup = []
    for rec in sorted(out, key=lambda r: (r["lineno"] or 0, r["type"])):
        key = (rec["lineno"], rec["source"])
        if key in seen:
            continue
        seen.add(key)
        dedup.append(rec)

    return dedup


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    p1306 = repo / V1306_REL
    p1309 = repo / V1309_REL
    p1304 = repo / V1304_REL

    for label, path in (
        ("v1306 evidence", p1306),
        ("v1309 evidence", p1309),
        ("v1304 evidence", p1304),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    e1306 = read_json(p1306)
    e1309 = read_json(p1309)
    e1304 = read_json(p1304)

    runner = Path(e1306["selected_runner"]).resolve()

    selected_external = e1309.get(
        "selected_external_alias_producer"
    )
    if not isinstance(selected_external, dict):
        raise RuntimeError(
            "v1309 lacks selected_external_alias_producer"
        )

    alias_source = Path(
        selected_external["path"]
    ).resolve()

    canonical_owner = e1304.get(
        "canonical_surface_owner"
    )
    if not isinstance(canonical_owner, dict):
        raise RuntimeError(
            "v1304 lacks canonical_surface_owner"
        )

    canonical_source = Path(
        canonical_owner["path"]
    ).resolve()

    for label, path in (
        ("v1291 runner", runner),
        ("v1193 alias producer", alias_source),
        ("canonical surface owner", canonical_source),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    runner_text = read_text(runner)
    alias_text = read_text(alias_source)
    canonical_text = read_text(canonical_source)

    runner_tree = ast.parse(runner_text, filename=str(runner))
    alias_tree = ast.parse(alias_text, filename=str(alias_source))
    canonical_tree = ast.parse(
        canonical_text,
        filename=str(canonical_source),
    )

    runner_funcs = top_functions(runner_tree)
    alias_funcs = top_functions(alias_tree)
    canonical_funcs = top_functions(canonical_tree)

    direct_alias_refs = find_direct_refs(
        runner_text,
        runner_tree,
        alias_source,
    )
    direct_canonical_refs = find_direct_refs(
        runner_text,
        runner_tree,
        canonical_source,
    )

    alias_assignment_sites = field_assignment_sites(
        alias_text,
        alias_tree,
        ALIASES,
    )
    canonical_assignment_sites = field_assignment_sites(
        canonical_text,
        canonical_tree,
        CANONICAL,
    )

    # Compare every runner function with v1193 functions, but especially main.
    similarity_to_alias = {}
    for name, fn in runner_funcs.items():
        similarity_to_alias[name] = function_similarity(
            name,
            fn,
            alias_funcs,
        )[:5]

    similarity_to_canonical = {}
    for name, fn in runner_funcs.items():
        similarity_to_canonical[name] = function_similarity(
            name,
            fn,
            canonical_funcs,
        )[:5]

    # Identify strongest copied-lineage function in the runner.
    ranked_lineage = []
    for runner_name, matches in similarity_to_alias.items():
        if not matches:
            continue
        top = matches[0]
        ranked_lineage.append(
            {
                "runner_function": runner_name,
                "best_alias_match": top,
            }
        )
    ranked_lineage.sort(
        key=lambda r: (
            -r["best_alias_match"]["score"],
            r["runner_function"],
        )
    )

    # Map alias field assignment owner(s) in v1193.
    alias_owner_functions = sorted(
        {
            rec["owner_function"]
            for rec in alias_assignment_sites
            if rec["owner_function"]
        }
    )
    canonical_owner_functions = sorted(
        {
            rec["owner_function"]
            for rec in canonical_assignment_sites
            if rec["owner_function"]
        }
    )

    relationship = "UNRESOLVED"

    if direct_alias_refs:
        relationship = "RUNNER_DIRECTLY_REFERENCES_V1193_SOURCE"
    else:
        # If any runner function exactly matches a v1193 function, copied lineage.
        exact_pairs = []
        for runner_name, matches in similarity_to_alias.items():
            for rec in matches:
                if rec["exact_ast"]:
                    exact_pairs.append(
                        (
                            runner_name,
                            rec["b_function"],
                        )
                    )
        if exact_pairs:
            relationship = "V1193_LOGIC_COPIED_INTO_V1291_RUNNER"
        else:
            # High literal/call similarity is enough to prove semantic lineage
            # for the narrow next trace, but not enough to authorize replay patch.
            top_score = (
                ranked_lineage[0]["best_alias_match"]["score"]
                if ranked_lineage else 0.0
            )
            if top_score >= 80.0:
                relationship = (
                    "V1193_LOGIC_DERIVED_IN_V1291_RUNNER_HIGH_SIMILARITY"
                )
            else:
                relationship = (
                    "RUNNER_REACHES_V1193_SEMANTICS_THROUGH_OTHER_HELPER"
                )

    blockers = []

    if not alias_assignment_sites:
        blockers.append(
            "v1193_alias_assignment_sites_not_bound"
        )

    if not canonical_assignment_sites:
        blockers.append(
            "canonical_surface_assignment_sites_not_bound"
        )

    if relationship == "UNRESOLVED":
        blockers.append(
            "runner_to_alias_semantic_relationship_unresolved"
        )

    ready = not blockers

    decision = (
        "V1291_RUNNER_TO_SURFACE_SEMANTIC_LINEAGE_BOUND"
        if ready
        else "V1291_RUNNER_TO_SURFACE_SEMANTIC_LINEAGE_BLOCKED"
    )

    if relationship == "V1193_LOGIC_COPIED_INTO_V1291_RUNNER":
        next_gate = (
            "PATCH_COPIED_V1193_SURFACE_PRODUCER_IN_V1291_RUNNER_TO_CANONICAL_OWNER"
        )
    elif relationship == "RUNNER_DIRECTLY_REFERENCES_V1193_SOURCE":
        next_gate = (
            "PATCH_V1291_V1193_BINDING_TO_CANONICAL_SURFACE_OWNER"
        )
    else:
        next_gate = (
            "TRACE_ONLY_BOUND_INTERMEDIATE_HELPER_BETWEEN_RUNNER_AND_V1193_SEMANTICS"
        )

    result = {
        "artifact_type": (
            "signalforge_v1291_runner_to_surface_semantic_lineage"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "relationship": relationship,
        "runner": str(runner),
        "alias_source": str(alias_source),
        "canonical_source": str(canonical_source),
        "runner_imports": imports(runner_tree),
        "runner_relevant_literals": relevant_literals(runner_tree),
        "alias_source_relevant_literals": relevant_literals(alias_tree),
        "canonical_source_relevant_literals": relevant_literals(canonical_tree),
        "direct_runner_refs_to_alias_source": direct_alias_refs,
        "direct_runner_refs_to_canonical_source": direct_canonical_refs,
        "alias_assignment_sites": alias_assignment_sites,
        "alias_owner_functions": alias_owner_functions,
        "canonical_assignment_sites": canonical_assignment_sites,
        "canonical_owner_functions": canonical_owner_functions,
        "ranked_runner_to_alias_function_lineage": ranked_lineage[:50],
        "runner_to_alias_similarity": similarity_to_alias,
        "runner_to_canonical_similarity": similarity_to_canonical,
        "greek_reads": False,
        "surface_replay": False,
        "target_regeneration": False,
        "forecast_replay": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "v1291_runner_to_surface_semantic_lineage_v1310.json"
    )
    out_path.write_text(
        json.dumps(
            result,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    print("--- v1291 runner-to-surface semantic lineage v1.0.310 ---")
    print(f"repository root:              {repo}")
    print(f"runner:                       {runner}")
    print(f"v1193 alias producer:         {alias_source}")
    print(f"canonical surface owner:      {canonical_source}")
    print("Greek reads:                  NO")
    print("surface replay:               NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()

    print("--- exact semantic assignment owners ---")
    print(f"v1193 alias owners:           {alias_owner_functions}")
    for rec in alias_assignment_sites[:20]:
        one_line = " ".join(rec["source"].split())
        print(
            f"  alias line {rec['lineno']} "
            f"owner={rec['owner_function']} "
            f"fields={rec['fields']}: "
            f"{one_line[:500]}"
        )

    print(f"canonical owners:             {canonical_owner_functions}")
    for rec in canonical_assignment_sites[:20]:
        one_line = " ".join(rec["source"].split())
        print(
            f"  canonical line {rec['lineno']} "
            f"owner={rec['owner_function']} "
            f"fields={rec['fields']}: "
            f"{one_line[:500]}"
        )
    print()

    print("--- runner lineage ---")
    print(f"direct_v1193_refs:            {len(direct_alias_refs)}")
    print(f"relationship:                 {relationship}")
    for rec in ranked_lineage[:15]:
        best = rec["best_alias_match"]
        print(
            f"  runner {rec['runner_function']} -> "
            f"v1193 {best['b_function']}: "
            f"score={best['score']:.3f} "
            f"exact_ast={best['exact_ast']} "
            f"literal_jaccard={best['literal_jaccard']:.3f} "
            f"call_jaccard={best['call_jaccard']:.3f}"
        )
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"relationship:                 {relationship}")
    print(f"alias_owner_functions:        {alias_owner_functions}")
    print(f"canonical_owner_functions:    {canonical_owner_functions}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
