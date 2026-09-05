from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path

VERSION = "1.0.10"

BINDINGS = {
    "historical_normalization_builder_v1576b":
        "tools/workflow/options/build_thetadata_full_normalized_authority_v1576b.py",
    "normalization_common_v1576b":
        "tools/workflow/options/thetadata_normalization_v1576b_common.py",
    "normalization_common_v1576a":
        "tools/workflow/options/thetadata_normalization_v1576_common.py",
    "oi_latest_timestamp_conflict_resolution_v1576d":
        "tools/workflow/options/resolve_thetadata_oi_timestamp_conflicts_v1576d.py",
    "raw_to_normalized_parity_certifier_v1577a":
        "tools/workflow/options/certify_thetadata_raw_to_normalized_parity_v1577a.py",
}

EXCLUDED = {
    "semantic_canary":
        "tools/workflow/options/run_thetadata_normalization_semantic_canary_v1576a.py",
    "conflict_reconciliation":
        "tools/workflow/options/reconcile_thetadata_conflicting_duplicates_v1576c.py",
}

REQUIRED_MARKERS = {
    "historical_normalization_builder_v1576b": (
        "thetadata_option_normalized_authority_v1576",
        "normal",
    ),
    "normalization_common_v1576b": (
        "normal",
    ),
    "normalization_common_v1576a": (
        "normal",
    ),
    "oi_latest_timestamp_conflict_resolution_v1576d": (
        "open_interest",
        "timestamp",
        "latest",
    ),
    "raw_to_normalized_parity_certifier_v1577a": (
        "parity",
        "physical",
    ),
}

def sha256(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()

def source(path: Path):
    return path.read_text(encoding="utf-8-sig")

def inventory(path: Path, text: str):
    out = {"functions": [], "classes": [], "imports": [], "parse_error": None}
    try:
        tree = ast.parse(text)
    except Exception as exc:
        out["parse_error"] = f"{type(exc).__name__}: {exc}"
        return out

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out["functions"].append({
                "name": node.name,
                "line": node.lineno,
                "args": [a.arg for a in node.args.args],
            })
        elif isinstance(node, ast.ClassDef):
            out["classes"].append({"name": node.name, "line": node.lineno})
        elif isinstance(node, ast.Import):
            for n in node.names:
                out["imports"].append(n.name)
        elif isinstance(node, ast.ImportFrom):
            out["imports"].append({
                "module": node.module,
                "names": [n.name for n in node.names],
            })
    return out

def relevant_functions(role, inv):
    keywords = {
        "historical_normalization_builder_v1576b":
            ("normal","build","ledger","process","write","scan","worker","task"),
        "normalization_common_v1576b":
            ("normal","row","key","expire","duplicate","write","read","zstd"),
        "normalization_common_v1576a":
            ("normal","row","key","expire","duplicate","write","read","zstd"),
        "oi_latest_timestamp_conflict_resolution_v1576d":
            ("rebuild","conflict","timestamp","key","ledger"),
        "raw_to_normalized_parity_certifier_v1577a":
            ("cert","parity","scan","key","conflict","coverage","write"),
    }[role]
    return [
        f for f in inv["functions"]
        if any(k in f["name"].lower() for k in keywords)
    ]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()

    repo = Path(a.repository_root).resolve()
    blockers = []
    locked = {}

    print("\n--- Options incremental normalization exact binding v1.0.10 ---")
    print(f"repository root:      {repo}")
    print("authority mutation:   NONE")
    print("selection:            deterministic / manual role resolution")
    print("historical builder:   build_thetadata_full_normalized_authority_v1576b.py")

    for role, rel in BINDINGS.items():
        path = repo / rel
        if not path.exists():
            blockers.append(f"missing:{role}:{rel}")
            continue

        txt = source(path)
        low = txt.lower()
        missing = [m for m in REQUIRED_MARKERS[role] if m.lower() not in low]
        inv = inventory(path, txt)

        if missing:
            blockers.append(
                f"semantic_marker_missing:{role}:{','.join(missing)}"
            )
        if inv["parse_error"]:
            blockers.append(
                f"python_parse_error:{role}:{inv['parse_error']}"
            )

        locked[role] = {
            "path": str(path),
            "relative_path": rel,
            "sha256": sha256(path),
            "size_bytes": path.stat().st_size,
            "semantic_markers_missing": missing,
            "relevant_functions": relevant_functions(role, inv),
            "imports": inv["imports"],
        }

    excluded_present = {}
    for role, rel in EXCLUDED.items():
        p = repo / rel
        excluded_present[role] = {
            "relative_path": rel,
            "exists": p.exists(),
            "reason": (
                "semantic_canary_not_authority_builder"
                if role == "semantic_canary"
                else "conflict_reconciliation_stage_not_base_builder"
            ),
        }

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_exact_binding_v1010"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "signalforge_options_incremental_normalization_exact_binding_v1010_summary.json"

    ready = not blockers and len(locked) == len(BINDINGS)
    summary = {
        "artifact_type": "signalforge_options_incremental_normalization_exact_binding",
        "version": VERSION,
        "is_ready": ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "authority_mutation": "NONE",
        "bindings": locked,
        "excluded_non_builders": excluded_present,
        "decision": (
            "INCREMENTAL_NORMALIZATION_EXACT_BINDING_READY"
            if ready else
            "INCREMENTAL_NORMALIZATION_EXACT_BINDING_BLOCKED"
        ),
        "next_gate": (
            "BUILD_INCREMENTAL_NORMALIZED_AUTHORITY_ADAPTER"
            if ready else
            "REPAIR_ONLY_EXACT_BINDING_BLOCKER"
        ),
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    print("\n--- locked implementations ---")
    for role in BINDINGS:
        item = locked.get(role)
        if not item:
            print(f"{role}: MISSING")
            continue
        print(f"{role}:")
        print(f"  path:   {item['relative_path']}")
        print(f"  sha256: {item['sha256']}")
        funcs = item["relevant_functions"]
        if funcs:
            print("  funcs:  " + ", ".join(f["name"] for f in funcs[:20]))

    print("\n--- exact binding compact ---")
    print(f"locked bindings:         {len(locked)} / {len(BINDINGS)}")
    print(f"blocker count:           {len(blockers)}")
    print("authority mutation:      NONE")
    print(f"decision:                {summary['decision']}")
    print(f"summary:                 {summary_path}")
    print(f"next gate:               {summary['next_gate']}")

    if blockers:
        print("\n--- blockers ---")
        for b in blockers:
            print(f"- {b}")

    return 0 if ready else 2

if __name__ == "__main__":
    raise SystemExit(main())
