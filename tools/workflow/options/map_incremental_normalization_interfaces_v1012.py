from __future__ import annotations

import argparse
import ast
import hashlib
import inspect
import json
import re
from pathlib import Path

VERSION = "1.0.12"

FILES = {
    "builder": "tools/workflow/options/build_thetadata_full_normalized_authority_v1576b.py",
    "common_b": "tools/workflow/options/thetadata_normalization_v1576b_common.py",
    "common_a": "tools/workflow/options/thetadata_normalization_v1576_common.py",
    "oi_resolver": "tools/workflow/options/resolve_thetadata_oi_timestamp_conflicts_v1576d.py",
    "certifier": "tools/workflow/options/certify_thetadata_raw_to_normalized_parity_v1577a.py",
}

def sha256(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()

def src(path: Path):
    return path.read_text(encoding="utf-8-sig")

def ast_function_map(source: str):
    tree = ast.parse(source)
    funcs = {}
    classes = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs[node.name] = {
                "line_start": node.lineno,
                "line_end": getattr(node, "end_lineno", node.lineno),
                "args": [a.arg for a in node.args.args],
                "defaults_count": len(node.args.defaults),
            }
        elif isinstance(node, ast.ClassDef):
            classes[node.name] = {
                "line_start": node.lineno,
                "line_end": getattr(node, "end_lineno", node.lineno),
            }
    return funcs, classes, tree

def call_sites(tree, interesting):
    sites = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = None
        if isinstance(node.func, ast.Name):
            name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            name = node.func.attr
        if name in interesting:
            sites.append({
                "function": name,
                "line": getattr(node, "lineno", None),
                "positional_arg_count": len(node.args),
                "keyword_args": [k.arg for k in node.keywords if k.arg],
            })
    return sorted(sites, key=lambda x: (x["line"] or 0, x["function"]))

def source_excerpt(source: str, start, end, pad=3):
    lines = source.splitlines()
    lo = max(1, start-pad)
    hi = min(len(lines), end+pad)
    return "\n".join(f"{i:>5}: {lines[i-1]}" for i in range(lo, hi+1))

def argparse_inventory(tree):
    args = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute) or node.func.attr != "add_argument":
            continue
        flags = []
        for a in node.args:
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                flags.append(a.value)
        kws = {}
        for kw in node.keywords:
            if kw.arg in {"default", "required", "action", "type", "nargs"}:
                try:
                    kws[kw.arg] = ast.literal_eval(kw.value)
                except Exception:
                    if isinstance(kw.value, ast.Name):
                        kws[kw.arg] = kw.value.id
        args.append({"flags": flags, "kwargs": kws, "line": node.lineno})
    return sorted(args, key=lambda x: x["line"])

def imports_inventory(tree):
    out = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            out.extend(n.name for n in node.names)
        elif isinstance(node, ast.ImportFrom):
            out.append({
                "module": node.module,
                "names": [n.name for n in node.names],
            })
    return out

def constants_inventory(tree):
    wanted = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if any(k in name.upper() for k in (
                "RAW", "NORMAL", "AUTHORITY", "STREAM", "MANIFEST", "LEDGER",
                "CONFLICT", "EXPIRED", "WORKER", "OUTPUT"
            )):
                try:
                    wanted[name] = ast.literal_eval(node.value)
                except Exception:
                    pass
    return wanted

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()
    repo = Path(a.repository_root).resolve()

    print("\n--- Options incremental normalization interface map v1.0.12 ---")
    print(f"repository root:    {repo}")
    print("authority mutation: NONE")
    print("purpose:            map exact reusable interfaces; no search / no scoring")

    blockers = []
    detail = {}
    all_calls = []

    interesting = {
        "normalized_row", "normalize_row", "canonical_key", "key_bytes",
        "iter_raw_rows", "write_zst_lines", "_rewrite_for_conflicts",
        "rebuild_normalized_ledger", "load_selected_conflicts",
        "scan_ledger_task", "scan_output_file", "build_conflict_authority",
        "write_receipt", "write_provider_state_matrix"
    }

    for role, rel in FILES.items():
        path = repo / rel
        if not path.exists():
            blockers.append(f"missing:{role}:{rel}")
            continue
        source = src(path)
        funcs, classes, tree = ast_function_map(source)
        sites = call_sites(tree, interesting)
        all_calls.extend({"role": role, **x} for x in sites)
        relevant_funcs = {
            n: meta for n, meta in funcs.items()
            if n in interesting or any(k in n.lower() for k in (
                "normal", "ledger", "row", "key", "conflict", "scan",
                "write", "build", "process", "worker"
            ))
        }
        excerpts = {
            n: source_excerpt(source, meta["line_start"], meta["line_end"], pad=2)
            for n, meta in relevant_funcs.items()
        }
        detail[role] = {
            "relative_path": rel,
            "sha256": sha256(path),
            "functions": funcs,
            "relevant_functions": relevant_funcs,
            "relevant_function_excerpts": excerpts,
            "call_sites": sites,
            "argparse": argparse_inventory(tree),
            "imports": imports_inventory(tree),
            "constants": constants_inventory(tree),
        }

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_interface_map_v1012"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    detail_path = out_dir / "signalforge_options_incremental_normalization_interface_map_v1012_detail.json"
    summary_path = out_dir / "signalforge_options_incremental_normalization_interface_map_v1012_summary.json"

    detail_path.write_text(json.dumps(detail, indent=2, sort_keys=True), encoding="utf-8")

    ready = not blockers and len(detail) == len(FILES)
    summary = {
        "artifact_type": "signalforge_options_incremental_normalization_interface_map",
        "version": VERSION,
        "is_ready": ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "authority_mutation": "NONE",
        "bound_file_count": len(detail),
        "interesting_call_site_count": len(all_calls),
        "decision": (
            "INCREMENTAL_NORMALIZATION_INTERFACE_MAP_READY"
            if ready else
            "INCREMENTAL_NORMALIZATION_INTERFACE_MAP_BLOCKED"
        ),
        "next_gate": (
            "BUILD_INCREMENTAL_NORMALIZED_AUTHORITY_ADAPTER"
            if ready else
            "REPAIR_ONLY_INTERFACE_MAP_BLOCKER"
        ),
        "detail": str(detail_path),
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    print("\n--- reusable function signatures ---")
    for role in ("common_b", "common_a", "oi_resolver", "certifier"):
        d = detail.get(role)
        if not d:
            continue
        print(f"\n{role}: {d['relative_path']}")
        for name, meta in d["relevant_functions"].items():
            args = ", ".join(meta["args"])
            print(f"  {name}({args})  lines {meta['line_start']}-{meta['line_end']}")

    b = detail.get("builder")
    if b:
        print("\n--- builder CLI ---")
        if b["argparse"]:
            for x in b["argparse"]:
                print(f"  line {x['line']}: {' '.join(x['flags'])} {x['kwargs']}")
        else:
            print("  no argparse add_argument calls detected")

        print("\n--- builder calls into normalization helpers ---")
        if b["call_sites"]:
            for x in b["call_sites"]:
                print(
                    f"  line {x['line']}: {x['function']} "
                    f"positional={x['positional_arg_count']} "
                    f"keywords={x['keyword_args']}"
                )
        else:
            print("  no direct interesting helper calls detected")

    print("\n--- interface map compact ---")
    print(f"bound files:             {len(detail)} / {len(FILES)}")
    print(f"interesting call sites:  {len(all_calls)}")
    print(f"blocker count:           {len(blockers)}")
    print("authority mutation:      NONE")
    print(f"decision:                {summary['decision']}")
    print(f"summary:                 {summary_path}")
    print(f"detail:                  {detail_path}")
    print(f"next gate:               {summary['next_gate']}")

    return 0 if ready else 2

if __name__ == "__main__":
    raise SystemExit(main())
