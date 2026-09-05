from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.106"

TARGETS = [
    "variant_f_stressed_stream_ablation",
    "run_variant_f_stressed_stream_ablation_backtest",
    "_vfstressedablation100",
    "variant_f_controlled_outcome_cost_basis_lock",
    "run_variant_f_controlled_outcome_cost_basis_lock",
    "variant_f_locked_candidate_stress_capital_backtest",
    "variant_f_last_working_framework_portfolio_backtest",
    "run_last_working_framework_portfolio_backtest",
    "variant_f_quote_enriched_stressed_preselection_ablation",
]

CONSTRUCTOR_TERMS = [
    "constructor",
    "constructors",
    "script",
    "scripts",
    "package",
    "package_extraction",
    "runner",
    "source",
    "retained",
    "protected",
    "quarantine",
]

KNOWN_CLEANUP_DIR = "promoted_rebuild_disk_cleanup_inventory_v100_20260804T104250Z"

KNOWN_INVENTORY_FILES = [
    "signalforge_rebuild_disk_full_inventory.csv",
    "signalforge_rebuild_disk_cleanup_candidates.csv",
    "signalforge_rebuild_disk_protected_inventory.csv",
    "signalforge_rebuild_disk_reference_index.csv",
    "signalforge_rebuild_disk_quarantine_plan.json",
    "signalforge_rebuild_disk_cleanup_inventory_summary.json",
    "signalforge_rebuild_disk_cleanup_inventory.md",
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


def cleanup_dirs(repo: Path) -> list[Path]:
    roots = []
    exact = repo / "artifacts" / KNOWN_CLEANUP_DIR
    if exact.exists():
        roots.append(exact)

    artifacts = repo / "artifacts"
    if artifacts.exists():
        for p in artifacts.iterdir():
            if not p.is_dir():
                continue
            low = p.name.lower()
            if "cleanup" in low and any(
                t in low for t in ("rebuild", "repository", "disk")
            ):
                roots.append(p)

    out = []
    seen = set()
    for p in roots:
        try:
            k = str(p.resolve())
        except Exception:
            k = str(p)
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out


def row_blob(row: dict[str, Any]) -> str:
    return json.dumps(row, sort_keys=True, default=str).lower()


def search_csv(path: Path) -> list[dict[str, Any]]:
    out = []
    try:
        with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
            reader = csv.DictReader(f)
            for rownum, row in enumerate(reader, start=2):
                blob = row_blob(row)
                target_hits = [t for t in TARGETS if t in blob]
                constructor_hits = [t for t in CONSTRUCTOR_TERMS if t in blob]
                if target_hits:
                    out.append(
                        {
                            "rownum": rownum,
                            "row": row,
                            "target_hits": target_hits,
                            "constructor_hits": constructor_hits,
                        }
                    )
    except Exception as exc:
        return [{"error": f"{type(exc).__name__}: {exc}"}]
    return out


def search_json(path: Path) -> list[dict[str, Any]]:
    text = safe_text(path)
    if text is None:
        return []
    try:
        obj = json.loads(text)
    except Exception:
        return []

    out = []

    def walk(v: Any, p: tuple[str, ...] = ()):
        if isinstance(v, dict):
            for k, vv in v.items():
                walk(vv, p + (str(k),))
        elif isinstance(v, list):
            for i, vv in enumerate(v):
                walk(vv, p + (str(i),))
        elif isinstance(v, str):
            low = v.lower()
            target_hits = [t for t in TARGETS if t in low]
            if target_hits:
                out.append(
                    {
                        "json_path": ".".join(p),
                        "value": v,
                        "target_hits": target_hits,
                    }
                )

    walk(obj)
    return out


def search_text(path: Path) -> list[dict[str, Any]]:
    text = safe_text(path)
    if text is None:
        return []
    out = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        low = line.lower()
        target_hits = [t for t in TARGETS if t in low]
        if target_hits:
            out.append(
                {
                    "lineno": lineno,
                    "line": line,
                    "target_hits": target_hits,
                }
            )
    return out


def inspect_cleanup_inventories(repo: Path) -> list[dict[str, Any]]:
    results = []
    for d in cleanup_dirs(repo):
        for name in KNOWN_INVENTORY_FILES:
            path = d / name
            if not path.exists():
                continue
            if path.suffix.lower() == ".csv":
                hits = search_csv(path)
            elif path.suffix.lower() == ".json":
                hits = search_json(path)
            else:
                hits = search_text(path)
            results.append(
                {
                    "path": rel(repo, path),
                    "hits": hits,
                }
            )

        # also inspect any inventory/reference/protected/quarantine files not on exact list
        for path in d.iterdir():
            if not path.is_file():
                continue
            low = path.name.lower()
            if not any(x in low for x in ("inventory", "reference", "protected", "quarantine", "constructor", "script")):
                continue
            if any(r["path"] == rel(repo, path) for r in results):
                continue
            if path.suffix.lower() == ".csv":
                hits = search_csv(path)
            elif path.suffix.lower() == ".json":
                hits = search_json(path)
            elif path.suffix.lower() in {".txt", ".md"}:
                hits = search_text(path)
            else:
                continue
            results.append({"path": rel(repo, path), "hits": hits})
    return results


def candidate_constructor_roots(repo: Path) -> list[Path]:
    roots = [
        repo,
        repo / "tools",
        repo / "artifacts",
        repo / "docs",
        Path.home() / "Downloads",
        Path(os.environ.get("LOCALAPPDATA", "")) / "SignalForgeAuditStaging",
        Path(os.environ.get("LOCALAPPDATA", "")) / "SignalForgeBacktestStaging",
    ]
    out = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        try:
            k = str(root.resolve())
        except Exception:
            k = str(root)
        if k in seen:
            continue
        seen.add(k)
        out.append(root)
    return out


def targeted_live_scan(repo: Path) -> list[dict[str, Any]]:
    rows = []
    seen = set()

    # Search names first, not file contents, and keep a hard bound per root.
    for root in candidate_constructor_roots(repo):
        count = 0
        try:
            iterator = root.rglob("*")
        except Exception:
            continue
        for path in iterator:
            count += 1
            if count > 350000:
                break
            low = path.name.lower()
            target_hits = [t for t in TARGETS if t in low]
            if not target_hits:
                continue
            try:
                k = str(path.resolve())
            except Exception:
                k = str(path)
            if k in seen:
                continue
            seen.add(k)
            rows.append(
                {
                    "path": str(path),
                    "repo_relative": rel(repo, path),
                    "is_file": path.is_file(),
                    "is_dir": path.is_dir(),
                    "target_hits": target_hits,
                    "size": path.stat().st_size if path.is_file() else None,
                }
            )

    return rows


def discover_constructor_dirs_by_name(repo: Path) -> list[dict[str, Any]]:
    rows = []
    roots = [repo, repo / "artifacts", repo / "tools", repo / "docs"]
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        count = 0
        for path in root.rglob("*"):
            count += 1
            if count > 250000:
                break
            if not path.is_dir():
                continue
            low = path.name.lower()
            if not any(t in low for t in ("constructor", "retained_script", "retained_package", "quarantine", "preserved_script")):
                continue
            try:
                k = str(path.resolve())
            except Exception:
                k = str(path)
            if k in seen:
                continue
            seen.add(k)
            rows.append({"path": str(path), "repo_relative": rel(repo, path)})
    return rows


def history_hits() -> list[dict[str, Any]]:
    out = []
    terms = TARGETS + [
        "script_removal_authorized",
        "do not remove scripts",
        "constructor",
        "constructors",
        "move-only quarantine",
        "package extraction",
        "quarantine plan",
        "cleanup inventory",
    ]
    for path in HISTORY_CANDIDATES:
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        idxs = []
        for i, line in enumerate(lines):
            low = line.lower()
            if any(t in low for t in terms):
                idxs.append(i)
        windows = []
        for idx in idxs:
            lo = max(0, idx - 8)
            hi = min(len(lines), idx + 14)
            if windows and lo <= windows[-1][1]:
                windows[-1] = (windows[-1][0], max(windows[-1][1], hi))
            else:
                windows.append((lo, hi))
        for lo, hi in windows[:100]:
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


def classify_inventory_hits(inventory_results: list[dict[str, Any]]) -> dict[str, Any]:
    exact_script = []
    exact_package = []
    exact_extraction = []
    protected = []
    cleanup_candidate = []
    referenced = []

    for rec in inventory_results:
        path_low = rec["path"].lower()
        for hit in rec["hits"]:
            blob = json.dumps(hit, sort_keys=True, default=str).lower()
            if "run_variant_f_stressed_stream_ablation_backtest.ps1" in blob:
                exact_script.append({"inventory": rec["path"], "hit": hit})
            if "signalforge_variant_f_stressed_stream_ablation_backtest_v1_0_0" in blob:
                exact_package.append({"inventory": rec["path"], "hit": hit})
            if "_vfstressedablation100" in blob:
                exact_extraction.append({"inventory": rec["path"], "hit": hit})
            if "protected" in path_low or "audit_evidence_keep" in blob or "active_rebuild_dependency" in blob:
                protected.append({"inventory": rec["path"], "hit": hit})
            if "cleanup_candidates" in path_low or "package_extraction_candidate" in blob:
                cleanup_candidate.append({"inventory": rec["path"], "hit": hit})
            if "reference_index" in path_low or "referenc" in blob:
                referenced.append({"inventory": rec["path"], "hit": hit})

    return {
        "exact_stressed_runner_records": exact_script,
        "exact_stressed_package_records": exact_package,
        "exact_stressed_extraction_records": exact_extraction,
        "protected_records": protected,
        "cleanup_candidate_records": cleanup_candidate,
        "reference_records": referenced,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    inventories = inspect_cleanup_inventories(repo)
    classified = classify_inventory_hits(inventories)
    live = targeted_live_scan(repo)
    constructor_dirs = discover_constructor_dirs_by_name(repo)
    history = history_hits()

    exact_retained_live = [
        r for r in live
        if "variant_f_stressed_stream_ablation" in " ".join(r["target_hits"])
    ]

    if exact_retained_live:
        conclusion = "EXACT_STRESSED_STREAM_CONSTRUCTOR_STILL_PRESENT"
    elif classified["exact_stressed_runner_records"]:
        conclusion = "EXACT_STRESSED_STREAM_RUNNER_PRESENT_IN_CLEANUP_INVENTORY"
    elif classified["exact_stressed_extraction_records"] or classified["exact_stressed_package_records"]:
        conclusion = "EXACT_STRESSED_STREAM_PACKAGE_OR_EXTRACTION_PRESENT_IN_CLEANUP_INVENTORY"
    else:
        conclusion = "NO_EXACT_STRESSED_STREAM_CONSTRUCTOR_RECORD_FOUND_YET"

    report = {
        "audit": "signalforge_retained_variant_f_constructor_recovery_v1_0_106",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "premise": (
            "The cleanup policy explicitly prohibited script removal until rebuilt "
            "pipeline replacement and source-level dependency checks. Therefore deleted "
            "run artifacts must be distinguished from retained constructors/scripts."
        ),
        "cleanup_dirs": [str(p) for p in cleanup_dirs(repo)],
        "inventory_results": inventories,
        "classified_inventory_hits": classified,
        "live_target_matches": live,
        "constructor_named_directories": constructor_dirs,
        "powershell_history_context": history,
        "conclusion": conclusion,
        "next_action": (
            "If the exact stressed-stream runner/package extraction is retained, freeze "
            "that constructor tree and its hashes. Otherwise identify the retained latest "
            "constructor that superseded it and compare its source lineage to the July 31 run."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"retained_variant_f_constructor_recovery_v1106_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    report_path = out_dir / "signalforge_retained_variant_f_constructor_recovery_v1106.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- retained Variant F constructor recovery v1.0.106 ---")
    print(f"cleanup inventory roots:          {len(cleanup_dirs(repo))}")
    print(f"inventory files inspected:        {len(inventories)}")
    print(f"exact runner inventory records:   {len(classified['exact_stressed_runner_records'])}")
    print(f"exact package inventory records:  {len(classified['exact_stressed_package_records'])}")
    print(f"exact extraction inventory rows:  {len(classified['exact_stressed_extraction_records'])}")
    print(f"live target-name matches:         {len(live)}")
    print(f"constructor-named directories:    {len(constructor_dirs)}")
    print("mutation:                         none")
    print()

    print("--- exact stressed-stream runner inventory records ---")
    if classified["exact_stressed_runner_records"]:
        for rec in classified["exact_stressed_runner_records"]:
            print(f"INVENTORY: {rec['inventory']}")
            print(json.dumps(rec["hit"], indent=2, sort_keys=True, default=str))
    else:
        print("NONE")
    print()

    print("--- exact stressed-stream package/extraction inventory records ---")
    rows = classified["exact_stressed_package_records"] + classified["exact_stressed_extraction_records"]
    if rows:
        for rec in rows:
            print(f"INVENTORY: {rec['inventory']}")
            print(json.dumps(rec["hit"], indent=2, sort_keys=True, default=str))
    else:
        print("NONE")
    print()

    print("--- protected / referenced constructor records ---")
    rows = classified["protected_records"] + classified["reference_records"]
    if rows:
        for rec in rows[:80]:
            print(f"INVENTORY: {rec['inventory']}")
            print(json.dumps(rec["hit"], sort_keys=True, default=str))
    else:
        print("NONE")
    print()

    print("--- cleanup-candidate package extraction records ---")
    if classified["cleanup_candidate_records"]:
        for rec in classified["cleanup_candidate_records"][:80]:
            print(f"INVENTORY: {rec['inventory']}")
            print(json.dumps(rec["hit"], sort_keys=True, default=str))
    else:
        print("NONE")
    print()

    print("--- live retained target matches ---")
    if live:
        for row in live:
            print(json.dumps(row, sort_keys=True, default=str))
    else:
        print("NONE")
    print()

    print("--- constructor / retained-script directory candidates ---")
    if constructor_dirs:
        for row in constructor_dirs[:100]:
            print(row["path"])
    else:
        print("NONE")
    print()

    print("--- relevant PowerShell history ---")
    if history:
        for block in history[:40]:
            important = []
            for item in block["lines"]:
                low = item["line"].lower()
                if (
                    any(t in low for t in TARGETS)
                    or "script_removal_authorized" in low
                    or "do not remove scripts" in low
                    or "constructor" in low
                    or "move-only quarantine" in low
                    or "package extraction" in low
                ):
                    important.append(item)
            if important:
                print(f"{block['path']} lines {block['start_line']}-{block['end_line']}")
                for item in important:
                    print(f"  {item['lineno']}: {item['line']}")
    else:
        print("NONE")
    print()

    print(f"conclusion: {conclusion}")
    print(f"full report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
