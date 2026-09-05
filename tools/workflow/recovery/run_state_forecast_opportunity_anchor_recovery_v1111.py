from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
from collections import deque
from pathlib import Path
from typing import Any

VERSION = "1.0.111"

ANCHORS = {
    "state_v1511": [
        "v1.5.11",
        "v1511",
        "state v1.5.11",
        "feature history",
    ],
    "forecast_v148": [
        "v1.4.8",
        "v148",
        "forecast v1.4.8",
        "frozen v1.4.8",
    ],
    "opportunity_v1519": [
        "v1.5.19",
        "v1519",
        "opportunity v1.5.19",
        "installed v1.5.19",
    ],
    "integration_v1520a": [
        "v1.5.20a",
        "v1520a",
        "current opportunity shadow",
        "state -> forecast -> opportunity",
        "state → forecast → opportunity",
    ],
}

PREFERRED_NAME_TERMS = [
    "state",
    "forecast",
    "forecasting",
    "opportunity",
    "current_opportunity_shadow",
    "feature_history",
    "v1511",
    "v148",
    "v1519",
    "v1520a",
]

SOURCE_ROOTS = [
    "src",
    "tools",
    "config",
]

ARTIFACT_NAME_TERMS = [
    "current_opportunity_shadow",
    "opportunity_shadow",
    "forecast",
    "state",
]

HISTORY_CANDIDATES = [
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/PowerShell/PSReadLine/ConsoleHost_history.txt",
]

MAX_SOURCE_FILE_BYTES = 8_000_000
MAX_DEP_FILES = 140
MAX_DEP_DEPTH = 7


def sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def safe_text(path: Path, max_bytes: int = MAX_SOURCE_FILE_BYTES) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)


def source_candidates(repo: Path) -> list[dict[str, Any]]:
    rows = []
    seen = set()

    for root_name in SOURCE_ROOTS:
        root = repo / root_name
        if not root.exists():
            continue

        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".py", ".ps1", ".json", ".yaml", ".yml", ".toml"}:
                continue

            low_name = path.name.lower()
            name_hits = [t for t in PREFERRED_NAME_TERMS if t in low_name]

            text = safe_text(path)
            text_low = text.lower() if text is not None else ""

            anchor_hits = {}
            for anchor, terms in ANCHORS.items():
                hits = [t for t in terms if t in text_low or t in low_name]
                if hits:
                    anchor_hits[anchor] = hits

            if not name_hits and not anchor_hits:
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
                    "path": rel(repo, path),
                    "absolute_path": str(path),
                    "suffix": path.suffix.lower(),
                    "size": path.stat().st_size,
                    "sha256": sha256_file(path),
                    "name_hits": name_hits,
                    "anchor_hits": anchor_hits,
                }
            )

    return rows


def score_candidate(row: dict[str, Any], anchor: str) -> int:
    path = row["path"].lower()
    score = 0

    if anchor in row["anchor_hits"]:
        score += 60 + 5 * len(row["anchor_hits"][anchor])

    if row["suffix"] in {".py", ".ps1"}:
        score += 20

    if anchor == "state_v1511":
        if "state" in path:
            score += 20
        if "feature" in path and "history" in path:
            score += 15
    elif anchor == "forecast_v148":
        if "forecast" in path:
            score += 25
    elif anchor == "opportunity_v1519":
        if "opportunity" in path:
            score += 25
    elif anchor == "integration_v1520a":
        if "current_opportunity_shadow" in path:
            score += 40
        if "integration" in path:
            score += 15

    if "/recovery/" in path:
        score -= 20
    if "/audit/" in path or "audit" in path:
        score -= 8

    return score


def ranked_by_anchor(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out = {}
    for anchor in ANCHORS:
        scored = []
        for row in rows:
            score = score_candidate(row, anchor)
            if score <= 0:
                continue
            scored.append({**row, "score": score})
        out[anchor] = sorted(scored, key=lambda r: (-r["score"], r["path"]))[:40]
    return out


def history_hits() -> list[dict[str, Any]]:
    out = []
    search_terms = sorted(
        set(
            t.lower()
            for terms in ANCHORS.values()
            for t in terms
        )
    )

    for path in HISTORY_CANDIDATES:
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        hit_idxs = []
        for i, line in enumerate(lines):
            low = line.lower()
            if any(t in low for t in search_terms):
                hit_idxs.append(i)

        windows = []
        for idx in hit_idxs:
            lo = max(0, idx - 8)
            hi = min(len(lines), idx + 14)
            if windows and lo <= windows[-1][1]:
                windows[-1] = (windows[-1][0], max(windows[-1][1], hi))
            else:
                windows.append((lo, hi))

        for lo, hi in windows[:80]:
            out.append(
                {
                    "history_path": str(path),
                    "start_line": lo + 1,
                    "end_line": hi,
                    "lines": [
                        {"lineno": i + 1, "line": lines[i]}
                        for i in range(lo, hi)
                    ],
                }
            )

    return out


def artifact_refs(repo: Path) -> list[dict[str, Any]]:
    artifacts = repo / "artifacts"
    if not artifacts.exists():
        return []

    rows = []
    # Bounded: top-level directory names + shallow summary/manifest/lock files only.
    for d in artifacts.iterdir():
        if not d.is_dir():
            continue
        low = d.name.lower()
        if not any(t in low for t in ARTIFACT_NAME_TERMS):
            continue

        row = {
            "artifact_dir": rel(repo, d),
            "mtime_utc": dt.datetime.fromtimestamp(d.stat().st_mtime, tz=dt.timezone.utc).isoformat(),
            "files": [],
        }

        for path in d.iterdir():
            if not path.is_file():
                continue
            plow = path.name.lower()
            if not any(x in plow for x in ("summary", "detail", "manifest", "lock", "report")):
                continue
            row["files"].append(
                {
                    "path": rel(repo, path),
                    "size": path.stat().st_size,
                    "sha256": sha256_file(path),
                }
            )

        rows.append(row)

    return sorted(rows, key=lambda r: r["mtime_utc"], reverse=True)[:120]


def module_to_local_path(repo: Path, module: str) -> Path | None:
    parts = module.split(".")
    candidates = [
        repo / "src" / Path(*parts).with_suffix(".py"),
        repo / Path(*parts).with_suffix(".py"),
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def resolve_python_imports(repo: Path, path: Path) -> list[Path]:
    text = safe_text(path)
    if text is None:
        return []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []

    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                modules.add(node.module)

    out = []
    seen = set()
    for module in modules:
        p = module_to_local_path(repo, module)
        if p is None:
            continue
        try:
            k = str(p.resolve())
        except Exception:
            k = str(p)
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out


PS_FILE_RE = re.compile(
    r'(?i)([A-Za-z0-9_./\\\-]+?\.(?:py|ps1|json|yaml|yml|toml))'
)


def resolve_powershell_refs(repo: Path, path: Path) -> list[Path]:
    text = safe_text(path)
    if text is None:
        return []
    out = []
    seen = set()
    for m in PS_FILE_RE.finditer(text):
        raw = m.group(1).replace("\\", "/")
        p = (repo / raw).resolve() if not re.match(r"^[A-Za-z]:", raw) else Path(raw)
        if not p.is_file():
            continue
        try:
            k = str(p.resolve())
        except Exception:
            k = str(p)
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out


def dependency_closure(repo: Path, seeds: list[Path]) -> dict[str, Any]:
    queue = deque((p, 0, None) for p in seeds if p.is_file())
    visited = {}
    edges = []
    unresolved = []

    while queue and len(visited) < MAX_DEP_FILES:
        path, depth, parent = queue.popleft()

        try:
            key = str(path.resolve())
        except Exception:
            key = str(path)

        if key in visited:
            if parent:
                edges.append({"from": parent, "to": rel(repo, path)})
            continue

        rec = {
            "path": rel(repo, path),
            "absolute_path": str(path),
            "depth": depth,
            "suffix": path.suffix.lower(),
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        visited[key] = rec

        if parent:
            edges.append({"from": parent, "to": rec["path"]})

        if depth >= MAX_DEP_DEPTH:
            continue

        deps = []
        if path.suffix.lower() == ".py":
            deps.extend(resolve_python_imports(repo, path))
        elif path.suffix.lower() == ".ps1":
            deps.extend(resolve_powershell_refs(repo, path))

        for dep in deps:
            queue.append((dep, depth + 1, rec["path"]))

    return {
        "files": sorted(visited.values(), key=lambda r: (r["depth"], r["path"])),
        "edges": edges,
        "unresolved": unresolved,
        "truncated": bool(queue),
        "max_files": MAX_DEP_FILES,
        "max_depth": MAX_DEP_DEPTH,
    }


def git_state(repo: Path) -> dict[str, Any]:
    def run(args):
        try:
            p = subprocess.run(
                args,
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            return p.returncode, p.stdout.strip(), p.stderr.strip()
        except Exception as exc:
            return -1, "", f"{type(exc).__name__}:{exc}"

    rc1, head, err1 = run(["git", "rev-parse", "HEAD"])
    rc2, branch, err2 = run(["git", "branch", "--show-current"])
    rc3, status, err3 = run(["git", "status", "--porcelain"])

    return {
        "head": head if rc1 == 0 else None,
        "branch": branch if rc2 == 0 else None,
        "dirty": bool(status) if rc3 == 0 else None,
        "status_porcelain": status.splitlines()[:200] if rc3 == 0 else [],
        "errors": [e for e in (err1, err2, err3) if e],
    }


def choose_seeds(repo: Path, ranked: dict[str, list[dict[str, Any]]]) -> dict[str, list[Path]]:
    out = {}
    for anchor, rows in ranked.items():
        chosen = []
        for row in rows:
            if row["suffix"] not in {".py", ".ps1"}:
                continue
            p = Path(row["absolute_path"])
            chosen.append(p)
            if len(chosen) >= 4:
                break
        out[anchor] = chosen
    return out


def anchor_status(ranked, seeds):
    out = {}
    for anchor in ANCHORS:
        rs = ranked.get(anchor, [])
        ss = seeds.get(anchor, [])
        if ss:
            state = "SOURCE_CANDIDATES_RECOVERED"
        elif rs:
            state = "METADATA_ONLY"
        else:
            state = "NOT_FOUND"
        out[anchor] = {
            "status": state,
            "top_candidate": rs[0]["path"] if rs else None,
            "top_score": rs[0]["score"] if rs else None,
            "seed_count": len(ss),
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    candidates = source_candidates(repo)
    ranked = ranked_by_anchor(candidates)
    history = history_hits()
    artifacts = artifact_refs(repo)
    seeds = choose_seeds(repo, ranked)

    per_anchor_closure = {}
    for anchor, paths in seeds.items():
        per_anchor_closure[anchor] = dependency_closure(repo, paths)

    statuses = anchor_status(ranked, seeds)
    git = git_state(repo)

    all_ready = all(
        statuses[a]["status"] == "SOURCE_CANDIDATES_RECOVERED"
        for a in ANCHORS
    )

    conclusion = (
        "STATE_FORECAST_OPPORTUNITY_ANCHOR_SOURCE_SURFACE_RECOVERED"
        if all_ready
        else "STATE_FORECAST_OPPORTUNITY_ANCHOR_HAS_GAPS"
    )

    report = {
        "audit": "signalforge_state_forecast_opportunity_anchor_recovery_v1_0_111",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "architectural_anchor": [
            "State v1.5.11",
            "Forecast v1.4.8",
            "Opportunity v1.5.19",
            "current State -> Forecast -> Opportunity integration v1.5.20a",
        ],
        "explicitly_out_of_scope": [
            "strategy-family eligibility redesign",
            "Construction enumeration",
            "Variant F",
            "Stage 22-24 portfolio replay",
            "quote outcome replay",
            "backtest performance",
        ],
        "candidate_sources": candidates,
        "ranked_candidates_by_anchor": ranked,
        "selected_seed_sources": {
            k: [rel(repo, p) for p in v]
            for k, v in seeds.items()
        },
        "dependency_closure_by_anchor": per_anchor_closure,
        "powershell_history_context": history,
        "artifact_references": artifacts,
        "anchor_status": statuses,
        "git_state": git,
        "conclusion": conclusion,
        "next_action": (
            "Lock the exact preserved State/Forecast/Opportunity constructors and "
            "dependencies. Then define a new Opportunity -> Structure Search Request "
            "contract without reintroducing strategy-family eligibility as a hard gate."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"state_forecast_opportunity_anchor_v1111_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    report_path = out_dir / "signalforge_state_forecast_opportunity_anchor_recovery_v1111.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    lock = {
        "lock_candidate": "state_forecast_opportunity_architectural_anchor_v1",
        "created_utc": report["created_utc"],
        "architectural_anchor": report["architectural_anchor"],
        "anchor_status": statuses,
        "selected_seed_sources": report["selected_seed_sources"],
        "dependency_files_by_anchor": {
            k: [
                {
                    "path": r["path"],
                    "sha256": r["sha256"],
                    "depth": r["depth"],
                }
                for r in closure["files"]
            ]
            for k, closure in per_anchor_closure.items()
        },
        "git_state": git,
        "policy": {
            "preserve": [
                "State v1.5.11 semantics",
                "Forecast v1.4.8 semantics",
                "Opportunity v1.5.19 semantics",
                "v1.5.20a integration semantics",
            ],
            "do_not_promote": [
                "Stage04 feature-native eligibility v1.0.65",
                "Stage05 current Construction reconstruction",
                "Variant F / Stage22-24 recovery branch",
            ],
            "next_boundary": "Opportunity -> Structure Search Request -> Construction/Search",
        },
    }

    lock_path = out_dir / "signalforge_state_forecast_opportunity_anchor_lock_candidate_v1111.json"
    lock_path.write_text(
        json.dumps(lock, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- State -> Forecast -> Opportunity anchor recovery v1.0.111 ---")
    print(f"source candidates:          {len(candidates)}")
    print(f"history context blocks:     {len(history)}")
    print(f"artifact references:        {len(artifacts)}")
    print("mutation:                   none")
    print()

    print("--- anchor status ---")
    for anchor, rec in statuses.items():
        print(
            f"{anchor:22} {rec['status']:28} "
            f"seeds={rec['seed_count']} "
            f"top={rec['top_candidate']}"
        )
    print()

    print("--- top source candidates ---")
    for anchor in ANCHORS:
        print(f"[{anchor}]")
        rows = ranked.get(anchor, [])
        if not rows:
            print("  NONE")
        else:
            for row in rows[:12]:
                print(
                    f"  score={row['score']:>3} {row['path']} "
                    f"sha256={row['sha256']}"
                )
        print()

    print("--- dependency closure compact ---")
    for anchor, closure in per_anchor_closure.items():
        print(
            f"{anchor}: files={len(closure['files'])} "
            f"edges={len(closure['edges'])} "
            f"truncated={closure['truncated']}"
        )
        for row in closure["files"][:20]:
            print(
                f"  d={row['depth']} {row['path']} sha256={row['sha256']}"
            )
    print()

    print("--- relevant PowerShell history ---")
    printed = 0
    for block in history:
        useful = []
        for item in block["lines"]:
            low = item["line"].lower()
            if any(
                t.lower() in low
                for terms in ANCHORS.values()
                for t in terms
            ):
                useful.append(item)
        if useful:
            print(
                f"{block['history_path']} "
                f"lines {block['start_line']}-{block['end_line']}"
            )
            for item in useful:
                print(f"  {item['lineno']}: {item['line']}")
            printed += 1
            if printed >= 25:
                break
    if printed == 0:
        print("NONE")
    print()

    print("--- newest matching artifact references ---")
    if artifacts:
        for row in artifacts[:30]:
            print(f"{row['artifact_dir']} mtime={row['mtime_utc']}")
            for f in row["files"][:8]:
                print(f"  {f['path']} sha256={f['sha256']}")
    else:
        print("NONE")
    print()

    print("--- git state ---")
    print(f"HEAD:   {git['head']}")
    print(f"branch: {git['branch']}")
    print(f"dirty:  {git['dirty']}")
    print()

    print(f"conclusion: {conclusion}")
    print(f"lock candidate: {lock_path}")
    print(f"full report:    {report_path}")
    print(
        "next action: lock the preserved upstream chain, then define the new "
        "Opportunity -> Structure Search Request contract."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
