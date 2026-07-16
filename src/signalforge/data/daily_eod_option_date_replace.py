from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO


STRUCTURAL_SURFACE_REPAIR_REASON = (
    "structural_option_surface_v2_coverage_repair"
)
SCHEMA_VERSION = "signalforge_option_date_replace.v1"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(8 * 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object: {path}")
    return value


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        path.name
        + ".tmp."
        + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
    )
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def row_date(row: dict[str, Any]) -> str | None:
    for field in ("quote_date", "date", "as_of_date", "market_date"):
        value = row.get(field)
        if value not in (None, ""):
            return str(value)[:10]
    return None


def resolve_structural_surface_repair_context(
    *,
    queue_path: Path,
    run_dates: list[str],
) -> dict[str, Any] | None:
    if len(run_dates) != 1 or not queue_path.is_file():
        return None

    queue = load_json(queue_path)
    target_date = str(run_dates[0])
    matches = [
        entry
        for entry in queue.get("sessions", [])
        if isinstance(entry, dict)
        and str(entry.get("run_date")) == target_date
    ]
    if len(matches) != 1:
        return None

    history = matches[0].get("repair_history")
    if not isinstance(history, list) or not history:
        return None

    latest = history[-1]
    if not isinstance(latest, dict):
        return None

    reason = str(latest.get("reason") or "")
    if reason != STRUCTURAL_SURFACE_REPAIR_REASON:
        return None

    return {
        "mode": "atomic_replace_exact_date",
        "reason": reason,
        "target_date": target_date,
        "repair_history_entry": latest,
    }


def scan_delta(
    *,
    delta_jsonl: Path,
    target_date: str,
) -> dict[str, Any]:
    digest = hashlib.sha256()
    row_count = 0
    date_mismatch_count = 0
    parse_failure_count = 0
    non_object_count = 0
    ends_with_newline = False
    last_byte = b""

    with delta_jsonl.open("rb") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            digest.update(raw_line)
            if raw_line:
                last_byte = raw_line[-1:]
            if not raw_line.strip():
                continue
            row_count += 1
            try:
                row = json.loads(raw_line)
            except json.JSONDecodeError:
                parse_failure_count += 1
                continue
            if not isinstance(row, dict):
                non_object_count += 1
                continue
            if row_date(row) != target_date:
                date_mismatch_count += 1

    ends_with_newline = last_byte in {b"\n", b"\r"}
    return {
        "path": str(delta_jsonl.resolve()),
        "row_count": row_count,
        "sha256": digest.hexdigest(),
        "size_bytes": delta_jsonl.stat().st_size,
        "date_mismatch_count": date_mismatch_count,
        "parse_failure_count": parse_failure_count,
        "non_object_count": non_object_count,
        "ends_with_newline": ends_with_newline,
    }


def build_date_replace_preflight(
    *,
    append_preflight: dict[str, Any],
    canonical_jsonl: Path,
    delta_jsonl: Path,
    target_date: str,
    repair_context: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = (
        output_dir
        / "signalforge_canonical_jsonl_atomic_date_replace_preflight.json"
    )
    delta = scan_delta(
        delta_jsonl=delta_jsonl,
        target_date=target_date,
    )
    checks = append_preflight.get("checks")
    collision = append_preflight.get("collision_state")
    canonical = append_preflight.get("canonical")
    append_delta = append_preflight.get("append_delta")

    blockers: list[str] = []

    if repair_context.get("reason") != STRUCTURAL_SURFACE_REPAIR_REASON:
        blockers.append("repair_reason_not_allowlisted")
    if repair_context.get("target_date") != target_date:
        blockers.append("repair_target_date_mismatch")
    if not isinstance(checks, dict):
        blockers.append("append_preflight_checks_missing")
        checks = {}
    if not isinstance(collision, dict):
        blockers.append("append_preflight_collision_state_missing")
        collision = {}
    if not isinstance(canonical, dict):
        blockers.append("append_preflight_canonical_state_missing")
        canonical = {}
    if not isinstance(append_delta, dict):
        blockers.append("append_preflight_delta_state_missing")
        append_delta = {}

    required_append_checks = (
        "canonical_target_parse_failure_count_is_zero",
        "delta_duplicate_key_count_is_zero",
        "delta_ends_with_newline",
        "delta_has_no_merge_metadata",
        "delta_incomplete_key_count_is_zero",
        "delta_parse_failure_count_is_zero",
        "delta_row_count_positive",
        "delta_unique_key_count_matches_rows",
    )
    for field in required_append_checks:
        if checks.get(field) is not True:
            blockers.append("append_preflight_check_failed:" + field)

    if collision.get("partial_or_duplicate_collision") is not True:
        blockers.append("append_preflight_not_partial_collision")
    if int(collision.get("collision_key_count") or 0) <= 0:
        blockers.append("partial_collision_has_no_existing_keys")
    if int(collision.get("missing_delta_key_count") or 0) <= 0:
        blockers.append("partial_collision_has_no_missing_keys")

    if delta["row_count"] <= 0:
        blockers.append("replacement_delta_empty")
    if delta["parse_failure_count"] != 0:
        blockers.append("replacement_delta_parse_failures")
    if delta["non_object_count"] != 0:
        blockers.append("replacement_delta_non_object_rows")
    if delta["date_mismatch_count"] != 0:
        blockers.append("replacement_delta_contains_other_dates")
    if delta["ends_with_newline"] is not True:
        blockers.append("replacement_delta_missing_final_newline")
    if str(append_delta.get("sha256") or "") != delta["sha256"]:
        blockers.append("replacement_delta_sha256_mismatch")
    if int(append_delta.get("row_count") or 0) != delta["row_count"]:
        blockers.append("replacement_delta_row_count_mismatch")

    canonical_sha256 = str(canonical.get("sha256") or "")
    canonical_row_count = int(canonical.get("row_count") or 0)
    canonical_size_bytes = int(canonical.get("size_bytes") or 0)

    if not canonical_sha256:
        blockers.append("canonical_prestate_sha256_missing")
    if canonical_row_count <= 0:
        blockers.append("canonical_prestate_row_count_invalid")
    if canonical_size_bytes <= 0:
        blockers.append("canonical_prestate_size_invalid")

    report = {
        "adapter_type": "signalforge_canonical_jsonl_atomic_date_replace_preflight",
        "artifact_type": "signalforge_canonical_jsonl_atomic_date_replace_preflight",
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "readiness_state": (
            "ready_to_replace_date"
            if not blockers
            else "date_replace_preflight_failed"
        ),
        "promotion_mode": "atomic_replace_exact_date",
        "target_date": target_date,
        "repair_context": repair_context,
        "canonical_jsonl": str(canonical_jsonl.resolve()),
        "delta_jsonl": str(delta_jsonl.resolve()),
        "canonical_prestate": {
            "sha256": canonical_sha256,
            "row_count": canonical_row_count,
            "size_bytes": canonical_size_bytes,
        },
        "replacement_delta": delta,
        "source_append_preflight": {
            "report_path": append_preflight.get("report_path"),
            "readiness_state": append_preflight.get("readiness_state"),
            "collision_state": collision,
            "checks": checks,
        },
        "blocker_count": len(blockers),
        "blockers": blockers,
        "report_path": str(report_path.resolve()),
        "policy_guards": {
            "single_date_only": True,
            "allowlisted_repair_reason_required": True,
            "partial_collision_required": True,
            "append_collision_guard_not_weakened": True,
            "canonical_mutation": False,
        },
        "created_at_utc": utc_now(),
    }
    write_json_atomic(report_path, report)
    return report


def _copy_line(
    *,
    target: BinaryIO,
    candidate_digest: Any,
    raw_line: bytes,
) -> None:
    target.write(raw_line)
    candidate_digest.update(raw_line)


def scan_target_date(
    *,
    canonical_jsonl: Path,
    target_date: str,
) -> dict[str, Any]:
    target_bytes = target_date.encode("utf-8")
    full_digest = hashlib.sha256()
    target_digest = hashlib.sha256()
    target_row_count = 0
    parse_failure_count = 0
    row_count = 0

    with canonical_jsonl.open("rb") as handle:
        for raw_line in handle:
            full_digest.update(raw_line)
            if not raw_line.strip():
                continue
            row_count += 1
            if target_bytes not in raw_line:
                continue
            try:
                row = json.loads(raw_line)
            except json.JSONDecodeError:
                parse_failure_count += 1
                continue
            if isinstance(row, dict) and row_date(row) == target_date:
                target_row_count += 1
                target_digest.update(raw_line)

    return {
        "row_count": row_count,
        "sha256": full_digest.hexdigest(),
        "size_bytes": canonical_jsonl.stat().st_size,
        "target_row_count": target_row_count,
        "target_sha256": target_digest.hexdigest(),
        "parse_failure_count_for_candidate_target_lines": (
            parse_failure_count
        ),
    }


def rollback_date_replace(
    promotion: dict[str, Any],
) -> dict[str, Any]:
    if promotion.get("promotion_action") != "atomic_replace_exact_date":
        return {
            "performed": False,
            "reason": "option_date_replace_was_not_performed",
        }

    canonical_path = Path(str(promotion["canonical_path"]))
    rollback_path = Path(str(promotion["rollback_hardlink"]))
    expected_sha256 = str(promotion["pre_sha256"])

    if not rollback_path.is_file():
        raise RuntimeError("Option date-replace rollback hardlink is missing.")

    temporary = canonical_path.with_name(
        canonical_path.name + ".date-replace-rollback.tmp"
    )
    if temporary.exists():
        temporary.unlink()

    with rollback_path.open("rb") as source, temporary.open("wb") as target:
        while True:
            chunk = source.read(8 * 1024 * 1024)
            if not chunk:
                break
            target.write(chunk)
        target.flush()
        os.fsync(target.fileno())

    os.replace(temporary, canonical_path)
    restored_sha256 = sha256_path(canonical_path)
    if restored_sha256 != expected_sha256:
        raise RuntimeError("Option date-replace rollback verification failed.")

    return {
        "performed": True,
        "canonical_path": str(canonical_path),
        "restored_sha256": restored_sha256,
    }


def promote_date_replace(
    *,
    preflight: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    if (
        preflight.get("is_ready") is not True
        or preflight.get("readiness_state") != "ready_to_replace_date"
    ):
        raise RuntimeError("Option date-replace preflight is not ready.")

    canonical_path = Path(str(preflight["canonical_jsonl"]))
    delta_path = Path(str(preflight["delta_jsonl"]))
    target_date = str(preflight["target_date"])
    expected_pre_sha256 = str(
        preflight["canonical_prestate"]["sha256"]
    )
    expected_pre_row_count = int(
        preflight["canonical_prestate"]["row_count"]
    )
    expected_delta_sha256 = str(
        preflight["replacement_delta"]["sha256"]
    )
    expected_delta_row_count = int(
        preflight["replacement_delta"]["row_count"]
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    rollback_dir = output_dir / "rollback"
    rollback_dir.mkdir(parents=True, exist_ok=True)
    rollback_path = rollback_dir / (
        canonical_path.name
        + ".pre_date_replace."
        + expected_pre_sha256[:12]
    )
    candidate_path = canonical_path.with_name(
        canonical_path.name
        + ".date-replace."
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        + ".tmp"
    )

    if candidate_path.exists():
        candidate_path.unlink()

    source_digest = hashlib.sha256()
    candidate_digest = hashlib.sha256()
    source_row_count = 0
    copied_row_count = 0
    removed_target_row_count = 0
    target_bytes = target_date.encode("utf-8")
    last_written_byte = b""

    try:
        with (
            canonical_path.open("rb") as source,
            candidate_path.open("wb") as candidate,
        ):
            for raw_line in source:
                source_digest.update(raw_line)
                if not raw_line.strip():
                    _copy_line(
                        target=candidate,
                        candidate_digest=candidate_digest,
                        raw_line=raw_line,
                    )
                    if raw_line:
                        last_written_byte = raw_line[-1:]
                    continue

                source_row_count += 1
                remove = False
                if target_bytes in raw_line:
                    row = json.loads(raw_line)
                    if isinstance(row, dict) and row_date(row) == target_date:
                        remove = True

                if remove:
                    removed_target_row_count += 1
                    continue

                _copy_line(
                    target=candidate,
                    candidate_digest=candidate_digest,
                    raw_line=raw_line,
                )
                copied_row_count += 1
                if raw_line:
                    last_written_byte = raw_line[-1:]

            if source_digest.hexdigest() != expected_pre_sha256:
                raise RuntimeError("canonical_prestate_changed_before_replace")
            if source_row_count != expected_pre_row_count:
                raise RuntimeError("canonical_prestate_row_count_changed")
            if removed_target_row_count <= 0:
                raise RuntimeError("canonical_target_date_rows_not_found")
            if candidate.tell() > 0 and last_written_byte not in {b"\n", b"\r"}:
                raise RuntimeError("canonical_non_target_prefix_missing_newline")

            with delta_path.open("rb") as delta:
                while True:
                    chunk = delta.read(8 * 1024 * 1024)
                    if not chunk:
                        break
                    candidate.write(chunk)
                    candidate_digest.update(chunk)

            candidate.flush()
            os.fsync(candidate.fileno())

        if sha256_path(delta_path) != expected_delta_sha256:
            raise RuntimeError("replacement_delta_changed_before_replace")

        predicted_post_row_count = (
            expected_pre_row_count
            - removed_target_row_count
            + expected_delta_row_count
        )
        candidate_size_bytes = candidate_path.stat().st_size
        candidate_sha256 = candidate_digest.hexdigest()

        if rollback_path.exists():
            if sha256_path(rollback_path) != expected_pre_sha256:
                raise RuntimeError("existing_rollback_hardlink_sha256_mismatch")
        else:
            os.link(canonical_path, rollback_path)

        os.replace(candidate_path, canonical_path)

        postverify = scan_target_date(
            canonical_jsonl=canonical_path,
            target_date=target_date,
        )
        blockers: list[str] = []
        if postverify["sha256"] != candidate_sha256:
            blockers.append("postverify_canonical_sha256_mismatch")
        if postverify["row_count"] != predicted_post_row_count:
            blockers.append("postverify_canonical_row_count_mismatch")
        if postverify["target_row_count"] != expected_delta_row_count:
            blockers.append("postverify_target_row_count_mismatch")
        if postverify["target_sha256"] != expected_delta_sha256:
            blockers.append("postverify_target_delta_sha256_mismatch")
        if postverify["parse_failure_count_for_candidate_target_lines"] != 0:
            blockers.append("postverify_target_candidate_parse_failures")

        promotion = {
            "adapter_type": "signalforge_canonical_jsonl_atomic_date_replace",
            "artifact_type": "signalforge_canonical_jsonl_atomic_date_replace",
            "schema_version": SCHEMA_VERSION,
            "promotion_action": "atomic_replace_exact_date",
            "is_ready": not blockers,
            "readiness_state": (
                "date_replace_promoted_and_verified"
                if not blockers
                else "date_replace_postverify_failed"
            ),
            "target_date": target_date,
            "canonical_path": str(canonical_path),
            "delta_path": str(delta_path),
            "rollback_hardlink": str(rollback_path),
            "pre_sha256": expected_pre_sha256,
            "post_sha256": postverify["sha256"],
            "pre_row_count": expected_pre_row_count,
            "removed_target_row_count": removed_target_row_count,
            "replacement_target_row_count": expected_delta_row_count,
            "predicted_post_row_count": predicted_post_row_count,
            "post_row_count": postverify["row_count"],
            "postverify": postverify,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "promoted_at_utc": utc_now(),
        }

        if blockers:
            rollback = rollback_date_replace(promotion)
            promotion["rollback"] = rollback
            write_json_atomic(
                output_dir
                / "signalforge_canonical_jsonl_atomic_date_replace_promotion.json",
                promotion,
            )
            raise RuntimeError(
                "Option date-replace post-promotion verification failed."
            )

        report_path = (
            output_dir
            / "signalforge_canonical_jsonl_atomic_date_replace_promotion.json"
        )
        promotion["report_path"] = str(report_path.resolve())
        write_json_atomic(report_path, promotion)
        return promotion

    except Exception:
        if candidate_path.exists():
            candidate_path.unlink()
        raise
