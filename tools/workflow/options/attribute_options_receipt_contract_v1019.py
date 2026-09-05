from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import importlib.util
import inspect
import json
import os
import sys
from pathlib import Path

VERSION = "1.0.19"

NORM_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)
BUILDER_REL = Path(
    "tools/workflow/options/build_thetadata_full_normalized_authority_v1576b.py"
)
Q2_DETAIL_REL = Path(
    "artifacts/current_run/00_sources/options/incremental_normalization_canary_v1014/"
    "signalforge_options_incremental_normalization_canary_v1014_detail.json"
)
Q2_STAGE_REL = Path(
    "artifacts/current_run/00_sources/options/incremental_normalization_canary_v1014/staging"
)

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def load_builder(repo: Path):
    p = repo / BUILDER_REL
    if str(p.parent) not in sys.path:
        sys.path.insert(0, str(p.parent))
    spec = importlib.util.spec_from_file_location("sf_builder_v1576b_v1019", p)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import frozen builder: {p}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def replace_prefix(obj, old_root: Path, new_root: Path):
    old1 = str(old_root)
    old2 = str(old_root).replace("\\", "/")
    new1 = str(new_root)
    new2 = str(new_root).replace("\\", "/")
    if isinstance(obj, dict):
        return {k: replace_prefix(v, old_root, new_root) for k, v in obj.items()}
    if isinstance(obj, list):
        return [replace_prefix(v, old_root, new_root) for v in obj]
    if isinstance(obj, tuple):
        return tuple(replace_prefix(v, old_root, new_root) for v in obj)
    if isinstance(obj, str):
        if obj.startswith(old1):
            return new1 + obj[len(old1):]
        if obj.startswith(old2):
            return new2 + obj[len(old2):]
    return obj

def flatten(obj, prefix="$"):
    out = {}
    if isinstance(obj, dict):
        if not obj:
            out[prefix] = {}
        for k in sorted(obj):
            out.update(flatten(obj[k], f"{prefix}.{k}"))
    elif isinstance(obj, list):
        if not obj:
            out[prefix] = []
        for i, v in enumerate(obj):
            out.update(flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out

def is_dynamic_path(path: str, a, b):
    p = path.lower()
    if any(x in p for x in ("time", "created", "updated", "generated", "wall", "elapsed")):
        return "timestamp_or_runtime"
    if any(x in p for x in ("path", "root", "file")):
        return "path"
    if "sha" in p or "hash" in p:
        return "hash"
    if "byte" in p or "size" in p:
        return "size"
    if "row" in p or "count" in p:
        return "count"
    if a is None or b is None:
        return "presence"
    return "value"

def diff_json(generated, certified):
    g = flatten(generated)
    c = flatten(certified)
    keys = sorted(set(g) | set(c))
    diffs = []
    for k in keys:
        gv = g.get(k, "__MISSING__")
        cv = c.get(k, "__MISSING__")
        if gv == cv:
            continue
        diffs.append({
            "path": k,
            "generated": gv,
            "certified": cv,
            "class": is_dynamic_path(k, gv, cv),
        })
    return diffs

def source_context(path: Path):
    source = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source)
    lines = source.splitlines()

    write_node = None
    call_nodes = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "write_receipt":
            write_node = node
        if isinstance(node, ast.Call):
            name = None
            if isinstance(node.func, ast.Name):
                name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                name = node.func.attr
            if name == "write_receipt":
                call_nodes.append(node)

    result = {
        "write_receipt_source": None,
        "call_sites": [],
    }
    if write_node:
        start = max(1, write_node.lineno - 2)
        end = min(len(lines), getattr(write_node, "end_lineno", write_node.lineno) + 2)
        result["write_receipt_source"] = "\n".join(
            f"{i:>5}: {lines[i-1]}" for i in range(start, end + 1)
        )

    for node in sorted(call_nodes, key=lambda n: n.lineno):
        start = max(1, node.lineno - 8)
        end = min(len(lines), node.lineno + 8)
        try:
            expr = ast.unparse(node)
        except Exception:
            expr = "write_receipt(...)"
        result["call_sites"].append({
            "line": node.lineno,
            "expression": expr,
            "context": "\n".join(
                f"{i:>5}: {lines[i-1]}" for i in range(start, end + 1)
            ),
        })
    return result

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()

    repo = Path(a.repository_root).resolve()
    norm_root = repo / NORM_REL
    builder_path = repo / BUILDER_REL
    q2_detail_path = repo / Q2_DETAIL_REL
    q2_stage_root = repo / Q2_STAGE_REL

    print("\n--- Options receipt contract attribution v1.0.19 ---", flush=True)
    print(f"repository root:      {repo}", flush=True)
    print("authority mutation:   NONE", flush=True)
    print("scope:                one certified SPY 2026Q2 receipt + frozen write_receipt", flush=True)

    blockers = []
    for p, label in (
        (norm_root, "normalized_authority"),
        (builder_path, "builder"),
        (q2_detail_path, "q2_canary_detail"),
        (q2_stage_root, "q2_stage"),
    ):
        if not p.exists():
            blockers.append(f"missing:{label}:{p}")

    if blockers:
        for b in blockers:
            print(f"- {b}", flush=True)
        return 2

    detail = json.loads(q2_detail_path.read_text(encoding="utf-8-sig"))
    desc = detail.get("descriptor") or {}
    proc = detail.get("process_result")
    receipt_s = desc.get("metadata_path")
    if not isinstance(proc, dict):
        blockers.append("q2_process_result_missing_or_not_object")
    if not receipt_s:
        blockers.append("q2_certified_receipt_path_missing")

    if blockers:
        for b in blockers:
            print(f"- {b}", flush=True)
        return 2

    certified_path = Path(receipt_s)
    if not certified_path.exists():
        print(f"- missing certified receipt: {certified_path}", flush=True)
        return 2

    builder = load_builder(repo)
    canonical_proc = replace_prefix(copy.deepcopy(proc), q2_stage_root, norm_root)

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "receipt_contract_attribution_v1019"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    generated_path = out_dir / "generated_spy_2026q2_receipt.json"

    builder.write_receipt(generated_path, canonical_proc)
    generated = json.loads(generated_path.read_text(encoding="utf-8-sig"))
    certified = json.loads(certified_path.read_text(encoding="utf-8-sig"))

    diffs = diff_json(generated, certified)
    classes = {}
    for d in diffs:
        classes[d["class"]] = classes.get(d["class"], 0) + 1

    srcctx = source_context(builder_path)

    # Structural contract comparison.
    generated_top = sorted(generated.keys()) if isinstance(generated, dict) else []
    certified_top = sorted(certified.keys()) if isinstance(certified, dict) else []
    same_top_level_keys = generated_top == certified_top

    # A write_receipt reproduction is "schema-compatible" if both are objects
    # and share the same top-level key set. Exact values are intentionally
    # reported rather than guessed.
    schema_compatible = (
        isinstance(generated, dict)
        and isinstance(certified, dict)
        and same_top_level_keys
    )

    result_detail = {
        "artifact_type": "signalforge_options_receipt_contract_attribution_detail",
        "version": VERSION,
        "builder": str(builder_path),
        "builder_sha256": sha256(builder_path),
        "certified_receipt": str(certified_path),
        "certified_receipt_sha256": sha256(certified_path),
        "generated_receipt": str(generated_path),
        "generated_receipt_sha256": sha256(generated_path),
        "generated_top_level_keys": generated_top,
        "certified_top_level_keys": certified_top,
        "same_top_level_keys": same_top_level_keys,
        "schema_compatible": schema_compatible,
        "difference_count": len(diffs),
        "difference_class_counts": classes,
        "differences": diffs,
        "source_context": srcctx,
    }
    detail_path = out_dir / "signalforge_options_receipt_contract_attribution_v1019_detail.json"
    detail_path.write_text(
        json.dumps(result_detail, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    # Print the actual source logic so the next promotion repair can be written
    # from evidence rather than another wrapper guess.
    print("\n--- frozen write_receipt source ---", flush=True)
    print(srcctx["write_receipt_source"] or "not found", flush=True)

    print("\n--- builder write_receipt call context ---", flush=True)
    for site in srcctx["call_sites"]:
        print(f"\nline {site['line']}: {site['expression']}", flush=True)
        print(site["context"], flush=True)

    print("\n--- receipt structural comparison ---", flush=True)
    print(f"generated top-level keys: {generated_top}", flush=True)
    print(f"certified top-level keys: {certified_top}", flush=True)
    print(f"same top-level keys:      {same_top_level_keys}", flush=True)
    print(f"difference count:         {len(diffs)}", flush=True)
    print(f"difference classes:       {classes}", flush=True)

    print("\n--- first receipt differences ---", flush=True)
    for d in diffs[:40]:
        print(f"{d['class']:>20} {d['path']}", flush=True)
        print(f"  generated: {d['generated']}", flush=True)
        print(f"  certified: {d['certified']}", flush=True)

    # This tool's purpose is attribution, not to block on expected differences.
    summary_path = out_dir / "signalforge_options_receipt_contract_attribution_v1019_summary.json"
    summary = {
        "artifact_type": "signalforge_options_receipt_contract_attribution",
        "version": VERSION,
        "is_ready": True,
        "authority_mutation": "NONE",
        "schema_compatible": schema_compatible,
        "same_top_level_keys": same_top_level_keys,
        "difference_count": len(diffs),
        "difference_class_counts": classes,
        "decision": "RECEIPT_CONTRACT_ATTRIBUTION_READY",
        "next_gate": "REPAIR_PROMOTION_RECEIPT_GENERATION_FROM_EXACT_BUILDER_CALL_CONTRACT",
        "detail": str(detail_path),
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    print("\n--- receipt attribution compact ---", flush=True)
    print(f"schema compatible:       {schema_compatible}", flush=True)
    print(f"difference count:        {len(diffs)}", flush=True)
    print("authority mutation:      NONE", flush=True)
    print("decision:                RECEIPT_CONTRACT_ATTRIBUTION_READY", flush=True)
    print(f"summary:                 {summary_path}", flush=True)
    print(f"detail:                  {detail_path}", flush=True)
    print("next gate:               REPAIR_PROMOTION_RECEIPT_GENERATION_FROM_EXACT_BUILDER_CALL_CONTRACT", flush=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
