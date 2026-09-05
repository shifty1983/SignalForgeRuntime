from __future__ import annotations

import argparse
import ast
import datetime as dt
import importlib
import inspect
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any


SIZING_MODULE = "signalforge.backtesting.all_rule_compliant_structure_universe_sizing"
SIZING_REL = Path("src/signalforge/backtesting/all_rule_compliant_structure_universe_sizing.py")
CURRENT_CANDIDATE_REL = Path(
    "artifacts/current_run/04_strategy_family_eligibility/"
    "signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
)


def read_jsonl_sample(path: Path, limit: int = 20) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
                if len(rows) >= limit:
                    break
    return rows


def read_jsonl_holding_profile(path: Path) -> dict[str, Any]:
    counts = Counter()
    examples = {}
    total = 0
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            total += 1
            value = obj.get("holding_period_days")
            if value is None:
                kind = "missing"
            elif isinstance(value, bool):
                kind = "bool"
            elif isinstance(value, int):
                kind = "int"
            elif isinstance(value, float):
                kind = "float"
            elif isinstance(value, list):
                kind = "list"
            else:
                kind = type(value).__name__
            counts[kind] += 1
            examples.setdefault(kind, value)

    return {
        "row_count": total,
        "holding_period_type_counts": dict(sorted(counts.items())),
        "holding_period_examples": examples,
    }


def function_source(path: Path, name: str) -> str | None:
    source = path.read_text(encoding="utf-8", errors="ignore")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(source, node)
    return None


def resolve_path(value: Any, repo: Path) -> Path | None:
    if value in (None, ""):
        return None
    p = Path(str(value))
    if not p.is_absolute():
        p = repo / p
    return p.resolve()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    src_path = str(repo / "src")
    if src_path not in os.sys.path:
        os.sys.path.insert(0, src_path)

    sizing = importlib.import_module(SIZING_MODULE)
    discovery_path, discovery_summary = sizing.discover_construction_source(repo)

    inputs = discovery_summary.get("inputs") or {}
    hist_candidate_path = resolve_path(inputs.get("qualified_candidate_rows_path"), repo)
    if hist_candidate_path is None or not hist_candidate_path.is_file():
        raise RuntimeError(
            f"historical qualified candidate path unavailable: {hist_candidate_path}"
        )

    historical_profile = read_jsonl_holding_profile(hist_candidate_path)
    historical_sample = read_jsonl_sample(hist_candidate_path, 12)

    current_path = repo / CURRENT_CANDIDATE_REL
    if not current_path.is_file():
        raise RuntimeError(f"current candidate basis missing: {current_path}")
    current_sample = read_jsonl_sample(current_path, 12)

    current_allowed_profile = Counter()
    current_allowed_examples = {}
    with current_path.open("r", encoding="utf-8") as f:
        current_rows = 0
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            current_rows += 1
            value = obj.get("allowed_holding_period_days")
            if value is None:
                kind = "missing"
            elif isinstance(value, list):
                kind = "list"
            elif isinstance(value, int):
                kind = "int"
            else:
                kind = type(value).__name__
            current_allowed_profile[kind] += 1
            current_allowed_examples.setdefault(kind, value)

    sizing_path = repo / SIZING_REL
    candidate_key_source = function_source(sizing_path, "_candidate_key")
    run_sizing_source = function_source(sizing_path, "run_sizing")

    # Extract only holding-related lines from run_sizing for compact evidence.
    holding_lines = []
    if run_sizing_source:
        for i, line in enumerate(run_sizing_source.splitlines(), start=1):
            if "holding" in line.lower() or "_candidate_key" in line:
                holding_lines.append({"relative_line": i, "line": line})

    distinct_hist_holdings = sorted({
        row.get("holding_period_days")
        for row in historical_sample
        if isinstance(row.get("holding_period_days"), (int, float)) and not isinstance(row.get("holding_period_days"), bool)
    })

    # Wider distinct historical holding values, bounded scan.
    hist_holdings = Counter()
    with hist_candidate_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            value = obj.get("holding_period_days")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                hist_holdings[int(value)] += 1

    current_allowed_sets = Counter()
    with current_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            value = obj.get("allowed_holding_period_days")
            if isinstance(value, list):
                normalized = tuple(
                    int(x) for x in value
                    if isinstance(x, (int, float)) and not isinstance(x, bool)
                )
                current_allowed_sets[normalized] += 1

    historical_is_scalar = (
        historical_profile["holding_period_type_counts"].get("int", 0)
        + historical_profile["holding_period_type_counts"].get("float", 0)
        == historical_profile["row_count"]
        and historical_profile["row_count"] > 0
    )

    if historical_is_scalar and current_allowed_sets:
        recommended_mapping = (
            "EXPAND_CURRENT_STAGE04_ROW_BY_ALLOWED_HOLDING_PERIOD"
        )
    else:
        recommended_mapping = "REVIEW_CONTRACT_BEFORE_REPLAY"

    report = {
        "audit": "signalforge_historical_holding_period_contract_audit_v1_0_83",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "discover_construction_source_signature": str(
            inspect.signature(sizing.discover_construction_source)
        ),
        "historical_construction_summary": str(discovery_path),
        "historical_qualified_candidate_rows": str(hist_candidate_path),
        "historical_candidate_profile": historical_profile,
        "historical_holding_period_counts": dict(sorted(hist_holdings.items())),
        "historical_candidate_sample": historical_sample,
        "current_candidate_rows": str(current_path),
        "current_row_count": current_rows,
        "current_allowed_holding_type_counts": dict(sorted(current_allowed_profile.items())),
        "current_allowed_holding_examples": current_allowed_examples,
        "current_allowed_holding_set_counts": {
            str(k): v for k, v in sorted(current_allowed_sets.items())
        },
        "current_candidate_sample": current_sample,
        "candidate_key_source": candidate_key_source,
        "run_sizing_holding_lines": holding_lines,
        "historical_scalar_holding_contract": historical_is_scalar,
        "recommended_current_to_historical_mapping": recommended_mapping,
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_holding_period_contract_audit_v1083_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_holding_period_contract_audit_v1083.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")

    print("--- historical holding-period contract audit v1.0.83 ---")
    print(f"historical construction summary: {discovery_path}")
    print(f"historical candidate rows:        {hist_candidate_path}")
    print(f"historical row count:             {historical_profile['row_count']:,}")
    print(f"historical holding types:         {historical_profile['holding_period_type_counts']}")
    print(f"historical holding values:        {dict(sorted(hist_holdings.items()))}")
    print()
    print(f"current candidate rows:           {current_rows:,}")
    print(f"current allowed holding types:    {dict(sorted(current_allowed_profile.items()))}")
    print("current allowed holding sets:")
    for key, value in sorted(current_allowed_sets.items()):
        print(f"  {list(key)}: {value}")
    print()
    print("--- historical _candidate_key ---")
    print(candidate_key_source or "ABSENT")
    print()
    print("--- historical run_sizing holding references ---")
    for row in holding_lines:
        print(row["line"])
    print()
    print(f"historical scalar holding contract: {historical_is_scalar}")
    print(f"recommended replay mapping:         {recommended_mapping}")
    print(f"full report: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
