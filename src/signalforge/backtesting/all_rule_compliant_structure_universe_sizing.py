from __future__ import annotations

import csv
import hashlib
import json
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping

from signalforge.engines.strategy_selection.all_rule_compliant_structure_universe import (
    SCHEMA_VERSION,
    candidate_id,
    candidate_strategy,
    control_is_rule_compliant,
    summarize_candidate_structures,
)


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="ignore") as handle:
        for line_number, line in enumerate(handle, 1):
            stripped = line.strip()
            if not stripped:
                continue
            value = json.loads(stripped)
            if isinstance(value, dict):
                yield value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: list[Mapping[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _existing_path(value: Any) -> Path | None:
    if value in (None, ""):
        return None
    path = Path(str(value))
    return path if path.is_file() else None


def discover_construction_source(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    candidates: list[tuple[int, float, Path, dict[str, Any]]] = []
    for path in repo_root.glob("artifacts/**/signalforge_feature_native_historical_strategy_leg_selection_summary.json"):
        try:
            summary = read_json(path)
        except Exception:
            continue
        if summary.get("is_ready") is not True:
            continue
        inputs = summary.get("inputs") or {}
        paths = summary.get("paths") or {}
        if not all(
            _existing_path(value) is not None
            for value in (
                inputs.get("qualified_candidate_rows_path"),
                inputs.get("option_rows_path"),
                paths.get("selected_rows_path"),
            )
        ):
            continue
        candidates.append((int(summary.get("selected_leg_row_count") or 0), path.stat().st_mtime, path, summary))
    if not candidates:
        raise FileNotFoundError("No ready feature-native leg-selection summary with live inputs was found.")
    _, _, path, summary = sorted(candidates, key=lambda item: (item[0], item[1]), reverse=True)[0]
    return path, summary


def _candidate_key(row: Mapping[str, Any]) -> tuple[str, str]:
    symbol = str(row.get("symbol") or row.get("underlying_symbol") or "").upper()
    date = str(row.get("decision_date") or row.get("date") or "")[:10]
    return symbol, date


def _control_map(path: Path) -> tuple[dict[str, dict[str, Any]], int]:
    result: dict[str, dict[str, Any]] = {}
    duplicates = 0
    for row in read_jsonl(path):
        key = str(row.get("source_strategy_candidate_id") or row.get("strategy_candidate_id") or row.get("candidate_row_id") or "")
        if not key:
            continue
        if key in result:
            duplicates += 1
        result[key] = row
    return result, duplicates


def _percentile(values: list[int], fraction: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def run_sizing(*, repo_root: Path, output_dir: Path, max_spread_pct: float = 0.50, exit_buffer_days: int = 1, sample_per_strategy_horizon: int = 25) -> dict[str, Any]:
    from signalforge.engines.strategy_selection import leg_execution_rule_alignment as alignment
    from signalforge.engines.strategy_selection import leg_selection

    output_dir.mkdir(parents=True, exist_ok=True)
    source_summary_path, source_summary = discover_construction_source(repo_root)
    inputs = source_summary["inputs"]
    source_paths = source_summary["paths"]
    candidate_path = Path(inputs["qualified_candidate_rows_path"])
    option_path = Path(inputs["option_rows_path"])
    control_path = Path(source_paths["selected_rows_path"])

    candidates = list(read_jsonl(candidate_path))
    needed = {_candidate_key(row) for row in candidates}
    needed.discard(("", ""))
    print(f"[inputs] candidates={len(candidates):,} symbol_dates={len(needed):,}", flush=True)
    option_index, option_stats = leg_selection._build_option_index(option_rows_path=option_path, needed_symbol_dates=needed)
    print(f"[options] indexed={option_stats['indexed_option_row_count']:,} source={option_stats['source_option_row_count']:,}", flush=True)
    controls, control_duplicates = _control_map(control_path)
    strategy_map = alignment.load_default_base_strategy_map()

    counts_path = output_dir / "signalforge_all_rule_compliant_structure_candidate_counts.jsonl"
    sample_path = output_dir / "signalforge_all_rule_compliant_structure_sample.jsonl"
    mismatch_path = output_dir / "signalforge_all_rule_compliant_structure_control_mismatches.jsonl"
    strategy_horizon: dict[tuple[str, int], Counter[str]] = defaultdict(Counter)
    state_counts: Counter[str] = Counter()
    structure_counts: list[int] = []
    total_structures = 0
    total_leg_rows = 0
    candidates_with_structures = 0
    duplicate_candidate_ids = 0
    seen_ids: set[str] = set()
    control_checked = 0
    control_compliant = 0
    control_mismatches = 0
    samples_written = 0
    sample_json_bytes = 0
    sample_group_counts: Counter[tuple[str, int]] = Counter()
    started = time.monotonic()

    with counts_path.open("w", encoding="utf-8", newline="\n") as counts_handle, sample_path.open("w", encoding="utf-8", newline="\n") as sample_handle, mismatch_path.open("w", encoding="utf-8", newline="\n") as mismatch_handle:
        for index, candidate in enumerate(candidates, 1):
            cid = candidate_id(candidate)
            if cid in seen_ids:
                duplicate_candidate_ids += 1
            seen_ids.add(cid)
            strategy = candidate_strategy(candidate)
            holding = int(float(candidate.get("holding_period_days") or 0))
            options = option_index.get(_candidate_key(candidate), [])
            result = summarize_candidate_structures(
                candidate,
                list(options),
                strategy_map=strategy_map,
                max_spread_pct=max_spread_pct,
                exit_buffer_days=exit_buffer_days,
                sample_limit=1,
                leg_selection_module=leg_selection,
                alignment_module=alignment,
            )
            total_structures += result.structure_count
            total_leg_rows += result.leg_row_count
            structure_counts.append(result.structure_count)
            candidates_with_structures += int(result.structure_count > 0)
            state_counts[result.enumeration_state] += 1
            key = (strategy, holding)
            strategy_horizon[key]["candidate_count"] += 1
            strategy_horizon[key]["candidate_with_structure_count"] += int(result.structure_count > 0)
            strategy_horizon[key]["structure_count"] += result.structure_count
            strategy_horizon[key]["leg_row_count"] += result.leg_row_count

            control = controls.get(cid)
            control_state = "not_current_control"
            control_reasons: list[str] = []
            if control is not None:
                control_checked += 1
                ok, control_reasons = control_is_rule_compliant(
                    candidate,
                    control,
                    list(options),
                    strategy_map=strategy_map,
                    max_spread_pct=max_spread_pct,
                    exit_buffer_days=exit_buffer_days,
                    leg_selection_module=leg_selection,
                    alignment_module=alignment,
                )
                control_state = "control_rule_compliant" if ok else "control_not_rule_compliant"
                control_compliant += int(ok)
                if not ok:
                    control_mismatches += 1
                    mismatch_handle.write(json.dumps({"source_strategy_candidate_id": cid, "strategy": strategy, "holding_period_days": holding, "reasons": control_reasons}, sort_keys=True) + "\n")

            count_row = {
                "schema_version": SCHEMA_VERSION,
                "source_strategy_candidate_id": cid,
                "symbol": candidate.get("symbol") or candidate.get("underlying_symbol"),
                "decision_date": str(candidate.get("decision_date") or candidate.get("date") or "")[:10],
                "strategy": strategy,
                "holding_period_days": holding,
                "map_status": candidate.get("map_status") or candidate.get("strategy_map_status"),
                "structure_count": result.structure_count,
                "leg_row_count": result.leg_row_count,
                "expiration_count_with_structures": result.expiration_count_with_structures,
                "enumeration_state": result.enumeration_state,
                "block_reasons": list(result.block_reasons),
                "current_control_state": control_state,
            }
            counts_handle.write(json.dumps(count_row, sort_keys=True, separators=(",", ":")) + "\n")
            if sample_group_counts[key] < sample_per_strategy_horizon:
                for sample in result.sample_structures:
                    if sample_group_counts[key] >= sample_per_strategy_horizon:
                        break
                    sample_row = dict(sample)
                    sample_row.update({"symbol": count_row["symbol"], "decision_date": count_row["decision_date"]})
                    encoded = json.dumps(sample_row, sort_keys=True, separators=(",", ":"))
                    sample_handle.write(encoded + "\n")
                    samples_written += 1
                    sample_group_counts[key] += 1
                    sample_json_bytes += len(encoded.encode("utf-8")) + 1

            if index % 1000 == 0 or index == len(candidates):
                elapsed = max(time.monotonic() - started, 0.001)
                rate = index / elapsed
                eta_minutes = (len(candidates) - index) / max(rate, 0.001) / 60.0
                print(f"[sizing] {index:,}/{len(candidates):,} ({100*index/len(candidates):.1f}%) structures={total_structures:,} rate={rate:.1f}/s eta={eta_minutes:.1f}m", flush=True)

    table_rows = []
    for (strategy, holding), values in sorted(strategy_horizon.items()):
        candidates_n = values["candidate_count"]
        structures_n = values["structure_count"]
        table_rows.append({
            "strategy": strategy,
            "holding_period_days": holding,
            "candidate_count": candidates_n,
            "candidate_with_structure_count": values["candidate_with_structure_count"],
            "candidate_coverage": values["candidate_with_structure_count"] / candidates_n if candidates_n else 0.0,
            "structure_count": structures_n,
            "leg_row_count": values["leg_row_count"],
            "average_structures_per_candidate": structures_n / candidates_n if candidates_n else 0.0,
        })
    strategy_path = output_dir / "signalforge_all_rule_compliant_structure_strategy_horizon_sizing.csv"
    write_csv(strategy_path, table_rows, ["strategy", "holding_period_days", "candidate_count", "candidate_with_structure_count", "candidate_coverage", "structure_count", "leg_row_count", "average_structures_per_candidate"])

    average_sample_bytes = sample_json_bytes / samples_written if samples_written else 0.0
    estimated_jsonl_bytes = int(total_structures * average_sample_bytes)
    estimated_parquet_bytes_low = int(estimated_jsonl_bytes * 0.12)
    estimated_parquet_bytes_high = int(estimated_jsonl_bytes * 0.30)
    checks = {
        "source_summary_ready": source_summary.get("is_ready") is True,
        "candidate_count_matches_source": len(candidates) == int(source_summary.get("input_qualified_candidate_row_count") or len(candidates)),
        "all_candidates_classified": sum(state_counts.values()) == len(candidates),
        "duplicate_candidate_ids_zero": duplicate_candidate_ids == 0,
        "control_duplicate_ids_zero": control_duplicates == 0,
        "all_current_controls_checked": control_checked == len(controls),
        "all_current_controls_rule_compliant": control_mismatches == 0,
        "structure_count_positive": total_structures > 0,
        "performance_admission_gate_absent": True,
        "canonical_mutation_not_performed": True,
    }
    blockers = [key for key, value in checks.items() if not value]
    summary = {
        "adapter_type": "all_rule_compliant_structure_universe_sizing_builder",
        "artifact_type": "signalforge_all_rule_compliant_structure_universe_sizing",
        "schema_version": "signalforge_all_rule_compliant_structure_universe_sizing.v1",
        "contract": "all_rule_compliant_structure_universe_sizing",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_candidate_row_count": len(candidates),
        "needed_symbol_date_count": len(needed),
        "candidate_with_structure_count": candidates_with_structures,
        "candidate_without_structure_count": len(candidates) - candidates_with_structures,
        "estimated_total_structure_count": total_structures,
        "estimated_total_leg_row_count": total_leg_rows,
        "current_control_row_count": len(controls),
        "current_control_checked_count": control_checked,
        "current_control_rule_compliant_count": control_compliant,
        "current_control_mismatch_count": control_mismatches,
        "enumeration_state_counts": dict(sorted(state_counts.items())),
        "structure_count_distribution": {
            "minimum": min(structure_counts) if structure_counts else None,
            "median": statistics.median(structure_counts) if structure_counts else None,
            "p90": _percentile(structure_counts, 0.90),
            "p95": _percentile(structure_counts, 0.95),
            "p99": _percentile(structure_counts, 0.99),
            "maximum": max(structure_counts) if structure_counts else None,
        },
        "storage_projection": {
            "sample_structure_row_count": samples_written,
            "average_compact_jsonl_structure_bytes": average_sample_bytes,
            "estimated_compact_jsonl_bytes": estimated_jsonl_bytes,
            "estimated_normalized_parquet_bytes_low": estimated_parquet_bytes_low,
            "estimated_normalized_parquet_bytes_high": estimated_parquet_bytes_high,
            "interpretation": "Sizing projection only. Full generation should use normalized structure and leg Parquet tables rather than repeating candidate context in JSONL.",
        },
        "enumeration_contract": {
            "universe": "every structure allowed by current strategy geometry and base execution entry rules",
            "arbitrary_combination_cap": None,
            "performance_filter": "none",
            "outcome_sign_filter": "none",
            "current_first_compliant_structure_preserved_as_control": True,
            "same_expiration_lifecycle_policy": "scheduled_close_common_date.planning_25pct_fees.v1",
            "calendar_lifecycle_policy": "calendar_close_before_front_expiry.planning_25pct_fees.contract_only.v1",
            "diagonal_lifecycle_policy": "diagonal_close_before_front_expiry.planning_25pct_fees.contract_only.v1",
        },
        "option_index": option_stats,
        "inputs": {
            "construction_summary_path": str(source_summary_path),
            "construction_summary_sha256": sha256(source_summary_path),
            "qualified_candidate_rows_path": str(candidate_path),
            "qualified_candidate_rows_sha256": sha256(candidate_path),
            "option_rows_path": str(option_path),
            "option_rows_sha256": sha256(option_path),
            "current_control_rows_path": str(control_path),
            "current_control_rows_sha256": sha256(control_path),
        },
        "parameters": {"max_spread_pct": max_spread_pct, "exit_buffer_days": exit_buffer_days, "sample_per_strategy_horizon": sample_per_strategy_horizon},
        "paths": {
            "candidate_counts_path": str(counts_path),
            "strategy_horizon_sizing_path": str(strategy_path),
            "sample_path": str(sample_path),
            "control_mismatches_path": str(mismatch_path),
            "summary_path": str(output_dir / "signalforge_all_rule_compliant_structure_universe_sizing_summary.json"),
        },
        "recommended_next_action": "review total structure/storage sizing, then materialize normalized structure and leg Parquet tables",
        "canonical_mutation_policy": "none",
        "performance_admission_gate": "none",
        "expectancy_trained": False,
        "promotion_performed": False,
        "commit_performed": False,
    }
    write_json(Path(summary["paths"]["summary_path"]), summary)
    return summary
