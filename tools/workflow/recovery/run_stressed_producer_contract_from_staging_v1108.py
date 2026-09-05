from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.108"

STAGING_ROOT = Path(os.environ.get("LOCALAPPDATA", "")) / "SignalForgeBacktestStaging"

RUN_PATTERNS = [
    re.compile(r"^vflockedstresscapital10[5-8]_20260731T"),
    re.compile(r"^vfsc107_20260731T"),
    re.compile(r"^vfsfull100_20260731T"),
]

TEXT_SUFFIXES = {".log", ".txt", ".json", ".jsonl", ".ps1", ".py", ".md"}

COMMAND_RE = re.compile(
    r"(?:command=)?(?P<cmd>[A-Za-z]:\\[^\r\n]*?python(?:\.exe)?\s+-m\s+[A-Za-z0-9_\.]+[^\r\n]*)",
    re.IGNORECASE,
)
MODULE_RE = re.compile(r"\bpython(?:\.exe)?\s+-m\s+([A-Za-z0-9_\.]+)", re.IGNORECASE)

IMPORTANT_TERMS = [
    "last working framework",
    "stage 22",
    "stage22",
    "stage 23",
    "stage23",
    "stage 24",
    "stage24",
    "native winner retention",
    "selected_trade_sequence",
    "position_sizing",
    "controlled net executable",
    "prespecified walk-forward ablation",
    "stressed producer",
    "stressed outcomes",
    "quote_enriched",
    "quote-enriched",
    "selected-leg-rows",
    "legacy-midpoint-rows",
    "option-rows",
    "outcome policy",
    "fill assumption",
    "fees:",
    "source mutation",
    "successor_replacement_attempted",
]

HISTORY_CANDIDATES = [
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/PowerShell/PSReadLine/ConsoleHost_history.txt",
]


def sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def safe_text(path: Path, max_bytes: int = 20_000_000) -> str | None:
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


def candidate_runs() -> list[Path]:
    if not STAGING_ROOT.exists():
        return []
    rows = []
    for p in STAGING_ROOT.iterdir():
        if not p.is_dir():
            continue
        if any(rx.search(p.name) for rx in RUN_PATTERNS):
            rows.append(p)
    return sorted(rows, key=lambda p: p.name)


def collect_commands(run_dir: Path) -> list[dict[str, Any]]:
    rows = []
    seen = set()

    for path in run_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = safe_text(path)
        if text is None:
            continue

        for lineno, line in enumerate(text.splitlines(), start=1):
            if "python" not in line.lower() or " -m " not in line.lower():
                continue
            mod = MODULE_RE.search(line)
            if not mod:
                continue
            key = (str(path), lineno, line.strip())
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                {
                    "run": run_dir.name,
                    "file": rel(run_dir, path),
                    "lineno": lineno,
                    "module": mod.group(1),
                    "line": line.strip(),
                }
            )
    return rows


def collect_important_lines(run_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for path in run_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = safe_text(path)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            low = line.lower()
            hits = [t for t in IMPORTANT_TERMS if t in low]
            if hits:
                rows.append(
                    {
                        "run": run_dir.name,
                        "file": rel(run_dir, path),
                        "lineno": lineno,
                        "terms": hits,
                        "line": line.strip(),
                    }
                )
                if len(rows) >= 2500:
                    return rows
    return rows


def walk_json(obj: Any, path: tuple[str, ...] = ()):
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


def collect_json_contract_fields(run_dir: Path) -> list[dict[str, Any]]:
    rows = []
    useful_key_terms = (
        "depends_on", "path", "policy", "source", "input", "output",
        "stage22", "stage23", "stage24", "candidate", "frozen", "contract",
        "execution_semantics", "explicit_exclusions", "selected", "holding",
        "capital", "risk", "cost", "fee", "fill", "outcome",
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
            keypath = ".".join(kp)
            low_key = keypath.lower()
            if not any(t in low_key for t in useful_key_terms):
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                rows.append(
                    {
                        "run": run_dir.name,
                        "file": rel(run_dir, path),
                        "json_path": keypath,
                        "value": value,
                    }
                )
                if len(rows) >= 5000:
                    return rows
    return rows


def history_boundary() -> list[dict[str, Any]]:
    out = []
    for path in HISTORY_CANDIDATES:
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        lo = max(0, 127180 - 1)
        hi = min(len(lines), 128180)
        for i in range(lo, hi):
            line = lines[i]
            low = line.lower()
            if any(
                t in low
                for t in (
                    "locked_candidate_stress_capital_backtest_v1_0_7",
                    "controlled_outcome_cost_basis_lock",
                    "stressed_stream_ablation_backtest",
                    "quote_enriched_stressed_preselection_ablation",
                )
            ):
                out.append({"lineno": i + 1, "line": line})
    return out


def module_to_repo_path(repo: Path, module: str) -> Path | None:
    parts = module.split(".")
    candidates = [
        repo / "src" / Path(*parts).with_suffix(".py"),
        repo / Path(*parts).with_suffix(".py"),
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def current_module_bindings(repo: Path, commands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    modules = sorted({r["module"] for r in commands})
    rows = []
    for module in modules:
        path = module_to_repo_path(repo, module)
        rows.append(
            {
                "module": module,
                "current_source_path": str(path) if path else None,
                "exists": bool(path),
                "sha256": sha256_file(path) if path else None,
            }
        )
    return rows


def summarize_contract(commands, important, json_fields):
    modules = sorted({x["module"] for x in commands})

    stage_modules = {
        "22_or_selection": sorted(
            {
                m for m in modules
                if any(x in m.lower() for x in ("selection", "winner", "ablation"))
            }
        ),
        "23_sequence": sorted(
            {m for m in modules if "selected_trade_sequence" in m.lower()}
        ),
        "24_sizing": sorted(
            {m for m in modules if "position_sizing" in m.lower()}
        ),
        "25_equity": sorted(
            {m for m in modules if "equity_reconstruction" in m.lower()}
        ),
        "26_metrics": sorted(
            {m for m in modules if "portfolio_metrics" in m.lower()}
        ),
        "quote_outcome": sorted(
            {
                m for m in modules
                if "quote" in m.lower() and "outcome" in m.lower()
            }
        ),
    }

    policy_lines = []
    for row in important:
        low = row["line"].lower()
        if any(
            t in low
            for t in (
                "outcome policy", "fill assumption", "fees:",
                "controlled net executable", "successor_replacement_attempted",
                "source mutation", "post-selection haircut",
            )
        ):
            policy_lines.append(row)

    exact_paths = []
    for row in json_fields:
        val = row.get("value")
        if not isinstance(val, str):
            continue
        low = val.lower()
        if any(
            t in low
            for t in (
                "prespecified_walk_forward_ablation_freeze",
                "chron_basis_controlled_execution_reconciliation",
                "last_working_framework",
                "selected_trade_sequence",
                "position_sizing",
                "option_contract_execution_features_v21",
            )
        ):
            exact_paths.append(row)

    return {
        "modules_by_stage": stage_modules,
        "policy_lines": policy_lines[:200],
        "exact_path_bindings": exact_paths[:500],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    runs = candidate_runs()
    all_commands = []
    all_important = []
    all_json = []
    run_summaries = []

    for run in runs:
        commands = collect_commands(run)
        important = collect_important_lines(run)
        fields = collect_json_contract_fields(run)

        all_commands.extend(commands)
        all_important.extend(important)
        all_json.extend(fields)

        run_summaries.append(
            {
                "run": run.name,
                "path": str(run),
                "command_count": len(commands),
                "important_line_count": len(important),
                "json_contract_field_count": len(fields),
                "modules": sorted({x["module"] for x in commands}),
            }
        )

    current_bindings = current_module_bindings(repo, all_commands)
    contract = summarize_contract(all_commands, all_important, all_json)
    history = history_boundary()

    # Distinguish pre-quote Stage 22-24 evidence from post-quote producer evidence.
    pre_runs = [
        r for r in run_summaries
        if r["run"].startswith(("vflockedstresscapital", "vfsc"))
    ]
    post_runs = [
        r for r in run_summaries
        if r["run"].startswith("vfsfull100")
    ]

    has_stage23 = bool(contract["modules_by_stage"]["23_sequence"])
    has_stage24 = bool(contract["modules_by_stage"]["24_sizing"])
    has_post_quote = bool(contract["modules_by_stage"]["quote_outcome"])

    if has_stage23 and has_stage24 and post_runs:
        conclusion = "PRE_QUOTE_NATIVE_FRAMEWORK_AND_POST_QUOTE_PRODUCER_CONTRACT_BRACKET_RECOVERED"
    elif has_stage23 and has_stage24:
        conclusion = "PRE_QUOTE_NATIVE_STAGE22_24_CONTRACT_RECOVERED"
    else:
        conclusion = "STAGING_CONTRACT_INCOMPLETE"

    report = {
        "audit": "signalforge_stressed_producer_contract_from_staging_v1_0_108",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "staging_root": str(STAGING_ROOT),
        "mutation": "none",
        "runs": run_summaries,
        "pre_quote_runs": pre_runs,
        "post_quote_runs": post_runs,
        "operator_history_boundary": history,
        "commands": all_commands,
        "important_lines": all_important,
        "json_contract_fields": all_json,
        "current_module_bindings": current_bindings,
        "reconstructed_contract": contract,
        "conclusion": conclusion,
        "recovery_interpretation": {
            "known_good_rule": "restore orchestration semantics, not deleted result artifacts",
            "pre_quote_framework": "native winner retention -> selected trade sequence -> position sizing",
            "post_quote_delta_to_isolate": "quote-native outcome producer / quote-store substitution before unchanged downstream walk-forward selection and portfolio framework",
            "prohibited": [
                "new strategy-family semantics",
                "new construction semantics",
                "new ranking logic",
                "post-selection haircut",
                "successor replacement order",
            ],
        },
        "next_action": (
            "Freeze the reconstructed contract and compare its exact module/input bindings "
            "against current retained sources. Then build a shadow replay that substitutes "
            "only the repaired quote authority while holding the native Stage 22-24 and "
            "downstream policy contract fixed."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"stressed_producer_contract_from_staging_v1108_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    report_path = out_dir / "signalforge_stressed_producer_contract_from_staging_v1108.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    lock = {
        "contract_id": "variant_f_pre_quote_stressed_producer_recovered_from_staging_v1",
        "pre_quote_native_framework": contract["modules_by_stage"],
        "policy_lines": contract["policy_lines"],
        "exact_path_bindings": contract["exact_path_bindings"],
        "current_module_bindings": current_bindings,
        "recovery_constraints": report["recovery_interpretation"],
    }
    lock_path = out_dir / "signalforge_pre_quote_stressed_producer_contract_lock_candidate_v1108.json"
    lock_path.write_text(
        json.dumps(lock, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- stressed producer contract recovery from staging v1.0.108 ---")
    print(f"candidate staging runs:      {len(runs)}")
    print(f"pre-quote staging runs:      {len(pre_runs)}")
    print(f"post-quote staging runs:     {len(post_runs)}")
    print(f"module command records:      {len(all_commands)}")
    print(f"important policy lines:      {len(all_important)}")
    print(f"JSON contract fields:        {len(all_json)}")
    print(f"current module bindings:     {len(current_bindings)}")
    print("mutation:                    none")
    print()

    print("--- staging runs ---")
    for r in run_summaries:
        print(
            f"{r['run']} commands={r['command_count']} "
            f"policy_lines={r['important_line_count']} "
            f"json_fields={r['json_contract_field_count']}"
        )
    print()

    print("--- exact recovered module commands ---")
    if all_commands:
        for row in all_commands[:300]:
            print(
                f"{row['run']} :: {row['file']}:{row['lineno']} :: "
                f"{row['module']} :: {row['line']}"
            )
    else:
        print("NONE")
    print()

    print("--- reconstructed native framework by stage ---")
    for stage, modules in contract["modules_by_stage"].items():
        print(f"{stage}:")
        if modules:
            for module in modules:
                print(f"  {module}")
        else:
            print("  NONE")
    print()

    print("--- recovered policy / cost-basis locks ---")
    if contract["policy_lines"]:
        for row in contract["policy_lines"][:120]:
            print(
                f"{row['run']} :: {row['file']}:{row['lineno']} :: {row['line']}"
            )
    else:
        print("NONE")
    print()

    print("--- exact retained input/output bindings ---")
    if contract["exact_path_bindings"]:
        for row in contract["exact_path_bindings"][:200]:
            print(
                f"{row['run']} :: {row['file']} :: "
                f"{row['json_path']} = {row['value']}"
            )
    else:
        print("NONE")
    print()

    print("--- current source bindings for recovered modules ---")
    for row in current_bindings:
        print(
            f"{row['module']} -> {row['current_source_path']} "
            f"exists={row['exists']} sha256={row['sha256']}"
        )
    print()

    print("--- operator boundary ---")
    for row in history:
        print(f"{row['lineno']}: {row['line']}")
    print()

    print(f"conclusion: {conclusion}")
    print(f"contract lock candidate: {lock_path}")
    print(f"full report:             {report_path}")
    print(
        "next action: bind the recovered old orchestration contract to current retained "
        "module sources and repaired quote authority in shadow mode only."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
