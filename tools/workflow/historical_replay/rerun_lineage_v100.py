"""Append-only lineage and retention bookkeeping for bounded historical reruns."""
from __future__ import annotations
import json, time, uuid
from pathlib import Path
from typing import Any, Mapping

EVENTS = {
    "DATE_STARTED", "STAGE_STARTED", "CHECKPOINT_REUSED", "ARTIFACT_CREATED",
    "ARTIFACT_VALIDATED", "ARTIFACT_PROMOTED", "ARTIFACT_RETAINED",
    "ARTIFACT_SUPERSEDED", "ARTIFACT_CLEANED", "DATE_COMPLETED", "DATE_CLEANED",
    "RUN_PAUSED", "RUN_RESUMED", "RUN_FAILED", "RUN_COMPLETED",
}

def new_run_id(prefix: str = "historical_full_rerun") -> str:
    return f"{prefix}_v100_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}_{uuid.uuid4().hex[:8]}"

def append_event(journal: Path, run_id: str, event: str, **fields: Any) -> None:
    if event not in EVENTS:
        raise ValueError(f"unsupported lineage event: {event}")
    journal.parent.mkdir(parents=True, exist_ok=True)
    rec = {"run_id": run_id, "event": event, "ts_utc": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), **fields}
    with journal.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")

def retention_leak_check(records: list[Mapping[str, Any]]) -> dict[str, Any]:
    leaks = [r for r in records if r.get("retention_class") == "REGENERABLE_INTERMEDIATE" and int(r.get("bytes", 0)) > 0 and not r.get("cleaned", False)]
    return {"checked": len(records), "leak_count": len(leaks), "leaks": leaks}

