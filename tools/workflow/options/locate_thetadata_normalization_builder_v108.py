from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import zipfile
from pathlib import Path

VERSION = "1.0.8"

NAME_HINTS = (
    "1576", "v1_5_76", "v1.5.76",
    "normaliz", "thetadata", "option",
)

CONTENT_REQUIRED = (
    "thetadata_option_normalized_authority_v1576",
    "expired",
    "duplicate",
)

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def safe_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except Exception:
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return ""

def filename_score(name: str) -> int:
    n = name.lower()
    score = 0
    if "1576" in n or "v1_5_76" in n or "v1.5.76" in n:
        score += 50
    if "normaliz" in n:
        score += 35
    if "thetadata" in n:
        score += 20
    if "option" in n:
        score += 10
    if any(x in n for x in ("builder", "build", "authority")):
        score += 15
    if any(x in n for x in ("1576d", "timestamp_conflict", "parity", "1577", "certif")):
        score -= 60
    return score

def content_score(text: str) -> tuple[int, list[str]]:
    low = text.lower()
    score = 0
    hits = []
    for token in CONTENT_REQUIRED:
        if token.lower() in low:
            score += 35
            hits.append(token)
    for token, pts in (
        ("12738", 10),
        ("12,738", 10),
        ("normalized_duplicate", 10),
        ("expired_rows", 10),
        ("zstd", 5),
        ("stream_ledgers", 5),
    ):
        if token.lower() in low:
            score += pts
            hits.append(token)
    return score, hits

def candidate_file(repo: Path, path: Path, origin: str):
    if path.suffix.lower() not in {".py", ".ps1", ".json", ".txt"}:
        return None
    fs = filename_score(path.name)
    text = safe_text(path)
    cs, hits = content_score(text)
    if fs <= 0 and cs <= 0:
        return None
    return {
        "origin": origin,
        "path": str(path),
        "relative_path": str(path.relative_to(repo)) if repo in path.parents else None,
        "filename_score": fs,
        "content_score": cs,
        "total_score": fs + cs,
        "content_hits": hits,
        "size_bytes": path.stat().st_size,
        "sha256": sha256(path),
    }

def walk_bounded(repo: Path):
    roots = [
        repo / "tools",
        repo / "scripts",
        repo / "artifacts" / "downloaded_packages",
    ]
    # Also inspect extracted package-like directories at repo root, but never the
    # huge data authority or current-run artifacts.
    for child in repo.iterdir():
        if child.is_dir() and (
            child.name.startswith("_") or
            "package" in child.name.lower() or
            "thetadata" in child.name.lower() or
            "normal" in child.name.lower()
        ):
            roots.append(child)

    seen = set()
    files = []
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            # Never wander into canonical/raw data or virtual environments.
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
                files.append(p)
    return files

def zip_candidates(zip_path: Path):
    out = []
    try:
        with zipfile.ZipFile(zip_path, "r") as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                ext = Path(name).suffix.lower()
                if ext not in {".py", ".ps1", ".json", ".txt"}:
                    continue
                fs = filename_score(Path(name).name)
                if fs <= 0 and "normaliz" not in name.lower():
                    continue

                text = ""
                # Only inspect small source/config entries; never inflate data.
                if info.file_size <= 5_000_000:
                    try:
                        text = z.read(info).decode("utf-8", errors="replace")
                    except Exception:
                        text = ""
                cs, hits = content_score(text)
                if fs <= 0 and cs <= 0:
                    continue
                out.append({
                    "origin": "zip_entry",
                    "zip_path": str(zip_path),
                    "entry": name,
                    "filename_score": fs,
                    "content_score": cs,
                    "total_score": fs + cs,
                    "content_hits": hits,
                    "entry_size_bytes": info.file_size,
                })
    except zipfile.BadZipFile:
        pass
    return out

def discover_zips(repo: Path, downloads: Path | None):
    zips = []
    roots = [
        repo / "artifacts" / "downloaded_packages",
        repo,
    ]
    if downloads:
        roots.append(downloads)

    seen = set()
    for root in roots:
        if not root.exists():
            continue
        # Downloads: top-level ZIPs only. Repo package archive: recurse.
        iterator = root.glob("*.zip") if downloads and root == downloads else root.rglob("*.zip")
        for p in iterator:
            key = str(p.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            n = p.name.lower()
            if any(x in n for x in ("1576", "normal", "thetadata", "option")):
                zips.append(p)
    return zips

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--downloads-root", default="")
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    downloads = Path(args.downloads_root).resolve() if args.downloads_root else None

    print("\n--- ThetaData v1.5.76 normalization builder locator v1.0.8 ---")
    print(f"repository root:      {repo}")
    print(f"downloads root:       {downloads if downloads else 'not supplied'}")
    print("authority mutation:   NONE")
    print("search scope:         source/package names + small source contents only")

    file_hits = []
    for path in walk_bounded(repo):
        c = candidate_file(repo, path, "repo_file")
        if c:
            file_hits.append(c)

    zip_hits = []
    zips = discover_zips(repo, downloads)
    for zp in zips:
        zip_hits.extend(zip_candidates(zp))

    file_hits.sort(key=lambda x: (x["total_score"], x["size_bytes"]), reverse=True)
    zip_hits.sort(key=lambda x: (x["total_score"], x["entry_size_bytes"]), reverse=True)

    # A strong source builder must contain the actual normalized-authority literal,
    # plus expired and duplicate semantics. Filename alone is never enough.
    strong_files = [
        x for x in file_hits
        if x["content_score"] >= 105
        and "1576d" not in Path(x["path"]).name.lower()
        and "1577" not in Path(x["path"]).name.lower()
    ]
    strong_zip_entries = [
        x for x in zip_hits
        if x["content_score"] >= 105
        and "1576d" not in x["entry"].lower()
        and "1577" not in x["entry"].lower()
    ]

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "normalization_builder_locator_v108"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "signalforge_thetadata_normalization_builder_locator_v108_summary.json"
    detail_path = out_dir / "signalforge_thetadata_normalization_builder_locator_v108_detail.json"

    if len(strong_files) == 1:
        decision = "NORMALIZATION_BUILDER_SOURCE_FOUND_INSTALLED"
        selected = strong_files[0]
        next_gate = "BIND_FOUND_INSTALLED_BUILDER"
        blockers = []
    elif len(strong_files) > 1:
        decision = "NORMALIZATION_BUILDER_SOURCE_AMBIGUOUS_INSTALLED"
        selected = None
        next_gate = "CHOOSE_ONLY_FROM_STRONG_INSTALLED_CANDIDATES"
        blockers = ["multiple_strong_installed_builder_candidates"]
    elif len(strong_zip_entries) == 1:
        decision = "NORMALIZATION_BUILDER_SOURCE_FOUND_IN_PACKAGE"
        selected = strong_zip_entries[0]
        next_gate = "EXTRACT_ONLY_SELECTED_BUILDER_SOURCE"
        blockers = []
    elif len(strong_zip_entries) > 1:
        decision = "NORMALIZATION_BUILDER_SOURCE_AMBIGUOUS_IN_PACKAGES"
        selected = None
        next_gate = "CHOOSE_ONLY_FROM_STRONG_PACKAGE_CANDIDATES"
        blockers = ["multiple_strong_package_builder_candidates"]
    else:
        decision = "NORMALIZATION_BUILDER_SOURCE_NOT_FOUND"
        selected = None
        next_gate = "RECONSTRUCT_INCREMENTAL_NORMALIZER_FROM_FROZEN_RESOLVER_AND_CERTIFIER_WITH_PARITY_CANARY"
        blockers = ["historical_v1576_builder_source_not_installed_or_packaged"]

    detail = {
        "artifact_type": "signalforge_thetadata_normalization_builder_locator_detail",
        "version": VERSION,
        "repo_file_candidates": file_hits[:50],
        "zip_entry_candidates": zip_hits[:100],
        "zip_files_inspected": [str(x) for x in zips],
    }
    detail_path.write_text(json.dumps(detail, indent=2, sort_keys=True), encoding="utf-8")

    summary = {
        "artifact_type": "signalforge_thetadata_normalization_builder_locator",
        "version": VERSION,
        "authority_mutation": "NONE",
        "strong_installed_candidate_count": len(strong_files),
        "strong_package_candidate_count": len(strong_zip_entries),
        "selected": selected,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "decision": decision,
        "next_gate": next_gate,
        "detail": str(detail_path),
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    print("\n--- strong installed candidates ---")
    if strong_files:
        for x in strong_files[:10]:
            print(f"{x['total_score']:>3} {x['relative_path']}")
    else:
        print("none")

    print("\n--- strong package candidates ---")
    if strong_zip_entries:
        for x in strong_zip_entries[:10]:
            print(f"{x['total_score']:>3} {x['zip_path']}")
            print(f"    {x['entry']}")
    else:
        print("none")

    print("\n--- locator compact ---")
    print(f"repo candidates:          {len(file_hits):,}")
    print(f"ZIP files inspected:      {len(zips):,}")
    print(f"ZIP entry candidates:     {len(zip_hits):,}")
    print(f"strong installed:         {len(strong_files)}")
    print(f"strong packaged:          {len(strong_zip_entries)}")
    print(f"authority mutation:       NONE")
    print(f"decision:                 {decision}")
    print(f"summary:                  {summary_path}")
    print(f"detail:                   {detail_path}")
    print(f"next gate:                {next_gate}")

    if selected:
        print("\n--- selected source ---")
        print(json.dumps(selected, indent=2, sort_keys=True))

    # Missing source is an informative terminal result, not a runtime failure.
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
