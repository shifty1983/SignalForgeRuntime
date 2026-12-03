"""Generalized single-date realized-outcome materializer.

The accepted canary module remains the economic core. This owner supplies the
full-range date interface, normalized partitions, provenance, and checkpoints.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import zstandard as zstd

from tools.workflow.historical_replay.build_bounded_realized_outcome_materialization_canary_v100 import build_once

POLICIES = ("HORIZON_TERMINAL_EXECUTABLE", "HORIZON_TERMINAL_MIDPOINT_CONTROL", "EXPIRATION_TERMINAL_EXECUTABLE")
MATERIALIZER_VERSION = "realized_outcome_materializer_v100"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _atomic_text(path: Path, rows: list[dict]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8")
    if not tmp.read_text(encoding="utf-8").strip():
        raise ValueError("empty materialization partition")
    os.replace(tmp, path)


def _atomic_zstd(path: Path, rows: list[dict]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    compressor = zstd.ZstdCompressor(level=3)
    with tmp.open("wb") as raw, compressor.stream_writer(raw) as stream:
        for row in rows:
            stream.write((json.dumps(row, sort_keys=True) + "\n").encode("utf-8"))
    if tmp.stat().st_size == 0:
        raise ValueError("empty compressed materialization partition")
    os.replace(tmp, path)


def materialize_realized_outcomes_for_decision_date(decision_date: str, frozen_parent_partition: list[dict], accepted_local_authorities: dict, output_root: Path, resume_state: dict | None = None) -> dict:
    """Materialize one arbitrary date; callers own chronological orchestration."""
    if not decision_date or any(row.get("decision_date") != decision_date for row in frozen_parent_partition):
        raise ValueError("parent partition date mismatch")
    output_root = Path(output_root)
    date_root = output_root / decision_date
    if (date_root / "DATE.COMPLETE.json").exists():
        return json.loads((date_root / "DATE.COMPLETE.json").read_text(encoding="utf-8"))
    date_root.mkdir(parents=True, exist_ok=True)
    work = date_root / "working"
    multipliers = accepted_local_authorities["multipliers"]
    raw_path = date_root / "raw_future_observation_path.jsonl.zst"
    raw_checkpoint = date_root / "RAW_FUTURE_OBSERVATION_PATH.COMPLETE.json"
    reused_raw = raw_path.exists() and raw_checkpoint.exists() and (work / "realized_outcomes.jsonl").exists()
    core = None if reused_raw else build_once(work, {decision_date: frozen_parent_partition}, multipliers, (decision_date,))
    raw_rows = [json.loads(line) for line in (work / "raw_future_paths.jsonl").open(encoding="utf-8")]
    outcome_rows = [json.loads(line) for line in (work / "realized_outcomes.jsonl").open(encoding="utf-8")]
    if not reused_raw:
        _atomic_zstd(raw_path, raw_rows)
        raw_checkpoint.write_text(json.dumps({"status": "COMPLETE", "rows": len(raw_rows), "sha256": sha256(raw_path)}, indent=2) + "\n", encoding="utf-8")
    policy_paths = {}
    for policy in POLICIES:
        rows = [row for row in outcome_rows if row["outcome_policy_id"] == policy]
        if len(rows) != len(frozen_parent_partition):
            raise ValueError(f"policy row count mismatch: {policy}")
        path = date_root / f"realized_outcome_policy_results_{policy}.jsonl.zst"
        _atomic_zstd(path, rows)
        policy_paths[policy] = {"path": str(path), "sha256": sha256(path), "rows": len(rows)}
    provenance = {"decision_date": decision_date, "parent_row_count": len(frozen_parent_partition), "matched_parent_count": len(frozen_parent_partition), "parent_freeze_sha256": accepted_local_authorities["parent_freeze_sha256"], "outcome_contract_sha256": accepted_local_authorities["outcome_contract_sha256"], "raw_path": str(raw_path), "raw_path_sha256": sha256(raw_path), "policy_result_shas": policy_paths, "source_authorities": accepted_local_authorities.get("source_authorities", {}), "materializer_version": MATERIALIZER_VERSION, "classification_counts": {policy: {} for policy in POLICIES}, "completion_state": "VALIDATED_PROMOTED", "resume_state": resume_state or {}}
    provenance_path = date_root / "provenance.json"
    _atomic_text(provenance_path, [provenance])
    complete = {"status": "COMPLETE", "decision_date": decision_date, "parent_rows": len(frozen_parent_partition), "raw_path_sha256": sha256(raw_path), "policy_result_shas": policy_paths, "provenance_sha256": sha256(provenance_path), "raw_path_reused": reused_raw}
    complete_path = date_root / "DATE.COMPLETE.json"
    complete_path.write_text(json.dumps(complete, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for path in work.glob("*.tmp"):
        path.unlink()
    return complete
