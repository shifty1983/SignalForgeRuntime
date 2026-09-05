from __future__ import annotations

import argparse
import json
import os
import re
import zipfile
from pathlib import Path

VERSION = "1.0.9"

# Deterministic filename/path evidence only. No semantic scoring.
VERSION_RE = re.compile(r"(?:v?1[._-]?5[._-]?76|v?1576)(?:[a-z0-9_-]*)", re.I)
NORMAL_RE = re.compile(r"normaliz|normalized", re.I)

# Exclude the diagnostic packages/scripts created during v1.0.6-v1.0.8.
EXCLUDE_TOKENS = (
    "incremental_normalization_binding_v1_0_6",
    "incremental_normalization_binding_v1_0_7",
    "normalization_builder_locator_v1_0_8",
    "resolve_options_incremental_normalization_binding_v106",
    "resolve_options_incremental_normalization_binding_v107",
    "locate_thetadata_normalization_builder_v108",
    "exact_locator_v1_0_9",
    "locate_thetadata_normalization_builder_exact_v109",
)

def excluded(s: str) -> bool:
    low = s.lower()
    return any(tok.lower() in low for tok in EXCLUDE_TOKENS)

def candidate_name(s: str) -> bool:
    if excluded(s):
        return False
    return bool(VERSION_RE.search(s)) or (
        bool(NORMAL_RE.search(s)) and any(x in s.lower() for x in ("thetadata", "option"))
    )

def repo_files(repo: Path):
    roots = [
        repo / "tools",
        repo / "scripts",
        repo / "artifacts" / "downloaded_packages",
    ]
    hits = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames
                if d not in {".git", ".venv", "__pycache__", "current_run"}
            ]
            for name in filenames:
                p = Path(dirpath) / name
                key = str(p.resolve()).lower()
                if key in seen:
                    continue
                seen.add(key)
                rel = str(p.relative_to(repo))
                if candidate_name(rel):
                    hits.append({
                        "type": "repo_file",
                        "relative_path": rel,
                        "size_bytes": p.stat().st_size,
                    })
    return sorted(hits, key=lambda x: x["relative_path"].lower())

def zip_files(repo: Path, downloads: Path | None):
    roots = [repo / "artifacts" / "downloaded_packages", repo]
    if downloads and downloads.exists():
        roots.append(downloads)
    out = []
    seen = set()
    for root in roots:
        iterator = root.glob("*.zip") if downloads and root == downloads else root.rglob("*.zip")
        for zp in iterator:
            key = str(zp.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            if excluded(str(zp)):
                continue
            if candidate_name(zp.name):
                out.append(zp)
                continue
            # Also inspect generic package names, but only their central directory.
            out.append(zp)
    return out

def zip_entries(zips):
    hits = []
    for zp in zips:
        try:
            with zipfile.ZipFile(zp, "r") as z:
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    if candidate_name(info.filename):
                        hits.append({
                            "type": "zip_entry",
                            "zip_path": str(zp),
                            "entry": info.filename,
                            "entry_size_bytes": info.file_size,
                        })
        except zipfile.BadZipFile:
            continue
    return sorted(hits, key=lambda x: (x["zip_path"].lower(), x["entry"].lower()))

def classify(repo_hits, zip_hits):
    exact_repo = [
        x for x in repo_hits
        if VERSION_RE.search(x["relative_path"])
        and NORMAL_RE.search(x["relative_path"])
    ]
    exact_zip = [
        x for x in zip_hits
        if VERSION_RE.search(x["entry"])
        and NORMAL_RE.search(x["entry"])
    ]
    version_repo = [x for x in repo_hits if VERSION_RE.search(x["relative_path"])]
    version_zip = [x for x in zip_hits if VERSION_RE.search(x["entry"])]

    if len(exact_repo) == 1:
        return "EXACT_V1576_NORMALIZATION_SOURCE_FOUND_INSTALLED", exact_repo[0], []
    if len(exact_repo) > 1:
        return "EXACT_V1576_NORMALIZATION_SOURCE_AMBIGUOUS_INSTALLED", None, exact_repo
    if len(exact_zip) == 1:
        return "EXACT_V1576_NORMALIZATION_SOURCE_FOUND_IN_PACKAGE", exact_zip[0], []
    if len(exact_zip) > 1:
        return "EXACT_V1576_NORMALIZATION_SOURCE_AMBIGUOUS_IN_PACKAGES", None, exact_zip

    # If no filename contains both version and normalization, surface every
    # v1576-named source/package entry. Do not guess among them.
    combined = version_repo + version_zip
    if len(combined) == 1:
        return "V1576_SOURCE_FOUND_SINGLE_FILENAME_CANDIDATE", combined[0], []
    if len(combined) > 1:
        return "V1576_SOURCE_FILENAME_CANDIDATES_REQUIRE_MANUAL_SELECTION", None, combined
    return "V1576_NORMALIZATION_BUILDER_SOURCE_NOT_PRESENT_BY_FILENAME", None, []

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--downloads-root", default="")
    a = ap.parse_args()

    repo = Path(a.repository_root).resolve()
    downloads = Path(a.downloads_root).resolve() if a.downloads_root else None

    print("\n--- ThetaData v1.5.76 exact builder locator v1.0.9 ---")
    print(f"repository root:      {repo}")
    print(f"downloads root:       {downloads if downloads else 'not supplied'}")
    print("authority mutation:   NONE")
    print("selection method:     exact filename/path evidence only")
    print("semantic scoring:     DISABLED")
    print("v1.0.6-v1.0.8 tools: EXCLUDED")

    r_hits = repo_files(repo)
    zips = zip_files(repo, downloads)
    z_hits = zip_entries(zips)

    decision, selected, candidates = classify(r_hits, z_hits)

    print("\n--- repository filename candidates ---")
    if not r_hits:
        print("none")
    else:
        for x in r_hits:
            print(x["relative_path"])

    print("\n--- ZIP filename candidates ---")
    if not z_hits:
        print("none")
    else:
        for x in z_hits:
            print(x["zip_path"])
            print(f"    {x['entry']}")

    if candidates:
        print("\n--- exact bounded candidates requiring selection ---")
        for x in candidates:
            if x["type"] == "repo_file":
                print(x["relative_path"])
            else:
                print(x["zip_path"])
                print(f"    {x['entry']}")

    out = (
        repo / "artifacts/current_run/00_sources/options/"
        "normalization_builder_exact_locator_v109"
    )
    out.mkdir(parents=True, exist_ok=True)
    summary_path = out / "signalforge_thetadata_normalization_builder_exact_locator_v109_summary.json"
    summary = {
        "artifact_type": "signalforge_thetadata_normalization_builder_exact_locator",
        "version": VERSION,
        "authority_mutation": "NONE",
        "selection_method": "filename_path_only_no_semantic_scoring",
        "repo_filename_candidates": r_hits,
        "zip_filename_candidates": z_hits,
        "selected": selected,
        "bounded_candidates": candidates,
        "decision": decision,
        "next_gate": (
            "BIND_EXACT_V1576_SOURCE"
            if selected else
            "MANUAL_SELECT_ONLY_LISTED_V1576_SOURCE"
            if candidates else
            "STOP_SOURCE_RECOVERY_RECONSTRUCT_WITH_PARITY_CANARY"
        ),
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    print("\n--- exact locator compact ---")
    print(f"repo filename candidates: {len(r_hits)}")
    print(f"ZIP filename candidates:  {len(z_hits)}")
    print(f"selected:                 {bool(selected)}")
    print(f"bounded candidates:       {len(candidates)}")
    print("authority mutation:       NONE")
    print(f"decision:                 {decision}")
    print(f"summary:                  {summary_path}")
    print(f"next gate:                {summary['next_gate']}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
