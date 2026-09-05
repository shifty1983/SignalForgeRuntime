
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.309"

V1306_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_call_chain_binding_v1306/"
    "v1291_surface_call_chain_binding_v1306.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_external_alias_producer_binding_v1309"
)

ALIASES = (
    "skew_25delta_iv_30d",
    "atm_term_slope_annualized",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )


def seg(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def top_functions(tree: ast.Module):
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def alias_hits(fn: ast.FunctionDef, text: str):
    out = []

    for node in ast.walk(fn):
        if not isinstance(
            node,
            (
                ast.Assign,
                ast.AnnAssign,
                ast.Dict,
                ast.Return,
                ast.Call,
                ast.Subscript,
            ),
        ):
            continue

        snippet = seg(text, node)
        aliases = [
            alias
            for alias in ALIASES
            if alias in snippet
        ]

        if aliases:
            out.append(
                {
                    "lineno": getattr(node, "lineno", None),
                    "end_lineno": getattr(node, "end_lineno", None),
                    "type": type(node).__name__,
                    "aliases": aliases,
                    "source": snippet,
                }
            )

    seen = set()
    dedup = []

    for rec in sorted(
        out,
        key=lambda r: (
            r["lineno"] or 0,
            r["type"],
            r["source"],
        ),
    ):
        key = (
            rec["lineno"],
            rec["type"],
            rec["source"],
        )
        if key in seen:
            continue
        seen.add(key)
        dedup.append(rec)

    return dedup


def module_imports(tree: ast.Module):
    out = []

    for node in ast.walk(tree):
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


def call_names(fn: ast.FunctionDef):
    out = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            try:
                out.add(ast.unparse(node.func))
            except Exception:
                pass
    return sorted(out)


def repo_python_files(repo: Path):
    roots = [
        repo / "tools",
        repo / "src",
    ]

    for root in roots:
        if not root.exists():
            continue

        for path in root.rglob("*.py"):
            yield path


def score_candidate(
    path: Path,
    fn_name: str,
    hits,
    runner_imports,
):
    aliases = sorted(
        {
            alias
            for hit in hits
            for alias in hit["aliases"]
        }
    )

    score = 0
    reasons = []

    if aliases == sorted(ALIASES):
        score += 100
        reasons.append("references_both_aliases")
    else:
        score += 35
        reasons.append("references_one_alias")

    hit_types = {hit["type"] for hit in hits}

    if "Dict" in hit_types:
        score += 25
        reasons.append("alias_dict_construction")

    if "Assign" in hit_types or "AnnAssign" in hit_types:
        score += 20
        reasons.append("alias_assignment")

    if "Return" in hit_types:
        score += 15
        reasons.append("alias_return_payload")

    low_name = fn_name.lower()

    if "surface" in low_name:
        score += 10
        reasons.append("surface_named_function")

    if "compare" in low_name:
        score -= 40
        reasons.append("comparison_penalty")

    if "audit" in low_name or "validate" in low_name:
        score -= 25
        reasons.append("validation_penalty")

    path_text = str(path).replace("\\", "/").lower()

    for imp in runner_imports:
        module = imp.get("module") or ""
        name = imp.get("name") or ""

        module_tail = module.split(".")[-1].lower()
        stem = path.stem.lower()

        if module_tail == stem:
            score += 30
            reasons.append("runner_imports_candidate_module")
            break

        if name and name == fn_name:
            score += 30
            reasons.append("runner_imports_candidate_function")
            break

    if "generated" in path.name.lower():
        score -= 5
        reasons.append("generated_source_penalty")

    return score, reasons, aliases


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = repo / V1306_REL

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1306 evidence: {evidence_path}"
        )

    evidence = read_json(evidence_path)

    if (
        evidence.get("decision")
        != "V1291_SURFACE_CALL_CHAIN_AND_PATCH_SEAM_BOUND"
    ):
        raise RuntimeError(
            "v1306 decision is not accepted"
        )

    runner = Path(
        evidence["selected_runner"]
    ).resolve()

    if not runner.is_file():
        raise RuntimeError(
            f"selected runner missing: {runner}"
        )

    runner_text = read_text(runner)
    runner_tree = ast.parse(
        runner_text,
        filename=str(runner),
    )
    runner_imports = module_imports(runner_tree)

    alias_files = []
    function_candidates = []
    module_level_hits = []

    for path in repo_python_files(repo):
        try:
            text = read_text(path)
        except Exception:
            continue

        if not any(alias in text for alias in ALIASES):
            continue

        alias_files.append(path.resolve())

        try:
            tree = ast.parse(text, filename=str(path))
        except Exception as exc:
            module_level_hits.append(
                {
                    "path": str(path),
                    "parse_error": repr(exc),
                }
            )
            continue

        funcs = top_functions(tree)
        file_function_hit_count = 0

        for fn_name, fn in funcs.items():
            hits = alias_hits(fn, text)
            if not hits:
                continue

            file_function_hit_count += 1
            score, reasons, aliases = score_candidate(
                path,
                fn_name,
                hits,
                runner_imports,
            )

            function_candidates.append(
                {
                    "path": str(path.resolve()),
                    "function": fn_name,
                    "lineno": fn.lineno,
                    "end_lineno": fn.end_lineno,
                    "score": score,
                    "reasons": reasons,
                    "aliases": aliases,
                    "hits": hits,
                    "calls": call_names(fn),
                    "source": seg(text, fn),
                }
            )

        if file_function_hit_count == 0:
            # Alias may be emitted at module-level or via literal mappings.
            snippets = []
            for node in ast.walk(tree):
                snippet = seg(text, node)
                if not snippet:
                    continue
                aliases = [
                    alias
                    for alias in ALIASES
                    if alias in snippet
                ]
                if aliases and isinstance(
                    node,
                    (
                        ast.Assign,
                        ast.AnnAssign,
                        ast.Dict,
                    ),
                ):
                    snippets.append(
                        {
                            "lineno": getattr(node, "lineno", None),
                            "type": type(node).__name__,
                            "aliases": aliases,
                            "source": snippet,
                        }
                    )

            module_level_hits.append(
                {
                    "path": str(path.resolve()),
                    "snippets": snippets[:50],
                }
            )

    function_candidates.sort(
        key=lambda r: (
            -r["score"],
            r["path"].lower(),
            r["lineno"],
            r["function"],
        )
    )

    blockers = []

    if not alias_files:
        blockers.append(
            "no_python_source_file_contains_alias_literals"
        )

    if not function_candidates:
        blockers.append(
            "no_function_scope_alias_producer_found"
        )

    selected = (
        function_candidates[0]
        if function_candidates
        else None
    )

    if selected:
        if selected["aliases"] != sorted(ALIASES):
            blockers.append(
                "top_external_alias_producer_does_not_reference_both_aliases"
            )

        if len(function_candidates) > 1:
            if (
                function_candidates[1]["score"]
                == selected["score"]
            ):
                blockers.append(
                    "top_external_alias_producer_score_tied"
                )

    ready = not blockers

    decision = (
        "V1291_EXTERNAL_NONCANONICAL_ALIAS_PRODUCER_EXACTLY_BOUND"
        if ready
        else "V1291_EXTERNAL_ALIAS_PRODUCER_BINDING_BLOCKED"
    )

    next_gate = (
        "TRACE_RUNNER_TO_BOUND_EXTERNAL_ALIAS_PRODUCER_AND_PATCH_EXACT_SEAM"
        if ready
        else "RECONCILE_ONLY_REPORTED_EXTERNAL_ALIAS_PRODUCER_BLOCKER"
    )

    result = {
        "artifact_type": (
            "signalforge_v1291_external_alias_producer_binding"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "selected_runner": str(runner),
        "runner_imports": runner_imports,
        "alias_fields": list(ALIASES),
        "alias_source_file_count": len(alias_files),
        "alias_source_files": [
            str(path)
            for path in alias_files
        ],
        "function_candidate_count":
            len(function_candidates),
        "selected_external_alias_producer":
            selected,
        "ranked_function_candidates":
            function_candidates[:100],
        "module_level_hits":
            module_level_hits[:100],
        "greek_reads": False,
        "surface_replay": False,
        "target_regeneration": False,
        "forecast_replay": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    out_path = (
        out_dir
        / "v1291_external_alias_producer_binding_v1309.json"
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

    print("--- v1291 external alias-producer binding v1.0.309 ---")
    print(f"repository root:              {repo}")
    print(f"selected runner:              {runner}")
    print("Greek reads:                  NO")
    print("surface replay:               NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()
    print("--- exact alias source files ---")
    print(
        f"alias_source_file_count:      "
        f"{len(alias_files)}"
    )
    for path in alias_files[:40]:
        print(f"  {path}")
    print()
    print("--- ranked function candidates ---")
    for i, rec in enumerate(
        function_candidates[:30],
        start=1,
    ):
        print(
            f"{i:02d}. {rec['path']} :: "
            f"{rec['function']} "
            f"line={rec['lineno']} "
            f"score={rec['score']} "
            f"aliases={rec['aliases']}"
        )
        print(
            f"    reasons={rec['reasons']}"
        )
        for hit in rec["hits"][:6]:
            one_line = " ".join(
                hit["source"].split()
            )
            print(
                f"    hit line {hit['lineno']} "
                f"{hit['type']}: "
                f"{one_line[:420]}"
            )
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"alias_source_file_count:      "
        f"{len(alias_files)}"
    )
    print(
        f"function_candidate_count:     "
        f"{len(function_candidates)}"
    )

    if selected:
        print(
            "selected_external_alias_producer:"
            f" {selected['path']} :: "
            f"{selected['function']}"
        )
        print(
            "selected_producer_line_range: "
            f"{selected['lineno']}-"
            f"{selected['end_lineno']}"
        )
        print(
            "selected_producer_aliases:    "
            f"{selected['aliases']}"
        )

    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
