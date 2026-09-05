from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path

VERSION = "1.0.11"

EXPECTED = {
    "historical_normalization_builder_v1576b": {
        "path": "tools/workflow/options/build_thetadata_full_normalized_authority_v1576b.py",
        "sha256": "d1b7f152bf5d24796ad6d925d9a5ffcf3ce4088888a0695d1e58e0be37262730",
    },
    "normalization_common_v1576b": {
        "path": "tools/workflow/options/thetadata_normalization_v1576b_common.py",
        "sha256": "83e7d4402931681ab6931247b389f5c6d9fe32c4c20de2b85588875980052b1b",
    },
    "normalization_common_v1576a": {
        "path": "tools/workflow/options/thetadata_normalization_v1576_common.py",
        "sha256": "52d8636582b04b132c1f58cc4788295cfef041fd019940607b6b7bcdf0ebe860",
    },
    "oi_latest_timestamp_conflict_resolution_v1576d": {
        "path": "tools/workflow/options/resolve_thetadata_oi_timestamp_conflicts_v1576d.py",
        "sha256": "ecee63744339287a46538cff9486e1e19fa336755d10c05aefe034f11ceb3db1",
    },
    "raw_to_normalized_parity_certifier_v1577a": {
        "path": "tools/workflow/options/certify_thetadata_raw_to_normalized_parity_v1577a.py",
        "sha256": "ed377c064944ed49fc8ffef1a24b69d729ed5862bb72b475286a0bfe12e485a2",
    },
}

ROLE_FUNCTION_HINTS = {
    "historical_normalization_builder_v1576b": (
        "write_receipt", "write_provider_state_matrix"
    ),
    "normalization_common_v1576b": (
        "normalize_strike", "normalize_right", "normalized_row",
        "key_bytes", "iter_raw_rows", "_rewrite_for_conflicts"
    ),
    "normalization_common_v1576a": (
        "normalize_strike", "normalize_right", "canonical_key",
        "normalize_row", "key_bytes", "write_zst_lines", "iter_raw_rows"
    ),
    "oi_latest_timestamp_conflict_resolution_v1576d": (
        "key_tuple", "load_selected_conflicts", "rebuild_normalized_ledger"
    ),
    "raw_to_normalized_parity_certifier_v1577a": (
        "canonical_key", "conflict_key_string", "build_conflict_authority",
        "scan_output_file", "scan_ledger_task", "scan_coverage_matrix", "write_csv"
    ),
}

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def top_level_functions(path: Path):
    source = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source)
    return sorted(
        n.name for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    )

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()

    repo = Path(a.repository_root).resolve()
    blockers = []
    locked = {}

    print("\n--- Options incremental normalization exact binding v1.0.11 ---")
    print(f"repository root:      {repo}")
    print("authority mutation:   NONE")
    print("identity policy:      exact installed SHA256")
    print("semantic marker grep: DISABLED")

    for role, spec in EXPECTED.items():
        path = repo / spec["path"]
        if not path.exists():
            blockers.append(f"missing:{role}:{spec['path']}")
            continue

        actual_sha = sha256(path)
        if actual_sha != spec["sha256"]:
            blockers.append(
                f"sha256_mismatch:{role}:expected={spec['sha256']}:actual={actual_sha}"
            )

        try:
            funcs = top_level_functions(path)
        except Exception as exc:
            funcs = []
            blockers.append(f"python_parse_error:{role}:{type(exc).__name__}:{exc}")

        missing_hints = [
            f for f in ROLE_FUNCTION_HINTS[role] if f not in funcs
        ]
        if missing_hints:
            blockers.append(
                f"function_identity_mismatch:{role}:missing={','.join(missing_hints)}"
            )

        locked[role] = {
            "relative_path": spec["path"],
            "path": str(path),
            "expected_sha256": spec["sha256"],
            "actual_sha256": actual_sha,
            "sha256_match": actual_sha == spec["sha256"],
            "required_functions": list(ROLE_FUNCTION_HINTS[role]),
            "missing_required_functions": missing_hints,
            "size_bytes": path.stat().st_size,
        }

    ready = (
        not blockers and
        len(locked) == len(EXPECTED) and
        all(x["sha256_match"] for x in locked.values())
    )

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_exact_binding_v1011"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "signalforge_options_incremental_normalization_exact_binding_v1011_summary.json"

    summary = {
        "artifact_type": "signalforge_options_incremental_normalization_exact_binding",
        "version": VERSION,
        "is_ready": ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "authority_mutation": "NONE",
        "identity_policy": "exact_installed_sha256_plus_function_identity",
        "bindings": locked,
        "decision": (
            "INCREMENTAL_NORMALIZATION_EXACT_BINDING_READY"
            if ready else
            "INCREMENTAL_NORMALIZATION_EXACT_BINDING_BLOCKED"
        ),
        "next_gate": (
            "BUILD_INCREMENTAL_NORMALIZED_AUTHORITY_ADAPTER"
            if ready else
            "REPAIR_ONLY_EXACT_IDENTITY_BLOCKER"
        ),
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    print("\n--- exact identity lock ---")
    for role in EXPECTED:
        x = locked.get(role)
        if not x:
            print(f"{role}: MISSING")
            continue
        print(f"{role}:")
        print(f"  path:         {x['relative_path']}")
        print(f"  sha256 match: {x['sha256_match']}")
        print(f"  sha256:       {x['actual_sha256']}")
        print(f"  funcs match:  {len(x['missing_required_functions']) == 0}")

    print("\n--- exact binding compact ---")
    print(f"locked bindings:         {len(locked)} / {len(EXPECTED)}")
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
