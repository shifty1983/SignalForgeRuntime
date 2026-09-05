from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any


VERSION = "1.0.95"
HIST_COMMIT = "da0c8e5107cb8c6a133d5ce4db21fbb60017712a"

TARGET_PATHS = [
    "tools/quantconnect/generate_signalforge_daily_backtest_research_pilot.py",
    "tools/quantconnect/generate_signalforge_daily_backtest_research_export.py",
    "tools/quantconnect/signalforge_daily_eod_research_export_combined.py",
    "tools/quantconnect/signalforge_daily_options_v21_canonical_append.py",
]

FILTER_TERMS = (
    "AddOption",
    "add_option",
    "SetFilter",
    "set_filter",
    "OptionFilterUniverse",
    "option_filter",
    "Strikes",
    "strikes",
    "Expiration",
    "expiration",
    "IncludeWeeklys",
    "include_weeklys",
    "WeeklysOnly",
    "weeklys_only",
    "FrontMonth",
    "front_month",
    "Contracts",
    "contracts",
    "OptionChain",
    "option_chain",
    "option_universe_eod",
    "option_quote_eod",
)

HIGH_VALUE_TERMS = (
    "AddOption",
    "SetFilter",
    "Strikes",
    "Expiration",
    "IncludeWeeklys",
    "WeeklysOnly",
    "FrontMonth",
    "option_universe_eod",
    "option_quote_eod",
)


def git(repo: Path, *args: str, timeout: int = 30) -> str | None:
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


def show_file(repo: Path, commit: str, path: str) -> str | None:
    return git(repo, "show", f"{commit}:{path}", timeout=30)


def contexts(source: str, terms: tuple[str, ...], radius: int = 8) -> list[dict[str, Any]]:
    lines = source.splitlines()
    out = []
    seen = set()
    for i, line in enumerate(lines):
        low = line.lower()
        matched = [term for term in terms if term.lower() in low]
        if not matched:
            continue
        lo = max(0, i - radius)
        hi = min(len(lines), i + radius + 1)
        key = (lo, hi)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "start_lineno": lo + 1,
                "end_lineno": hi,
                "matched_terms": matched,
                "lines": [
                    {"lineno": j + 1, "line": lines[j]}
                    for j in range(lo, hi)
                ],
            }
        )
    return out


def call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        parts = []
        cur: ast.AST = node.func
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def ast_filter_calls(source: str) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(source)
    except Exception as exc:
        return [{"parse_error": f"{type(exc).__name__}:{exc}"}]

    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = call_name(node) or ""
        low = name.lower()
        if not any(term.lower() in low for term in FILTER_TERMS):
            continue
        args = [ast.get_source_segment(source, a) for a in node.args]
        kws = {
            kw.arg: ast.get_source_segment(source, kw.value)
            for kw in node.keywords if kw.arg
        }
        out.append(
            {
                "lineno": getattr(node, "lineno", None),
                "call": name,
                "args": args,
                "keywords": kws,
                "source": ast.get_source_segment(source, node),
            }
        )
    return out


def assignments(source: str) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(source)
    except Exception:
        return []

    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        else:
            targets = [node.target]
            value = node.value

        names = []
        for target in targets:
            if isinstance(target, ast.Name):
                names.append(target.id)
            elif isinstance(target, ast.Attribute):
                names.append(target.attr)

        blob = " ".join(names).lower()
        value_text = ast.get_source_segment(source, value) or ""
        low = (blob + " " + value_text).lower()

        if any(
            token in low
            for token in (
                "strike",
                "expiration",
                "expiry",
                "dte",
                "weekly",
                "option_filter",
                "contract",
                "universe",
            )
        ):
            out.append(
                {
                    "lineno": getattr(node, "lineno", None),
                    "names": names,
                    "value": value_text,
                    "source": ast.get_source_segment(source, node),
                }
            )
    return out


def grep_tree(repo: Path, commit: str) -> list[dict[str, Any]]:
    patterns = [
        "SetFilter",
        "set_filter",
        "Strikes(",
        ".strikes(",
        "Expiration(",
        ".expiration(",
        "IncludeWeeklys",
        "include_weeklys",
        "WeeklysOnly",
        "FrontMonth",
        "AddOption",
        "add_option",
        "option_universe_eod.json",
        "option_quote_eod.json",
    ]
    merged = {}
    for pattern in patterns:
        out = git(
            repo,
            "grep",
            "-n",
            "-I",
            "-F",
            pattern,
            commit,
            "--",
            "tools/quantconnect",
            "src",
            timeout=30,
        )
        if not out:
            continue
        for line in out.splitlines():
            m = re.match(r"^[^:]+:(.*?):(\d+):(.*)$", line)
            if not m:
                continue
            key = (m.group(1), int(m.group(2)), m.group(3))
            rec = merged.setdefault(
                key,
                {
                    "path": m.group(1),
                    "lineno": int(m.group(2)),
                    "line": m.group(3),
                    "patterns": [],
                },
            )
            if pattern not in rec["patterns"]:
                rec["patterns"].append(pattern)
    return sorted(merged.values(), key=lambda r: (r["path"], r["lineno"]))


def source_row_evidence(repo: Path) -> list[dict[str, Any]]:
    candidates = [
        repo / "data/canonical/signalforge_pipeline/00_qc_source_root/"
        "source_raw_metadata/options_data/"
        "signalforge_option_contract_execution_features_v21_summary.json",
        repo / "artifacts/option_contract_execution_features_v21_20210601_20260531/"
        "signalforge_option_contract_execution_features_v21_summary.json",
    ]

    rows = []
    for path in candidates:
        if not path.is_file():
            continue
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        rows.append(
            {
                "path": str(path),
                "input_row_count": obj.get("input_row_count"),
                "output_row_count": obj.get("output_row_count"),
                "bad_row_count": obj.get("bad_row_count"),
                "source_jsonl": obj.get("source_jsonl"),
                "symbol_count": obj.get("symbol_count"),
                "symbol_date_count": obj.get("symbol_date_count"),
                "liquidity_tier_counts": obj.get("liquidity_tier_counts"),
                "quote_complete_rate": obj.get("quote_complete_rate"),
                "greeks_complete_rate": obj.get("greeks_complete_rate"),
            }
        )
    return rows


def current_daily_qc_evidence(repo: Path) -> list[dict[str, Any]]:
    roots = [
        repo / "data/incoming/quantconnect",
        repo / "artifacts",
    ]
    hits = []
    seen = set()

    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.json"):
            if path in seen:
                continue
            seen.add(path)
            try:
                if path.stat().st_size > 5_000_000:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            low = text.lower()
            if (
                "option_universe_row_count" not in low
                and "option_quote_row_count" not in low
                and "option_universe_eod.json" not in low
            ):
                continue
            try:
                obj = json.loads(text)
            except Exception:
                continue

            blob = json.dumps(obj)
            for key in (
                "option_universe_row_count",
                "option_quote_row_count",
                "export_date",
                "run_date",
            ):
                if key in blob:
                    pass
            hits.append(
                {
                    "path": str(path),
                    "sample": obj,
                }
            )
            if len(hits) >= 25:
                return hits
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    if git(repo, "rev-parse", "--is-inside-work-tree") is None:
        raise RuntimeError("repository is not a git worktree")

    historical_files = []
    for path in TARGET_PATHS:
        source = show_file(repo, HIST_COMMIT, path)
        if source is None:
            continue
        historical_files.append(
            {
                "path": path,
                "contexts": contexts(source, FILTER_TERMS, radius=10),
                "filter_calls": ast_filter_calls(source),
                "filter_assignments": assignments(source),
            }
        )

    grep_hits = grep_tree(repo, HIST_COMMIT)
    summary_evidence = source_row_evidence(repo)

    # Also inspect current versions to see whether the acquisition contract
    # survived after the historical research run.
    current_files = []
    for path in TARGET_PATHS:
        p = repo / path
        if not p.is_file():
            continue
        source = p.read_text(encoding="utf-8", errors="ignore")
        current_files.append(
            {
                "path": path,
                "contexts": contexts(source, FILTER_TERMS, radius=10),
                "filter_calls": ast_filter_calls(source),
                "filter_assignments": assignments(source),
            }
        )

    high_value = []
    for row in grep_hits:
        line_low = row["line"].lower()
        if any(term.lower() in line_low for term in HIGH_VALUE_TERMS):
            high_value.append(row)

    explicit_filter_evidence = [
        row for row in high_value
        if any(
            token in row["line"].lower()
            for token in (
                "setfilter",
                "set_filter",
                "strikes(",
                ".strikes(",
                "expiration(",
                ".expiration(",
                "includeweeklys",
                "include_weeklys",
                "weeklysonly",
                "frontmonth",
            )
        )
    ]

    conclusion = (
        "EXPLICIT_QC_OPTION_UNIVERSE_FILTER_RECOVERED"
        if explicit_filter_evidence
        else "NO_EXPLICIT_FILTER_FOUND_IN_FIRST_PASS_TRACE_PRODUCER_SELECTION_LOGIC"
    )

    report = {
        "audit": "signalforge_historical_qc_option_universe_acquisition_contract_audit_v1_0_95",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "historical_commit": HIST_COMMIT,
        "mutation": "none",
        "historical_source_files": historical_files,
        "current_source_files": current_files,
        "git_tree_filter_hits": grep_hits,
        "explicit_filter_evidence": explicit_filter_evidence,
        "historical_v21_summary_evidence": summary_evidence,
        "conclusion": conclusion,
        "recommended_next_action": (
            "If explicit strikes/expiration/weeklys filters are recovered, reproduce "
            "those exact filters against the current normalized chain and rerun the "
            "historical cardinality. If no explicit filter exists, inspect the "
            "OptionUniverse history/acquisition call itself because the historical "
            "3,766,624 -> 3,766,624 v21 pass proves population reduction occurred "
            "before the v21 builder."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_qc_option_universe_contract_v1095_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_qc_option_universe_contract_v1095.json"
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- historical QuantConnect option-universe acquisition contract v1.0.95 ---")
    print(f"historical commit:            {HIST_COMMIT}")
    print(f"historical target files:      {len(historical_files)}")
    print(f"Git-tree option/filter hits:  {len(grep_hits)}")
    print(f"explicit filter evidence:     {len(explicit_filter_evidence)}")
    print(f"v21 summary evidence files:   {len(summary_evidence)}")
    print("mutation:                     none")
    print()

    print("--- historical v21 population evidence ---")
    for row in summary_evidence:
        print(f"path:             {row['path']}")
        print(f"source_jsonl:     {row['source_jsonl']}")
        print(f"input rows:       {row['input_row_count']}")
        print(f"output rows:      {row['output_row_count']}")
        print(f"bad rows:         {row['bad_row_count']}")
        print(f"symbol dates:     {row['symbol_date_count']}")
        print()

    print("--- explicit QuantConnect universe filter evidence ---")
    if explicit_filter_evidence:
        for row in explicit_filter_evidence:
            print(
                f"{row['path']}:{row['lineno']}: {row['line'].strip()} "
                f"[patterns={','.join(row['patterns'])}]"
            )
    else:
        print("NONE")
    print()

    print("--- high-value subscription / universe lines ---")
    for row in high_value[:150]:
        print(
            f"{row['path']}:{row['lineno']}: {row['line'].strip()} "
            f"[patterns={','.join(row['patterns'])}]"
        )
    print()

    print("--- historical AST filter calls ---")
    for rec in historical_files:
        print(f"[{rec['path']}]")
        for call in rec["filter_calls"][:100]:
            if "parse_error" in call:
                print(f"  parse_error={call['parse_error']}")
                continue
            print(
                f"  line {call['lineno']}: {call['source']}"
            )
        for assign in rec["filter_assignments"][:80]:
            print(
                f"  line {assign['lineno']} assign "
                f"{assign['names']} = {assign['value']}"
            )
    print()

    print(f"conclusion: {conclusion}")
    print(f"full report: {out_path}")
    print(
        "next action: reproduce the recovered acquisition population contract "
        "against 2026-08-27 before changing Stage 05 Construction."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
