
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.311"

V1310_REL = Path(
    "artifacts/current_run/"
    "04_v1291_runner_to_surface_semantic_lineage_v1310/"
    "v1291_runner_to_surface_semantic_lineage_v1310.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_intermediate_surface_helper_binding_v1311"
)

TARGET_FN = "materialize_symbol_surface"
CANONICAL_FN = "surface_from_rows"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def seg(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def module_imports(tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append({
                    "kind": "import",
                    "module": alias.name,
                    "name": None,
                    "asname": alias.asname,
                    "lineno": node.lineno,
                })
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                out.append({
                    "kind": "from",
                    "module": node.module or "",
                    "name": alias.name,
                    "asname": alias.asname,
                    "lineno": node.lineno,
                })
    return out


def resolve_module(repo: Path, module: str) -> list[Path]:
    if not module:
        return []
    rel = Path(*module.split("."))
    out = []
    for root in (repo, repo / "src", repo / "tools"):
        p1 = root / rel.with_suffix(".py")
        p2 = root / rel / "__init__.py"
        if p1.is_file():
            out.append(p1.resolve())
        if p2.is_file():
            out.append(p2.resolve())
    return out


def calls(tree: ast.AST, text: str) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        try:
            func = ast.unparse(node.func)
        except Exception:
            func = ""
        src = seg(text, node)
        if any(
            token in (func + " " + src)
            for token in (
                TARGET_FN,
                CANONICAL_FN,
                "surface",
                "quarter",
                "greek",
            )
        ):
            out.append({
                "lineno": node.lineno,
                "func": func,
                "args": [ast.unparse(a) for a in node.args],
                "keywords": {
                    kw.arg if kw.arg is not None else "**": ast.unparse(kw.value)
                    for kw in node.keywords
                },
                "source": src,
            })
    return out


def functions(tree: ast.Module, text: str) -> list[dict[str, Any]]:
    out = []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        src = seg(text, node)
        if any(
            token in src
            for token in (
                TARGET_FN,
                CANONICAL_FN,
                "surface",
                "quarter",
                "greek",
            )
        ):
            out.append({
                "name": node.name,
                "lineno": node.lineno,
                "end_lineno": node.end_lineno,
                "source": src,
            })
    return out


def inspect(path: Path) -> dict[str, Any]:
    text = read_text(path)
    tree = ast.parse(text, filename=str(path))
    return {
        "path": str(path),
        "imports": module_imports(tree),
        "calls": calls(tree, text),
        "functions": functions(tree, text),
        "contains_materialize_symbol_surface":
            TARGET_FN in text,
        "contains_surface_from_rows":
            CANONICAL_FN in text,
    }


def discover_exact_target_sources(repo: Path) -> list[Path]:
    out = []
    for root in (repo / "tools", repo / "src"):
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            try:
                text = read_text(path)
            except Exception:
                continue
            if f"def {TARGET_FN}" in text:
                out.append(path.resolve())
    return sorted(set(out))


def find_runner_calls_to_imports(
    repo: Path,
    runner_info: dict[str, Any],
) -> list[dict[str, Any]]:
    results = []

    for imp in runner_info["imports"]:
        for path in resolve_module(repo, imp["module"]):
            try:
                mod_info = inspect(path)
            except Exception:
                continue

            if not (
                mod_info["contains_materialize_symbol_surface"]
                or mod_info["contains_surface_from_rows"]
                or any("surface" in fn["name"].lower()
                       for fn in mod_info["functions"])
            ):
                continue

            results.append({
                "import_binding": imp,
                "module_info": mod_info,
            })

    return results


def score_helper(rec: dict[str, Any], runner_text: str) -> tuple[int, list[str]]:
    mod = rec["module_info"]
    imp = rec["import_binding"]
    score = 0
    reasons = []

    if mod["contains_materialize_symbol_surface"]:
        score += 100
        reasons.append("defines_or_references_materialize_symbol_surface")

    for fn in mod["functions"]:
        if fn["name"] == TARGET_FN:
            score += 100
            reasons.append("defines_exact_target_function")
        if "surface" in fn["name"].lower():
            score += 10

    if imp["kind"] == "from" and imp.get("name"):
        bound_name = imp.get("asname") or imp["name"]
        if bound_name in runner_text:
            score += 25
            reasons.append("imported_symbol_referenced_by_runner")

    module_tail = imp["module"].split(".")[-1]
    alias = imp.get("asname") or module_tail
    if alias and f"{alias}." in runner_text:
        score += 25
        reasons.append("imported_module_referenced_by_runner")

    if mod["contains_surface_from_rows"]:
        score += 20
        reasons.append("also_contains_surface_from_rows")

    return score, reasons


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    epath = repo / V1310_REL
    if not epath.is_file():
        raise RuntimeError(f"missing v1310 evidence: {epath}")

    e = read_json(epath)
    if (
        e.get("decision")
        != "V1291_RUNNER_TO_SURFACE_SEMANTIC_LINEAGE_BOUND"
    ):
        raise RuntimeError("v1310 decision is not accepted")

    runner = Path(e["runner"]).resolve()
    alias_source = Path(e["alias_source"]).resolve()
    canonical_source = Path(e["canonical_source"]).resolve()

    for label, path in (
        ("runner", runner),
        ("alias source", alias_source),
        ("canonical source", canonical_source),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    runner_text = read_text(runner)
    runner_info = inspect(runner)

    imported_surface_helpers = find_runner_calls_to_imports(
        repo,
        runner_info,
    )

    ranked = []
    for rec in imported_surface_helpers:
        score, reasons = score_helper(rec, runner_text)
        ranked.append({
            **rec,
            "score": score,
            "reasons": reasons,
        })

    ranked.sort(
        key=lambda r: (
            -r["score"],
            r["module_info"]["path"].lower(),
        )
    )

    exact_target_sources = discover_exact_target_sources(repo)

    # Also bind exact call sites in the runner that reference imported helper symbols.
    callsite_candidates = []
    for rec in ranked:
        imp = rec["import_binding"]
        if imp["kind"] == "from":
            symbol = imp.get("asname") or imp.get("name")
            patterns = {symbol} if symbol else set()
        else:
            module_tail = imp["module"].split(".")[-1]
            alias = imp.get("asname") or module_tail
            patterns = {alias} if alias else set()

        for call in runner_info["calls"]:
            func = call["func"]
            if any(
                func == p or func.startswith(p + ".")
                for p in patterns
            ):
                callsite_candidates.append({
                    "helper_path": rec["module_info"]["path"],
                    "import_binding": imp,
                    "runner_call": call,
                    "helper_score": rec["score"],
                })

    blockers = []

    if not exact_target_sources:
        blockers.append(
            "no_repository_source_defines_materialize_symbol_surface"
        )

    selected = ranked[0] if ranked else None

    if selected is None:
        blockers.append(
            "no_imported_surface_helper_bound_from_runner"
        )
    else:
        if not selected["module_info"][
            "contains_materialize_symbol_surface"
        ]:
            blockers.append(
                "top_imported_helper_does_not_reach_materialize_symbol_surface"
            )

        if len(ranked) > 1 and ranked[1]["score"] == selected["score"]:
            blockers.append(
                "top_imported_surface_helper_score_tied"
            )

    selected_calls = []
    if selected:
        selected_path = selected["module_info"]["path"]
        selected_calls = [
            rec for rec in callsite_candidates
            if rec["helper_path"] == selected_path
        ]

    if selected and not selected_calls:
        blockers.append(
            "selected_helper_has_no_bound_runner_callsite"
        )

    ready = not blockers

    decision = (
        "V1291_INTERMEDIATE_SURFACE_HELPER_AND_RUNNER_CALLSITE_BOUND"
        if ready
        else "V1291_INTERMEDIATE_SURFACE_HELPER_BINDING_BLOCKED"
    )

    next_gate = (
        "PATCH_SELECTED_HELPER_SEMANTIC_SEAM_TO_CANONICAL_SURFACE_FROM_ROWS_AND_EXECUTE_GREEK_ONLY_REPLAY"
        if ready
        else "RECONCILE_ONLY_REPORTED_INTERMEDIATE_HELPER_BLOCKER"
    )

    result = {
        "artifact_type": (
            "signalforge_v1291_intermediate_surface_helper_binding"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "runner": str(runner),
        "alias_source": str(alias_source),
        "canonical_source": str(canonical_source),
        "exact_materialize_symbol_surface_sources": [
            str(p) for p in exact_target_sources
        ],
        "ranked_imported_surface_helpers": ranked,
        "runner_callsite_candidates": callsite_candidates,
        "selected_helper": selected,
        "selected_runner_callsites": selected_calls,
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
        / "v1291_intermediate_surface_helper_binding_v1311.json"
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

    print("--- v1291 intermediate surface-helper binding v1.0.311 ---")
    print(f"repository root:              {repo}")
    print(f"runner:                       {runner}")
    print(f"v1193 alias source:           {alias_source}")
    print(f"canonical source:             {canonical_source}")
    print("Greek reads:                  NO")
    print("surface replay:               NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()

    print("--- exact materialize_symbol_surface definitions ---")
    print(f"definition_count:             {len(exact_target_sources)}")
    for p in exact_target_sources:
        print(f"  {p}")
    print()

    print("--- imported helper ranking ---")
    for i, rec in enumerate(ranked[:20], start=1):
        print(
            f"{i:02d}. score={rec['score']} "
            f"path={rec['module_info']['path']}"
        )
        print(
            f"    import={rec['import_binding']}"
        )
        print(
            f"    reasons={rec['reasons']}"
        )
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")

    if selected:
        print(
            "selected_helper:              "
            f"{selected['module_info']['path']}"
        )
        print(
            "selected_helper_import:       "
            f"{selected['import_binding']}"
        )

    print(
        f"selected_runner_callsite_count:"
        f"{len(selected_calls)}"
    )
    for rec in selected_calls[:20]:
        print(
            "  call: "
            f"line {rec['runner_call']['lineno']} "
            f"{rec['runner_call']['source']}"
        )

    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
