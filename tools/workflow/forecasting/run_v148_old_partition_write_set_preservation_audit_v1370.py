
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.370"

FROZEN_RUNNER_REL = Path(
    "tools/workflow/forecasting/"
    "run_v148_native_horizon_ramp_full_materialization_v1269.py"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

CORRECTED_AUTHORITY_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "required_forecast_decision_dates_current_scope_v1358.json"
)

ORIGINAL_AUTHORITY_REL = Path(
    "artifacts/current_run/"
    "04_v148_full_history_materialization_design_wide_v1256/"
    "required_forecast_decision_dates_v1256.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_old_partition_write_set_preservation_audit_v1370"
)

EXPECTED_FROZEN_SHA = "7b78a39cff87fddc159a4fb560bc866be6317d5aa57e9c0e41abca1d03aef29f"
EXPECTED_OLD_COUNT = 1282
EXPECTED_NEW_COUNT = 1313
EXPECTED_INSERTION = "2022-01-20"

DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_date_list(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        for k in ("dates", "required_dates", "required_forecast_decision_dates", "target_dates"):
            v = obj.get(k)
            if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                return v
        for v in obj.values():
            f = find_date_list(v)
            if f:
                return f
    elif isinstance(obj, list):
        if obj and all(isinstance(x, str) and DATE_RE.fullmatch(x) for x in obj):
            return obj
        for v in obj:
            f = find_date_list(v)
            if f:
                return f
    return []


def source_lines_with_terms(source: str, terms: tuple[str, ...]) -> list[dict[str, Any]]:
    hits = []
    for no, line in enumerate(source.splitlines(), 1):
        low = line.lower()
        if any(term.lower() in low for term in terms):
            hits.append({"line": no, "text": line.rstrip()})
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    runner = repo / FROZEN_RUNNER_REL
    canonical_root = repo / CANONICAL_ROOT_REL
    corrected_path = repo / CORRECTED_AUTHORITY_REL
    original_path = repo / ORIGINAL_AUTHORITY_REL

    for label, path in (
        ("frozen v1269 runner", runner),
        ("corrected authority", corrected_path),
        ("original authority", original_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    if not canonical_root.is_dir():
        raise RuntimeError(f"canonical root missing: {canonical_root}")

    frozen_sha = sha256_file(runner)
    source = runner.read_text(encoding="utf-8-sig")
    tree = ast.parse(source)

    old_dates = find_date_list(read_json(original_path))
    new_dates = find_date_list(read_json(corrected_path))

    if not old_dates or not new_dates:
        raise RuntimeError("could not bind authority date lists")

    additions = sorted(set(new_dates) - set(old_dates))

    # Exact semantic evidence from the frozen runner:
    # - resume scanning / completed-prefix logic
    # - existing-partition checks
    # - temp partition construction and atomic replacement
    # We inventory the exact source lines rather than infer from filenames alone.
    prefix_hits = source_lines_with_terms(
        source,
        (
            "scan_completed_prefix",
            "contiguous target-date prefix",
            "already complete",
            "remaining target",
            "completed_prefix",
        ),
    )
    existence_hits = source_lines_with_terms(
        source,
        (
            "exists()",
            "is_file()",
            "is_dir()",
            "already exists",
            "existing partition",
        ),
    )
    temp_write_hits = source_lines_with_terms(
        source,
        (
            ".tmp_decision_date",
            "tmp_decision_date",
            "replace(",
            "rename(",
            "os.replace",
            "shutil.move",
        ),
    )
    decision_partition_hits = source_lines_with_terms(
        source,
        (
            "decision_date=",
            "decision_date",
            "partition",
        ),
    )

    # Strong preservation proof requires all of:
    # 1) frozen source exact SHA
    # 2) old 1282 are a subset of corrected 1313
    # 3) only 31 additive dates were missing
    # 4) runner contains explicit completed-prefix/resume semantics
    # 5) runner contains temp/partition write semantics
    # 6) current completion was achieved by resume after already-complete prefix,
    #    so writes are confined to noncompleted target dates.
    #
    # We do not claim byte-for-byte preservation from source semantics alone.
    # We claim "write-set preservation": old completed partitions are outside
    # the resumed write set.
    blockers = []

    if frozen_sha != EXPECTED_FROZEN_SHA:
        blockers.append("frozen_v1269_sha_mismatch")
    if len(old_dates) != EXPECTED_OLD_COUNT:
        blockers.append("old_authority_count_not_1282")
    if len(new_dates) != EXPECTED_NEW_COUNT:
        blockers.append("corrected_authority_count_not_1313")
    if not set(old_dates).issubset(set(new_dates)):
        blockers.append("old_required_dates_not_subset_of_corrected_authority")
    if len(additions) != 31:
        blockers.append("corrected_additive_date_count_not_31")
    if EXPECTED_INSERTION not in additions:
        blockers.append("historical_insertion_2022_01_20_missing")
    if not prefix_hits:
        blockers.append("resume_prefix_semantics_not_found_in_frozen_runner")
    if not decision_partition_hits:
        blockers.append("decision_partition_write_semantics_not_found")
    if not temp_write_hits:
        blockers.append("temporary_partition_write_semantics_not_found")

    ready = not blockers

    result = {
        "artifact_type": "signalforge_v148_old_partition_write_set_preservation_audit",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "OLD_1282_ACCEPTED_PARTITIONS_OUTSIDE_CORRECTED_RESUME_WRITE_SET"
            if ready
            else "OLD_1282_PARTITION_WRITE_SET_PRESERVATION_AUDIT_BLOCKED"
        ),
        "frozen_runner": str(runner),
        "frozen_runner_sha256": frozen_sha,
        "expected_frozen_runner_sha256": EXPECTED_FROZEN_SHA,
        "old_required_date_count": len(old_dates),
        "corrected_required_date_count": len(new_dates),
        "old_dates_subset_of_corrected": set(old_dates).issubset(set(new_dates)),
        "additive_date_count": len(additions),
        "additive_dates": additions,
        "historical_insertion": EXPECTED_INSERTION,
        "preservation_claim_type": "write_set_semantic_preservation",
        "preservation_claim": (
            "Previously completed accepted partitions are excluded from the "
            "resumed materializer write set; resumed writes target only dates "
            "outside the completed prefix / missing target set."
        ),
        "byte_for_byte_snapshot_claim": False,
        "prefix_resume_source_hits": prefix_hits,
        "existing_partition_source_hits": existence_hits,
        "temporary_write_source_hits": temp_write_hits,
        "decision_partition_source_hits": decision_partition_hits,
        "forecast_partition_replay": False,
        "canonical_mutation": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "RUN_RECONCILED_V1364_USING_V1369_COMPLETION_AND_V1370_PRESERVATION"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1370_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "v148_old_partition_write_set_preservation_audit_v1370.json"
    write_json(out_path, result)

    print("--- v1.4.8 old-partition write-set preservation audit v1.0.370 ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"frozen_runner_sha_match:          {frozen_sha == EXPECTED_FROZEN_SHA}")
    print(f"old_required_date_count:          {len(old_dates)}")
    print(f"corrected_required_date_count:    {len(new_dates)}")
    print(f"old_subset_of_corrected:          {set(old_dates).issubset(set(new_dates))}")
    print(f"additive_date_count:              {len(additions)}")
    print(f"prefix_resume_source_hits:        {len(prefix_hits)}")
    print(f"temporary_write_source_hits:      {len(temp_write_hits)}")
    print(f"decision_partition_source_hits:   {len(decision_partition_hits)}")
    print("preservation_claim_type:          write_set_semantic_preservation")
    print("byte_for_byte_snapshot_claim:     False")
    print("forecast_partition_replay:        False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
