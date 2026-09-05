from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import zipfile
from pathlib import Path
from typing import Any


VERSION = "1.0.100"

PRE_PACKAGE = "signalforge_variant_f_stressed_stream_ablation_backtest_v1_0_0"
PRE_RUNNER = "run_variant_f_stressed_stream_ablation_backtest.ps1"

POST_PACKAGE = "signalforge_variant_f_quote_enriched_stressed_preselection_ablation_v1_0_0"
POST_RUNNER = "run_variant_f_quote_enriched_stressed_preselection_ablation.ps1"

# The v1.0.99 recovery found this exact command neighborhood.
HISTORY_LINE_START = 127205
HISTORY_LINE_END = 127318

HISTORY_CANDIDATES = [
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/PowerShell/PSReadLine/ConsoleHost_history.txt",
]


def sha256_path(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)


def stat(path: Path) -> dict[str, Any]:
    try:
        st = path.stat()
        return {
            "exists": True,
            "size": st.st_size,
            "mtime_utc": dt.datetime.fromtimestamp(
                st.st_mtime, tz=dt.timezone.utc
            ).isoformat(),
            "sha256": sha256_path(path) if path.is_file() else None,
        }
    except OSError:
        return {
            "exists": False,
            "size": None,
            "mtime_utc": None,
            "sha256": None,
        }


def history_block() -> dict[str, Any] | None:
    for path in HISTORY_CANDIDATES:
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        lo = max(0, HISTORY_LINE_START - 1)
        hi = min(len(lines), HISTORY_LINE_END)
        block = lines[lo:hi]
        return {
            "path": str(path),
            "start_line": lo + 1,
            "end_line": hi,
            "lines": [
                {"lineno": lo + i + 1, "line": line}
                for i, line in enumerate(block)
            ],
        }
    return None


def extract_command_windows(history: dict[str, Any] | None) -> dict[str, Any]:
    result = {
        "pre_package_lines": [],
        "post_package_lines": [],
        "all_boundary_lines": [],
    }
    if not history:
        return result

    lines = history["lines"]
    pre_idxs = [
        i for i, item in enumerate(lines)
        if PRE_PACKAGE.lower() in item["line"].lower()
        or PRE_RUNNER.lower() in item["line"].lower()
    ]
    post_idxs = [
        i for i, item in enumerate(lines)
        if POST_PACKAGE.lower() in item["line"].lower()
        or POST_RUNNER.lower() in item["line"].lower()
    ]

    def window(indexes, before=18, after=28):
        if not indexes:
            return []
        lo = max(0, min(indexes) - before)
        hi = min(len(lines), max(indexes) + after + 1)
        return lines[lo:hi]

    result["pre_package_lines"] = window(pre_idxs)
    result["post_package_lines"] = window(post_idxs)
    if pre_idxs or post_idxs:
        lo = max(0, min(pre_idxs + post_idxs) - 15)
        hi = min(len(lines), max(pre_idxs + post_idxs) + 25)
        result["all_boundary_lines"] = lines[lo:hi]
    return result


def candidate_roots(repo: Path) -> list[Path]:
    roots = [
        repo,
        Path.home() / "Downloads",
        repo / "artifacts/downloaded_packages",
        repo / "tools",
    ]
    out = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        key = str(root.resolve())
        if key not in seen:
            seen.add(key)
            out.append(root)
    return out


def exact_name_hits(repo: Path) -> list[dict[str, Any]]:
    hits = []
    seen = set()
    needles = [
        PRE_PACKAGE.lower(),
        PRE_RUNNER.lower(),
        POST_PACKAGE.lower(),
        POST_RUNNER.lower(),
        "vfstressedablation",
        "stressed_stream_ablation",
        "quote_enriched_stressed_preselection",
    ]

    for root in candidate_roots(repo):
        for path in root.rglob("*"):
            low = str(path).lower()
            if not any(n in low for n in needles):
                continue
            try:
                key = str(path.resolve())
            except Exception:
                key = str(path)
            if key in seen:
                continue
            seen.add(key)

            kind = "dir" if path.is_dir() else "file"
            role = []
            if PRE_PACKAGE.lower() in low or PRE_RUNNER.lower() in low or "vfstressedablation" in low:
                role.append("pre_quote_baseline")
            if POST_PACKAGE.lower() in low or POST_RUNNER.lower() in low or "quote_enriched_stressed_preselection" in low:
                role.append("first_quote_enriched")

            rec = {
                "path": str(path),
                "repo_relative": rel(repo, path),
                "kind": kind,
                "role": role,
            }
            rec.update(stat(path))
            hits.append(rec)

    return sorted(
        hits,
        key=lambda r: (
            0 if "pre_quote_baseline" in r["role"] else 1,
            0 if r["kind"] == "file" else 1,
            r["path"],
        ),
    )


def inspect_runner(path: Path) -> dict[str, Any]:
    rec = {
        "path": str(path),
        "sha256": sha256_path(path),
        "text": None,
        "referenced_paths": [],
        "referenced_packages": [],
        "powershell_invocations": [],
    }
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:
        rec["error"] = f"{type(exc).__name__}:{exc}"
        return rec

    rec["text"] = text
    refs = set()

    for m in re.finditer(
        r'(?i)([A-Za-z0-9_./\\:\-\(\) ]+\.(?:py|ps1|json|jsonl|csv|zip))',
        text,
    ):
        value = m.group(1).strip(" `\"'")
        if value:
            refs.add(value)

    rec["referenced_paths"] = sorted(refs)

    rec["referenced_packages"] = sorted(
        x for x in refs if x.lower().endswith(".zip")
    )

    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if (
            stripped.startswith("& ")
            or stripped.startswith(".\\")
            or "python " in stripped.lower()
            or "py -" in stripped.lower()
        ):
            rec["powershell_invocations"].append(
                {"lineno": line_no, "line": line}
            )

    return rec


def find_runners(hits: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out = {"pre": [], "post": []}
    seen = set()

    for hit in hits:
        if hit["kind"] != "file":
            continue
        path = Path(hit["path"])
        name = path.name.lower()

        if name == PRE_RUNNER.lower():
            key = str(path.resolve())
            if key not in seen:
                seen.add(key)
                out["pre"].append(inspect_runner(path))

        if name == POST_RUNNER.lower():
            key = str(path.resolve())
            if key not in seen:
                seen.add(key)
                out["post"].append(inspect_runner(path))

    return out


def inspect_zip_if_present(path: Path) -> dict[str, Any]:
    rec = {
        "path": str(path),
        "sha256": sha256_path(path),
        "members": [],
        "runner_members": [],
        "python_members": [],
        "json_members": [],
        "error": None,
    }
    try:
        with zipfile.ZipFile(path, "r") as z:
            names = z.namelist()
            rec["members"] = names
            rec["runner_members"] = [
                n for n in names
                if Path(n).name.lower() in {PRE_RUNNER.lower(), POST_RUNNER.lower()}
                or n.lower().endswith(".ps1")
            ]
            rec["python_members"] = [n for n in names if n.lower().endswith(".py")]
            rec["json_members"] = [
                n for n in names
                if n.lower().endswith(".json")
                and any(t in Path(n).name.lower() for t in ("manifest", "config", "lock", "summary"))
            ]
    except Exception as exc:
        rec["error"] = f"{type(exc).__name__}: {exc}"
    return rec


def zip_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for hit in hits:
        if hit["kind"] != "file":
            continue
        path = Path(hit["path"])
        if path.suffix.lower() != ".zip":
            continue
        out.append(inspect_zip_if_present(path))
    return out


def package_tree(root: Path) -> dict[str, Any]:
    rows = []
    if not root.exists() or not root.is_dir():
        return {"root": str(root), "files": rows}

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if len(rows) >= 3000:
            break
        rows.append(
            {
                "relative_path": path.relative_to(root).as_posix(),
                "size": path.stat().st_size,
                "sha256": sha256_path(path),
            }
        )
    return {"root": str(root), "files": rows}


def candidate_pre_roots(hits, runners):
    roots = []
    seen = set()

    for runner in runners["pre"]:
        p = Path(runner["path"]).parent
        key = str(p.resolve())
        if key not in seen:
            seen.add(key)
            roots.append(p)

    for hit in hits:
        if "pre_quote_baseline" not in hit["role"] or hit["kind"] != "dir":
            continue
        p = Path(hit["path"])
        # Prefer actual extracted package dir over very broad parent.
        if PRE_PACKAGE.lower() in p.name.lower() or "vfstressedablation" in p.name.lower():
            key = str(p.resolve())
            if key not in seen:
                seen.add(key)
                roots.append(p)
    return roots


def current_path_resolution(repo: Path, runner_rec: dict[str, Any]):
    resolved = []
    for raw in runner_rec.get("referenced_paths", []):
        normalized = raw.replace("\\", "/")
        candidates = []

        p = Path(raw)
        if p.is_absolute():
            candidates.append(p)
        else:
            candidates.append(Path(runner_rec["path"]).parent / p)
            candidates.append(repo / p)

        found = None
        for cand in candidates:
            if cand.exists():
                found = cand
                break

        resolved.append(
            {
                "raw": raw,
                "resolved": str(found) if found else None,
                "exists": found is not None,
                "sha256": sha256_path(found) if found and found.is_file() else None,
            }
        )
    return resolved


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    history = history_block()
    windows = extract_command_windows(history)
    hits = exact_name_hits(repo)
    runners = find_runners(hits)
    zips = zip_hits(hits)

    pre_roots = candidate_pre_roots(hits, runners)
    trees = [package_tree(root) for root in pre_roots[:10]]

    for runner in runners["pre"]:
        runner["current_path_resolution"] = current_path_resolution(repo, runner)

    for runner in runners["post"]:
        runner["current_path_resolution"] = current_path_resolution(repo, runner)

    exact_boundary = bool(
        windows["pre_package_lines"]
        and windows["post_package_lines"]
    )

    baseline_runner = runners["pre"][0] if runners["pre"] else None
    baseline_root = (
        str(Path(baseline_runner["path"]).parent)
        if baseline_runner
        else (str(pre_roots[0]) if pre_roots else None)
    )

    report = {
        "audit": "signalforge_exact_pre_quote_variant_f_baseline_recovery_v1_0_100",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "recovery_target": {
            "last_pre_quote_package": PRE_PACKAGE + ".zip",
            "last_pre_quote_runner": PRE_RUNNER,
            "first_quote_enriched_package": POST_PACKAGE + ".zip",
            "first_quote_enriched_runner": POST_RUNNER,
            "history_window": [HISTORY_LINE_START, HISTORY_LINE_END],
        },
        "history": history,
        "command_windows": windows,
        "exact_pre_to_post_boundary_recovered": exact_boundary,
        "filesystem_hits": hits,
        "runner_inspection": runners,
        "zip_inspection": zips,
        "candidate_pre_quote_package_roots": [str(p) for p in pre_roots],
        "candidate_pre_quote_package_trees": trees,
        "recommended_baseline_runner": baseline_runner,
        "recommended_baseline_root": baseline_root,
        "conclusion": (
            "EXACT_PRE_QUOTE_BASELINE_RUNNER_RECOVERED"
            if baseline_runner
            else (
                "EXACT_PRE_TO_POST_COMMAND_BOUNDARY_RECOVERED_RUNNER_FILE_MISSING"
                if exact_boundary
                else "EXACT_BOUNDARY_NOT_RECOVERED"
            )
        ),
        "next_action": (
            "Freeze the exact pre-quote stressed-stream package implementation. "
            "Resolve every runner dependency and compare only those code/config files "
            "against today's repo. Preserve repaired quote data and do not restore old data."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"exact_pre_quote_variant_f_baseline_v1100_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    report_path = out_dir / "signalforge_exact_pre_quote_variant_f_baseline_v1100.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    lock = {
        "baseline_identity": {
            "package": PRE_PACKAGE + ".zip",
            "runner": PRE_RUNNER,
            "runner_path": baseline_runner["path"] if baseline_runner else None,
            "runner_sha256": baseline_runner["sha256"] if baseline_runner else None,
            "package_root": baseline_root,
        },
        "boundary_identity": {
            "next_package": POST_PACKAGE + ".zip",
            "next_runner": POST_RUNNER,
            "exact_history_boundary_recovered": exact_boundary,
        },
        "recovery_policy": {
            "restore_logic_from_baseline": True,
            "preserve_repaired_quote_data": True,
            "restore_old_quote_data": False,
            "permit_new_construction_semantics": False,
            "permit_new_strategy_eligibility_semantics": False,
            "require_upstream_population_parity": True,
        },
    }
    lock_path = out_dir / "signalforge_exact_pre_quote_baseline_lock_candidate_v1100.json"
    lock_path.write_text(
        json.dumps(lock, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("--- exact pre-quote Variant F baseline recovery v1.0.100 ---")
    print(f"pre-quote package:       {PRE_PACKAGE}.zip")
    print(f"pre-quote runner:        {PRE_RUNNER}")
    print(f"first enriched package:  {POST_PACKAGE}.zip")
    print(f"first enriched runner:   {POST_RUNNER}")
    print(
        f"exact history boundary:  "
        f"{'YES' if exact_boundary else 'NO'}"
    )
    print(f"filesystem hits:         {len(hits)}")
    print(f"pre runners recovered:   {len(runners['pre'])}")
    print(f"post runners recovered:  {len(runners['post'])}")
    print(f"candidate package roots: {len(pre_roots)}")
    print("mutation:                none")
    print()

    print("--- exact operator boundary ---")
    if windows["all_boundary_lines"]:
        for item in windows["all_boundary_lines"]:
            print(f"{item['lineno']}: {item['line']}")
    else:
        print("NOT RECOVERED")
    print()

    print("--- recovered pre-quote runner(s) ---")
    if runners["pre"]:
        for runner in runners["pre"]:
            print(f"runner: {runner['path']}")
            print(f"sha256: {runner['sha256']}")
            print("invocations:")
            for inv in runner["powershell_invocations"]:
                print(f"  {inv['lineno']}: {inv['line']}")
            print("referenced paths:")
            for ref in runner["current_path_resolution"][:100]:
                print(
                    f"  {ref['raw']} -> {ref['resolved']} "
                    f"exists={ref['exists']}"
                )
    else:
        print("NONE")
    print()

    print("--- candidate extracted package roots ---")
    if pre_roots:
        for root in pre_roots:
            print(f"  {root}")
    else:
        print("NONE")
    print()

    print("--- matching ZIP(s) ---")
    if zips:
        for rec in zips:
            print(f"ZIP: {rec['path']}")
            print(f"  sha256: {rec['sha256']}")
            print(f"  runners: {rec['runner_members']}")
            print(f"  python members: {len(rec['python_members'])}")
            print(f"  config/manifest JSON members: {len(rec['json_members'])}")
    else:
        print("NONE")
    print()

    print("--- recommended baseline ---")
    print(f"runner: {baseline_runner['path'] if baseline_runner else 'NONE'}")
    print(f"root:   {baseline_root or 'NONE'}")
    print()

    print(f"conclusion: {report['conclusion']}")
    print(f"baseline lock candidate: {lock_path}")
    print(f"full report:             {report_path}")
    print(
        "next action: if the runner/root is recovered, build the exact implementation "
        "closure from that package and compare it with current logic before rerunning."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
