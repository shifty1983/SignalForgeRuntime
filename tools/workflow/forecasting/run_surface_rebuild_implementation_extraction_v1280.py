
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.280"

FILES = {
    "v1120": Path(
        "tools/workflow/construction/"
        "run_exact_current_option_chain_materialization_v1120.py"
    ),
    "v1195": Path(
        "tools/workflow/forecasting/"
        "run_date_range_historical_surface_panel_v1195.py"
    ),
    "v1220": Path(
        "tools/workflow/forecasting/"
        "run_full_physical_surface_targets_v1220.py"
    ),
}

WANTED = {
    "v1120": (
        "merge_symbol",
        "main",
    ),
    "v1195": (
        "normalize_merge_result",
        "expiry_surface",
        "surface_from_rows",
        "main",
    ),
    "v1220": (
        "atm_from_expiry",
        "build_surface_row",
        "process_date",
        "load_all_partitions",
        "build_forward_targets",
        "main",
    ),
}

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_surface_rebuild_implementation_extraction_v1280"
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def sig(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    parts = []

    positional = list(node.args.posonlyargs) + list(node.args.args)
    defaults = [None] * (len(positional) - len(node.args.defaults)) + list(node.args.defaults)

    for arg, default in zip(positional, defaults):
        piece = arg.arg
        if arg.annotation:
            piece += f": {ast.unparse(arg.annotation)}"
        if default is not None:
            piece += f" = {ast.unparse(default)}"
        parts.append(piece)

    if node.args.vararg:
        parts.append("*" + node.args.vararg.arg)
    elif node.args.kwonlyargs:
        parts.append("*")

    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        piece = arg.arg
        if arg.annotation:
            piece += f": {ast.unparse(arg.annotation)}"
        if default is not None:
            piece += f" = {ast.unparse(default)}"
        parts.append(piece)

    if node.args.kwarg:
        parts.append("**" + node.args.kwarg.arg)

    ret = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{node.name}({', '.join(parts)}){ret}"


def module_constants(tree: ast.Module) -> list[dict[str, Any]]:
    out = []

    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        names = []
        value = None

        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)
            value = node.value
        else:
            if isinstance(node.target, ast.Name):
                names.append(node.target.id)
            value = node.value

        if not names or value is None:
            continue

        joined = " ".join(names).lower()

        if any(
            token in joined
            for token in (
                "day",
                "date",
                "root",
                "path",
                "source",
                "quote",
                "greek",
                "interest",
                "horizon",
                "tolerance",
                "dte",
                "delta",
                "expiry",
                "surface",
                "target",
            )
        ):
            try:
                rendered = ast.unparse(value)
            except Exception:
                rendered = "<unparse failed>"

            out.append(
                {
                    "names": names,
                    "lineno": node.lineno,
                    "value": rendered,
                }
            )

    return out


def imports(tree: ast.Module) -> list[str]:
    out = []

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append(
                    f"import {alias.name}"
                    + (f" as {alias.asname}" if alias.asname else "")
                )
        elif isinstance(node, ast.ImportFrom):
            names = ", ".join(
                alias.name + (f" as {alias.asname}" if alias.asname else "")
                for alias in node.names
            )
            out.append(f"from {node.module or ''} import {names}")

    return out


def extract(path: Path, wanted: tuple[str, ...], repo: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    lines = text.splitlines()
    tree = ast.parse(text, filename=str(path))

    funcs = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    missing = [
        name
        for name in wanted
        if name not in funcs
    ]

    records = {}

    for name in wanted:
        node = funcs.get(name)
        if node is None:
            continue

        lo = node.lineno - 1
        hi = getattr(node, "end_lineno", node.lineno)

        source = "\n".join(
            f"{idx + 1:05d}: {lines[idx]}"
            for idx in range(lo, min(hi, len(lines)))
        )

        calls = []
        globals_read = set()
        constants_read = set()

        local_names = {
            arg.arg
            for arg in (
                list(node.args.posonlyargs)
                + list(node.args.args)
                + list(node.args.kwonlyargs)
            )
        }

        assigned = set()

        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                assigned.add(child.id)

        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                try:
                    calls.append(ast.unparse(child.func))
                except Exception:
                    pass

            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                if child.id not in local_names and child.id not in assigned:
                    globals_read.add(child.id)

                if child.id.isupper():
                    constants_read.add(child.id)

        records[name] = {
            "signature": sig(node),
            "lineno": node.lineno,
            "end_lineno": getattr(node, "end_lineno", None),
            "calls": sorted(set(calls)),
            "globals_read": sorted(globals_read),
            "uppercase_globals_read": sorted(constants_read),
            "source": source,
        }

    return {
        "path": str(path),
        "relative_path": str(path.relative_to(repo)),
        "sha256": sha256_file(path),
        "imports": imports(tree),
        "module_constants": module_constants(tree),
        "missing_functions": missing,
        "functions": records,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    paths = {
        name: repo / rel
        for name, rel in FILES.items()
    }

    for name, path in paths.items():
        if not path.is_file():
            raise RuntimeError(f"missing accepted source {name}: {path}")

    records = {
        name: extract(path, WANTED[name], repo)
        for name, path in paths.items()
    }

    blockers = []

    for name, rec in records.items():
        if rec["missing_functions"]:
            blockers.append(
                f"{name}_missing_functions:{rec['missing_functions']}"
            )

    merge = records["v1120"]["functions"].get("merge_symbol")
    surface = records["v1195"]["functions"].get("surface_from_rows")
    targets = records["v1220"]["functions"].get("build_forward_targets")

    if merge is None:
        blockers.append("v1120_merge_symbol_not_bound")
    if surface is None:
        blockers.append("v1195_surface_from_rows_not_bound")
    if targets is None:
        blockers.append("v1220_build_forward_targets_not_bound")

    if merge is not None and "DAY" not in merge["uppercase_globals_read"]:
        blockers.append("v1120_merge_symbol_DAY_global_not_detected")

    if not blockers:
        ready = True
        decision = "SURFACE_REBUILD_IMPLEMENTATION_CONTRACTS_EXTRACTED"
        conclusion = (
            "The accepted v1120 normalized-row merge implementation, v1195 "
            "historical surface extraction, and v1220 forward-target implementation "
            "are source-bound with exact signatures and bodies. v1120 is the "
            "authoritative merge source because its merge_symbol loader was already "
            "proven at July10 and traced directly to the Aug27 normalized Q3 authority."
        )
        next_gate = "BUILD_Q3_NORMALIZED_AUTHORITY_STREAMING_SURFACE_CANARY"
    else:
        ready = False
        decision = "SURFACE_REBUILD_IMPLEMENTATION_EXTRACTION_BLOCKED"
        conclusion = (
            "Reconcile only the reported accepted-source extraction blocker "
            "before implementing the Q3 streaming canary."
        )
        next_gate = "RECONCILE_ONLY_IMPLEMENTATION_EXTRACTION_BLOCKERS"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "artifact_type": "signalforge_surface_rebuild_implementation_extraction_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "merge_authority": {
            "owner": "v1120",
            "reason": (
                "accepted exact current-chain producer; same merge_symbol loader "
                "was proven against historical July10 and traced to normalized Aug27 Q3 inputs"
            ),
        },
        "scripts": {
            name: {
                "relative_path": rec["relative_path"],
                "sha256": rec["sha256"],
                "missing_functions": rec["missing_functions"],
                "function_signatures": {
                    fn: data["signature"]
                    for fn, data in rec["functions"].items()
                },
                "uppercase_globals_read": {
                    fn: data["uppercase_globals_read"]
                    for fn, data in rec["functions"].items()
                },
            }
            for name, rec in records.items()
        },
        "blocker_count": len(blockers),
        "blockers": blockers,
        "source_mutation": False,
        "repair_from": "v1.0.279",
        "repair_scope": (
            "replace unavailable guessed v1192 source filename with exact accepted "
            "v1120 merge_symbol authority"
        ),
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    evidence = {
        **summary,
        "full_extraction": records,
    }

    summary_path = out_dir / "surface_rebuild_implementation_extraction_summary_v1280.json"
    evidence_path = out_dir / "surface_rebuild_implementation_extraction_evidence_v1280.json"

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print("--- surface rebuild implementation extraction v1.0.280 ---")
    print(f"repository root:              {repo}")
    print("v1279 repair:                 v1120 merge_symbol is merge authority")
    print("source mutation:              NO")
    print()

    for name in ("v1120", "v1195", "v1220"):
        rec = records[name]
        print(f"--- {name} ---")
        print(f"path:                         {rec['relative_path']}")
        print(f"sha256:                       {rec['sha256']}")
        for fn_name, fn in rec["functions"].items():
            print(f"{fn_name}: {fn['signature']}")
            print(f"uppercase_globals_read:       {fn['uppercase_globals_read']}")
            print("SOURCE_BEGIN")
            print(fn["source"])
            print("SOURCE_END")
        print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        "merge_authority:              "
        f"{records['v1120']['relative_path']}::merge_symbol"
    )
    print(
        "surface_authority:            "
        f"{records['v1195']['relative_path']}::surface_from_rows"
    )
    print(
        "target_authority:             "
        f"{records['v1220']['relative_path']}::build_forward_targets"
    )
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
