#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import importlib.util
import inspect
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

DATE_KEYS = ("date", "quote_date", "decision_date", "source_date", "as_of_date")
STATE_KEYS = ("regime_state", "market_regime", "macro_regime", "regime")

WEEKLY_HINTS = (
    "fred_weekly_pipeline",
    "weekly_regime",
    "fred_weekly",
)
PROXY_TERMS = (
    "market_price", "proxy", "momentum", "trend", "volatility",
    "credit", "yield", "breadth", "growth_positive",
    "inflation_falling", "risk_on", "risk_off",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_date(value: Any) -> Optional[date]:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if len(text) >= 10:
        text = text[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def flatten(node: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(node, dict):
        for key, value in node.items():
            name = str(key)
            full = f"{prefix}.{name}" if prefix else name
            out[name] = value
            out[full] = value
            if isinstance(value, dict):
                out.update(flatten(value, full))
    return out


def first_value(mapping: dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return None


def records_from_json(obj: Any) -> list[dict[str, Any]]:
    if isinstance(obj, list) and all(isinstance(item, dict) for item in obj):
        return obj
    if isinstance(obj, dict):
        for key in ("rows", "records", "data", "items", "prices", "market_price_rows"):
            value = obj.get(key)
            if isinstance(value, list) and all(isinstance(item, dict) for item in value):
                return value
        candidates = [
            value for value in obj.values()
            if isinstance(value, list) and value and all(isinstance(item, dict) for item in value)
        ]
        if candidates:
            return max(candidates, key=len)
    return []


def read_rows(path: Path) -> Iterator[dict[str, Any]]:
    if path.suffix.lower() in {".jsonl", ".ndjson"}:
        with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    value = json.loads(line)
                except Exception:
                    continue
                if isinstance(value, dict):
                    yield value
        return

    data = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = records_from_json(data)
    if rows:
        yield from rows


def inspect_market(path: Path) -> dict[str, Any]:
    rows = 0
    dates: set[date] = set()
    fields: Counter[str] = Counter()
    for row in read_rows(path):
        rows += 1
        flat = flatten(row)
        fields.update(flat.keys())
        current_date = parse_date(first_value(flat, DATE_KEYS))
        if current_date:
            dates.add(current_date)
    return {
        "row_count": rows,
        "unique_date_count": len(dates),
        "first_date": min(dates).isoformat() if dates else None,
        "last_date": max(dates).isoformat() if dates else None,
        "fields": sorted(fields),
    }


def discover_weekly_engine(repo_root: Path) -> list[dict[str, Any]]:
    candidates = []
    roots = [repo_root / "src", repo_root / "scripts", repo_root / "tools"]

    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            lower_path = str(path).lower()
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            if not any(hint in lower_path or hint in text.lower() for hint in WEEKLY_HINTS):
                continue

            try:
                tree = ast.parse(text)
            except SyntaxError:
                tree = None

            functions = []
            constants = []
            imports = []

            if tree:
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        functions.append({
                            "name": node.name,
                            "args": [arg.arg for arg in node.args.args],
                            "line_number": node.lineno,
                        })
                    elif isinstance(node, ast.Assign):
                        for target in node.targets:
                            if isinstance(target, ast.Name) and target.id.isupper():
                                constants.append(target.id)
                    elif isinstance(node, (ast.Import, ast.ImportFrom)):
                        imports.append(ast.unparse(node) if hasattr(ast, "unparse") else "")

            term_hits = {
                term: len(re.findall(re.escape(term), text, flags=re.I))
                for term in PROXY_TERMS
            }
            proxy_hit_count = sum(term_hits.values())

            score = 0
            if "fred_weekly_pipeline" in lower_path:
                score += 40
            if "weekly" in lower_path:
                score += 15
            if "regime" in lower_path:
                score += 15
            if functions:
                score += 10
            if proxy_hit_count:
                score += min(proxy_hit_count, 30)

            candidates.append({
                "path": str(path),
                "sha256": sha256(path),
                "score": score,
                "function_count": len(functions),
                "functions": functions,
                "constants": sorted(set(constants)),
                "imports": imports,
                "proxy_term_hits": term_hits,
                "has_main": bool(re.search(r"def main\(|__main__", text)),
            })

    candidates.sort(key=lambda item: item["score"], reverse=True)
    return candidates


def find_existing_weekly_outputs(repo_root: Path) -> list[dict[str, Any]]:
    found = []
    artifacts = repo_root / "artifacts"
    if not artifacts.exists():
        return found

    for path in artifacts.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".json", ".jsonl", ".csv"}:
            continue
        lower = str(path).lower()
        if "weekly" not in lower or "regime" not in lower:
            continue
        try:
            if path.stat().st_size > 100_000_000:
                continue
        except OSError:
            continue

        rows = 0
        dates: set[date] = set()
        states: Counter[str] = Counter()
        try:
            for row in read_rows(path):
                rows += 1
                flat = flatten(row)
                current_date = parse_date(first_value(flat, DATE_KEYS))
                state = first_value(flat, STATE_KEYS)
                if current_date:
                    dates.add(current_date)
                if state not in (None, ""):
                    states[str(state)] += 1
        except Exception:
            continue

        if dates and states:
            found.append({
                "path": str(path),
                "row_count": rows,
                "unique_date_count": len(dates),
                "first_date": min(dates).isoformat(),
                "last_date": max(dates).isoformat(),
                "state_counts": dict(states),
            })

    found.sort(key=lambda item: (item["unique_date_count"], item["row_count"]), reverse=True)
    return found


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--r0-summary", required=True)
    parser.add_argument("--r0-contract", required=True)
    parser.add_argument("--market-data", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    r0_summary_path = Path(args.r0_summary).resolve()
    r0_contract_path = Path(args.r0_contract).resolve()
    market_path = Path(args.market_data).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    blockers: list[str] = []
    warnings: list[str] = []

    try:
        r0 = json.loads(r0_summary_path.read_text(encoding="utf-8"))
        contract = json.loads(r0_contract_path.read_text(encoding="utf-8"))
        market = inspect_market(market_path)
        engines = discover_weekly_engine(repo_root)
        weekly_outputs = find_existing_weekly_outputs(repo_root)

        if not r0.get("is_ready"):
            blockers.append("r0_not_ready")
        if market["unique_date_count"] < 1200:
            blockers.append(
                f"canonical_market_date_count_too_small:{market['unique_date_count']}"
            )
        if not engines:
            blockers.append("fred_weekly_engine_not_resolved")

        primary = engines[0] if engines else None
        likely_callable_functions = []
        if primary:
            for function in primary["functions"]:
                name = function["name"].lower()
                if any(token in name for token in ("build", "compute", "classify", "regime", "run")):
                    likely_callable_functions.append(function)

        if primary and not likely_callable_functions:
            blockers.append("weekly_engine_callable_not_resolved")

        proxy_contract = {
            "contract_id": "daily_market_session_execution_of_fred_weekly_logic_v1",
            "logic_source": primary["path"] if primary else None,
            "logic_source_sha256": primary["sha256"] if primary else None,
            "semantic_policy": "reuse_fred_weekly_logic_without_threshold_or_feature_changes",
            "cadence_change_only": True,
            "source_cadence": "weekly_market_proxy_evaluation",
            "target_cadence": "every_canonical_market_session",
            "market_input_source": str(market_path),
            "market_input_sha256": sha256(market_path),
            "lookback_policy": "same_lookbacks_as_fred_weekly_engine",
            "point_in_time_policy": "only_rows_dated_on_or_before_each_decision_date",
            "future_market_data": "prohibited",
            "quarterly_fred_anchor_policy": "same_as_existing_fred_weekly_engine",
            "threshold_changes": "prohibited",
            "feature_changes": "prohibited",
            "missing_input_policy": "preserve_existing_weekly_engine_behavior",
            "warmup_policy": "preserve_existing_weekly_engine_behavior_and_explicitly_label_unavailable_dates",
        }

        engine_resolution = {
            "weekly_engine_candidate_count": len(engines),
            "primary_engine_path": primary["path"] if primary else None,
            "primary_engine_sha256": primary["sha256"] if primary else None,
            "primary_engine_score": primary["score"] if primary else None,
            "primary_engine_functions": primary["functions"] if primary else [],
            "likely_callable_functions": likely_callable_functions,
            "primary_engine_constants": primary["constants"] if primary else [],
            "primary_engine_proxy_term_hits": primary["proxy_term_hits"] if primary else {},
            "existing_weekly_output_candidate_count": len(weekly_outputs),
        }

        daily_rows_path = output_dir / "signalforge_daily_regime_using_fred_weekly_logic_rows.jsonl"
        parity_csv = output_dir / "signalforge_daily_regime_weekly_date_parity.csv"

        # Do not invoke until a unique function/CLI signature and output contract are resolved.
        invocation_resolved = (
            primary is not None
            and len(likely_callable_functions) == 1
        )

        if not invocation_resolved:
            blockers.append(
                "weekly_engine_invocation_contract_not_unique:"
                f"candidate_functions_{len(likely_callable_functions)}"
            )

        daily_execution = {
            "canonical_market_date_count": market["unique_date_count"],
            "daily_regime_row_count": 0,
            "warmup_unavailable_date_count": 0,
            "future_data_violation_count": 0,
            "execution_completed": False,
            "reason": (
                "weekly_engine_invocation_contract_not_yet_unique"
                if blockers else None
            ),
        }

        parity_validation = {
            "existing_weekly_output_candidate_count": len(weekly_outputs),
            "weekly_dates_compared": 0,
            "exact_state_match_count": 0,
            "state_mismatch_count": 0,
            "parity_authorized": False,
            "highest_coverage_existing_weekly_output": (
                weekly_outputs[0] if weekly_outputs else None
            ),
        }

        proxy_lock_path = output_dir / "signalforge_daily_fred_weekly_logic_proxy_contract_lock.json"
        proxy_lock_path.write_text(
            json.dumps(proxy_contract, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        evidence_rows = []
        for engine in engines:
            for function in engine["functions"]:
                evidence_rows.append({
                    "engine_path": engine["path"],
                    "engine_sha256": engine["sha256"],
                    "engine_score": engine["score"],
                    "function_name": function["name"],
                    "function_args": "|".join(function["args"]),
                    "line_number": function["line_number"],
                    "is_likely_callable": function in likely_callable_functions,
                    "constants": "|".join(engine["constants"]),
                    "proxy_term_hits": json.dumps(engine["proxy_term_hits"], sort_keys=True),
                })

        engine_csv = output_dir / "signalforge_fred_weekly_engine_evidence.csv"
        write_csv(
            engine_csv,
            evidence_rows,
            [
                "engine_path", "engine_sha256", "engine_score",
                "function_name", "function_args", "line_number",
                "is_likely_callable", "constants", "proxy_term_hits",
            ],
        )

        # Emit an empty parity file with contract columns until execution.
        write_csv(
            parity_csv,
            [],
            [
                "date", "existing_weekly_state", "daily_engine_state",
                "exact_match", "existing_source", "daily_source",
            ],
        )

        disposition = {
            "corrected_stage_r1_contract_frozen": not any(
                item.startswith("r0_") or item.startswith("canonical_")
                for item in blockers
            ),
            "weekly_logic_daily_execution_authorized": False,
            "invocation_adapter_authorized": True,
            "stage_r2_daily_regime_promotion_authorized": False,
            "daily_behavior_rebuild_authorized": False,
            "strategy_rerun_authorized": False,
            "paper_candidate_change_authorized": False,
            "recommended_next_action": (
                "Inspect the primary Weekly engine function list and select the exact public "
                "entry point already used by the weekly workflow. Build one thin cadence adapter "
                "that loops canonical market dates and calls that function unchanged. Validate "
                "exact parity on historical weekly dates before accepting daily rows."
            ),
        }

        report_path = output_dir / "signalforge_full_calendar_pipeline_rebuild_stage_r1_daily_weekly_logic.md"
        lines = [
            "# SignalForge Corrected Stage R1 — Daily Cadence Using FRED Weekly Logic",
            "",
            f"- Ready: `{not blockers}`",
            f"- Blockers: `{len(blockers)}`",
            "",
            "## Architecture",
            "",
            "- The quarterly FRED pipeline remains the macro anchor.",
            "- The existing FRED Weekly engine remains the regime logic.",
            "- Only the evaluation cadence changes from weekly to every market session.",
            "- Features, thresholds, lookbacks, missing-data behavior, and labels remain unchanged.",
            "",
            "## Current result",
            "",
            "The engine and candidate callables were inventoried. Execution remains blocked "
            "until one exact existing public entry point is identified, avoiding a second "
            "implementation of the regime rules.",
            "",
            "## Boundaries",
            "",
            "- No daily regime rows generated yet.",
            "- No behavior or strategy stages executed.",
            "- No canonical or paper mutation.",
        ]
        if blockers:
            lines += ["", "## Blockers", ""] + [f"- `{item}`" for item in blockers]
        report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        summary = {
            "artifact_type": "signalforge_full_calendar_pipeline_rebuild_stage_r1_daily_weekly_logic_summary",
            "is_ready": not blockers,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": len(warnings),
            "warnings": warnings,
            "weekly_engine_resolution": engine_resolution,
            "proxy_contract": proxy_contract,
            "daily_execution": daily_execution,
            "parity_validation": parity_validation,
            "disposition": disposition,
            "paths": {
                "weekly_engine_evidence_csv": str(engine_csv),
                "weekly_proxy_contract_lock_json": str(proxy_lock_path),
                "daily_regime_rows_jsonl": str(daily_rows_path),
                "weekly_date_parity_csv": str(parity_csv),
                "report_markdown": str(report_path),
            },
            "canonical_source_mutated": False,
            "daily_regime_generated": False,
            "downstream_stage_executed": False,
            "paper_candidate_change_authorized": False,
        }

        (output_dir / "signalforge_full_calendar_pipeline_rebuild_stage_r1_daily_weekly_logic_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        if blockers:
            sys.exit(1)

    except Exception as exc:
        summary = {
            "artifact_type": "signalforge_full_calendar_pipeline_rebuild_stage_r1_daily_weekly_logic_summary",
            "is_ready": False,
            "blocker_count": 1,
            "blockers": [f"{type(exc).__name__}:{exc}"],
            "canonical_source_mutated": False,
            "daily_regime_generated": False,
            "downstream_stage_executed": False,
            "paper_candidate_change_authorized": False,
        }
        (output_dir / "signalforge_full_calendar_pipeline_rebuild_stage_r1_daily_weekly_logic_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print("--- corrected Stage R1 compact ---")
        print("is_ready: False")
        print("blocker_count: 1")
        print("--- blockers ---")
        print(summary["blockers"][0])
        raise


if __name__ == "__main__":
    main()
