#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

LEGACY_FRED_PATHS = (
    "artifacts/fred_regime_pipeline/signalforge_fred_regime_pipeline.json",
    r"artifacts\fred_regime_pipeline\signalforge_fred_regime_pipeline.json",
)

LEGACY_OUTPUT_PATHS = (
    "artifacts/qc_replay_5y_historical_regime_date_map",
    r"artifacts\qc_replay_5y_historical_regime_date_map",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def inspect_fred(path: Path) -> dict[str, Any]:
    payload = load_json(path)

    if not isinstance(payload, dict):
        raise RuntimeError("canonical_fred_regime_top_level_not_object")

    rows = payload.get("regime_rows")
    if not isinstance(rows, list):
        raise RuntimeError("canonical_fred_regime_rows_not_resolved")

    required = {
        "artifact_type",
        "is_ready",
        "status",
        "regime_rows",
        "regime_row_count",
    }
    missing = sorted(required - set(payload.keys()))

    return {
        "path": str(path),
        "sha256": sha256(path),
        "size_bytes": path.stat().st_size,
        "artifact_type": payload.get("artifact_type"),
        "status": payload.get("status"),
        "is_ready": payload.get("is_ready"),
        "regime_row_count_declared": payload.get("regime_row_count"),
        "regime_row_count_observed": len(rows),
        "latest_date": payload.get("latest_date"),
        "missing_required_top_level_keys": missing,
    }


def replace_literal(source: str, old_values: tuple[str, ...], new_value: str) -> tuple[str, int]:
    count = 0
    output = source
    for old in old_values:
        occurrences = output.count(old)
        if occurrences:
            output = output.replace(old, new_value)
            count += occurrences
    return output, count


def inventory_files(root: Path) -> list[dict[str, Any]]:
    rows = []
    if not root.exists():
        return rows

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue

        rows.append({
            "path": str(path),
            "relative_path": str(path.relative_to(root)),
            "size_bytes": stat.st_size,
            "suffix": path.suffix.lower(),
            "sha256": sha256(path) if stat.st_size <= 100_000_000 else "",
        })

    rows.sort(key=lambda row: row["size_bytes"], reverse=True)
    return rows


def derive_date_coverage(path: Path) -> dict[str, Any]:
    result = {
        "candidate_path": str(path),
        "row_count": None,
        "unique_date_count": None,
        "first_date": None,
        "last_date": None,
    }

    try:
        payload = load_json(path)
    except Exception:
        return result

    rows = []
    if isinstance(payload, list):
        rows = [row for row in payload if isinstance(row, dict)]
    elif isinstance(payload, dict):
        for key in (
            "rows",
            "regime_rows",
            "historical_regime_date_map",
            "historical_regime_rows",
            "items",
            "data",
        ):
            value = payload.get(key)
            if isinstance(value, list):
                rows = [row for row in value if isinstance(row, dict)]
                if rows:
                    break

    dates = set()
    for row in rows:
        value = (
            row.get("quote_date")
            or row.get("date")
            or row.get("decision_date")
            or row.get("as_of_date")
        )
        if value not in (None, ""):
            dates.add(str(value)[:10])

    result.update({
        "row_count": len(rows),
        "unique_date_count": len(dates),
        "first_date": min(dates) if dates else None,
        "last_date": max(dates) if dates else None,
    })
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--r1b-artifact-root", required=True)
    parser.add_argument("--shadow-producer", required=True)
    parser.add_argument("--patch-lock", required=True)
    parser.add_argument("--canonical-fred-regime", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    r1b_root = Path(args.r1b_artifact_root).resolve()
    source_shadow = Path(args.shadow_producer).resolve()
    patch_lock_path = Path(args.patch_lock).resolve()
    fred_path = Path(args.canonical_fred_regime).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    blockers: list[str] = []
    warnings: list[str] = []

    stdout_path = output_dir / "r1b_shadow_stdout.txt"
    stderr_path = output_dir / "r1b_shadow_stderr.txt"
    executed_shadow_path = output_dir / "build_historical_regime_date_map_r1b_contract_resolved_shadow.py"
    shadow_output_root = output_dir / "daily_regime_shadow_output"

    try:
        patch_lock = load_json(patch_lock_path)
        if not patch_lock.get("execution_authorized"):
            blockers.append("r1b_patch_execution_not_authorized")

        fred = inspect_fred(fred_path)
        if fred["missing_required_top_level_keys"]:
            blockers.append(
                "canonical_fred_regime_schema_missing:"
                + ",".join(fred["missing_required_top_level_keys"])
            )
        if fred["is_ready"] is not True:
            blockers.append("canonical_fred_regime_not_ready")
        if fred["regime_row_count_declared"] != fred["regime_row_count_observed"]:
            blockers.append("canonical_fred_regime_row_count_mismatch")

        source = source_shadow.read_text(encoding="utf-8")

        fred_literal = str(fred_path).replace("\\", "\\\\")
        patched, fred_replace_count = replace_literal(
            source,
            LEGACY_FRED_PATHS,
            fred_literal,
        )

        output_literal = str(shadow_output_root).replace("\\", "\\\\")
        patched, output_replace_count = replace_literal(
            patched,
            LEGACY_OUTPUT_PATHS,
            output_literal,
        )

        if fred_replace_count != 1:
            blockers.append(
                f"legacy_fred_path_replacement_count_not_one:{fred_replace_count}"
            )

        # Output replacement may be zero if output is CLI-derived. That is not fatal,
        # but execution must then be checked for mutation of the old path.
        if output_replace_count == 0:
            warnings.append("legacy_output_path_literal_not_found")

        ast.parse(patched)
        executed_shadow_path.write_text(patched, encoding="utf-8")

        compile_result = subprocess.run(
            [sys.executable, "-m", "py_compile", str(executed_shadow_path)],
            cwd=repo_root,
            capture_output=True,
            text=True,
        )
        if compile_result.returncode != 0:
            blockers.append("contract_resolved_shadow_compile_failed")

        old_output = repo_root / "artifacts" / "qc_replay_5y_historical_regime_date_map"
        old_output_before = {}
        if old_output.exists():
            for path in old_output.rglob("*"):
                if path.is_file():
                    try:
                        old_output_before[str(path)] = (
                            path.stat().st_size,
                            path.stat().st_mtime_ns,
                        )
                    except OSError:
                        pass

        return_code = None
        if not blockers:
            env = os.environ.copy()
            env["PYTHONPATH"] = str(repo_root / "src") + os.pathsep + env.get("PYTHONPATH", "")
            env["SIGNALFORGE_R1B_CANONICAL_MARKET_DATA"] = str(
                repo_root
                / "data"
                / "canonical"
                / "signalforge_pipeline"
                / "00_qc_source_root"
                / "source_raw"
                / "market_price"
                / "signalforge_qc_replay_market_price_behavior_input.json"
            )

            process = subprocess.run(
                [sys.executable, str(executed_shadow_path)],
                cwd=repo_root,
                env=env,
                capture_output=True,
                text=True,
            )
            return_code = process.returncode
            stdout_path.write_text(process.stdout, encoding="utf-8")
            stderr_path.write_text(process.stderr, encoding="utf-8")

            if process.returncode != 0:
                first_line = next(
                    (
                        line.strip()
                        for line in (process.stderr + "\n" + process.stdout).splitlines()
                        if line.strip()
                    ),
                    "unknown_error",
                )
                blockers.append(
                    f"r1b_shadow_execution_failed:{first_line[:300]}"
                )

        old_output_changed = False
        if old_output.exists():
            for path in old_output.rglob("*"):
                if not path.is_file():
                    continue
                try:
                    current = (path.stat().st_size, path.stat().st_mtime_ns)
                except OSError:
                    continue
                if old_output_before.get(str(path)) != current:
                    old_output_changed = True
                    break

        if old_output_changed:
            blockers.append("legacy_output_directory_mutated")

        inventory = inventory_files(shadow_output_root)

        # If the producer ignored the isolated output replacement, inventory newly
        # created JSON files beneath this stage's output directory instead.
        if not inventory:
            inventory = [
                row
                for row in inventory_files(output_dir)
                if Path(row["path"]) not in {
                    stdout_path,
                    stderr_path,
                    executed_shadow_path,
                }
            ]

        date_candidates = []
        for row in inventory:
            path = Path(row["path"])
            if path.suffix.lower() == ".json":
                coverage = derive_date_coverage(path)
                if coverage["unique_date_count"]:
                    date_candidates.append(coverage)

        date_candidates.sort(
            key=lambda item: item["unique_date_count"] or 0,
            reverse=True,
        )
        best_coverage = date_candidates[0] if date_candidates else None

        output_csv = output_dir / "r1b_shadow_output_inventory.csv"
        with output_csv.open("w", encoding="utf-8", newline="") as handle:
            fields = [
                "path",
                "relative_path",
                "size_bytes",
                "suffix",
                "sha256",
            ]
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(inventory)

        fred_resolution = fred | {
            "legacy_expected_path": (
                "artifacts/fred_regime_pipeline/"
                "signalforge_fred_regime_pipeline.json"
            ),
            "legacy_path_exists": (
                repo_root
                / "artifacts"
                / "fred_regime_pipeline"
                / "signalforge_fred_regime_pipeline.json"
            ).exists(),
            "contract_resolved": fred_replace_count == 1,
        }

        patch_validation = {
            "source_shadow_path": str(source_shadow),
            "source_shadow_sha256": sha256(source_shadow),
            "executed_shadow_path": str(executed_shadow_path),
            "executed_shadow_sha256": (
                sha256(executed_shadow_path)
                if executed_shadow_path.exists()
                else None
            ),
            "legacy_fred_path_replacement_count": fred_replace_count,
            "legacy_output_path_replacement_count": output_replace_count,
            "python_syntax_valid": True,
            "compile_return_code": compile_result.returncode,
            "original_shadow_mutated": False,
            "original_producer_mutated": False,
            "weekly_logic_changed": False,
        }

        execution_result = {
            "execution_attempted": return_code is not None,
            "return_code": return_code,
            "stdout_bytes": stdout_path.stat().st_size if stdout_path.exists() else 0,
            "stderr_bytes": stderr_path.stat().st_size if stderr_path.exists() else 0,
            "legacy_output_directory_mutated": old_output_changed,
            "isolated_output_root": str(shadow_output_root),
        }

        output_summary = {
            "output_file_count": len(inventory),
            "output_total_bytes": sum(row["size_bytes"] for row in inventory),
            "best_date_coverage_candidate": best_coverage,
            "date_candidate_count": len(date_candidates),
        }

        execution_lock = {
            "artifact_type": "signalforge_r1b_contract_input_execution_lock",
            "contract_id": "r1b_canonical_fred_input_execution_v1",
            "fred_input_resolution": fred_resolution,
            "shadow_patch_validation": patch_validation,
            "execution_result": execution_result,
            "output_inventory": output_summary,
            "output_files": inventory,
            "promotion_authorized": False,
            "weekly_parity_validation_required": True,
            "canonical_mutation": False,
            "paper_candidate_change": False,
        }
        lock_path = output_dir / "signalforge_r1b_contract_input_execution_lock.json"
        lock_path.write_text(
            json.dumps(execution_lock, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        disposition = {
            "contract_resolved_execution_complete": not blockers,
            "daily_regime_promotion_authorized": False,
            "weekly_parity_audit_authorized": not blockers,
            "daily_behavior_rebuild_authorized": False,
            "recommended_next_action": (
                "If execution completed, validate output coverage, point-in-time source "
                "dates, and exact parity on every frozen weekly baseline date before "
                "promoting the daily regime calendar."
                if not blockers
                else "Resolve only the first execution blocker and rerun this stage."
            ),
        }

        report_path = output_dir / "signalforge_full_calendar_pipeline_rebuild_stage_r1b_contract_input_execution.md"
        report_path.write_text(
            "\n".join(
                [
                    "# SignalForge R1B Contract-Resolved Input Execution",
                    "",
                    f"- Ready: `{not blockers}`",
                    f"- Canonical FRED input: `{fred_path}`",
                    f"- FRED SHA-256: `{fred['sha256']}`",
                    f"- Shadow return code: `{return_code}`",
                    f"- Output files: `{len(inventory)}`",
                    "",
                    "The original producer and original R1B shadow are unchanged. "
                    "Only the executed copy resolves the stale FRED path to the "
                    "canonical support artifact.",
                ]
            ) + "\n",
            encoding="utf-8",
        )

        summary = {
            "artifact_type": "signalforge_full_calendar_pipeline_rebuild_stage_r1b_contract_input_execution_summary",
            "is_ready": not blockers,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": len(warnings),
            "warnings": warnings,
            "fred_input_resolution": fred_resolution,
            "shadow_patch_validation": patch_validation,
            "execution_result": execution_result,
            "output_inventory": output_summary,
            "disposition": disposition,
            "paths": {
                "executed_shadow_producer": str(executed_shadow_path),
                "shadow_stdout_txt": str(stdout_path),
                "shadow_stderr_txt": str(stderr_path),
                "output_inventory_csv": str(output_csv),
                "execution_lock_json": str(lock_path),
                "report_markdown": str(report_path),
            },
            "files_deleted": 0,
            "canonical_source_mutated": False,
            "original_producer_mutated": False,
            "paper_candidate_change_authorized": False,
        }

        (output_dir / "signalforge_full_calendar_pipeline_rebuild_stage_r1b_contract_input_execution_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        if blockers:
            sys.exit(1)

    except Exception as exc:
        summary = {
            "artifact_type": "signalforge_full_calendar_pipeline_rebuild_stage_r1b_contract_input_execution_summary",
            "is_ready": False,
            "blocker_count": 1,
            "blockers": [f"{type(exc).__name__}:{exc}"],
            "files_deleted": 0,
            "canonical_source_mutated": False,
            "original_producer_mutated": False,
            "paper_candidate_change_authorized": False,
        }
        (output_dir / "signalforge_full_calendar_pipeline_rebuild_stage_r1b_contract_input_execution_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print("--- R1B contract-input execution compact ---")
        print("is_ready: False")
        print("blocker_count: 1")
        print("--- blockers ---")
        print(summary["blockers"][0])
        raise


if __name__ == "__main__":
    main()
