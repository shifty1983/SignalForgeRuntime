from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.109"
STAGING = Path(os.environ.get("LOCALAPPDATA", "")) / "SignalForgeBacktestStaging"

PRE_DIRS = [
    "vflockedstresscapital105_20260731T002937Z",
    "vflockedstresscapital106_20260731T004026Z",
    "vfsc107_20260731T004820Z",
]

# Search only tightly adjacent continuation surfaces after the July 31 stressed run.
POST_PREFIXES = [
    "vfscont",
    "vfsfull",
    "vfquote",
    "vfstress",
]

STAGE22_TERMS = [
    "native_winner_retention",
    "winner_retention",
    "selected_strategy_outcome",
    "selected_strategy_outcomes",
    "selector",
    "selection",
    "prespecified",
    "walk_forward",
    "ablation",
    "expectancy",
]

OUTCOME_TERMS = [
    "quote_enriched",
    "quote-enriched",
    "stressed_preselection",
    "stressed_stream",
    "stressed producer",
    "prior stressed producer",
    "quote outcome",
    "quote_outcome",
    "controlled outcome",
    "controlled_outcome",
    "cost_basis",
    "cost basis",
    "selected-leg",
    "selected_leg",
    "legacy-midpoint",
    "legacy_midpoint",
    "option-rows",
    "option_rows",
]

MODULE_RE = re.compile(r"\bpython(?:\.exe)?\s+-m\s+([A-Za-z0-9_\.]+)", re.I)

TEXT_SUFFIXES = {".json", ".jsonl", ".log", ".txt", ".md", ".ps1", ".py", ".csv"}


def safe_text(path: Path, max_bytes=20_000_000):
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def sha256_file(path: Path):
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def rel(base: Path, path: Path):
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except Exception:
        return str(path)


def walk_json(obj, path=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            kp = path + (str(k),)
            yield kp, v
            yield from walk_json(v, kp)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            kp = path + (str(i),)
            yield kp, v
            yield from walk_json(v, kp)


def pre_dirs():
    return [STAGING / name for name in PRE_DIRS if (STAGING / name).is_dir()]


def post_dirs():
    if not STAGING.is_dir():
        return []
    rows = []
    for p in STAGING.iterdir():
        if not p.is_dir():
            continue
        low = p.name.lower()
        if any(low.startswith(prefix) for prefix in POST_PREFIXES):
            rows.append(p)
    return sorted(rows, key=lambda p: p.name)


def scan_lines(run_dir: Path, terms: list[str], limit=3000):
    rows = []
    for path in run_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = safe_text(path)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            low = line.lower()
            hits = [t for t in terms if t in low]
            if hits:
                mod = MODULE_RE.search(line)
                rows.append({
                    "run": run_dir.name,
                    "file": rel(run_dir, path),
                    "lineno": lineno,
                    "terms": hits,
                    "module": mod.group(1) if mod else None,
                    "line": line.strip(),
                })
                if len(rows) >= limit:
                    return rows
    return rows


def json_contract_fields(run_dir: Path, terms: list[str], limit=5000):
    rows = []
    for path in run_dir.rglob("*.json"):
        text = safe_text(path)
        if text is None:
            continue
        try:
            obj = json.loads(text)
        except Exception:
            continue

        for kp, value in walk_json(obj):
            keypath = ".".join(kp)
            blob = (keypath + " " + (value if isinstance(value, str) else "")).lower()
            if not any(t in blob for t in terms):
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                rows.append({
                    "run": run_dir.name,
                    "file": rel(run_dir, path),
                    "json_path": keypath,
                    "value": value,
                })
                if len(rows) >= limit:
                    return rows
    return rows


def find_stage22_specific_files(run_dir: Path):
    rows = []
    for path in run_dir.rglob("*"):
        if not path.is_file():
            continue
        low = rel(run_dir, path).lower()
        if any(x in low for x in (
            "01_native_winner_retention",
            "/22/",
            "22_selected_strategy_outcomes",
            "selected_strategy_outcome_rows_summary",
        )):
            rows.append({
                "run": run_dir.name,
                "path": rel(run_dir, path),
                "size": path.stat().st_size,
                "sha256": sha256_file(path),
            })
    return rows


def extract_stage22_contract(run_dir: Path):
    rows = []
    candidates = []
    for path in run_dir.rglob("*.json"):
        low = rel(run_dir, path).lower()
        if any(x in low for x in (
            "native_winner_retention",
            "selected_strategy_outcome_rows_summary",
            "/22/",
            "22_selected_strategy_outcomes",
        )):
            candidates.append(path)

    for path in candidates:
        text = safe_text(path)
        if text is None:
            continue
        try:
            obj = json.loads(text)
        except Exception:
            continue

        for kp, value in walk_json(obj):
            key = ".".join(kp)
            kl = key.lower()
            if not any(x in kl for x in (
                "contract", "adapter_type", "artifact_type",
                "source", "input", "depends_on", "policy", "selector",
                "selection", "expectancy", "candidate", "winner",
                "prespecified", "walk_forward", "ablation", "path",
                "successor_replacement_attempted", "explicit_exclusions",
                "row_count", "selected",
            )):
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                rows.append({
                    "run": run_dir.name,
                    "file": rel(run_dir, path),
                    "json_path": key,
                    "value": value,
                })
    return rows


def extract_modules_from_lines(lines):
    return sorted({r["module"] for r in lines if r.get("module")})


def module_path(repo: Path, module: str):
    parts = module.split(".")
    for p in (
        repo / "src" / Path(*parts).with_suffix(".py"),
        repo / Path(*parts).with_suffix(".py"),
    ):
        if p.is_file():
            return p
    return None


def module_bindings(repo: Path, modules):
    rows = []
    for module in sorted(set(modules)):
        p = module_path(repo, module)
        rows.append({
            "module": module,
            "current_source_path": str(p) if p else None,
            "exists": bool(p),
            "sha256": sha256_file(p) if p else None,
        })
    return rows


def outcome_candidate_score(row):
    line = row["line"].lower()
    score = 0
    if row.get("module"):
        score += 20
    if "prior stressed producer" in line or "stressed producer" in line:
        score += 30
    if "quote_enriched" in line or "quote-enriched" in line:
        score += 15
    if "quote_outcome" in line or "quote outcome" in line:
        score += 15
    if "controlled_outcome" in line or "controlled outcome" in line:
        score += 12
    if "--option-rows" in line or "--selected-leg" in line or "--legacy-midpoint" in line:
        score += 20
    return score


def stage22_candidate_score(row):
    line = row["line"].lower()
    score = 0
    if row.get("module"):
        score += 20
    if "native_winner_retention" in line:
        score += 25
    if "selected_strategy_outcome" in line:
        score += 20
    if "walk_forward" in line:
        score += 10
    if "ablation" in line:
        score += 10
    if "expectancy" in line:
        score += 8
    return score


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    pre = pre_dirs()
    post = post_dirs()

    stage22_lines = []
    stage22_fields = []
    stage22_files = []
    stage22_contract = []

    for d in pre:
        stage22_lines.extend(scan_lines(d, STAGE22_TERMS, limit=2500))
        stage22_fields.extend(json_contract_fields(d, STAGE22_TERMS, limit=4000))
        stage22_files.extend(find_stage22_specific_files(d))
        stage22_contract.extend(extract_stage22_contract(d))

    outcome_lines = []
    outcome_fields = []
    for d in post:
        outcome_lines.extend(scan_lines(d, OUTCOME_TERMS, limit=3500))
        outcome_fields.extend(json_contract_fields(d, OUTCOME_TERMS, limit=5000))

    stage22_ranked = sorted(
        [
            {**r, "score": stage22_candidate_score(r)}
            for r in stage22_lines
            if stage22_candidate_score(r) > 0
        ],
        key=lambda r: (-r["score"], r["run"], r["file"], r["lineno"]),
    )
    outcome_ranked = sorted(
        [
            {**r, "score": outcome_candidate_score(r)}
            for r in outcome_lines
            if outcome_candidate_score(r) > 0
        ],
        key=lambda r: (-r["score"], r["run"], r["file"], r["lineno"]),
    )

    stage22_modules = extract_modules_from_lines(stage22_ranked)
    outcome_modules = extract_modules_from_lines(outcome_ranked)
    bindings = module_bindings(repo, stage22_modules + outcome_modules)

    conclusion_parts = []
    if stage22_contract:
        conclusion_parts.append("STAGE22_CONTRACT_EVIDENCE_RECOVERED")
    if stage22_modules:
        conclusion_parts.append("STAGE22_MODULE_COMMAND_RECOVERED")
    if outcome_ranked:
        conclusion_parts.append("POST_QUOTE_STRESSED_PRODUCER_EVIDENCE_RECOVERED")
    if outcome_modules:
        conclusion_parts.append("OUTCOME_PRODUCER_MODULE_COMMAND_RECOVERED")

    conclusion = "+".join(conclusion_parts) if conclusion_parts else "MISSING_CONTRACTS_NOT_RECOVERED"

    report = {
        "audit": "signalforge_stage22_and_stressed_outcome_contract_recovery_v1_0_109",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "staging_root": str(STAGING),
        "mutation": "none",
        "pre_quote_runs": [str(p) for p in pre],
        "post_quote_candidate_runs": [str(p) for p in post],
        "stage22_specific_files": stage22_files,
        "stage22_contract_fields": stage22_contract,
        "stage22_ranked_lines": stage22_ranked,
        "stage22_json_hits": stage22_fields,
        "outcome_ranked_lines": outcome_ranked,
        "outcome_json_hits": outcome_fields,
        "stage22_modules": stage22_modules,
        "outcome_modules": outcome_modules,
        "current_module_bindings": bindings,
        "conclusion": conclusion,
        "next_action": (
            "If Stage 22 and the stressed outcome producer modules/contracts are recovered, "
            "merge them with the v1.0.108 Stage 23-25 contract into one immutable old-system "
            "contract. Only then prepare a shadow replay substituting repaired quote authority."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"stage22_stressed_outcome_contract_v1109_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    report_path = out_dir / "signalforge_stage22_and_stressed_outcome_contract_v1109.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")

    compact = {
        "pre_quote_runs": [p.name for p in pre],
        "post_quote_candidate_runs": [p.name for p in post],
        "stage22_modules": stage22_modules,
        "outcome_modules": outcome_modules,
        "top_stage22_evidence": stage22_ranked[:100],
        "top_outcome_producer_evidence": outcome_ranked[:100],
        "stage22_contract_fields": stage22_contract[:500],
        "current_module_bindings": bindings,
        "conclusion": conclusion,
    }
    compact_path = out_dir / "signalforge_stage22_and_stressed_outcome_contract_compact_v1109.json"
    compact_path.write_text(json.dumps(compact, indent=2, sort_keys=True, default=str), encoding="utf-8")

    print("--- Stage 22 + stressed outcome contract recovery v1.0.109 ---")
    print(f"pre-quote staging runs:           {len(pre)}")
    print(f"post-quote candidate runs:        {len(post)}")
    print(f"Stage22 specific files:           {len(stage22_files)}")
    print(f"Stage22 contract fields:          {len(stage22_contract)}")
    print(f"Stage22 ranked evidence lines:    {len(stage22_ranked)}")
    print(f"Stage22 module commands:          {len(stage22_modules)}")
    print(f"outcome producer evidence lines:  {len(outcome_ranked)}")
    print(f"outcome producer module commands: {len(outcome_modules)}")
    print("mutation:                         none")
    print()

    print("--- recovered Stage 22 module candidates ---")
    if stage22_modules:
        for m in stage22_modules:
            print(m)
    else:
        print("NONE")
    print()

    print("--- top Stage 22 contract evidence ---")
    if stage22_ranked:
        for row in stage22_ranked[:120]:
            print(
                f"score={row['score']} {row['run']} :: {row['file']}:{row['lineno']} :: "
                f"module={row['module']} :: {row['line']}"
            )
    else:
        print("NONE")
    print()

    print("--- Stage 22 structured contract fields ---")
    if stage22_contract:
        for row in stage22_contract[:250]:
            print(
                f"{row['run']} :: {row['file']} :: "
                f"{row['json_path']} = {row['value']}"
            )
    else:
        print("NONE")
    print()

    print("--- recovered stressed / quote outcome producer modules ---")
    if outcome_modules:
        for m in outcome_modules:
            print(m)
    else:
        print("NONE")
    print()

    print("--- top stressed / quote outcome producer evidence ---")
    if outcome_ranked:
        for row in outcome_ranked[:160]:
            print(
                f"score={row['score']} {row['run']} :: {row['file']}:{row['lineno']} :: "
                f"module={row['module']} :: {row['line']}"
            )
    else:
        print("NONE")
    print()

    print("--- current source bindings ---")
    if bindings:
        for row in bindings:
            print(
                f"{row['module']} -> {row['current_source_path']} "
                f"exists={row['exists']} sha256={row['sha256']}"
            )
    else:
        print("NONE")
    print()

    print(f"conclusion: {conclusion}")
    print(f"compact report: {compact_path}")
    print(f"full report:    {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
