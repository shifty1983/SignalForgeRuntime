from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import zipfile
from pathlib import Path
from typing import Any


VERSION = "1.0.99"

BASELINE_TERMS = [
    "variant_f",
    "variant f",
    "current_stream_native_control_replay",
    "prespecified_walk_forward_ablation_freeze",
    "stressed_stream_ablation",
    "ablation_backtest",
    "paper_candidate",
    "paper candidate",
    "selected_winner",
    "bounded_observed_outcome",
    "grouped_selected_winner",
]

BOUNDARY_TERMS = [
    "1952",
    "1,952",
    "incomplete",
    "quote",
    "enrichment",
    "observability",
    "retention",
    "recovered",
    "repair",
]

DRIFT_TERMS = [
    "b4",
    "r5",
    "rebuild",
    "reconciliation",
    "stage04",
    "stage05",
    "construction",
]

KNOWN_SEQUENCE_NAMES = [
    "promoted_variant_f_paper_candidate_readiness_gap_audit",
    "promoted_variant_f_current_stream_native_control_replay",
    "promoted_variant_f_prespecified_walk_forward_ablation_freeze",
    "signalforge_variant_f_stressed_stream_ablation_backtest",
    "signalforge_grouped_selected_winner_bounded_observed_outcome_portfolio_replay",
]

PS_HISTORY_CANDIDATES = [
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/PowerShell/PSReadLine/ConsoleHost_history.txt",
]


def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)


def safe_stat(path: Path):
    try:
        st = path.stat()
        return {
            "size": st.st_size,
            "mtime": dt.datetime.fromtimestamp(
                st.st_mtime, tz=dt.timezone.utc
            ).isoformat(),
        }
    except OSError:
        return {"size": None, "mtime": None}


def classify(text: str) -> tuple[str, int, list[str]]:
    low = text.lower()
    baseline_hits = [t for t in BASELINE_TERMS if t in low]
    boundary_hits = [t for t in BOUNDARY_TERMS if t in low]
    drift_hits = [t for t in DRIFT_TERMS if t in low]
    known_hits = [t for t in KNOWN_SEQUENCE_NAMES if t in low]

    score = 0
    reasons = []
    if known_hits:
        score += 40 * len(known_hits)
        reasons += [f"known:{x}" for x in known_hits]
    if baseline_hits:
        score += 8 * len(baseline_hits)
        reasons += [f"baseline:{x}" for x in baseline_hits]
    if boundary_hits:
        score += 2 * len(boundary_hits)
        reasons += [f"boundary:{x}" for x in boundary_hits]
    if drift_hits:
        score -= 3 * len(drift_hits)
        reasons += [f"drift:{x}" for x in drift_hits]

    if known_hits or baseline_hits:
        phase = "baseline_or_immediate_rerun"
    elif boundary_hits:
        phase = "quote_gap_boundary"
    elif drift_hits:
        phase = "post_rerun_drift"
    else:
        phase = "other"

    return phase, score, reasons


def search_history() -> list[dict[str, Any]]:
    rows = []
    for path in PS_HISTORY_CANDIDATES:
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue

        hit_indexes = []
        for i, line in enumerate(lines):
            low = line.lower()
            if any(t in low for t in BASELINE_TERMS + BOUNDARY_TERMS):
                hit_indexes.append(i)

        # Merge nearby hits into command-context windows.
        windows = []
        for idx in hit_indexes:
            lo = max(0, idx - 5)
            hi = min(len(lines), idx + 8)
            if windows and lo <= windows[-1][1] + 1:
                windows[-1] = (windows[-1][0], max(windows[-1][1], hi))
            else:
                windows.append((lo, hi))

        for lo, hi in windows:
            block = "\n".join(lines[lo:hi])
            phase, score, reasons = classify(block)
            rows.append(
                {
                    "history_path": str(path),
                    "start_line": lo + 1,
                    "end_line": hi,
                    "phase": phase,
                    "score": score,
                    "reasons": reasons,
                    "lines": [
                        {"lineno": i + 1, "line": lines[i]}
                        for i in range(lo, hi)
                    ],
                }
            )
    return sorted(rows, key=lambda r: (-r["score"], r["history_path"], r["start_line"]))


def candidate_roots(repo: Path) -> list[Path]:
    roots = [
        Path.home() / "Downloads",
        repo / "artifacts/downloaded_packages",
        repo / "_downloaded_packages",
        repo / "packages",
        repo / "artifacts",
    ]
    out = []
    seen = set()
    for root in roots:
        try:
            key = str(root.resolve())
        except Exception:
            key = str(root)
        if key in seen or not root.exists():
            continue
        seen.add(key)
        out.append(root)
    return out


def scan_files(repo: Path) -> list[dict[str, Any]]:
    rows = []
    seen = set()
    for root in candidate_roots(repo):
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            name_low = path.name.lower()
            path_low = str(path).lower()
            if not any(t in path_low for t in BASELINE_TERMS + BOUNDARY_TERMS):
                continue
            try:
                key = str(path.resolve())
            except Exception:
                key = str(path)
            if key in seen:
                continue
            seen.add(key)
            phase, score, reasons = classify(str(path))
            stat = safe_stat(path)
            rows.append(
                {
                    "path": str(path),
                    "repo_relative": rel(repo, path),
                    "root": str(root),
                    "name": path.name,
                    "suffix": path.suffix.lower(),
                    "phase": phase,
                    "score": score,
                    "reasons": reasons,
                    **stat,
                }
            )
    return sorted(rows, key=lambda r: (-r["score"], r.get("mtime") or "", r["path"]))


def inspect_zip(path: Path) -> dict[str, Any]:
    rec = {
        "path": str(path),
        "members": [],
        "runner_members": [],
        "source_members": [],
        "manifest_members": [],
        "zip_error": None,
    }
    try:
        with zipfile.ZipFile(path, "r") as z:
            names = z.namelist()
            rec["members"] = names[:5000]
            rec["runner_members"] = [
                n for n in names
                if n.lower().endswith((".ps1", ".bat", ".cmd", ".sh"))
                or (
                    n.lower().endswith(".py")
                    and any(x in Path(n).name.lower() for x in ("run", "replay", "backtest", "ablation"))
                )
            ]
            rec["source_members"] = [
                n for n in names
                if n.lower().endswith(".py")
                and (
                    n.startswith("src/")
                    or "/src/" in n
                    or "backtesting" in n.lower()
                    or "strategy" in n.lower()
                )
            ][:1000]
            rec["manifest_members"] = [
                n for n in names
                if Path(n).name.lower() in {
                    "manifest.json", "package_manifest.json", "readme.txt", "readme.md"
                }
                or "summary" in Path(n).name.lower()
            ][:200]
    except Exception as exc:
        rec["zip_error"] = f"{type(exc).__name__}: {exc}"
    return rec


def inspect_candidate_zips(file_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in file_rows:
        if row["suffix"] != ".zip":
            continue
        if row["score"] <= 0:
            continue
        info = inspect_zip(Path(row["path"]))
        info.update(
            {
                "phase": row["phase"],
                "score": row["score"],
                "mtime": row["mtime"],
                "reasons": row["reasons"],
            }
        )
        out.append(info)
    return sorted(out, key=lambda r: (-r["score"], r.get("mtime") or "", r["path"]))


def extract_history_package_refs(history_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    refs = []
    patterns = [
        re.compile(r'([A-Za-z]:\\[^"\']+?\.zip)', re.I),
        re.compile(r'([\w.\-() ]+\.zip)', re.I),
    ]
    seen = set()
    for block in history_rows:
        for item in block["lines"]:
            line = item["line"]
            for pattern in patterns:
                for m in pattern.finditer(line):
                    value = m.group(1).strip()
                    key = (value.lower(), item["lineno"])
                    if key in seen:
                        continue
                    seen.add(key)
                    phase, score, reasons = classify(value + " " + line)
                    refs.append(
                        {
                            "history_path": block["history_path"],
                            "lineno": item["lineno"],
                            "line": line,
                            "package_ref": value,
                            "phase": phase,
                            "score": score,
                            "reasons": reasons,
                        }
                    )
    return sorted(refs, key=lambda r: (-r["score"], r["lineno"]))


def sequence_candidates(history_rows, file_rows, zip_rows):
    items = []

    for row in file_rows:
        if row["score"] <= 0:
            continue
        items.append(
            {
                "source": "filesystem",
                "label": row["name"],
                "path": row["path"],
                "mtime": row["mtime"],
                "phase": row["phase"],
                "score": row["score"],
                "reasons": row["reasons"],
            }
        )

    for row in history_rows:
        if row["score"] <= 0:
            continue
        lines = [x["line"] for x in row["lines"]]
        label = next(
            (
                line.strip()
                for line in lines
                if any(t in line.lower() for t in KNOWN_SEQUENCE_NAMES)
            ),
            lines[0].strip() if lines else "",
        )
        items.append(
            {
                "source": "powershell_history",
                "label": label[:500],
                "path": row["history_path"],
                "history_lines": [row["start_line"], row["end_line"]],
                "mtime": None,
                "phase": row["phase"],
                "score": row["score"],
                "reasons": row["reasons"],
            }
        )

    # Deduplicate filesystem variants by basename, prefer ZIP.
    return sorted(items, key=lambda r: (-r["score"], r.get("mtime") or "", r["label"]))


def choose_baseline(zip_rows, file_rows, history_rows):
    # Prefer the actual stressed-stream ablation package, because shared project
    # history places the quote-gap repair immediately after that rerun sequence.
    preferences = [
        "signalforge_variant_f_stressed_stream_ablation_backtest",
        "promoted_variant_f_prespecified_walk_forward_ablation_freeze",
        "promoted_variant_f_current_stream_native_control_replay",
    ]
    for pref in preferences:
        for row in zip_rows:
            if pref in row["path"].lower():
                return {
                    "kind": "zip_package",
                    "preference": pref,
                    "path": row["path"],
                    "mtime": row["mtime"],
                    "runner_members": row["runner_members"],
                    "source_members": row["source_members"],
                    "manifest_members": row["manifest_members"],
                    "reason": (
                        "Recovered operator package from the final Variant F "
                        "pre-quote-gap rerun sequence."
                    ),
                }
        for row in file_rows:
            if pref in row["path"].lower():
                return {
                    "kind": "filesystem_artifact_or_package",
                    "preference": pref,
                    "path": row["path"],
                    "mtime": row["mtime"],
                    "reason": "Recovered named baseline object from filesystem.",
                }

    # Fall back to highest-ranked direct history evidence.
    for row in history_rows:
        block = "\n".join(x["line"] for x in row["lines"]).lower()
        if "variant_f" in block or "variant f" in block:
            return {
                "kind": "powershell_history",
                "path": row["history_path"],
                "lines": [row["start_line"], row["end_line"]],
                "commands": [x["line"] for x in row["lines"]],
                "reason": "Recovered exact operator command block.",
            }
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    history_rows = search_history()
    file_rows = scan_files(repo)
    zip_rows = inspect_candidate_zips(file_rows)
    package_refs = extract_history_package_refs(history_rows)
    sequence = sequence_candidates(history_rows, file_rows, zip_rows)
    baseline = choose_baseline(zip_rows, file_rows, history_rows)

    report = {
        "audit": "signalforge_operator_history_known_good_baseline_recovery_v1_0_99",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "objective": (
            "Recover the exact last known-good pre-quote-gap runner/package from "
            "operator history and package files, even when result artifacts were deleted."
        ),
        "powershell_history_hits": history_rows,
        "filesystem_hits": file_rows,
        "zip_package_inspection": zip_rows,
        "package_references_from_history": package_refs,
        "ranked_sequence_evidence": sequence,
        "recommended_baseline_package_or_command": baseline,
        "conclusion": (
            "OPERATOR_BASELINE_RECOVERED"
            if baseline
            else "OPERATOR_BASELINE_NOT_FOUND_IN_LOCAL_HISTORY_OR_PACKAGES"
        ),
        "next_action": (
            "If the stressed-stream ablation package or exact operator command is "
            "recovered, extract its runner and source dependency contract and compare "
            "that frozen implementation with current code. Preserve repaired quote data."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"operator_history_baseline_recovery_v1099_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    report_path = out_dir / "signalforge_operator_history_baseline_recovery_v1099.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    compact_path = out_dir / "signalforge_recovered_baseline_package_v1099.json"
    compact_path.write_text(
        json.dumps(
            {
                "recommended_baseline": baseline,
                "top_sequence_evidence": sequence[:30],
                "top_package_refs": package_refs[:30],
                "recovery_policy": {
                    "restore_known_good_logic": True,
                    "preserve_repaired_quote_data": True,
                    "restore_old_data": False,
                    "allow_semantic_redesign": False,
                },
            },
            indent=2,
            sort_keys=True,
            default=str,
        ),
        encoding="utf-8",
    )

    print("--- operator-history known-good baseline recovery v1.0.99 ---")
    print(f"PowerShell history blocks:     {len(history_rows)}")
    print(f"matching filesystem objects:   {len(file_rows)}")
    print(f"matching ZIP packages:         {len(zip_rows)}")
    print(f"history package references:    {len(package_refs)}")
    print("mutation:                      none")
    print()

    print("--- high-value PowerShell history ---")
    if history_rows:
        for row in history_rows[:20]:
            print(
                f"score={row['score']:>4} phase={row['phase']} "
                f"{row['history_path']} lines {row['start_line']}-{row['end_line']}"
            )
            for item in row["lines"]:
                if any(
                    t in item["line"].lower()
                    for t in BASELINE_TERMS + ["zip", "run_", "ps1"]
                ):
                    print(f"  {item['lineno']}: {item['line']}")
    else:
        print("NONE")
    print()

    print("--- recovered baseline packages / objects ---")
    if file_rows:
        for row in file_rows[:50]:
            print(
                f"score={row['score']:>4} phase={row['phase']:<26} "
                f"mtime={row['mtime']} path={row['path']}"
            )
    else:
        print("NONE")
    print()

    print("--- candidate ZIP package contents ---")
    if zip_rows:
        for row in zip_rows[:20]:
            print(f"ZIP: {row['path']}")
            print(f"  mtime: {row['mtime']}")
            print(f"  runners:")
            for name in row["runner_members"][:30]:
                print(f"    {name}")
            print(f"  source members:")
            for name in row["source_members"][:20]:
                print(f"    {name}")
            if row["zip_error"]:
                print(f"  ERROR: {row['zip_error']}")
    else:
        print("NONE")
    print()

    print("--- recovered package references from operator history ---")
    for row in package_refs[:40]:
        print(
            f"line {row['lineno']}: {row['package_ref']} | {row['line']}"
        )
    print()

    print("--- recommended known-good baseline package/command ---")
    if baseline:
        print(json.dumps(baseline, indent=2, sort_keys=True))
    else:
        print("NONE")
    print()

    print(f"conclusion: {report['conclusion']}")
    print(f"compact recovery: {compact_path}")
    print(f"full report:      {report_path}")
    print(
        "next action: freeze the recovered package/runner implementation and "
        "restore that logic around the repaired quote authority."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
