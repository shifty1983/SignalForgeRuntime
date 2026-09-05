from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import re
import subprocess
from pathlib import Path
from typing import Any


VERSION = "1.0.93"

COMMITS = [
    "c02f32c6f29150272369a5695b04683c5968cef8",
    "876dd51323979de3df7bd6428796472c33d84e32",
    "da0c8e5107cb8c6a133d5ce4db21fbb60017712a",
]

TARGET_PATHS = [
    "src/signalforge/backtesting/migrated_workflow_stage8_strategy_leg_selection_rebuild_probe.py",
    "src/signalforge/backtesting/historical_strategy_leg_selection_rows_cli.py",
    "src/signalforge/backtesting/feature_native_historical_leg_selection_replay.py",
    "src/signalforge/engines/strategy_selection/leg_selection.py",
]

GREP_PATTERNS = [
    "migrated_workflow_stage8_strategy_leg_selection_rebuild_probe",
    "historical_strategy_leg_selection_rows_cli",
    "feature_native_historical_leg_selection_replay",
    "build_feature_native_construction_leg_selection_replay",
    "--option-rows",
    "--raw-option-input",
    "raw_option_input",
    "option_rows_path",
    "option_rows",
    "option_contract_execution_features",
    "execution_features",
    "option_behavior_rows",
    "historical_option",
]


def git(repo: Path, *args: str, timeout: int = 30, check: bool = False) -> str | None:
    try:
        cp = subprocess.run(
            ["git", *args],
            cwd=repo,
            check=check,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except Exception:
        return None
    if cp.returncode != 0:
        return None
    return cp.stdout


def show_file(repo: Path, commit: str, path: str) -> str | None:
    return git(repo, "show", f"{commit}:{path}", timeout=20)


def source_contract(source: str) -> dict[str, Any]:
    out = {
        "argparse": [],
        "assignments": [],
        "functions": [],
        "path_literals": [],
    }
    try:
        tree = ast.parse(source)
    except Exception as exc:
        out["parse_error"] = f"{type(exc).__name__}: {exc}"
        return out

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = None
            if isinstance(node.func, ast.Name):
                name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                name = node.func.attr

            if name == "add_argument":
                args = [ast.get_source_segment(source, a) for a in node.args]
                kws = {
                    kw.arg: ast.get_source_segment(source, kw.value)
                    for kw in node.keywords if kw.arg
                }
                joined = " ".join(x or "" for x in args).lower()
                if any(
                    term in joined
                    for term in ("option", "raw", "input", "candidate", "artifact")
                ):
                    out["argparse"].append(
                        {
                            "lineno": getattr(node, "lineno", None),
                            "args": args,
                            "keywords": kws,
                            "source": ast.get_source_segment(source, node),
                        }
                    )

        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            if isinstance(node, ast.Assign):
                targets = node.targets
                value = node.value
            else:
                targets = [node.target]
                value = node.value
            names = []
            for t in targets:
                if isinstance(t, ast.Name):
                    names.append(t.id)
                elif isinstance(t, ast.Attribute):
                    names.append(t.attr)
            if any(
                any(token in n.lower() for token in ("option", "input", "path", "artifact"))
                for n in names
            ):
                out["assignments"].append(
                    {
                        "lineno": getattr(node, "lineno", None),
                        "names": names,
                        "value": ast.get_source_segment(source, value),
                        "source": ast.get_source_segment(source, node),
                    }
                )

        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            seg = ast.get_source_segment(source, node) or ""
            low = seg.lower()
            if any(
                token in low
                for token in (
                    "option_rows",
                    "raw_option_input",
                    "option input",
                    "discover",
                    "artifact",
                    "execution",
                )
            ):
                out["functions"].append(
                    {
                        "name": node.name,
                        "lineno": node.lineno,
                        "source": seg,
                    }
                )

        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
            low = value.lower()
            if (
                "/" in value
                or "\\" in value
                or any(ext in low for ext in (".jsonl", ".json", ".parquet", ".zst", ".csv"))
            ):
                if any(
                    token in low
                    for token in (
                        "option",
                        "artifact",
                        "execution",
                        "historical",
                        "canonical",
                        "data",
                    )
                ):
                    out["path_literals"].append(
                        {
                            "lineno": getattr(node, "lineno", None),
                            "value": value,
                        }
                    )

    return out


def grep_commit(repo: Path, commit: str) -> list[dict[str, Any]]:
    rows = []
    for pattern in GREP_PATTERNS:
        out = git(
            repo,
            "grep",
            "-n",
            "-I",
            "-F",
            pattern,
            commit,
            "--",
            ".",
            timeout=30,
        )
        if not out:
            continue
        for line in out.splitlines():
            # git grep output with commit is commit:path:line:text
            m = re.match(r"^[^:]+:(.*?):(\d+):(.*)$", line)
            if m:
                rows.append(
                    {
                        "pattern": pattern,
                        "path": m.group(1),
                        "lineno": int(m.group(2)),
                        "line": m.group(3),
                    }
                )
            else:
                rows.append({"pattern": pattern, "raw": line})
    # de-duplicate same source line hit by many patterns but preserve matched patterns
    merged = {}
    for row in rows:
        if "path" not in row:
            merged[("raw", row["raw"], row["pattern"])] = row
            continue
        key = (row["path"], row["lineno"], row["line"])
        rec = merged.setdefault(
            key,
            {
                "path": row["path"],
                "lineno": row["lineno"],
                "line": row["line"],
                "patterns": [],
            },
        )
        if row["pattern"] not in rec["patterns"]:
            rec["patterns"].append(row["pattern"])
    return sorted(
        merged.values(),
        key=lambda r: (r.get("path", ""), r.get("lineno", 0), r.get("line", "")),
    )


def candidate_launch_files(grep_rows: list[dict[str, Any]]) -> list[str]:
    scores = {}
    for row in grep_rows:
        path = row.get("path")
        if not path:
            continue
        low = path.lower()
        s = scores.setdefault(path, 0)
        if any(low.endswith(ext) for ext in (".ps1", ".bat", ".cmd", ".py", ".sh")):
            s += 2
        text = row.get("line", "").lower()
        if "--option-rows" in text or "--raw-option-input" in text:
            s += 10
        if "migrated_workflow_stage8" in text:
            s += 8
        if "feature_native_historical_leg_selection_replay" in text:
            s += 8
        if "historical_strategy_leg_selection_rows_cli" in text:
            s += 6
        scores[path] = s
    return [
        path for path, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        if _ > 0
    ]


def commit_meta(repo: Path, commit: str) -> dict[str, Any]:
    out = git(repo, "show", "-s", "--format=%H%n%ci%n%s%n%P", commit) or ""
    lines = out.splitlines()
    return {
        "commit": lines[0] if len(lines) > 0 else commit,
        "date": lines[1] if len(lines) > 1 else None,
        "subject": lines[2] if len(lines) > 2 else None,
        "parents": lines[3].split() if len(lines) > 3 else [],
    }


def changed_files(repo: Path, commit: str) -> list[str]:
    out = git(repo, "show", "--pretty=", "--name-only", commit, timeout=20) or ""
    return [line.strip() for line in out.splitlines() if line.strip()]


def scan_parent_windows(repo: Path, commit: str, terms: list[str]) -> list[dict[str, Any]]:
    # Inspect up to 20 commits ending at target to catch wrappers added shortly before.
    out = git(repo, "rev-list", "--max-count=20", commit, timeout=20) or ""
    rows = []
    for sha in out.splitlines():
        for term in terms:
            grep = git(repo, "grep", "-n", "-I", "-F", term, sha, "--", ".", timeout=20)
            if not grep:
                continue
            rows.append(
                {
                    "commit": sha,
                    "term": term,
                    "hits": grep.splitlines()[:100],
                }
            )
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    if git(repo, "rev-parse", "--is-inside-work-tree") is None:
        raise RuntimeError(f"not a git repository: {repo}")

    commit_reports = []

    for commit in COMMITS:
        meta = commit_meta(repo, commit)
        grep_rows = grep_commit(repo, commit)
        launch_files = candidate_launch_files(grep_rows)

        target_sources = []
        for path in TARGET_PATHS:
            source = show_file(repo, commit, path)
            if source is None:
                continue
            target_sources.append(
                {
                    "path": path,
                    "source": source,
                    "contract": source_contract(source),
                }
            )

        launch_sources = []
        for path in launch_files[:40]:
            source = show_file(repo, commit, path)
            if source is None:
                continue
            launch_sources.append(
                {
                    "path": path,
                    "source": source,
                    "contract": source_contract(source) if path.endswith(".py") else None,
                }
            )

        parent_window = scan_parent_windows(
            repo,
            commit,
            [
                "--option-rows",
                "--raw-option-input",
                "migrated_workflow_stage8_strategy_leg_selection_rebuild_probe.py",
                "feature_native_historical_leg_selection_replay.py",
            ],
        )

        commit_reports.append(
            {
                "metadata": meta,
                "changed_files": changed_files(repo, commit),
                "grep_rows": grep_rows,
                "candidate_launch_files": launch_files,
                "target_sources": target_sources,
                "launch_sources": launch_sources,
                "parent_window_lineage": parent_window,
            }
        )

    # Extract likely concrete option paths/producer expressions.
    concrete = []
    for cr in commit_reports:
        sha = cr["metadata"]["commit"]
        for source_rec in cr["target_sources"] + cr["launch_sources"]:
            contract = source_rec.get("contract") or {}
            for row in contract.get("path_literals", []):
                value = row["value"]
                if any(
                    ext in value.lower()
                    for ext in (".jsonl", ".json", ".parquet", ".zst", ".csv")
                ):
                    concrete.append(
                        {
                            "commit": sha,
                            "path": source_rec["path"],
                            "lineno": row["lineno"],
                            "value": value,
                            "kind": "path_literal",
                        }
                    )
            for row in contract.get("assignments", []):
                val = row.get("value") or ""
                if any(
                    token in val.lower()
                    for token in (
                        "option",
                        "execution",
                        "canonical",
                        "artifact",
                    )
                ):
                    concrete.append(
                        {
                            "commit": sha,
                            "path": source_rec["path"],
                            "lineno": row["lineno"],
                            "value": val,
                            "names": row["names"],
                            "kind": "assignment_expression",
                        }
                    )

        for row in cr["grep_rows"]:
            line = row.get("line", "")
            if any(
                token in line.lower()
                for token in (
                    "--option-rows",
                    "--raw-option-input",
                    "option_contract_execution_features",
                    "option_behavior_rows",
                )
            ):
                concrete.append(
                    {
                        "commit": sha,
                        "path": row.get("path"),
                        "lineno": row.get("lineno"),
                        "value": line,
                        "kind": "git_grep_line",
                    }
                )

    report = {
        "audit": "signalforge_historical_stage8_option_input_git_lineage_audit_v1_0_93",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "commits": commit_reports,
        "concrete_option_input_evidence": concrete,
        "conclusion": (
            "HISTORICAL_STAGE8_OPTION_INPUT_SOURCE_EVIDENCE_RECOVERED"
            if concrete
            else "NO_CONCRETE_OPTION_INPUT_PATH_IN_TRACKED_GIT"
        ),
        "recommended_next_action": (
            "Use concrete option-input/producer evidence to reproduce the historical "
            "Stage 8 option population on 2026-08-27, then rerun the historical "
            "all-rule cardinality. If Git proves the input was the canonical execution "
            "feature file itself, compare its historical per-symbol-date density with "
            "the current normalized 2,915 contracts/symbol-date before changing core."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_stage8_option_input_git_lineage_v1093_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_stage8_option_input_git_lineage_v1093.json"
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- historical Stage 8 option-input Git lineage audit v1.0.93 ---")
    print(f"commits inspected:               {len(commit_reports)}")
    print(f"concrete input evidence rows:    {len(concrete)}")
    print("mutation:                        none")
    print()

    for cr in commit_reports:
        meta = cr["metadata"]
        print(
            f"--- commit {meta['commit']} | {meta['date']} | {meta['subject']} ---"
        )
        print(f"changed files:              {len(cr['changed_files'])}")
        print(f"grep lineage rows:          {len(cr['grep_rows'])}")
        print(f"candidate launch files:     {len(cr['candidate_launch_files'])}")
        print(f"target source files found:  {len(cr['target_sources'])}")
        print()

        print("candidate launch files:")
        for path in cr["candidate_launch_files"][:30]:
            print(f"  {path}")

        print("option-related argparse / assignments:")
        for rec in cr["target_sources"]:
            print(f"  [{rec['path']}]")
            for a in rec["contract"].get("argparse", []):
                print(
                    f"    line {a['lineno']} argparse: "
                    f"{a['source'].replace(chr(10), ' ')}"
                )
            for a in rec["contract"].get("assignments", [])[:30]:
                print(
                    f"    line {a['lineno']} assign {a['names']} = "
                    f"{a['value']}"
                )
            for a in rec["contract"].get("path_literals", [])[:30]:
                print(
                    f"    line {a['lineno']} literal: {a['value']}"
                )

        print("high-value grep lines:")
        for row in cr["grep_rows"]:
            line = row.get("line", "")
            if any(
                token in line.lower()
                for token in (
                    "--option-rows",
                    "--raw-option-input",
                    "option_contract_execution_features",
                    "option_behavior_rows",
                    "migrated_workflow_stage8",
                    "feature_native_historical_leg_selection_replay",
                )
            ):
                print(
                    f"  {row.get('path')}:{row.get('lineno')}: {line}"
                )
        print()

    print("--- concrete option-input evidence ---")
    if concrete:
        for row in concrete:
            print(
                f"{row['commit']} {row.get('path')}:{row.get('lineno')} "
                f"[{row['kind']}] {row['value']}"
            )
    else:
        print("NONE")
    print()

    print(f"conclusion: {report['conclusion']}")
    print(f"full report: {out_path}")
    print(
        "next action: reconstruct the historical Stage 8 option-input producer "
        "from the strongest concrete evidence above."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
