"""Restore only the six Stage06-bound campaign option-chain outputs from verified Zstd retention."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
from tools.workflow.historical_replay import lossless_full_chain_storage_v100 as zstd_store

PACKAGE = ROOT / "artifacts/current_run/562_restore_campaign_d1_source_evidence_replay_v100"
SAMPLE = ROOT / "artifacts/current_run/561_date_stratified_d1_package_limit_research_v100/stratified_candidates_v100.jsonl"
RUNS = ROOT / "artifacts/current_run/operator_historical_runs/standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
DATES = ("2023-07-07", "2024-02-21", "2024-10-07", "2025-05-23", "2026-01-09", "2026-08-26")
RECEIPT = "zstd_retention_receipt_v101.json"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def line_count(path: Path) -> int:
    count = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            count += chunk.count(b"\n")
    return count


def main() -> int:
    if not SAMPLE.is_file():
        raise RuntimeError("PACKAGE_561_SAMPLE_MISSING")
    parents: dict[str, dict[str, str]] = {}
    campaign = []
    with SAMPLE.open("r", encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            ident = row["candidate_identity"]
            if ident.get("era") != "COMPLETE_VERIFIED_ISOLATED_HISTORICAL_CAMPAIGN":
                continue
            day = ident["decision_date"]
            provenance = row["parent_candidate"]["provenance"]
            source = provenance["option_chain_source"]
            digest = provenance["option_chain_source_sha256"]
            current = parents.setdefault(day, {"path": source, "sha256": digest})
            if current != {"path": source, "sha256": digest}:
                raise RuntimeError("CAMPAIGN_PARENT_SOURCE_IDENTITY_NOT_UNIQUE:" + day)
            campaign.append(row)
    if len(campaign) != 96 or set(parents) != set(DATES):
        raise RuntimeError("PACKAGE_561_CAMPAIGN_SAMPLE_SCOPE_MISMATCH")

    prepared = []
    required_bytes = 0
    before_receipts = {}
    for day in DATES:
        run_root = RUNS / f"run_{day}"
        target = Path(parents[day]["path"])
        expected = parents[day]["sha256"]
        marker_path = run_root / "engine/02_HISTORICAL_OPTION_CHAIN.COMPLETE.json"
        ledger_path = run_root / "workflow_ledger_v100.json"
        if target.resolve() != (run_root / "engine/historical_option_chain.jsonl").resolve():
            raise RuntimeError("PARENT_SOURCE_PATH_OUTSIDE_EXPECTED_DATE_ROOT:" + day)
        if not marker_path.is_file() or not ledger_path.is_file():
            raise RuntimeError("ORIGINAL_COMPLETION_EVIDENCE_MISSING:" + day)
        marker = json.loads(marker_path.read_text(encoding="utf-8-sig"))
        ledger = json.loads(ledger_path.read_text(encoding="utf-8-sig"))
        receipt_path = run_root / RECEIPT
        receipt_hash = sha(receipt_path)
        receipt = retention.verify_zstd_retention(run_root, day, ledger["source_manifest_sha256"])
        rows = [x for x in receipt["files"] if x.get("logical_relative_path") == "engine/historical_option_chain.jsonl"]
        if len(rows) != 1:
            raise RuntimeError("EXACT_CHAIN_RETENTION_RECORD_NOT_UNIQUE:" + day)
        record = rows[0]
        archive = (run_root / record["archive_relative_path"]).resolve()
        checks = {
            "retention_status_archived_verified": record.get("status") == "ARCHIVED_VERIFIED",
            "archive_physical_hash_matches_receipt": archive.is_file() and sha(archive) == record.get("stored_sha256"),
            "parent_hash_matches_decoded_hash": expected == record.get("raw_sha256"),
            "marker_hash_matches_decoded_hash": marker.get("output_sha256") == record.get("raw_sha256"),
            "marker_and_ledger_date_match": marker.get("decision_date") == day and ledger.get("decision_date") == day,
            "marker_path_matches_stage06_parent": Path(marker.get("output_path", "")).resolve() == target.resolve(),
        }
        if not all(checks.values()):
            raise RuntimeError("EXACT_ORIGINAL_SOURCE_BINDING_FAILED:" + day)
        if target.exists() or target.is_symlink():
            if target.is_file() and not target.is_symlink() and sha(target) == expected:
                state = "ALREADY_PRESENT_EXACT"
            else:
                raise RuntimeError("RESTORATION_TARGET_EXISTS_WITH_UNVERIFIED_BYTES:" + day)
        else:
            state = "RESTORE_REQUIRED"
        pending_path_chars = len(str(target)) + len(".pending.") + 12
        if pending_path_chars > retention.MAX_WINDOWS_PATH_CHARS:
            raise RuntimeError("WINDOWS_REHYDRATION_PATH_LIMIT_EXCEEDED:" + day)
        required_bytes += int(record["raw_bytes"]) if state == "RESTORE_REQUIRED" else 0
        before_receipts[day] = receipt_hash
        prepared.append({"date": day, "target": target, "expected_sha256": expected,
                         "expected_bytes": int(record["raw_bytes"]), "expected_rows": int(marker["canonical_chain_rows"]),
                         "record": record, "archive": archive, "receipt_path": receipt_path,
                         "completion_marker_path": marker_path, "completion_marker_sha256": sha(marker_path),
                         "receipt_sha256": receipt_hash, "source_manifest_sha256": ledger["source_manifest_sha256"],
                         "state": state, "checks": checks})

    free_before = shutil.disk_usage(ROOT).free
    if free_before < required_bytes + 64 * 1024 * 1024:
        raise RuntimeError("INSUFFICIENT_DISK_SPACE_FOR_EXACT_REHYDRATION")

    restored = []
    for item in prepared:
        target = item["target"]
        if item["state"] == "RESTORE_REQUIRED":
            zstd_store.materialize_record(item["archive"], target, item["expected_sha256"], item["expected_bytes"],
                                          maximum_bytes=item["expected_bytes"])
            state = "RESTORED_FROM_VERIFIED_ZSTD_RETENTION"
        else:
            state = item["state"]
        actual_sha = sha(target)
        actual_bytes = target.stat().st_size
        actual_rows = line_count(target)
        if actual_sha != item["expected_sha256"] or actual_bytes != item["expected_bytes"] or actual_rows != item["expected_rows"]:
            raise RuntimeError("RESTORED_SOURCE_POSTWRITE_VERIFICATION_FAILED:" + item["date"])
        if sha(item["receipt_path"]) != item["receipt_sha256"] or sha(item["completion_marker_path"]) != item["completion_marker_sha256"]:
            raise RuntimeError("RETENTION_OR_COMPLETION_EVIDENCE_CHANGED_DURING_RESTORATION:" + item["date"])
        restored.append({"date": item["date"], "restoration_status": state, "target_path": str(target),
                         "expected_original_sha256": item["expected_sha256"], "restored_physical_sha256": actual_sha,
                         "decoded_logical_sha256": item["record"]["raw_sha256"], "bytes": actual_bytes,
                         "rows": actual_rows, "retained_archive_path": str(item["archive"]),
                         "retained_archive_sha256": item["record"]["stored_sha256"],
                         "receipt_sha256_unchanged": item["receipt_sha256"],
                         "completion_marker_sha256_unchanged": item["completion_marker_sha256"],
                         "source_manifest_sha256": item["source_manifest_sha256"], "pre_restore_checks": item["checks"]})

    result = {"artifact_type": "campaign_d1_quote_chain_exact_restoration_v100",
              "decision": "CAMPAIGN_D_SOURCE_FILES_RESTORED_FROM_VERIFIED_RETENTION",
              "is_ready": True, "blocker_count": 0, "candidate_sample_rows": len(campaign),
              "restored_date_count": len(restored), "restored_dates": restored,
              "total_restored_logical_bytes": sum(x["bytes"] for x in restored),
              "available_disk_bytes_before_restore": free_before, "available_disk_bytes_after_restore": shutil.disk_usage(ROOT).free,
              "source_manifests_and_retention_receipts_mutated": False,
              "historical_construction_or_campaign_closure_mutated": False,
              "external_source_reconstruction": False, "next_action": "RERUN_ONLY_THE_SIX_CAMPAIGN_STRATA_WITH_THE_RESTORED_PARENT_D_SOURCES"}
    out = PACKAGE / "source_restoration_result_v100.json"
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
