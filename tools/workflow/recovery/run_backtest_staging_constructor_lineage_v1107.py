from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.107"

STAGING_ROOT = Path(os.environ.get("LOCALAPPDATA", "")) / "SignalForgeBacktestStaging"

TARGET_DIR_PREFIXES = [
    "vflockedstresscapital",
    "vfsc",
    "vflastworking",
    "vfstress",
]

TARGET_TERMS = [
    "variant_f_locked_candidate_stress_capital_backtest",
    "variant_f_last_working_framework_portfolio_backtest",
    "variant_f_controlled_outcome_cost_basis_lock",
    "variant_f_stressed_stream_ablation_backtest",
    "source_replay_stage22_to_stage24",
    "stage22",
    "stage23",
    "stage24",
    "selected_trade_sequence",
    "position_sizing",
    "portfolio",
]

INTERESTING_SUFFIXES = {
    ".py", ".ps1", ".json", ".jsonl", ".csv", ".txt", ".md",
    ".yaml", ".yml", ".toml",
}


def sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            while True:
                b = f.read(1024 * 1024)
                if not b:
                    break
                h.update(b)
        return h.hexdigest()
    except OSError:
        return None


def safe_text(path: Path, max_bytes: int = 12_000_000) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def rel(base: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except Exception:
        return str(path)


def candidate_run_dirs() -> list[Path]:
    if not STAGING_ROOT.exists():
        return []
    rows = []
    for p in STAGING_ROOT.iterdir():
        if not p.is_dir():
            continue
        low = p.name.lower()
        if any(low.startswith(prefix) for prefix in TARGET_DIR_PREFIXES):
            rows.append(p)
    return sorted(rows, key=lambda p: p.name)


def inventory_run_dir(run_dir: Path) -> dict[str, Any]:
    files = []
    source_files = []
    manifests = []
    references = []
    max_files = 10000
    count = 0

    for path in run_dir.rglob("*"):
        if not path.is_file():
            continue
        count += 1
        if count > max_files:
            break

        rec = {
            "path": rel(run_dir, path),
            "absolute_path": str(path),
            "suffix": path.suffix.lower(),
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        files.append(rec)

        if path.suffix.lower() in {".py", ".ps1"}:
            source_files.append(rec)

        low_name = path.name.lower()
        if any(x in low_name for x in ("summary", "detail", "manifest", "lock", "source", "replay")):
            manifests.append(rec)

        if path.suffix.lower() not in INTERESTING_SUFFIXES:
            continue
        text = safe_text(path)
        if text is None:
            continue

        low = text.lower()
        hits = [t for t in TARGET_TERMS if t in low]
        if not hits:
            continue

        line_hits = []
        for lineno, line in enumerate(text.splitlines(), start=1):
            ll = line.lower()
            terms = [t for t in TARGET_TERMS if t in ll]
            if terms:
                line_hits.append({
                    "lineno": lineno,
                    "line": line,
                    "terms": terms,
                })
                if len(line_hits) >= 100:
                    break

        references.append({
            "path": rel(run_dir, path),
            "absolute_path": str(path),
            "terms": hits,
            "line_hits": line_hits,
        })

    return {
        "run_dir": str(run_dir),
        "run_name": run_dir.name,
        "file_count": len(files),
        "source_file_count": len(source_files),
        "manifest_candidate_count": len(manifests),
        "files": files,
        "source_files": source_files,
        "manifest_candidates": manifests,
        "references": references,
    }


def json_walk(obj: Any, path: tuple[str, ...] = ()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            kp = path + (str(k),)
            yield kp, v
            yield from json_walk(v, kp)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            kp = path + (str(i),)
            yield kp, v
            yield from json_walk(v, kp)


def extract_source_lineage(run_inventory: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    run_dir = Path(run_inventory["run_dir"])

    for rec in run_inventory["manifest_candidates"]:
        path = run_dir / rec["path"]
        if path.suffix.lower() != ".json":
            continue
        text = safe_text(path)
        if text is None:
            continue
        try:
            obj = json.loads(text)
        except Exception:
            continue

        for kp, value in json_walk(obj):
            key = kp[-1].lower() if kp else ""

            useful = (
                any(x in key for x in (
                    "source", "script", "runner", "path", "sha",
                    "stage22", "stage23", "stage24", "input", "module"
                ))
                or (
                    isinstance(value, str)
                    and any(x in value.lower() for x in (
                        ".py", ".ps1", "stage22", "stage23", "stage24",
                        "selected_trade_sequence", "position_sizing",
                        "last_working_framework", "locked_candidate"
                    ))
                )
            )
            if not useful:
                continue

            if isinstance(value, (str, int, float, bool)) or value is None:
                out.append({
                    "manifest": rec["path"],
                    "json_path": ".".join(kp),
                    "value": value,
                })

    return out


def score_run(run: dict[str, Any], lineage: list[dict[str, Any]]) -> int:
    score = 0
    low = run["run_name"].lower()

    if "vfsc107" in low:
        score += 40
    if "lockedstresscapital106" in low:
        score += 35
    if "lockedstresscapital105" in low:
        score += 30
    if "lockedstresscapital104" in low:
        score += 20

    score += min(30, run["source_file_count"] * 5)
    score += min(30, len(lineage) // 5)

    if any("source_replay_stage22_to_stage24" in r["path"].lower() for r in run["files"]):
        score += 50

    return score


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    runs = []
    for run_dir in candidate_run_dirs():
        inv = inventory_run_dir(run_dir)
        lineage = extract_source_lineage(inv)
        inv["source_lineage"] = lineage
        inv["recovery_score"] = score_run(inv, lineage)
        runs.append(inv)

    runs = sorted(runs, key=lambda r: (-r["recovery_score"], r["run_name"]))

    source_files = []
    lineage_rows = []
    for run in runs:
        for rec in run["source_files"]:
            source_files.append({
                "run_name": run["run_name"],
                **rec,
            })
        for rec in run["source_lineage"]:
            lineage_rows.append({
                "run_name": run["run_name"],
                **rec,
            })

    exact_stage_replay_dirs = []
    for run in runs:
        for rec in run["files"]:
            if "source_replay_stage22_to_stage24" in rec["path"].lower():
                exact_stage_replay_dirs.append({
                    "run_name": run["run_name"],
                    "path": rec["path"],
                    "absolute_path": rec["absolute_path"],
                })

    conclusion = (
        "RETAINED_STAGE22_24_SOURCE_REPLAY_SURFACE_RECOVERED"
        if exact_stage_replay_dirs
        else (
            "RETAINED_VARIANT_F_STAGING_LINEAGE_RECOVERED"
            if runs
            else "NO_VARIANT_F_BACKTEST_STAGING_RECOVERED"
        )
    )

    report = {
        "audit": "signalforge_backtest_staging_constructor_lineage_recovery_v1_0_107",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "staging_root": str(STAGING_ROOT),
        "mutation": "none",
        "run_count": len(runs),
        "runs": runs,
        "all_source_files": source_files,
        "all_source_lineage": lineage_rows,
        "stage22_24_replay_files": exact_stage_replay_dirs,
        "conclusion": conclusion,
        "next_action": (
            "Freeze the highest-scoring retained staging run. If source_replay_stage22_to_stage24 "
            "contains actual code or manifests with source hashes, reconstruct the exact pre-stressed "
            "constructor chain from that retained staging surface."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"backtest_staging_constructor_lineage_v1107_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    report_path = out_dir / "signalforge_backtest_staging_constructor_lineage_v1107.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- backtest staging constructor lineage recovery v1.0.107 ---")
    print(f"staging root:                 {STAGING_ROOT}")
    print(f"candidate run directories:    {len(runs)}")
    print(f"retained source files:        {len(source_files)}")
    print(f"source-lineage records:       {len(lineage_rows)}")
    print(f"stage22->24 replay files:     {len(exact_stage_replay_dirs)}")
    print("mutation:                     none")
    print()

    print("--- ranked retained staging runs ---")
    if runs:
        for run in runs[:20]:
            print(
                f"score={run['recovery_score']:>3} "
                f"name={run['run_name']} "
                f"files={run['file_count']} "
                f"source_files={run['source_file_count']} "
                f"lineage={len(run['source_lineage'])}"
            )
    else:
        print("NONE")
    print()

    print("--- retained .py / .ps1 source files ---")
    if source_files:
        for rec in source_files[:200]:
            print(
                f"{rec['run_name']} :: {rec['path']} "
                f"size={rec['size']} sha256={rec['sha256']}"
            )
    else:
        print("NONE")
    print()

    print("--- Stage 22 -> Stage 24 retained replay surface ---")
    if exact_stage_replay_dirs:
        for rec in exact_stage_replay_dirs[:200]:
            print(f"{rec['run_name']} :: {rec['path']}")
    else:
        print("NONE")
    print()

    print("--- source / runner / hash lineage from retained manifests ---")
    if lineage_rows:
        for rec in lineage_rows[:300]:
            print(
                f"{rec['run_name']} :: {rec['manifest']} :: "
                f"{rec['json_path']} = {rec['value']}"
            )
    else:
        print("NONE")
    print()

    print("--- semantic references inside staging files ---")
    printed = 0
    for run in runs:
        for rec in run["references"]:
            if printed >= 100:
                break
            print(f"{run['run_name']} :: {rec['path']}")
            for hit in rec["line_hits"][:15]:
                print(f"  {hit['lineno']}: {hit['line']}")
            printed += 1
        if printed >= 100:
            break
    if printed == 0:
        print("NONE")
    print()

    print(f"conclusion: {conclusion}")
    print(f"full report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
