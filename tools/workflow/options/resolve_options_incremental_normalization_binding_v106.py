from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path

VERSION = "1.0.6"

RAW_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "options_data/thetadata_option_observation_authority_v1571"
)
NORM_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)

SEARCH_ROOTS = (
    Path("tools/workflow/options"),
    Path("tools/workflow"),
)

ROLE_MARKERS = {
    "historical_normalization_builder_v1576": (
        "v1.5.76",
        "thetadata_option_normalized_authority_v1576",
        "conflicting duplicates",
    ),
    "oi_latest_timestamp_conflict_resolution_v1576d": (
        "v1.5.76d",
        "latest timestamp",
        "open_interest",
    ),
    "raw_to_normalized_parity_certifier_v1577a": (
        "v1.5.77",
        "raw_to_normalized",
        "parity",
    ),
}

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")

def ast_inventory(path: Path, text: str):
    out = {
        "functions": [],
        "classes": [],
        "constants": {},
        "parse_error": None,
    }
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
        elif isinstance(node, ast.Assign):
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                continue
            name = node.targets[0].id
            if name in {
                "VERSION", "STREAMS", "HARD_FREE_GIB", "RESERVE_GIB",
                "RAW_AUTHORITY", "NORMALIZED_AUTHORITY"
            }:
                try:
                    out["constants"][name] = ast.literal_eval(node.value)
                except Exception:
                    pass
    return out

def score_candidate(role: str, path: Path, text: str):
    low = text.lower()
    name = path.name.lower()
    score = 0
    hits = []

    for marker in ROLE_MARKERS[role]:
        if marker.lower() in low or marker.lower() in name:
            score += 20
            hits.append(marker)

    if role == "historical_normalization_builder_v1576":
        extras = (
            ("normalize", 8),
            ("expired", 5),
            ("duplicate", 5),
            ("zstd", 3),
            ("12,738", 3),
            ("12738", 3),
        )
    elif role == "oi_latest_timestamp_conflict_resolution_v1576d":
        extras = (
            ("40282", 8),
            ("timestamp", 5),
            ("open_interest", 5),
            ("conflict", 5),
            ("latest", 5),
        )
    else:
        extras = (
            ("provider_state", 5),
            ("accounting", 5),
            ("eligibility", 4),
            ("cert", 5),
            ("physical", 4),
        )

    for token, pts in extras:
        if token.lower() in low:
            score += pts
            hits.append(token)

    if path.suffix.lower() == ".py":
        score += 2
    return score, hits

def find_candidates(repo: Path):
    paths = []
    seen = set()
    for rel in SEARCH_ROOTS:
        root = repo / rel
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in {".py", ".ps1", ".json", ".txt"}:
                continue
            key = str(path.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            paths.append(path)

    # Root runners are cheap and often preserve the authoritative package name.
    for path in repo.glob("run_*"):
        if path.is_file() and path.suffix.lower() in {".ps1", ".py"}:
            key = str(path.resolve()).lower()
            if key not in seen:
                seen.add(key)
                paths.append(path)
    return paths

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    raw = repo / RAW_REL
    norm = repo / NORM_REL

    print("\n--- Options incremental normalization binding v1.0.6 ---")
    print(f"repository root:       {repo}")
    print(f"RAW authority:         {raw}")
    print(f"normalized authority:  {norm}")
    print("authority mutation:    NONE")
    print("scope:                 bind proven normalization implementation only")

    blockers = []
    if not raw.exists():
        blockers.append(f"missing_raw_authority:{raw}")
    if not norm.exists():
        blockers.append(f"missing_normalized_authority:{norm}")

    all_paths = find_candidates(repo)
    role_results = {}

    for role in ROLE_MARKERS:
        candidates = []
        for path in all_paths:
            text = read_text(path)
            score, hits = score_candidate(role, path, text)
            if score <= 0:
                continue
            entry = {
                "path": str(path),
                "relative_path": str(path.relative_to(repo)),
                "score": score,
                "hits": hits,
                "sha256": sha256(path),
                "size_bytes": path.stat().st_size,
            }
            if path.suffix.lower() == ".py":
                inv = ast_inventory(path, text)
                entry["python_inventory"] = inv
                relevant = []
                for fn in inv["functions"]:
                    n = fn["name"].lower()
                    if any(x in n for x in (
                        "normal", "dedup", "duplicate", "conflict", "timestamp",
                        "parity", "cert", "ledger", "row", "key", "write", "read"
                    )):
                        relevant.append(fn)
                entry["relevant_functions"] = relevant
            candidates.append(entry)

        candidates.sort(
            key=lambda x: (x["score"], x["size_bytes"]),
            reverse=True,
        )
        role_results[role] = candidates[:12]

    selected = {}
    ambiguous_roles = []
    missing_roles = []

    for role, candidates in role_results.items():
        if not candidates:
            missing_roles.append(role)
            continue
        selected[role] = candidates[0]
        if len(candidates) > 1:
            top = candidates[0]["score"]
            second = candidates[1]["score"]
            if second >= top - 3:
                ambiguous_roles.append(role)

    # Stronger semantic evidence for the historical builder: the known v1576b
    # build processed all 12,738 stream ledgers and wrote the v1576 authority.
    builder = selected.get("historical_normalization_builder_v1576")
    if builder:
        text = read_text(Path(builder["path"])).lower()
        builder["semantic_evidence"] = {
            "normalized_authority_literal": "thetadata_option_normalized_authority_v1576" in text,
            "normalization_term": "normal" in text,
            "expired_term": "expired" in text,
            "duplicate_term": "duplicate" in text,
        }
        if not all(builder["semantic_evidence"].values()):
            blockers.append("selected_historical_builder_missing_frozen_semantic_markers")

    resolver = selected.get("oi_latest_timestamp_conflict_resolution_v1576d")
    if resolver:
        text = read_text(Path(resolver["path"])).lower()
        resolver["semantic_evidence"] = {
            "open_interest_term": "open_interest" in text or "open interest" in text,
            "timestamp_term": "timestamp" in text,
            "latest_term": "latest" in text,
            "conflict_term": "conflict" in text,
        }
        if not all(resolver["semantic_evidence"].values()):
            blockers.append("selected_oi_resolver_missing_latest_timestamp_markers")

    cert = selected.get("raw_to_normalized_parity_certifier_v1577a")
    if cert:
        text = read_text(Path(cert["path"])).lower()
        cert["semantic_evidence"] = {
            "parity_term": "parity" in text,
            "physical_term": "physical" in text,
            "cert_term": "cert" in text,
        }
        if not all(cert["semantic_evidence"].values()):
            blockers.append("selected_certifier_missing_parity_markers")

    if missing_roles:
        blockers.extend(f"missing_binding:{r}" for r in missing_roles)
    if ambiguous_roles:
        blockers.extend(f"ambiguous_binding:{r}" for r in ambiguous_roles)

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_binding_v106"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    detail_path = out_dir / "signalforge_options_incremental_normalization_binding_v106_detail.json"
    summary_path = out_dir / "signalforge_options_incremental_normalization_binding_v106_summary.json"

    detail = {
        "artifact_type": "signalforge_options_incremental_normalization_binding_detail",
        "version": VERSION,
        "repository_root": str(repo),
        "raw_authority": str(raw),
        "normalized_authority": str(norm),
        "candidate_count_scanned": len(all_paths),
        "role_candidates": role_results,
    }
    detail_path.write_text(json.dumps(detail, indent=2, sort_keys=True), encoding="utf-8")

    ready = not blockers and len(selected) == 3
    summary = {
        "artifact_type": "signalforge_options_incremental_normalization_binding",
        "version": VERSION,
        "is_ready": ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "raw_authority": str(raw),
        "normalized_authority": str(norm),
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

    print("\n--- selected bindings ---")
    for role in ROLE_MARKERS:
        item = selected.get(role)
        if item:
            print(f"{role}:")
            print(f"  path:   {item['relative_path']}")
            print(f"  score:  {item['score']}")
            print(f"  sha256: {item['sha256']}")
            funcs = item.get("relevant_functions") or []
            if funcs:
                names = ", ".join(x["name"] for x in funcs[:12])
                print(f"  funcs:  {names}")
        else:
            print(f"{role}: MISSING")

    print("\n--- binding compact ---")
    print(f"files scanned:            {len(all_paths):,}")
    print(f"selected bindings:        {len(selected)} / 3")
    print(f"ambiguous roles:          {len(ambiguous_roles)}")
    print(f"blocker count:            {len(blockers)}")
    print(f"authority mutation:       NONE")
    print(f"decision:                 {summary['decision']}")
    print(f"summary:                  {summary_path}")
    print(f"detail:                   {detail_path}")
    print(f"next gate:                {summary['next_gate']}")

    return 0 if ready else 2

if __name__ == "__main__":
    raise SystemExit(main())
