from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object: {path}")
    return value


def write_json_atomic(path: Path, value: Any) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely reopen one promoted EOD session for a source-coverage repair.")
    parser.add_argument("--date", required=True)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--reason", default="structural_option_surface_v2_coverage_repair")
    args = parser.parse_args()

    repo = args.repo_root.resolve()
    queue_path = repo / "artifacts/daily_eod_backfill/current_backfill.json"
    queue = load_json(queue_path)

    if queue.get("current_batch") is not None:
        raise RuntimeError("Cannot reopen a session while current_batch is active.")

    matches = [entry for entry in queue.get("sessions", []) if str(entry.get("run_date")) == args.date]
    if len(matches) != 1:
        raise RuntimeError(f"Expected exactly one queue session for {args.date}; found {len(matches)}.")

    entry = matches[0]
    if entry.get("state") != "promoted_and_verified":
        raise RuntimeError(f"Session is not promoted_and_verified: state={entry.get('state')!r}")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = repo / "artifacts/daily_eod_backfill/repair_backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"current_backfill.pre_{args.date.replace('-', '')}_{stamp}.json"
    shutil.copy2(queue_path, backup_path)

    entry.setdefault("repair_history", []).append({
        "reopened_at_utc": datetime.now(timezone.utc).isoformat(),
        "reason": args.reason,
        "previous_state": entry.get("state"),
        "previous_batch_id": entry.get("batch_id"),
        "previous_closure": entry.get("closure"),
        "previous_promoted_at_utc": entry.get("promoted_at_utc"),
    })
    entry.update({
        "state": "pending",
        "batch_id": None,
        "generated_at_utc": None,
        "prepare_started_at_utc": None,
        "promoted_at_utc": None,
        "closure": None,
        "last_error": None,
    })
    queue["state"] = "active"
    queue["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
    write_json_atomic(queue_path, queue)

    result = {
        "artifact_type": "signalforge_daily_eod_session_reopen",
        "is_ready": True,
        "run_date": args.date,
        "state": "pending",
        "reason": args.reason,
        "queue_path": str(queue_path),
        "backup_path": str(backup_path),
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
