from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

WORKFLOW_DIR_REL = Path("workflow/current")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    wd = repo / WORKFLOW_DIR_REL
    lock_path = wd / "CURRENT_WORKFLOW.lock.json"

    if not lock_path.is_file():
        raise RuntimeError(f"missing workflow lock: {lock_path}")

    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    failures = []

    print("--- validate workflow/current lock v1.0.136 ---")
    for name, rec in sorted((lock.get("files") or {}).items()):
        p = wd / name
        if not p.is_file():
            failures.append(f"missing:{name}")
            print(f"{name:<50} MISSING")
            continue
        actual = sha256(p)
        ok = actual == rec.get("sha256")
        print(f"{name:<50} {'OK' if ok else 'HASH MISMATCH'}")
        if not ok:
            failures.append(f"hash_mismatch:{name}")

    status_path = wd / "signalforge_current_stage_status.json"
    if status_path.is_file():
        status = json.loads(status_path.read_text(encoding="utf-8"))
        missing = status.get("completed_evidence_missing_stage_ids") or []
        if missing:
            failures.append(
                "completed_stage_evidence_missing:" + ",".join(missing)
            )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {not failures}")
    print(f"failure_count:                {len(failures)}")
    for x in failures:
        print(f"  FAILURE: {x}")

    if failures:
        raise RuntimeError(
            "workflow/current validation failed: " + ",".join(failures)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
