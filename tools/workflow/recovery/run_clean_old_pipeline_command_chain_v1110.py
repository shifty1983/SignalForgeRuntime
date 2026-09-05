from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.110"
STAGING = Path(os.environ.get("LOCALAPPDATA", "")) / "SignalForgeBacktestStaging"

PRE_EXACT = {
    "vflockedstresscapital105_20260731T002937Z",
    "vflockedstresscapital106_20260731T004026Z",
    "vfsc107_20260731T004820Z",
}
POST_PREFIXES = ("vfsfull", "vfscont", "vfquote", "vfstress")

# Deliberately exclude JSONL row payloads. v1.0.109 was polluted by trade-row content.
SCAN_SUFFIXES = {".log", ".json", ".txt", ".md", ".csv"}

MODULE_RE = re.compile(
    r"(?:^|[\s\"'=])(?:[A-Za-z]:\\[^\r\n]*?python(?:\.exe)?|python(?:\.exe)?)\s+-m\s+([A-Za-z0-9_\.]+)",
    re.IGNORECASE,
)

ROLE_HINTS = {
    "outcome_producer": (
        "feature_native_executable_quote_outcome_replay",
        "quote_outcome",
        "stressed outcome",
        "stressed producer",
    ),
    "expectancy": (
        "walk_forward_expectancy",
        "expectancy",
    ),
    "selection": (
        "historical_strategy_selection",
        "strategy_selection",
        "grouped ranked",
        "grouped_ranked",
        "winner_retention",
    ),
    "stage22_attachment": (
        "selected_strategy_outcome",
        "selected_strategy_outcomes",
        "selected outcome",
    ),
    "stage23_sequence": (
        "portfolio_selected_trade_sequence",
        "selected_trade_sequence",
    ),
    "stage24_sizing": (
        "portfolio_position_sizing",
        "position_sizing",
    ),
    "stage25_equity": (
        "portfolio_equity_reconstruction",
        "equity_reconstruction",
    ),
}

POLICY_TERMS = (
    "planning_25pct_adverse_half_spread_fees_v1",
    "25% adverse half-spread",
    "0.75 dollars per contract per leg side",
    "post-selection haircut",
    "successor_replacement_attempted",
    "uses_realized_outcome_for_selection",
    "ranking_score",
    "raw_score",
    "minimum_sample_count",
    "sample_confidence_multiplier",
    "scope_confidence_multipliers",
    "allows_partial_future_outcome_rows",
    "eligible_expectancy_state",
)

PATH_TERMS = (
    "selected-leg-rows",
    "option-rows",
    "legacy-midpoint-rows",
    "legacy-midpoint-summary",
    "expectancy-rows",
    "expectancy-summary",
    "strategy-selection-rows",
    "strategy-selection-summary",
    "selected-strategy-outcome-rows",
    "selected-strategy-outcome-summary",
    "selected-trade-sequence-rows",
    "selected-trade-sequence-summary",
    "position-sizing-rows",
    "position-sizing-summary",
    "output-dir",
    "frozen ablation",
    "prior stressed contract",
    "current canonical quotes",
)


def safe_text(path: Path, max_bytes: int = 12_000_000) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def rel(base: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except Exception:
        return str(path)


def candidate_runs() -> list[Path]:
    if not STAGING.is_dir():
        return []
    rows = []
    for p in STAGING.iterdir():
        if not p.is_dir():
            continue
        low = p.name.lower()
        if p.name in PRE_EXACT or low.startswith(POST_PREFIXES):
            rows.append(p)
    return sorted(rows, key=lambda p: p.name)


def classify_role(module: str, line: str, file_name: str) -> list[str]:
    blob = f"{module} {line} {file_name}".lower()
    roles = []
    for role, hints in ROLE_HINTS.items():
        if any(h in blob for h in hints):
            roles.append(role)
    return roles


def collect_module_commands(run_dir: Path) -> list[dict[str, Any]]:
    rows = []
    seen = set()
    for path in run_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SCAN_SUFFIXES:
            continue
        # Never inspect raw row payloads even if mis-suffixed by name.
        low_name = path.name.lower()
        if "rows.jsonl" in low_name or low_name.endswith(".jsonl"):
            continue
        text = safe_text(path)
        if text is None:
            continue

        for lineno, line in enumerate(text.splitlines(), start=1):
            if " -m " not in line.lower():
                continue
            m = MODULE_RE.search(line)
            if not m:
                continue
            module = m.group(1)
            key = (run_dir.name, rel(run_dir, path), lineno, module, line.strip())
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                {
                    "run": run_dir.name,
                    "file": rel(run_dir, path),
                    "lineno": lineno,
                    "module": module,
                    "roles": classify_role(module, line, path.name),
                    "line": line.strip(),
                }
            )
    return rows


def collect_policy_and_path_lines(run_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for path in run_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SCAN_SUFFIXES:
            continue
        text = safe_text(path)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            low = line.lower()
            policy_hits = [t for t in POLICY_TERMS if t.lower() in low]
            path_hits = [t for t in PATH_TERMS if t.lower() in low]
            if policy_hits or path_hits:
                rows.append(
                    {
                        "run": run_dir.name,
                        "file": rel(run_dir, path),
                        "lineno": lineno,
                        "policy_hits": policy_hits,
                        "path_hits": path_hits,
                        "line": line.strip(),
                    }
                )
                if len(rows) >= 6000:
                    return rows
    return rows


def walk_json(obj: Any, path=()):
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


def collect_structured_contracts(run_dir: Path) -> list[dict[str, Any]]:
    rows = []
    key_terms = (
        "contract", "adapter_type", "artifact_type", "depends_on",
        "selection_policy", "ranking_score", "raw_score", "minimum_sample_count",
        "eligible_expectancy_state", "allows_partial_future_outcome_rows",
        "uses_realized_outcome_for_selection", "successor_replacement_attempted",
        "paths", "source_policy", "candidate_rows_resolution_method",
        "outcome_policy", "fill_assumption", "fee", "capital_grid",
    )
    for path in run_dir.rglob("*.json"):
        text = safe_text(path)
        if text is None:
            continue
        try:
            obj = json.loads(text)
        except Exception:
            continue
        for kp, value in walk_json(obj):
            key = ".".join(kp)
            if not any(t in key.lower() for t in key_terms):
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                rows.append(
                    {
                        "run": run_dir.name,
                        "file": rel(run_dir, path),
                        "json_path": key,
                        "value": value,
                    }
                )
                if len(rows) >= 8000:
                    return rows
    return rows


def module_source(repo: Path, module: str) -> Path | None:
    parts = module.split(".")
    for p in (
        repo / "src" / Path(*parts).with_suffix(".py"),
        repo / Path(*parts).with_suffix(".py"),
    ):
        if p.is_file():
            return p
    return None


def current_bindings(repo: Path, modules: list[str]) -> list[dict[str, Any]]:
    rows = []
    for module in sorted(set(modules)):
        p = module_source(repo, module)
        rows.append(
            {
                "module": module,
                "source_path": str(p) if p else None,
                "exists": bool(p),
                "sha256": sha256_file(p) if p else None,
            }
        )
    return rows


def best_by_role(commands: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out = {role: [] for role in ROLE_HINTS}
    for row in commands:
        for role in row["roles"]:
            out[role].append(row)

    # Deduplicate exact module+command by role while preferring .log over embedded JSON traceback.
    for role, rows in out.items():
        unique = {}
        for row in rows:
            key = (row["module"], row["line"])
            quality = 2 if row["file"].lower().endswith(".log") else 1
            prev = unique.get(key)
            if prev is None or quality > prev[0]:
                unique[key] = (quality, row)
        out[role] = [
            v[1] for v in sorted(
                unique.values(),
                key=lambda x: (-x[0], x[1]["run"], x[1]["file"], x[1]["lineno"]),
            )
        ]
    return out


def infer_chain_status(by_role):
    required = [
        "outcome_producer",
        "expectancy",
        "selection",
        "stage23_sequence",
        "stage24_sizing",
    ]
    recovered = {role: bool(by_role.get(role)) for role in required}
    # Stage 22 may be a pure adapter/attachment rather than standalone CLI; it is
    # separately proven from structured contract evidence.
    return recovered


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    runs = candidate_runs()
    commands = []
    policy_lines = []
    structured = []

    for run in runs:
        commands.extend(collect_module_commands(run))
        policy_lines.extend(collect_policy_and_path_lines(run))
        structured.extend(collect_structured_contracts(run))

    by_role = best_by_role(commands)
    modules = [r["module"] for r in commands]
    bindings = current_bindings(repo, modules)

    # Recover Stage 22 as a contract even when no dedicated CLI was logged.
    stage22_contract_rows = [
        r for r in structured
        if (
            "selected_strategy_outcome" in str(r["value"]).lower()
            or "selected_strategy_outcome" in r["file"].lower()
            or "selected_strategy_outcome" in r["json_path"].lower()
        )
    ]

    chain_status = infer_chain_status(by_role)
    stage22_contract_recovered = bool(stage22_contract_rows)

    if (
        chain_status["outcome_producer"]
        and chain_status["expectancy"]
        and chain_status["selection"]
        and stage22_contract_recovered
        and chain_status["stage23_sequence"]
        and chain_status["stage24_sizing"]
    ):
        conclusion = "COMPLETE_OLD_PIPELINE_COMMAND_CONTRACT_RECOVERED"
    else:
        conclusion = "OLD_PIPELINE_COMMAND_CONTRACT_STILL_HAS_GAPS"

    report = {
        "audit": "signalforge_clean_old_pipeline_command_chain_recovery_v1_0_110",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "staging_root": str(STAGING),
        "mutation": "none",
        "v1109_correction": (
            "v1.0.109 scanned JSONL portfolio rows, producing keyword pollution and "
            "a false-positive Stage 22 module identification. v1.0.110 excludes JSONL "
            "entirely and uses only logs/manifests/summaries."
        ),
        "runs": [str(p) for p in runs],
        "module_commands": commands,
        "commands_by_role": by_role,
        "stage22_contract_rows": stage22_contract_rows,
        "policy_and_path_lines": policy_lines,
        "structured_contract_fields": structured,
        "current_module_bindings": bindings,
        "chain_status": chain_status,
        "stage22_contract_recovered": stage22_contract_recovered,
        "conclusion": conclusion,
        "next_action": (
            "If complete, freeze this command/policy chain as the old-system execution "
            "contract and perform source-semantic/hash comparison before any replay. "
            "If gaps remain, target only the missing role's logs/manifests."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"clean_old_pipeline_chain_v1110_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    report_path = out_dir / "signalforge_clean_old_pipeline_command_chain_v1110.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    compact = {
        "chain_status": chain_status,
        "stage22_contract_recovered": stage22_contract_recovered,
        "commands_by_role": {
            role: rows[:20] for role, rows in by_role.items()
        },
        "stage22_contract_rows": stage22_contract_rows[:100],
        "current_module_bindings": bindings,
        "conclusion": conclusion,
    }
    compact_path = out_dir / "signalforge_clean_old_pipeline_command_chain_compact_v1110.json"
    compact_path.write_text(
        json.dumps(compact, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- clean old-pipeline command-chain recovery v1.0.110 ---")
    print(f"staging runs inspected:       {len(runs)}")
    print(f"logged module commands:       {len(commands)}")
    print(f"Stage22 contract rows:        {len(stage22_contract_rows)}")
    print(f"policy/path evidence lines:   {len(policy_lines)}")
    print(f"structured contract fields:   {len(structured)}")
    print("JSONL row scanning:           DISABLED")
    print("mutation:                     none")
    print()

    print("--- recovered command chain status ---")
    for role in (
        "outcome_producer",
        "expectancy",
        "selection",
        "stage22_attachment",
        "stage23_sequence",
        "stage24_sizing",
        "stage25_equity",
    ):
        rows = by_role.get(role, [])
        status = "RECOVERED" if rows else "NOT_LOGGED"
        print(f"{role:22} {status:12} commands={len(rows)}")
    print(f"{'stage22_contract':22} {'RECOVERED' if stage22_contract_recovered else 'MISSING'}")
    print()

    print("--- exact commands by role ---")
    for role in (
        "outcome_producer",
        "expectancy",
        "selection",
        "stage22_attachment",
        "stage23_sequence",
        "stage24_sizing",
        "stage25_equity",
    ):
        print(f"[{role}]")
        rows = by_role.get(role, [])
        if not rows:
            print("  NONE")
        else:
            for row in rows[:20]:
                print(
                    f"  {row['run']} :: {row['file']}:{row['lineno']} :: "
                    f"{row['module']}"
                )
                print(f"    {row['line']}")
        print()

    print("--- Stage 22 attachment contract evidence ---")
    if stage22_contract_rows:
        for row in stage22_contract_rows[:120]:
            print(
                f"{row['run']} :: {row['file']} :: "
                f"{row['json_path']} = {row['value']}"
            )
    else:
        print("NONE")
    print()

    print("--- recovered policy locks ---")
    printed = 0
    for row in policy_lines:
        if not row["policy_hits"]:
            continue
        print(
            f"{row['run']} :: {row['file']}:{row['lineno']} :: {row['line']}"
        )
        printed += 1
        if printed >= 160:
            break
    if printed == 0:
        print("NONE")
    print()

    print("--- current source bindings ---")
    for row in bindings:
        print(
            f"{row['module']} -> {row['source_path']} "
            f"exists={row['exists']} sha256={row['sha256']}"
        )
    print()

    print(f"conclusion: {conclusion}")
    print(f"compact report: {compact_path}")
    print(f"full report:    {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
