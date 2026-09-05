from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path

VERSION = "1.0.7"

RAW_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "options_data/thetadata_option_observation_authority_v1571"
)
NORM_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except Exception:
        return path.read_text(encoding="utf-8", errors="replace")

def py_inventory(path: Path, source: str):
    out = {"functions": [], "classes": [], "parse_error": None}
    try:
        tree = ast.parse(source)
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
    return out

def is_inspection_or_binding(path: Path) -> bool:
    n = path.name.lower()
    return any(tok in n for tok in (
        "binding_v10",
        "resolve_options_incremental_normalization_binding",
        "inspect_",
        "inventory_",
        "audit_",
    ))

def gather(repo: Path):
    roots = [
        repo / "tools/workflow/options",
        repo / "tools/workflow",
    ]
    found = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*.py"):
            key = str(p.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            if is_inspection_or_binding(p):
                continue
            found.append(p)
    return found

def normalize_name(n):
    return n.lower().replace("-", "_")

def builder_candidate(path: Path, source: str, inv):
    name = normalize_name(path.name)
    low = source.lower()

    # Hard role gate: this must be one of the frozen v1.5.76 authority builders,
    # not the v1576d conflict resolver or v1577 certifier.
    has_v1576 = ("v1576" in name or "v1_5_76" in name or "1.5.76" in low)
    excluded = any(x in name for x in (
        "v1576d", "timestamp_conflict", "conflict", "certif", "parity"
    ))
    if not has_v1576 or excluded:
        return None

    fn_names = [f["name"].lower() for f in inv["functions"]]
    implementation_fn = any(
        any(tok in fn for tok in ("normal", "build", "write", "process", "scan", "ledger"))
        for fn in fn_names
    )
    authority_literal = "thetadata_option_normalized_authority_v1576" in low
    semantic_terms = all(tok in low for tok in ("expired", "duplicate"))
    if not implementation_fn or not authority_literal or not semantic_terms:
        return None

    score = 100
    if "normal" in name:
        score += 30
    if "build" in name:
        score += 20
    if "v1576b" in name:
        score += 20
    if "zstd" in low:
        score += 5
    if "12738" in low or "12,738" in low:
        score += 5
    return score

def oi_candidate(path: Path, source: str, inv):
    name = normalize_name(path.name)
    low = source.lower()
    if not ("v1576d" in name or "1.5.76d" in low):
        return None
    if not ("open_interest" in low or "open interest" in low):
        return None
    if not all(tok in low for tok in ("timestamp", "latest", "conflict")):
        return None
    fn_names = [f["name"].lower() for f in inv["functions"]]
    if not any(any(tok in fn for tok in ("rebuild", "conflict", "timestamp", "key")) for fn in fn_names):
        return None
    score = 150
    if "timestamp" in name:
        score += 20
    if "conflict" in name:
        score += 20
    return score

def cert_candidate(path: Path, source: str, inv):
    name = normalize_name(path.name)
    low = source.lower()
    if not ("v1577a" in name or "1.5.77a" in low or "v1577" in name):
        return None
    if not all(tok in low for tok in ("parity", "physical")):
        return None
    fn_names = [f["name"].lower() for f in inv["functions"]]
    if not any(any(tok in fn for tok in ("cert", "parity", "scan", "conflict", "key")) for fn in fn_names):
        return None
    score = 150
    if "certif" in name:
        score += 20
    if "parity" in name:
        score += 20
    return score

ROLE_FUNCS = {
    "historical_normalization_builder_v1576": builder_candidate,
    "oi_latest_timestamp_conflict_resolution_v1576d": oi_candidate,
    "raw_to_normalized_parity_certifier_v1577a": cert_candidate,
}

def candidate_entry(repo, path, source, inv, score):
    fn_names = [
        f for f in inv["functions"]
        if any(tok in f["name"].lower() for tok in (
            "normal", "build", "write", "process", "scan", "ledger",
            "rebuild", "conflict", "timestamp", "cert", "parity", "key"
        ))
    ]
    return {
        "path": str(path),
        "relative_path": str(path.relative_to(repo)),
        "score": score,
        "sha256": sha256(path),
        "size_bytes": path.stat().st_size,
        "relevant_functions": fn_names[:30],
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    raw = repo / RAW_REL
    norm = repo / NORM_REL

    print("\n--- Options incremental normalization binding v1.0.7 ---")
    print(f"repository root:       {repo}")
    print(f"RAW authority:         {raw}")
    print(f"normalized authority:  {norm}")
    print("authority mutation:    NONE")
    print("repair:                exclude resolver/self-selection; hard role gates")

    blockers = []
    if not raw.exists():
        blockers.append(f"missing_raw_authority:{raw}")
    if not norm.exists():
        blockers.append(f"missing_normalized_authority:{norm}")

    files = gather(repo)
    by_role = {role: [] for role in ROLE_FUNCS}

    for path in files:
        source = text(path)
        inv = py_inventory(path, source)
        if inv["parse_error"]:
            continue
        for role, matcher in ROLE_FUNCS.items():
            score = matcher(path, source, inv)
            if score is not None:
                by_role[role].append(
                    candidate_entry(repo, path, source, inv, score)
                )

    for role in by_role:
        by_role[role].sort(
            key=lambda x: (x["score"], x["size_bytes"]),
            reverse=True
        )

    selected = {}
    ambiguous = []
    for role, candidates in by_role.items():
        if not candidates:
            blockers.append(f"missing_binding:{role}")
            continue

        selected[role] = candidates[0]

        # Ambiguity only exists among files that passed the hard role gate.
        # A tie at the top is therefore meaningful; unrelated scripts can no
        # longer create false ambiguity.
        if len(candidates) > 1 and candidates[1]["score"] == candidates[0]["score"]:
            ambiguous.append(role)
            blockers.append(f"ambiguous_binding:{role}")

    # Historical builder may legitimately be a v1576a/b/c variant. If two
    # exact-score candidates exist, surface them rather than guessing.
    ready = not blockers and len(selected) == 3

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_binding_v107"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    detail_path = out_dir / "signalforge_options_incremental_normalization_binding_v107_detail.json"
    summary_path = out_dir / "signalforge_options_incremental_normalization_binding_v107_summary.json"

    detail = {
        "artifact_type": "signalforge_options_incremental_normalization_binding_detail",
        "version": VERSION,
        "files_scanned": len(files),
        "role_candidates": by_role,
    }
    detail_path.write_text(json.dumps(detail, indent=2, sort_keys=True), encoding="utf-8")

    summary = {
        "artifact_type": "signalforge_options_incremental_normalization_binding",
        "version": VERSION,
        "is_ready": ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "ambiguous_roles": ambiguous,
        "selected_bindings": selected,
        "authority_mutation": "NONE",
        "decision": (
            "INCREMENTAL_NORMALIZATION_BINDING_READY"
            if ready else
            "INCREMENTAL_NORMALIZATION_BINDING_BLOCKED"
        ),
        "next_gate": (
            "BUILD_INCREMENTAL_NORMALIZED_AUTHORITY_ADAPTER"
            if ready else
            "RESOLVE_ONLY_REPORTED_BINDING_BLOCKER"
        ),
        "detail": str(detail_path),
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    print("\n--- selected frozen implementations ---")
    for role in ROLE_FUNCS:
        item = selected.get(role)
        if not item:
            print(f"{role}: MISSING")
            continue
        print(f"{role}:")
        print(f"  path:   {item['relative_path']}")
        print(f"  score:  {item['score']}")
        print(f"  sha256: {item['sha256']}")
        funcs = item.get("relevant_functions") or []
        if funcs:
            print("  funcs:  " + ", ".join(f["name"] for f in funcs[:15]))

    if blockers:
        print("\n--- bounded blockers ---")
        for b in blockers:
            print(f"- {b}")
        for role in ambiguous:
            print(f"\n{role} gated candidates:")
            for item in by_role[role][:5]:
                print(f"  {item['score']:>3} {item['relative_path']}")

    print("\n--- binding compact ---")
    print(f"files scanned:            {len(files):,}")
    print(f"selected bindings:        {len(selected)} / 3")
    print(f"ambiguous roles:          {len(ambiguous)}")
    print(f"blocker count:            {len(blockers)}")
    print(f"authority mutation:       NONE")
    print(f"decision:                 {summary['decision']}")
    print(f"summary:                  {summary_path}")
    print(f"detail:                   {detail_path}")
    print(f"next gate:                {summary['next_gate']}")

    return 0 if ready else 2

if __name__ == "__main__":
    raise SystemExit(main())
