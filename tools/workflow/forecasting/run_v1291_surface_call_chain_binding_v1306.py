
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.306"

V1301_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_schema_provenance_trace_v1301/"
    "v1291_surface_schema_provenance_trace_v1301.json"
)
V1304_REL = Path(
    "artifacts/current_run/"
    "04_canonical_surface_minimum_replay_scope_binding_v1304/"
    "canonical_surface_minimum_replay_scope_binding_v1304.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_call_chain_binding_v1306"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def source_segment(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def imported_modules(tree: ast.AST) -> list[dict[str, Any]]:
    out = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append(
                    {
                        "type": "import",
                        "module": alias.name,
                        "name": None,
                        "asname": alias.asname,
                        "lineno": node.lineno,
                    }
                )

        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                out.append(
                    {
                        "type": "from",
                        "module": module,
                        "name": alias.name,
                        "asname": alias.asname,
                        "lineno": node.lineno,
                    }
                )

    return out


def relevant_calls(text: str, tree: ast.AST) -> list[dict[str, Any]]:
    out = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        try:
            func = ast.unparse(node.func)
        except Exception:
            func = ""

        snippet = source_segment(text, node)
        low = (func + " " + snippet).lower()

        if any(
            token in low
            for token in (
                "surface",
                "greek",
                "quarter",
                "checkpoint",
                "target",
                "build_forward",
                "row",
            )
        ):
            out.append(
                {
                    "lineno": node.lineno,
                    "func": func,
                    "args": [ast.unparse(a) for a in node.args],
                    "keywords": {
                        kw.arg if kw.arg is not None else "**":
                            ast.unparse(kw.value)
                        for kw in node.keywords
                    },
                    "source": snippet,
                }
            )

    seen = set()
    dedup = []

    for rec in sorted(out, key=lambda r: (r["lineno"], r["func"])):
        key = (rec["lineno"], rec["source"])
        if key in seen:
            continue
        seen.add(key)
        dedup.append(rec)

    return dedup


def functions(text: str, tree: ast.AST) -> list[dict[str, Any]]:
    out = []

    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue

        snippet = source_segment(text, node)
        low = snippet.lower()

        if any(
            token in low
            for token in (
                "surface",
                "greek",
                "quarter",
                "checkpoint",
                "forward_target",
            )
        ):
            calls = []

            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    try:
                        calls.append(ast.unparse(child.func))
                    except Exception:
                        pass

            out.append(
                {
                    "name": node.name,
                    "lineno": node.lineno,
                    "end_lineno": node.end_lineno,
                    "calls": sorted(set(calls)),
                    "source": snippet,
                }
            )

    return out


def resolve_module_path(repo: Path, module: str) -> list[Path]:
    if not module:
        return []

    rel = Path(*module.split("."))
    candidates = []

    for root in (
        repo,
        repo / "src",
        repo / "tools",
    ):
        py = root / rel.with_suffix(".py")
        pkg = root / rel / "__init__.py"

        if py.is_file():
            candidates.append(py.resolve())
        if pkg.is_file():
            candidates.append(pkg.resolve())

    return candidates


def discover_runner_candidates(repo: Path, prov: dict[str, Any]) -> list[Path]:
    out = []

    for raw in prov.get("v1291_runner_candidates", []):
        path = Path(raw)
        if path.is_file():
            out.append(path.resolve())

    # Include exact v1291-named source files under tools as fallback.
    tools = repo / "tools"
    if tools.exists():
        for path in tools.rglob("*1291*.py"):
            try:
                text = read_text(path)
            except Exception:
                continue

            if any(
                token in text
                for token in (
                    "Greek_only",
                    "quarter_native",
                    "historical_physical_surface_panel_v1291",
                )
            ):
                out.append(path.resolve())

    seen = set()
    dedup = []

    for path in out:
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        dedup.append(path)

    return dedup


def inspect_python(path: Path) -> dict[str, Any]:
    text = read_text(path)
    tree = ast.parse(text, filename=str(path))

    return {
        "path": str(path),
        "imports": imported_modules(tree),
        "calls": relevant_calls(text, tree),
        "functions": functions(text, tree),
        "contains_surface_from_rows_name":
            "surface_from_rows" in text,
        "contains_build_forward_targets_name":
            "build_forward_targets" in text,
        "contains_v1291_panel_name":
            "historical_physical_surface_panel_v1291" in text,
    }


def inspect_import_neighborhood(
    repo: Path,
    runner_info: dict[str, Any],
) -> list[dict[str, Any]]:
    inspected = []
    seen = set()

    for imp in runner_info["imports"]:
        module = imp["module"]

        for path in resolve_module_path(repo, module):
            key = str(path).lower()
            if key in seen:
                continue
            seen.add(key)

            try:
                text = read_text(path)
                tree = ast.parse(text, filename=str(path))
            except Exception:
                continue

            low = text.lower()

            if not any(
                token in low
                for token in (
                    "surface_from_rows",
                    "surface",
                    "skew_25delta",
                    "atm_term_slope",
                    "greek",
                )
            ):
                continue

            inspected.append(
                {
                    "path": str(path),
                    "import_binding": imp,
                    "contains_surface_from_rows":
                        "def surface_from_rows" in text
                        or "surface_from_rows" in text,
                    "contains_canonical_fields":
                        (
                            "skew_25delta" in text
                            and "atm_term_slope" in text
                        ),
                    "calls": relevant_calls(text, tree)[:150],
                    "functions": functions(text, tree)[:100],
                }
            )

    return inspected


def score_runner(info: dict[str, Any]) -> int:
    score = 0
    name = Path(info["path"]).name.lower()

    if "1291" in name:
        score += 10
    if info["contains_v1291_panel_name"]:
        score += 10
    if info["contains_build_forward_targets_name"]:
        score += 5

    # The actual accepted runner can legitimately not mention surface_from_rows.
    if any(
        "quarter" in rec["func"].lower()
        or "greek" in rec["func"].lower()
        for rec in info["calls"]
    ):
        score += 5

    return score


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    prov_path = repo / V1301_REL
    scope_path = repo / V1304_REL

    for label, path in (
        ("v1301 provenance", prov_path),
        ("v1304 replay scope", scope_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    prov = read_json(prov_path)
    scope = read_json(scope_path)

    if (
        scope.get("minimum_replay_scope")
        != "RERUN_CANONICAL_SURFACE_FROM_GREEK_PARTITIONS_ONLY"
    ):
        raise RuntimeError(
            "v1304 does not authorize Greek-only canonical replay"
        )

    runners = discover_runner_candidates(repo, prov)

    if not runners:
        raise RuntimeError(
            "no v1291 runner candidates found from provenance or repo"
        )

    runner_infos = []

    for path in runners:
        try:
            info = inspect_python(path)
        except Exception as exc:
            runner_infos.append(
                {
                    "path": str(path),
                    "parse_error": repr(exc),
                    "score": -1,
                }
            )
            continue

        info["score"] = score_runner(info)
        info["import_neighborhood"] = inspect_import_neighborhood(
            repo,
            info,
        )
        runner_infos.append(info)

    valid = [
        rec for rec in runner_infos
        if rec.get("score", -1) >= 0
    ]
    valid.sort(
        key=lambda rec: (
            -rec["score"],
            rec["path"].lower(),
        )
    )

    if not valid:
        raise RuntimeError(
            "all v1291 runner candidates failed parsing"
        )

    top = valid[0]

    # Identify real patch seam candidates.
    seams = []

    for fn in top.get("functions", []):
        low = fn["source"].lower()

        if any(
            token in low
            for token in (
                "surface",
                "quarter",
                "greek",
            )
        ):
            seams.append(
                {
                    "location": top["path"],
                    "function": fn["name"],
                    "lineno": fn["lineno"],
                    "calls": fn["calls"],
                    "kind": "runner_function",
                }
            )

    for mod in top.get("import_neighborhood", []):
        for fn in mod.get("functions", []):
            src_low = fn["source"].lower()

            if (
                "surface_from_rows" in src_low
                or (
                    "skew_25delta" in src_low
                    and "atm_term_slope" in src_low
                )
                or "surface" in fn["name"].lower()
            ):
                seams.append(
                    {
                        "location": mod["path"],
                        "function": fn["name"],
                        "lineno": fn["lineno"],
                        "calls": fn["calls"],
                        "kind": "imported_surface_function",
                    }
                )

    direct_surface_imports = [
        mod
        for mod in top.get("import_neighborhood", [])
        if mod.get("contains_surface_from_rows")
    ]

    blockers = []

    if not seams:
        blockers.append(
            "no_surface_patch_seam_found_in_runner_or_direct_imports"
        )

    ready = not blockers

    if direct_surface_imports:
        preferred_patch_mode = (
            "PATCH_IMPORTED_SURFACE_MODULE_BINDING"
        )
    else:
        preferred_patch_mode = (
            "PATCH_RUNNER_WRAPPER_FUNCTION_CALL_CHAIN"
        )

    result = {
        "artifact_type": (
            "signalforge_v1291_surface_call_chain_binding"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1291_SURFACE_CALL_CHAIN_AND_PATCH_SEAM_BOUND"
            if ready
            else "V1291_SURFACE_CALL_CHAIN_BINDING_BLOCKED"
        ),
        "selected_runner": top["path"],
        "selected_runner_score": top["score"],
        "selected_runner_contains_direct_surface_from_rows":
            top.get("contains_surface_from_rows_name"),
        "selected_runner_calls": top.get("calls", []),
        "selected_runner_functions": top.get("functions", []),
        "selected_runner_import_neighborhood":
            top.get("import_neighborhood", []),
        "surface_patch_seam_candidates": seams,
        "preferred_patch_mode": preferred_patch_mode,
        "canonical_surface_owner":
            scope.get("canonical_surface_owner"),
        "surface_replay": False,
        "target_regeneration": False,
        "forecast_replay": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "PATCH_EXACT_BOUND_SURFACE_SEAM_AND_EXECUTE_GREEK_ONLY_CANONICAL_REPLAY"
            if ready
            else "RECONCILE_ONLY_REPORTED_CALL_CHAIN_BLOCKER"
        ),
        "all_runner_candidates": runner_infos,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "v1291_surface_call_chain_binding_v1306.json"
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

    print("--- v1291 surface call-chain binding v1.0.306 ---")
    print(f"repository root:              {repo}")
    print("surface replay:               NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()
    print("--- selected v1291 runner ---")
    print(f"path:                         {top['path']}")
    print(f"score:                        {top['score']}")
    print(
        "direct surface_from_rows:     "
        f"{top.get('contains_surface_from_rows_name')}"
    )
    print()
    print("--- surface patch seam candidates ---")
    print(f"seam_count:                   {len(seams)}")
    for rec in seams[:30]:
        print(
            f"{rec['kind']}: "
            f"{rec['location']} :: "
            f"{rec['function']} "
            f"(line {rec['lineno']})"
        )
        print(f"  calls={rec['calls']}")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(
        "decision:                     "
        f"{result['decision']}"
    )
    print(
        "selected_runner:              "
        f"{top['path']}"
    )
    print(
        "preferred_patch_mode:         "
        f"{preferred_patch_mode}"
    )
    print(f"seam_count:                   {len(seams)}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(
        "next_gate:                    "
        f"{result['next_gate']}"
    )
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
