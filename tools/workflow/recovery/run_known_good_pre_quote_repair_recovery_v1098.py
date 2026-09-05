from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import os
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


VERSION = "1.0.98"

# We are looking for the system immediately before quote-gap remediation.
TARGET_TERMS = {
    "high": [
        "1952",
        "1,952",
        "incomplete",
        "variant_f",
        "variant f",
        "current_stream_native_control_replay",
        "stressed_stream_ablation",
        "prespecified_walk_forward_ablation",
        "paper_candidate",
        "paper candidate",
        "selected_winner",
        "bounded_observed_outcome",
    ],
    "quote_repair": [
        "quote repair",
        "quote_repair",
        "quote enriched",
        "quote_enriched",
        "quote enrichment",
        "quote_enrichment",
        "recovered quote",
        "recovered_quote",
        "held contract retention",
        "held_contract_retention",
        "observability resolution",
        "outcome observability",
    ],
    "rebuild_drift": [
        "b4",
        "r5",
        "rebuild",
        "reconciliation",
        "construction semantic",
        "stage04",
        "stage 04",
        "stage05",
        "stage 05",
    ],
}

PREFERRED_ARTIFACT_NAME_FRAGMENTS = [
    "promoted_variant_f_current_stream_native_control_replay",
    "promoted_variant_f_prespecified_walk_forward_ablation_freeze",
    "promoted_variant_f_stressed_stream_ablation_backtest",
    "promoted_variant_f_paper_candidate_readiness_gap_audit",
    "grouped_selected_winner_bounded_observed_outcome_portfolio_replay",
    "selected_winner",
]

SOURCE_PATH_KEYS = {
    "source_path",
    "source",
    "runner",
    "runner_path",
    "script",
    "script_path",
    "entrypoint",
    "entry_point",
    "backtest_script",
    "workflow_script",
    "module",
    "source_file",
    "source_files",
    "paths",
}

GIT_KEYS = {
    "git_commit",
    "git_sha",
    "commit",
    "commit_sha",
    "source_commit",
    "repository_commit",
    "head_commit",
    "git_head",
}

READY_KEYS = {
    "is_ready",
    "ready",
    "accepted",
    "is_accepted",
    "promotion_ready",
    "paper_candidate_ready",
}

DATE_MIN = dt.datetime(2026, 7, 20, tzinfo=dt.timezone.utc)
DATE_MAX = dt.datetime(2026, 8, 10, tzinfo=dt.timezone.utc)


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


def safe_read_text(path: Path, max_bytes: int = 12_000_000) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def parse_timestamp_from_name(name: str) -> dt.datetime | None:
    patterns = [
        r"(20\d{6}T\d{6}Z)",
        r"(20\d{6}T\d{6})",
        r"(20\d{6}_\d{6})",
        r"(20\d{6})",
    ]
    for pattern in patterns:
        m = re.search(pattern, name)
        if not m:
            continue
        text = m.group(1)
        for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%dT%H%M%S", "%Y%m%d_%H%M%S", "%Y%m%d"):
            try:
                return dt.datetime.strptime(text, fmt).replace(tzinfo=dt.timezone.utc)
            except ValueError:
                pass
    return None


def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)


def walk_values(obj: Any, path: tuple[str, ...] = ()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            kp = path + (str(k),)
            yield kp, v
            yield from walk_values(v, kp)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            kp = path + (str(i),)
            yield kp, v
            yield from walk_values(v, kp)


def extract_metadata(obj: Any) -> dict[str, Any]:
    meta = {
        "git_values": [],
        "source_values": [],
        "ready_values": [],
        "row_counts": [],
        "blockers": [],
        "artifact_types": [],
        "decision_dates": [],
    }
    if not isinstance(obj, (dict, list)):
        return meta

    for kp, value in walk_values(obj):
        key = kp[-1].lower() if kp else ""
        if key in GIT_KEYS and isinstance(value, (str, int)):
            meta["git_values"].append({"path": ".".join(kp), "value": str(value)})
        if key in SOURCE_PATH_KEYS:
            if isinstance(value, str):
                meta["source_values"].append({"path": ".".join(kp), "value": value})
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, str):
                        meta["source_values"].append({"path": ".".join(kp), "value": item})
            elif isinstance(value, dict):
                for v in value.values():
                    if isinstance(v, str):
                        meta["source_values"].append({"path": ".".join(kp), "value": v})

        if key in READY_KEYS and isinstance(value, (bool, str, int)):
            meta["ready_values"].append({"path": ".".join(kp), "value": value})

        if any(token in key for token in ("row_count", "trade_count", "candidate_count", "winner_count", "structure_count")):
            if isinstance(value, (int, float)):
                meta["row_counts"].append({"path": ".".join(kp), "value": value})

        if "blocker" in key:
            if isinstance(value, str):
                meta["blockers"].append(value)
            elif isinstance(value, list):
                meta["blockers"].extend(str(x) for x in value)

        if key in {"artifact_type", "adapter_type", "contract"} and isinstance(value, str):
            meta["artifact_types"].append({"path": ".".join(kp), "value": value})

        if key in {"decision_date", "run_date", "start_date", "end_date"} and isinstance(value, str):
            meta["decision_dates"].append({"path": ".".join(kp), "value": value})

    return meta


def artifact_score(path: Path, text: str, meta: dict[str, Any]) -> tuple[int, list[str], str]:
    low = (path.as_posix() + "\n" + text[:2_000_000]).lower()
    score = 0
    reasons = []

    for frag in PREFERRED_ARTIFACT_NAME_FRAGMENTS:
        if frag in path.name.lower() or frag in path.as_posix().lower():
            score += 25
            reasons.append(f"name:{frag}")

    for term in TARGET_TERMS["high"]:
        if term.lower() in low:
            score += 4
            reasons.append(f"term:{term}")

    quote_hits = sum(1 for term in TARGET_TERMS["quote_repair"] if term.lower() in low)
    rebuild_hits = sum(1 for term in TARGET_TERMS["rebuild_drift"] if term.lower() in low)

    # Prefer the last system before quote repair. Quote-repair artifacts are evidence
    # of the boundary, not baseline candidates.
    if quote_hits:
        score -= 10 * quote_hits
        reasons.append(f"quote_repair_hits:{quote_hits}")
    if rebuild_hits:
        score -= 3 * rebuild_hits
        reasons.append(f"rebuild_hits:{rebuild_hits}")

    ready_true = any(
        rv["value"] is True or str(rv["value"]).lower() in {"true", "ready", "accepted", "yes", "1"}
        for rv in meta["ready_values"]
    )
    if ready_true:
        score += 10
        reasons.append("ready:true")

    blockers = [b for b in meta["blockers"] if str(b).strip()]
    if blockers:
        score -= min(10, len(blockers) * 2)
        reasons.append(f"blockers:{len(blockers)}")

    ts = parse_timestamp_from_name(path.as_posix())
    phase = "unknown"
    if ts:
        if ts < dt.datetime(2026, 7, 27, tzinfo=dt.timezone.utc):
            score += 8
            reasons.append("pre_quote_repair_window")
            phase = "pre_quote_repair"
        elif ts <= DATE_MAX:
            phase = "quote_repair_or_drift_window"
        else:
            phase = "post_repair"

    # Strong signal: the incomplete count itself.
    if re.search(r"\b1[,]?952\b", low):
        score += 30
        reasons.append("exact_1952_reference")

    # Artifacts from current Stage04/05 construction work are diagnostic, not baseline.
    if "historical_acquisition_surface_current_cardinality" in low or "construction_preflight" in low:
        score -= 40
        reasons.append("current_diagnostic_branch")

    return score, reasons, phase


def scan_artifacts(repo: Path) -> list[dict[str, Any]]:
    root = repo / "artifacts"
    rows = []
    if not root.exists():
        return rows

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".json", ".txt", ".md", ".csv"}:
            continue

        text = safe_read_text(path)
        if text is None:
            continue
        low = text.lower()
        p_low = path.as_posix().lower()

        if not (
            any(term.lower() in low or term.lower() in p_low for term in TARGET_TERMS["high"])
            or any(frag in p_low for frag in PREFERRED_ARTIFACT_NAME_FRAGMENTS)
        ):
            continue

        obj = None
        if path.suffix.lower() == ".json":
            try:
                obj = json.loads(text)
            except Exception:
                pass
        meta = extract_metadata(obj) if obj is not None else {
            "git_values": [], "source_values": [], "ready_values": [],
            "row_counts": [], "blockers": [], "artifact_types": [],
            "decision_dates": []
        }
        score, reasons, phase = artifact_score(path, text, meta)
        rows.append(
            {
                "path": rel(repo, path),
                "name": path.name,
                "timestamp_from_path": (
                    parse_timestamp_from_name(path.as_posix()).isoformat()
                    if parse_timestamp_from_name(path.as_posix()) else None
                ),
                "phase": phase,
                "score": score,
                "reasons": reasons,
                "metadata": meta,
                "text_hits": {
                    "high": [t for t in TARGET_TERMS["high"] if t.lower() in (low + p_low)],
                    "quote_repair": [t for t in TARGET_TERMS["quote_repair"] if t.lower() in (low + p_low)],
                    "rebuild_drift": [t for t in TARGET_TERMS["rebuild_drift"] if t.lower() in (low + p_low)],
                },
            }
        )

    return sorted(rows, key=lambda r: (-r["score"], r["path"]))


def git_commits(repo: Path) -> list[dict[str, Any]]:
    out = run_git(
        repo,
        [
            "log",
            "--all",
            "--since=2026-07-20",
            "--until=2026-08-10 23:59:59",
            "--date=iso-strict",
            "--format=%H%x09%ad%x09%s",
        ],
        timeout=30,
    )
    if not out:
        return []

    rows = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        sha, date_text, subject = parts
        low = subject.lower()
        score = 0
        reasons = []

        for term in (
            "variant f",
            "variant_f",
            "backtest",
            "ablation",
            "paper candidate",
            "selection",
            "outcome",
            "quote",
            "repair",
            "replay",
        ):
            if term in low:
                score += 4
                reasons.append(term)

        if any(x in low for x in ("quote", "repair", "rebuild", "r5", "b4")):
            score -= 3

        rows.append(
            {
                "commit": sha,
                "date": date_text,
                "subject": subject,
                "score": score,
                "reasons": reasons,
            }
        )
    return sorted(rows, key=lambda r: (-r["score"], r["date"]))


def resolve_git_for_artifact(repo: Path, artifact: dict[str, Any]) -> list[dict[str, Any]]:
    results = []
    candidates = []
    for rec in artifact["metadata"]["git_values"]:
        v = rec["value"].strip()
        if re.fullmatch(r"[0-9a-fA-F]{7,40}", v):
            candidates.append(v)

    for sha in candidates:
        meta = run_git(repo, ["show", "-s", "--format=%H%n%ci%n%s%n%P", sha], timeout=15)
        if not meta:
            continue
        lines = meta.splitlines()
        results.append(
            {
                "commit": lines[0] if lines else sha,
                "date": lines[1] if len(lines) > 1 else None,
                "subject": lines[2] if len(lines) > 2 else None,
                "parents": lines[3].split() if len(lines) > 3 else [],
            }
        )
    return results


def normalize_source_candidate(repo: Path, value: str) -> dict[str, Any] | None:
    text = value.strip()
    if not text:
        return None

    # Extract repository-relative source-looking substring.
    text2 = text.replace("\\", "/")
    m = re.search(r"((?:src|tools|config|legacy)/[^,\s\"']+\.(?:py|ps1|json|yaml|yml|toml))", text2)
    if m:
        rel_text = m.group(1)
    else:
        if not any(ext in text2.lower() for ext in (".py", ".ps1", ".json", ".yaml", ".yml", ".toml")):
            return None
        rel_text = text2

    p = Path(rel_text)
    exists = (repo / p).exists() if not p.is_absolute() else p.exists()
    return {
        "raw": value,
        "normalized": rel_text,
        "exists_current": exists,
    }


def source_candidates(repo: Path, artifact: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    seen = set()
    for rec in artifact["metadata"]["source_values"]:
        value = rec["value"]
        cand = normalize_source_candidate(repo, value)
        if cand is None:
            continue
        key = cand["normalized"]
        if key in seen:
            continue
        seen.add(key)
        cand["metadata_path"] = rec["path"]
        out.append(cand)
    return out


def find_artifact_root(repo: Path, artifact_path: str) -> Path | None:
    p = repo / artifact_path
    if not p.exists():
        return None
    cur = p.parent
    artifacts_root = (repo / "artifacts").resolve()
    while cur.resolve() != artifacts_root and cur.parent != cur:
        # Root artifact dir commonly has timestamp/version in the directory name.
        if parse_timestamp_from_name(cur.name):
            return cur
        cur = cur.parent
    return p.parent


def collect_runner_files(root: Path | None) -> list[str]:
    if root is None or not root.exists():
        return []
    rows = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        low = p.name.lower()
        if p.suffix.lower() in {".ps1", ".py", ".bat", ".cmd"} and any(
            token in low for token in ("run", "replay", "backtest", "ablation", "variant", "select")
        ):
            rows.append(str(p))
    return sorted(rows)


def historical_source_at_commit(repo: Path, commit: str, path: str) -> dict[str, Any]:
    out = run_git(repo, ["show", f"{commit}:{path}"], timeout=20)
    if out is None:
        return {"path": path, "exists_at_commit": False}
    sha = __import__("hashlib").sha256(out.encode("utf-8")).hexdigest()
    return {
        "path": path,
        "exists_at_commit": True,
        "sha256": sha,
        "line_count": len(out.splitlines()),
    }


def source_dependency_closure(repo: Path, commit: str, seed_paths: list[str]) -> dict[str, Any]:
    """
    Lightweight static local import closure at a historical commit.
    Only follows signalforge/src and explicit tools references.
    """
    visited = set()
    edges = []
    unresolved = []
    queue = [p for p in seed_paths if p.endswith(".py")]

    while queue and len(visited) < 250:
        path = queue.pop(0)
        if path in visited:
            continue
        visited.add(path)

        source = run_git(repo, ["show", f"{commit}:{path}"], timeout=20)
        if source is None:
            unresolved.append({"from": path, "reference": path, "reason": "missing_at_commit"})
            continue

        try:
            tree = ast.parse(source)
        except Exception:
            continue

        refs = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                mod = node.module
                if mod.startswith("signalforge."):
                    relp = "src/" + mod.replace(".", "/") + ".py"
                    refs.add(relp)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    mod = alias.name
                    if mod.startswith("signalforge."):
                        relp = "src/" + mod.replace(".", "/") + ".py"
                        refs.add(relp)

        for ref in sorted(refs):
            exists = run_git(repo, ["cat-file", "-e", f"{commit}:{ref}"], timeout=10)
            ok = exists is not None
            edges.append({"from": path, "to": ref, "exists_at_commit": ok})
            if ok and ref not in visited:
                queue.append(ref)
            elif not ok:
                unresolved.append({"from": path, "reference": ref, "reason": "missing_at_commit"})

    files = []
    for path in sorted(visited):
        meta = historical_source_at_commit(repo, commit, path)
        if meta.get("exists_at_commit"):
            files.append(meta)

    return {
        "seed_paths": seed_paths,
        "file_count": len(files),
        "files": files,
        "edges": edges,
        "unresolved": unresolved,
    }


def infer_boundary(artifacts: list[dict[str, Any]]) -> dict[str, Any]:
    pre = [a for a in artifacts if a["phase"] == "pre_quote_repair"]
    quote = [a for a in artifacts if a["text_hits"]["quote_repair"]]
    return {
        "top_pre_quote_candidates": pre[:15],
        "top_quote_repair_boundary_evidence": quote[:15],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    if run_git(repo, ["rev-parse", "--is-inside-work-tree"]) is None:
        raise RuntimeError(f"not a Git repository: {repo}")

    artifacts = scan_artifacts(repo)
    commits = git_commits(repo)
    boundary = infer_boundary(artifacts)

    # Enrich top artifact candidates with Git and runner/source evidence.
    enriched = []
    for artifact in artifacts[:25]:
        git_meta = resolve_git_for_artifact(repo, artifact)
        sources = source_candidates(repo, artifact)
        root = find_artifact_root(repo, artifact["path"])
        runners = collect_runner_files(root)

        enriched.append(
            {
                **artifact,
                "git_metadata": git_meta,
                "source_candidates": sources,
                "artifact_root": rel(repo, root) if root else None,
                "runner_files_inside_artifact_root": [
                    rel(repo, Path(r)) for r in runners
                ],
            }
        )

    # Select likely baseline.
    baseline = None
    for art in enriched:
        if art["score"] <= 0:
            continue
        if art["text_hits"]["quote_repair"]:
            continue
        if art["phase"] == "post_repair":
            continue
        baseline = art
        break

    baseline_commit = None
    baseline_seed_sources = []
    if baseline:
        if baseline["git_metadata"]:
            baseline_commit = baseline["git_metadata"][0]["commit"]

        baseline_seed_sources = [
            x["normalized"] for x in baseline["source_candidates"]
            if x["normalized"].startswith(("src/", "tools/"))
        ]

    # If baseline metadata lacks commit, identify nearest commit by timestamp.
    nearest_commits = []
    if baseline and not baseline_commit and baseline["timestamp_from_path"]:
        ts = dt.datetime.fromisoformat(baseline["timestamp_from_path"].replace("Z", "+00:00"))
        log = run_git(
            repo,
            [
                "log",
                "--all",
                f"--before={ts.isoformat()}",
                "-n",
                "10",
                "--format=%H%x09%ci%x09%s",
            ],
            timeout=20,
        )
        if log:
            for line in log.splitlines():
                p = line.split("\t", 2)
                if len(p) == 3:
                    nearest_commits.append(
                        {"commit": p[0], "date": p[1], "subject": p[2]}
                    )
            if nearest_commits:
                baseline_commit = nearest_commits[0]["commit"]

    closure = None
    if baseline_commit and baseline_seed_sources:
        closure = source_dependency_closure(
            repo,
            baseline_commit,
            baseline_seed_sources[:20],
        )

    current_head = run_git(repo, ["rev-parse", "HEAD"])
    current_branch = run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"])
    dirty = run_git(repo, ["status", "--porcelain"])

    report = {
        "audit": "signalforge_known_good_pre_quote_repair_system_recovery_audit_v1_0_98",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "objective": (
            "Recover the last known-good pre-quote-repair trading/backtest system, "
            "preserve its code/config semantics, and later rerun it with repaired quote data only."
        ),
        "current_git": {
            "head": (current_head or "").strip() or None,
            "branch": (current_branch or "").strip() or None,
            "dirty": bool((dirty or "").strip()),
            "dirty_entries": (dirty or "").splitlines(),
        },
        "artifact_candidate_count": len(artifacts),
        "artifact_candidates": enriched,
        "boundary": boundary,
        "git_commits_20260720_20260810": commits,
        "recommended_baseline_artifact": baseline,
        "recommended_baseline_commit": baseline_commit,
        "nearest_pre_artifact_commits_if_metadata_missing": nearest_commits,
        "baseline_source_dependency_closure": closure,
        "conclusion": (
            "KNOWN_GOOD_BASELINE_CANDIDATE_RECOVERED"
            if baseline
            else "NO_BASELINE_CANDIDATE_AUTOMATICALLY_RECOVERED"
        ),
        "next_action": (
            "Freeze the recovered baseline commit and implementation closure; "
            "compare it to current source/config; restore baseline logic only while "
            "retaining repaired quote/canonical data. Then rerun the original entrypoint "
            "and require upstream parity before interpreting newly completed outcomes."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"known_good_pre_quote_repair_recovery_v1098_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    report_path = out_dir / "signalforge_known_good_pre_quote_repair_recovery_v1098.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")

    # Compact baseline manifest for easy follow-up.
    manifest = {
        "artifact": baseline["path"] if baseline else None,
        "artifact_root": baseline["artifact_root"] if baseline else None,
        "artifact_score": baseline["score"] if baseline else None,
        "artifact_reasons": baseline["reasons"] if baseline else None,
        "git_commit": baseline_commit,
        "source_candidates": baseline_seed_sources,
        "runner_files_inside_artifact_root": (
            baseline["runner_files_inside_artifact_root"] if baseline else []
        ),
        "dependency_file_count": closure["file_count"] if closure else None,
        "dependency_files": [f["path"] for f in closure["files"]] if closure else [],
        "recovery_policy": {
            "restore_logic": True,
            "restore_historical_data": False,
            "preserve_repaired_quote_data": True,
            "allow_semantic_rebuild": False,
            "require_upstream_parity_before_performance_interpretation": True,
        },
    }
    manifest_path = out_dir / "signalforge_known_good_baseline_candidate_v1098.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")

    print("--- known-good pre-quote-repair system recovery audit v1.0.98 ---")
    print(f"artifact candidates found:     {len(artifacts)}")
    print(f"Git commits in search window:  {len(commits)}")
    print(f"current HEAD:                  {(current_head or '').strip()}")
    print(f"current branch:                {(current_branch or '').strip()}")
    print(f"current worktree dirty:        {bool((dirty or '').strip())}")
    print("mutation:                      none")
    print()

    print("--- top baseline candidates ---")
    for idx, art in enumerate(enriched[:15], start=1):
        print(
            f"{idx:>2}. score={art['score']:>4} phase={art['phase']:<28} "
            f"path={art['path']}"
        )
        print(f"    reasons={','.join(art['reasons'][:12])}")
        if art["git_metadata"]:
            for gm in art["git_metadata"][:2]:
                print(
                    f"    git={gm['commit']} | {gm['date']} | {gm['subject']}"
                )
        if art["source_candidates"]:
            print("    sources:")
            for src in art["source_candidates"][:8]:
                print(
                    f"      {src['normalized']} current_exists={src['exists_current']}"
                )
    print()

    print("--- quote-repair boundary evidence ---")
    for art in boundary["top_quote_repair_boundary_evidence"][:12]:
        print(
            f"score={art['score']:>4} phase={art['phase']:<28} path={art['path']}"
        )
        print(
            "    quote_terms="
            + ",".join(art["text_hits"]["quote_repair"][:8])
        )
    print()

    print("--- recommended known-good baseline ---")
    if baseline:
        print(f"artifact:       {baseline['path']}")
        print(f"artifact root:  {baseline['artifact_root']}")
        print(f"score:          {baseline['score']}")
        print(f"phase:          {baseline['phase']}")
        print(f"reasons:        {','.join(baseline['reasons'])}")
        print(f"commit:         {baseline_commit}")
        print("source candidates:")
        if baseline_seed_sources:
            for path in baseline_seed_sources:
                print(f"  {path}")
        else:
            print("  NONE RECORDED IN ARTIFACT METADATA")
        print("runner files inside artifact root:")
        if baseline["runner_files_inside_artifact_root"]:
            for path in baseline["runner_files_inside_artifact_root"]:
                print(f"  {path}")
        else:
            print("  NONE")
    else:
        print("NONE")
    print()

    print("--- recovered baseline dependency closure ---")
    if closure:
        print(f"files:          {closure['file_count']}")
        print(f"edges:          {len(closure['edges'])}")
        print(f"unresolved:     {len(closure['unresolved'])}")
        for f in closure["files"][:80]:
            print(f"  {f['path']} sha256={f['sha256']}")
    else:
        print("NOT YET RESOLVED")
    print()

    print("--- candidate Git commits around baseline window ---")
    for row in commits[:30]:
        print(
            f"score={row['score']:>3} {row['date']} {row['commit']} {row['subject']}"
        )
    print()

    print(f"conclusion: {report['conclusion']}")
    print(f"baseline manifest: {manifest_path}")
    print(f"full report:       {report_path}")
    print(
        "next action: inspect the recommended baseline and its exact runner/source "
        "chain. Then freeze that code/config and replay it with repaired quote data only."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
