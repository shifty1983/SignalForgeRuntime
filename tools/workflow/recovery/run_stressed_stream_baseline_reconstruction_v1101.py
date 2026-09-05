from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any


VERSION = "1.0.101"

EXACT_TERMS = [
    "variant_f_stressed_stream_ablation_backtest",
    "stressed_stream_ablation_backtest",
    "stressed_stream_ablation",
    "preselection_stressed",
    "preselection-stressed",
    "prespecified_walk_forward_ablation_freeze",
    "controlled_outcome_cost_basis_lock",
    "quote_enriched_stressed_preselection_ablation",
]

SEMANTIC_TERMS = [
    "variant f",
    "variant_f",
    "ablation",
    "stressed stream",
    "stressed_stream",
    "preselection",
    "cost basis",
    "cost_basis",
    "walk forward",
    "walk_forward",
    "selected winner",
    "selected_winner",
    "outcome",
]

HISTORY_START = 126700
HISTORY_END = 127800

HISTORY_CANDIDATES = [
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/PowerShell/PSReadLine/ConsoleHost_history.txt",
]

TEXT_SUFFIXES = {
    ".py", ".ps1", ".json", ".jsonl", ".csv", ".md", ".txt",
    ".yaml", ".yml", ".toml",
}


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_git(repo: Path, args: list[str], timeout: int = 30) -> str | None:
    try:
        cp = subprocess.run(
            ["git", *args],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except Exception:
        return None
    if cp.returncode != 0:
        return None
    return cp.stdout


def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)


def safe_text(path: Path, max_bytes: int = 15_000_000) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def score_text(path_text: str, content: str) -> tuple[int, list[str]]:
    low = (path_text + "\n" + content).lower()
    score = 0
    reasons = []

    for term in EXACT_TERMS:
        if term in low:
            score += 40
            reasons.append("exact:" + term)

    for term in SEMANTIC_TERMS:
        if term in low:
            score += 3
            reasons.append("semantic:" + term)

    if "quote_enriched" in low or "quote-enriched" in low:
        score -= 8
        reasons.append("post_boundary_quote_enriched")

    if any(x in low for x in ("stage04", "stage05", "v109", "construction cardinality")):
        score -= 10
        reasons.append("current_rebuild_branch")

    return score, reasons


def scan_repo_contents(repo: Path) -> list[dict[str, Any]]:
    roots = [
        repo / "src",
        repo / "tools",
        repo / "config",
        repo / "docs",
        repo / "legacy",
        repo / "artifacts",
    ]
    rows = []

    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
                continue
            text = safe_text(path)
            if text is None:
                continue
            low = text.lower()
            p_low = str(path).lower()
            if not any(t in low or t in p_low for t in EXACT_TERMS + SEMANTIC_TERMS):
                continue

            score, reasons = score_text(str(path), text)
            if score <= 0:
                continue

            line_hits = []
            for i, line in enumerate(text.splitlines(), start=1):
                line_low = line.lower()
                hits = [t for t in EXACT_TERMS + SEMANTIC_TERMS if t in line_low]
                if hits:
                    line_hits.append(
                        {
                            "lineno": i,
                            "line": line,
                            "terms": hits,
                        }
                    )
                    if len(line_hits) >= 80:
                        break

            rows.append(
                {
                    "path": rel(repo, path),
                    "absolute_path": str(path),
                    "score": score,
                    "reasons": reasons,
                    "sha256": sha256_text(text),
                    "line_hits": line_hits,
                }
            )

    return sorted(rows, key=lambda r: (-r["score"], r["path"]))


def git_grep_all(repo: Path) -> list[dict[str, Any]]:
    commits_text = run_git(repo, ["rev-list", "--all"], timeout=30) or ""
    commits = [x.strip() for x in commits_text.splitlines() if x.strip()]
    rows = []
    seen = set()

    for commit in commits[:500]:
        for term in EXACT_TERMS:
            out = run_git(
                repo,
                ["grep", "-n", "-I", "-F", term, commit, "--", "src", "tools", "config", "docs", "legacy"],
                timeout=20,
            )
            if not out:
                continue
            for line in out.splitlines():
                # git grep output: path:line:text
                m = re.match(r"^(.*?):(\d+):(.*)$", line)
                if not m:
                    continue
                key = (commit, m.group(1), int(m.group(2)), m.group(3))
                if key in seen:
                    continue
                seen.add(key)
                rows.append(
                    {
                        "commit": commit,
                        "path": m.group(1),
                        "lineno": int(m.group(2)),
                        "line": m.group(3),
                        "term": term,
                    }
                )

    return rows


def history_window() -> dict[str, Any] | None:
    for path in HISTORY_CANDIDATES:
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        lo = max(0, HISTORY_START - 1)
        hi = min(len(lines), HISTORY_END)
        selected = lines[lo:hi]
        hits = []
        for i, line in enumerate(selected):
            low = line.lower()
            terms = [t for t in EXACT_TERMS + SEMANTIC_TERMS if t in low]
            if terms:
                hits.append(
                    {
                        "lineno": lo + i + 1,
                        "line": line,
                        "terms": terms,
                    }
                )
        return {
            "path": str(path),
            "start_line": lo + 1,
            "end_line": hi,
            "hits": hits,
            "lines": [
                {"lineno": lo + i + 1, "line": line}
                for i, line in enumerate(selected)
            ],
        }
    return None


def extract_package_sequence(history: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not history:
        return []

    rows = []
    for item in history["lines"]:
        line = item["line"]
        low = line.lower()
        if ".zip" not in low and "run_" not in low:
            continue
        if not any(t in low for t in EXACT_TERMS + SEMANTIC_TERMS):
            continue
        rows.append(item)
    return rows


def ast_inventory(path: Path) -> dict[str, Any] | None:
    text = safe_text(path)
    if text is None or path.suffix.lower() != ".py":
        return None
    try:
        tree = ast.parse(text)
    except Exception as exc:
        return {"parse_error": f"{type(exc).__name__}: {exc}"}

    imports = []
    functions = []
    classes = []
    calls = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.append(node.module)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(
                {
                    "name": node.name,
                    "lineno": node.lineno,
                    "args": [a.arg for a in node.args.args],
                }
            )
        elif isinstance(node, ast.ClassDef):
            classes.append({"name": node.name, "lineno": node.lineno})
        elif isinstance(node, ast.Call):
            func = node.func
            name = None
            if isinstance(func, ast.Name):
                name = func.id
            elif isinstance(func, ast.Attribute):
                parts = []
                cur = func
                while isinstance(cur, ast.Attribute):
                    parts.append(cur.attr)
                    cur = cur.value
                if isinstance(cur, ast.Name):
                    parts.append(cur.id)
                name = ".".join(reversed(parts))
            if name and any(
                token in name.lower()
                for token in ("variant", "ablation", "selection", "outcome", "replay", "walk")
            ):
                calls.append(
                    {
                        "name": name,
                        "lineno": getattr(node, "lineno", None),
                        "source": ast.get_source_segment(text, node),
                    }
                )

    return {
        "imports": sorted(set(imports)),
        "functions": functions,
        "classes": classes,
        "calls": calls[:100],
    }


def enrich_source_candidates(repo: Path, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in rows[:80]:
        p = repo / row["path"]
        enriched = dict(row)
        inv = ast_inventory(p)
        if inv is not None:
            enriched["ast"] = inv
        out.append(enriched)
    return out


def artifact_lineage(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        if not row["path"].startswith("artifacts/"):
            continue
        if row["score"] < 15:
            continue
        out.append(row)
    return out[:80]


def recycle_bin_search() -> list[dict[str, Any]]:
    # Best effort only; never errors the audit if Windows denies access.
    root = Path("C:/$Recycle.Bin")
    out = []
    if not root.exists():
        return out
    try:
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            low = path.name.lower()
            if any(t in low for t in EXACT_TERMS):
                out.append(
                    {
                        "path": str(path),
                        "size": path.stat().st_size,
                    }
                )
                if len(out) >= 100:
                    break
    except Exception:
        pass
    return out


def rank_likely_implementation_sources(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ranked = []
    for row in rows:
        if not row["path"].startswith(("src/", "tools/")):
            continue

        score = row["score"]
        low = row["path"].lower()

        if "backtesting" in low:
            score += 12
        if "variant" in low:
            score += 12
        if "ablation" in low:
            score += 12
        if "outcome" in low:
            score += 6
        if "selection" in low:
            score += 6

        rec = dict(row)
        rec["implementation_score"] = score
        ranked.append(rec)

    return sorted(ranked, key=lambda r: (-r["implementation_score"], r["path"]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    repo_rows = scan_repo_contents(repo)
    source_rows = enrich_source_candidates(repo, repo_rows)
    git_rows = git_grep_all(repo)
    history = history_window()
    sequence = extract_package_sequence(history)
    artifact_rows = artifact_lineage(repo_rows)
    recycle_hits = recycle_bin_search()
    likely = rank_likely_implementation_sources(source_rows)

    conclusion = (
        "BASELINE_IMPLEMENTATION_REFERENCES_RECOVERED"
        if likely or git_rows
        else "BASELINE_PACKAGE_IDENTITY_ONLY_NO_IMPLEMENTATION_REFERENCE_FOUND"
    )

    report = {
        "audit": "signalforge_stressed_stream_baseline_implementation_reconstruction_v1_0_101",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "baseline_identity": {
            "package": "signalforge_variant_f_stressed_stream_ablation_backtest_v1_0_0.zip",
            "runner": "run_variant_f_stressed_stream_ablation_backtest.ps1",
            "first_quote_enriched_package": "signalforge_variant_f_quote_enriched_stressed_preselection_ablation_v1_0_0.zip",
        },
        "powershell_history": history,
        "package_sequence_lines": sequence,
        "current_repo_content_hits": source_rows,
        "likely_implementation_sources": likely,
        "artifact_lineage_hits": artifact_rows,
        "git_exact_identifier_hits": git_rows,
        "recycle_bin_exact_name_hits": recycle_hits,
        "conclusion": conclusion,
        "next_action": (
            "Use the highest-ranked pre-quote implementation sources plus operator "
            "sequence to reconstruct the stressed-stream runner contract. If an exact "
            "source module is recovered, freeze it and its local import/config closure; "
            "then compare current code and rerun with repaired quote data only."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"stressed_stream_baseline_reconstruction_v1101_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    report_path = out_dir / "signalforge_stressed_stream_baseline_reconstruction_v1101.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    compact = {
        "baseline_identity": report["baseline_identity"],
        "package_sequence_lines": sequence,
        "top_likely_implementation_sources": [
            {
                "path": r["path"],
                "implementation_score": r["implementation_score"],
                "sha256": r.get("sha256"),
                "line_hits": r.get("line_hits", [])[:20],
                "ast": r.get("ast"),
            }
            for r in likely[:25]
        ],
        "git_exact_identifier_hits": git_rows[:100],
        "artifact_lineage_hits": [
            {
                "path": r["path"],
                "score": r["score"],
                "line_hits": r["line_hits"][:20],
            }
            for r in artifact_rows[:30]
        ],
        "recycle_bin_hits": recycle_hits,
    }
    compact_path = out_dir / "signalforge_stressed_stream_baseline_reconstruction_compact_v1101.json"
    compact_path.write_text(
        json.dumps(compact, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- stressed-stream baseline implementation reconstruction v1.0.101 ---")
    print(f"current repo content hits:      {len(repo_rows)}")
    print(f"likely implementation sources: {len(likely)}")
    print(f"artifact lineage hits:          {len(artifact_rows)}")
    print(f"Git exact identifier hits:      {len(git_rows)}")
    print(f"Recycle Bin exact-name hits:    {len(recycle_hits)}")
    print("mutation:                       none")
    print()

    print("--- exact operator package sequence ---")
    for item in sequence:
        print(f"{item['lineno']}: {item['line']}")
    print()

    print("--- top likely implementation sources ---")
    if likely:
        for row in likely[:30]:
            print(
                f"score={row['implementation_score']:>4} "
                f"path={row['path']} sha256={row.get('sha256')}"
            )
            for hit in row.get("line_hits", [])[:12]:
                print(
                    f"  {hit['lineno']}: {hit['line']}"
                )
            ast_info = row.get("ast")
            if ast_info and "parse_error" not in ast_info:
                print(
                    "  imports="
                    + ",".join(ast_info["imports"][:20])
                )
                print(
                    "  functions="
                    + ",".join(x["name"] for x in ast_info["functions"][:25])
                )
    else:
        print("NONE")
    print()

    print("--- Git exact baseline identifier hits ---")
    if git_rows:
        for row in git_rows[:100]:
            print(
                f"{row['commit']} {row['path']}:{row['lineno']} "
                f"[{row['term']}] {row['line']}"
            )
    else:
        print("NONE")
    print()

    print("--- surviving artifact lineage ---")
    if artifact_rows:
        for row in artifact_rows[:40]:
            print(f"score={row['score']:>4} path={row['path']}")
            for hit in row["line_hits"][:10]:
                print(f"  {hit['lineno']}: {hit['line']}")
    else:
        print("NONE")
    print()

    print("--- Recycle Bin exact-name recovery ---")
    if recycle_hits:
        for row in recycle_hits:
            print(f"{row['path']} size={row['size']}")
    else:
        print("NONE")
    print()

    print(f"conclusion: {conclusion}")
    print(f"compact report: {compact_path}")
    print(f"full report:    {report_path}")
    print(
        "next action: reconstruct the exact pre-quote runner dependency chain "
        "from the strongest source/artifact evidence recovered above."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
