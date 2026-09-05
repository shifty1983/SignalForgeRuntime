from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any


VERSION = "1.0.104"

ARTIFACT_STEM = "promoted_variant_f_stressed_stream_ablation_backtest_v100_20260731T054703Z"
PACKAGE_STEM = "signalforge_variant_f_stressed_stream_ablation_backtest_v1_0_0"
RUNNER_NAME = "run_variant_f_stressed_stream_ablation_backtest.ps1"

NEEDLES = [
    ARTIFACT_STEM.lower(),
    PACKAGE_STEM.lower(),
    RUNNER_NAME.lower(),
    "variant_f_stressed_stream_ablation_backtest",
]

HISTORY_CANDIDATES = [
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/PowerShell/PSReadLine/ConsoleHost_history.txt",
]


def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)


def safe_text(path: Path, max_bytes: int = 20_000_000) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def line_hits(path: Path, text: str) -> list[dict[str, Any]]:
    rows = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        low = line.lower()
        hits = [needle for needle in NEEDLES if needle in low]
        if hits:
            rows.append(
                {
                    "lineno": lineno,
                    "line": line,
                    "needles": hits,
                }
            )
    return rows


def targeted_text_roots(repo: Path) -> list[Path]:
    roots = [
        repo / "docs/signalforge_rebuild",
        repo / "artifacts/repository_rebuild_boundary_cleanup_v1565e_20260825T092758Z",
        repo / "artifacts/repository_rebuild_boundary_cleanup_v1565f_20260825T093433Z",
    ]
    # Include any sibling cleanup evidence directories without scanning all artifacts.
    artifacts = repo / "artifacts"
    if artifacts.exists():
        for p in artifacts.iterdir():
            if p.is_dir() and "repository_rebuild_boundary_cleanup" in p.name.lower():
                roots.append(p)

    out = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        key = str(root.resolve())
        if key in seen:
            continue
        seen.add(key)
        out.append(root)
    return out


def scan_targeted_text(repo: Path) -> list[dict[str, Any]]:
    rows = []
    suffixes = {".csv", ".json", ".jsonl", ".txt", ".md", ".ps1", ".py"}
    for root in targeted_text_roots(repo):
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in suffixes:
                continue
            text = safe_text(path)
            if text is None:
                continue
            hits = line_hits(path, text)
            if not hits:
                continue
            rows.append(
                {
                    "path": rel(repo, path),
                    "absolute_path": str(path),
                    "hits": hits,
                }
            )
    return rows


def parse_csv_exact_rows(path: Path) -> list[dict[str, Any]]:
    out = []
    try:
        with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
            reader = csv.DictReader(f)
            for rownum, row in enumerate(reader, start=2):
                blob = json.dumps(row, sort_keys=True, default=str).lower()
                if any(n in blob for n in NEEDLES):
                    out.append({"rownum": rownum, "row": row})
    except Exception as exc:
        return [{"error": f"{type(exc).__name__}: {exc}"}]
    return out


def parse_json_exact_values(path: Path) -> list[dict[str, Any]]:
    text = safe_text(path)
    if text is None:
        return []
    try:
        obj = json.loads(text)
    except Exception:
        return []

    out = []

    def walk(value: Any, p: tuple[str, ...] = ()):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, p + (str(k),))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, p + (str(i),))
        elif isinstance(value, str):
            low = value.lower()
            hits = [n for n in NEEDLES if n in low]
            if hits:
                out.append(
                    {
                        "json_path": ".".join(p),
                        "value": value,
                        "needles": hits,
                    }
                )

    walk(obj)
    return out


def structured_cleanup_records(repo: Path, text_hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for rec in text_hits:
        path = Path(rec["absolute_path"])
        if path.suffix.lower() == ".csv":
            exact = parse_csv_exact_rows(path)
        elif path.suffix.lower() == ".json":
            exact = parse_json_exact_values(path)
        else:
            continue
        if exact:
            rows.append(
                {
                    "path": rel(repo, path),
                    "records": exact,
                }
            )
    return rows


def scan_live_exact_names(repo: Path) -> list[dict[str, Any]]:
    roots = [
        Path.home() / "Downloads",
        repo / "artifacts",
        repo / "tools",
        repo / "docs",
    ]
    rows = []
    seen = set()

    for root in roots:
        if not root.exists():
            continue
        count = 0
        for path in root.rglob("*"):
            count += 1
            if count > 400000:
                break
            low = path.name.lower()
            if not any(n in low for n in NEEDLES):
                continue
            try:
                key = str(path.resolve())
            except Exception:
                key = str(path)
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                {
                    "path": str(path),
                    "repo_relative": rel(repo, path),
                    "is_file": path.is_file(),
                    "is_dir": path.is_dir(),
                    "size": path.stat().st_size if path.is_file() else None,
                }
            )
    return rows


def find_cleanup_source_refs(repo: Path, text_hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Find source/tools that mention the cleanup artifact filenames or deletion policy.
    terms = [
        "repository_cleanup_deletion_manifest_v1565e",
        "repository_delete_now_manifest_v1565f",
        "repository_cleanup_three_class_inventory_v1565f",
        "forensic_until_cleanup",
        "DELETE_NOW",
    ]
    rows = []
    for root_name in ("tools", "src", "docs/signalforge_rebuild"):
        root = repo / root_name
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".py", ".ps1", ".md", ".txt", ".csv"}:
                continue
            text = safe_text(path, max_bytes=10_000_000)
            if text is None:
                continue
            low = text.lower()
            hits = [t for t in terms if t.lower() in low]
            if not hits:
                continue
            lines = []
            for lineno, line in enumerate(text.splitlines(), start=1):
                if any(t.lower() in line.lower() for t in terms):
                    lines.append({"lineno": lineno, "line": line})
                    if len(lines) >= 80:
                        break
            rows.append(
                {
                    "path": rel(repo, path),
                    "terms": hits,
                    "lines": lines,
                }
            )
    return rows


def powershell_history_exact() -> list[dict[str, Any]]:
    out = []
    for path in HISTORY_CANDIDATES:
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        hit_indexes = []
        for i, line in enumerate(lines):
            low = line.lower()
            if any(n in low for n in NEEDLES) or "repository_rebuild_boundary_cleanup" in low:
                hit_indexes.append(i)

        # bounded context around each hit
        merged = []
        for idx in hit_indexes:
            lo = max(0, idx - 10)
            hi = min(len(lines), idx + 18)
            if merged and lo <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
            else:
                merged.append((lo, hi))

        for lo, hi in merged[:50]:
            out.append(
                {
                    "path": str(path),
                    "start_line": lo + 1,
                    "end_line": hi,
                    "lines": [
                        {"lineno": i + 1, "line": lines[i]}
                        for i in range(lo, hi)
                    ],
                }
            )
    return out


def infer_companion_names() -> list[str]:
    return [
        ARTIFACT_STEM,
        ARTIFACT_STEM + "_results.zip",
        "artifacts\\" + ARTIFACT_STEM,
        "artifacts\\" + ARTIFACT_STEM + "_results.zip",
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    text_hits = scan_targeted_text(repo)
    structured = structured_cleanup_records(repo, text_hits)
    live = scan_live_exact_names(repo)
    cleanup_sources = find_cleanup_source_refs(repo, text_hits)
    history = powershell_history_exact()

    exact_registry_hits = []
    delete_hits = []
    backup_hits = []

    for rec in structured:
        low_path = rec["path"].lower()
        if "artifact_registry" in low_path:
            exact_registry_hits.append(rec)
        if any(x in low_path for x in ("deletion_manifest", "delete_now_manifest", "cleanup_inventory", "three_class_inventory")):
            delete_hits.append(rec)
        if "backup" in low_path:
            backup_hits.append(rec)

    conclusion = (
        "EXACT_DELETION_PROVEN_WITH_CLEANUP_METADATA"
        if delete_hits
        else (
            "REGISTRY_RECORD_ONLY_DELETION_RECORD_NOT_FOUND"
            if exact_registry_hits
            else "NO_EXACT_FORENSIC_RECORD_FOUND"
        )
    )

    report = {
        "audit": "signalforge_deleted_stressed_stream_artifact_forensic_recovery_v1_0_104",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "target": {
            "artifact_stem": ARTIFACT_STEM,
            "package_stem": PACKAGE_STEM,
            "runner": RUNNER_NAME,
            "expected_companions": infer_companion_names(),
        },
        "targeted_text_hits": text_hits,
        "structured_records": structured,
        "artifact_registry_records": exact_registry_hits,
        "cleanup_delete_records": delete_hits,
        "backup_registry_records": backup_hits,
        "live_exact_name_matches": live,
        "cleanup_implementation_refs": cleanup_sources,
        "powershell_history_context": history,
        "conclusion": conclusion,
        "next_action": (
            "Use the exact deletion row to determine whether the cleanup process "
            "created any archive/quarantine/backup before deletion. If not, recover "
            "the stressed-stream implementation from the nearest surviving pre-delete "
            "package or from the first quote-enriched package by removing only its "
            "quote overlay delta."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"deleted_stressed_stream_forensic_v1104_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    report_path = out_dir / "signalforge_deleted_stressed_stream_forensic_v1104.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- deleted stressed-stream artifact forensic recovery v1.0.104 ---")
    print(f"target artifact:          artifacts\\{ARTIFACT_STEM}")
    print(f"target package:           {PACKAGE_STEM}.zip")
    print(f"target runner:            {RUNNER_NAME}")
    print(f"targeted text files:      {len(text_hits)}")
    print(f"registry records:         {len(exact_registry_hits)}")
    print(f"cleanup delete records:   {len(delete_hits)}")
    print(f"backup registry records:  {len(backup_hits)}")
    print(f"live exact-name matches:  {len(live)}")
    print(f"cleanup source refs:      {len(cleanup_sources)}")
    print("mutation:                 none")
    print()

    print("--- exact artifact registry record(s) ---")
    if exact_registry_hits:
        for rec in exact_registry_hits:
            print(f"FILE: {rec['path']}")
            for row in rec["records"]:
                print(json.dumps(row, sort_keys=True))
    else:
        print("NONE")
    print()

    print("--- exact cleanup deletion record(s) ---")
    if delete_hits:
        for rec in delete_hits:
            print(f"FILE: {rec['path']}")
            for row in rec["records"]:
                print(json.dumps(row, sort_keys=True))
    else:
        print("NONE")
    print()

    print("--- backup / preserved forensic metadata record(s) ---")
    if backup_hits:
        for rec in backup_hits:
            print(f"FILE: {rec['path']}")
            for row in rec["records"]:
                print(json.dumps(row, sort_keys=True))
    else:
        print("NONE")
    print()

    print("--- live exact-name matches ---")
    if live:
        for row in live:
            print(json.dumps(row, sort_keys=True))
    else:
        print("NONE")
    print()

    print("--- cleanup implementation references ---")
    if cleanup_sources:
        for rec in cleanup_sources[:40]:
            print(f"FILE: {rec['path']} terms={','.join(rec['terms'])}")
            for item in rec["lines"][:20]:
                print(f"  {item['lineno']}: {item['line']}")
    else:
        print("NONE")
    print()

    print("--- PowerShell history context ---")
    if history:
        for block in history[:20]:
            print(
                f"{block['path']} lines {block['start_line']}-{block['end_line']}"
            )
            for item in block["lines"]:
                low = item["line"].lower()
                if (
                    any(n in low for n in NEEDLES)
                    or "repository_rebuild_boundary_cleanup" in low
                    or "remove-item" in low
                ):
                    print(f"  {item['lineno']}: {item['line']}")
    else:
        print("NONE")
    print()

    print(f"conclusion: {conclusion}")
    print(f"full report: {report_path}")
    print(
        "next action: determine from the cleanup records whether an archive/quarantine "
        "copy exists; otherwise reconstruct from the immediately adjacent surviving "
        "implementation rather than redesigning the system."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
