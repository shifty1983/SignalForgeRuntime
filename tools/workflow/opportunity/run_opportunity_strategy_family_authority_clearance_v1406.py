
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.406"

V1405_REL = Path(
    "artifacts/current_run/"
    "05_opportunity_strategy_family_field_semantic_reconciliation_v1405/"
    "opportunity_strategy_family_field_semantic_reconciliation_v1405.json"
)

V1404_REL = Path(
    "artifacts/current_run/"
    "05_closed_forecast_existing_opportunity_handoff_validation_v1404/"
    "closed_forecast_existing_opportunity_handoff_validation_v1404.json"
)

OPPORTUNITY_REL = Path(
    "artifacts/current_run/03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)

DIRECT_PRODUCER_RELS = (
    Path("tools/workflow/opportunity/run_stage03_opportunity_v1059.py"),
    Path("src/signalforge/engines/opportunity/forecast_native.py"),
)

TRACKER_REL = Path(
    "tools/workflow/opportunity/accept_stage03_tracker_v1060.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "05_opportunity_strategy_family_authority_clearance_v1406"
)

TARGET_NULL_PATHS = (
    "features.state.features.matrix_metadata.strategy_family",
    "features.state.features.strategy_family_bias",
)

PROVENANCE_PATH = "provenance.strategy_family_logic"

EXPECTED_ROWS = 965
EXPECTED_FORECAST_JOIN = 965
EXPECTED_PHYSICAL_JOIN = 965

AUTHORITY_CALL_TERMS = (
    "strategy_family_eligibility",
    "eligible_strategy",
    "strategy_eligibility",
    "build_strategy_family_eligibility",
    "select_strategy_family",
    "strategy_family_selector",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def get_profile(v1405: dict[str, Any], path: str) -> dict[str, Any]:
    return (
        v1405.get("row_profile", {})
        .get("field_profiles", {})
        .get(path, {})
    )


def source_line_hits(
    path: Path,
    patterns: tuple[str, ...],
) -> list[dict[str, Any]]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    lines = text.splitlines()

    hits = []

    for line_number, line in enumerate(lines, 1):
        if not any(pattern in line for pattern in patterns):
            continue

        start = max(0, line_number - 4)
        end = min(len(lines), line_number + 3)

        hits.append({
            "line": line_number,
            "text": line.strip(),
            "context": [
                {
                    "line": idx + 1,
                    "text": lines[idx].strip(),
                }
                for idx in range(start, end)
            ],
        })

    return hits


def direct_producer_semantics(
    path: Path,
) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    lines = text.splitlines()

    hits = source_line_hits(
        path,
        (
            "strategy_family_logic",
            "strategy_family_bias",
            "strategy_family",
        ),
    )

    explicit_none_assignment = any(
        (
            '"strategy_family_logic": "none"' in line
            or "'strategy_family_logic': 'none'" in line
            or '"strategy_family_logic":"none"' in line
            or "'strategy_family_logic':'none'" in line
        )
        for line in lines
    )

    explicit_used_false = any(
        (
            '"strategy_family_logic_used": False' in line
            or "'strategy_family_logic_used': False" in line
            or '"strategy_family_logic_used":False' in line
            or "'strategy_family_logic_used':False" in line
        )
        for line in lines
    )

    explicit_used_true = any(
        (
            '"strategy_family_logic_used": True' in line
            or "'strategy_family_logic_used': True" in line
            or '"strategy_family_logic_used":True' in line
            or "'strategy_family_logic_used':True" in line
        )
        for line in lines
    )

    literal_assignments = []

    for line_number, line in enumerate(lines, 1):
        stripped = line.strip()

        if "strategy_family_logic" not in stripped:
            continue

        if ":" not in stripped:
            continue

        # Capture only simple quoted dict literals, not arbitrary expressions.
        left, right = stripped.split(":", 1)

        if "strategy_family_logic" not in left:
            continue

        right = right.strip().rstrip(",")

        if len(right) >= 2 and right[0] in ("'", '"') and right[-1] == right[0]:
            literal_assignments.append({
                "line": line_number,
                "value": right[1:-1],
                "text": stripped,
            })

    non_none_literals = sorted({
        rec["value"]
        for rec in literal_assignments
        if rec["value"] != "none"
    })

    authority_term_hits = []

    for line_number, line in enumerate(lines, 1):
        low = line.lower()

        for term in AUTHORITY_CALL_TERMS:
            if term in low:
                authority_term_hits.append({
                    "line": line_number,
                    "term": term,
                    "text": line.strip(),
                })

    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "explicit_strategy_family_logic_none_assignment":
            explicit_none_assignment,
        "explicit_strategy_family_logic_used_false":
            explicit_used_false,
        "explicit_strategy_family_logic_used_true":
            explicit_used_true,
        "strategy_family_logic_literal_assignments":
            literal_assignments,
        "non_none_strategy_family_logic_literals":
            non_none_literals,
        "eligibility_or_selector_term_hit_count":
            len(authority_term_hits),
        "eligibility_or_selector_term_hits":
            authority_term_hits,
        "strategy_family_related_source_hits":
            hits,
    }


def tracker_semantics(path: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    lines = text.splitlines()

    hits = source_line_hits(
        path,
        ("strategy_family_logic_used",),
    )

    explicit_true_literal = any(
        (
            '"strategy_family_logic_used": True' in line
            or "'strategy_family_logic_used': True" in line
            or '"strategy_family_logic_used":True' in line
            or "'strategy_family_logic_used':True" in line
        )
        for line in lines
    )

    gating_hits = []

    for line_number, line in enumerate(lines, 1):
        low = line.lower()

        if "strategy_family_logic_used" not in low:
            continue

        stripped = low.strip()

        if (
            stripped.startswith("if ")
            or stripped.startswith("elif ")
            or stripped.startswith("while ")
            or " filter(" in low
            or " select(" in low
            or "eligib" in low
        ):
            gating_hits.append({
                "line": line_number,
                "text": line.strip(),
            })

    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "references_strategy_family_logic_used":
            "strategy_family_logic_used" in text,
        "explicit_true_literal":
            explicit_true_literal,
        "gating_or_selection_reference_count":
            len(gating_hits),
        "gating_or_selection_references":
            gating_hits,
        "source_hits":
            hits,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1405_path = repo / V1405_REL
    v1404_path = repo / V1404_REL
    opportunity_path = repo / OPPORTUNITY_REL
    producer_paths = [
        repo / rel
        for rel in DIRECT_PRODUCER_RELS
    ]
    tracker_path = repo / TRACKER_REL

    required = [
        ("v1405 profile", v1405_path),
        ("v1404 blocked handoff", v1404_path),
        ("Opportunity artifact", opportunity_path),
        ("Opportunity tracker", tracker_path),
    ]
    required.extend(
        (f"Opportunity producer {i+1}", path)
        for i, path in enumerate(producer_paths)
    )

    for label, path in required:
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1405 = read_json(v1405_path)
    v1404 = read_json(v1404_path)

    blockers = []

    if v1405.get("is_ready") is not True:
        blockers.append("v1405_not_ready")
    if v1405.get("decision") != (
        "V1404_STRATEGY_FAMILY_FLAGGED_PATHS_SEMANTICALLY_PROFILED"
    ):
        blockers.append("v1405_decision_mismatch")
    if v1405.get("blocker_count") != 0:
        blockers.append("v1405_has_blockers")
    if v1405.get("opportunity_mutation") is not False:
        blockers.append("v1405_unexpected_opportunity_mutation")
    if v1405.get("workflow_mutation") is not False:
        blockers.append("v1405_unexpected_workflow_mutation")

    if v1404.get("is_ready") is not False:
        blockers.append("v1404_not_blocked_as_expected")
    if v1404.get("blocker_count") != 1:
        blockers.append(
            f"v1404_blocker_count_not_1:{v1404.get('blocker_count')}"
        )
    if v1404.get("forecast_join_matched") != EXPECTED_FORECAST_JOIN:
        blockers.append("v1404_forecast_join_not_965")
    if v1404.get("forecast_join_missing") != 0:
        blockers.append("v1404_forecast_join_missing_nonzero")
    if v1404.get("forecast_join_extra") != 0:
        blockers.append("v1404_forecast_join_extra_nonzero")
    if v1404.get("physical_sidecar_join_matched") != EXPECTED_PHYSICAL_JOIN:
        blockers.append("v1404_physical_join_not_965")
    if v1404.get("physical_sidecar_join_missing") != 0:
        blockers.append("v1404_physical_join_missing_nonzero")
    if v1404.get("physical_sidecar_join_extra") != 0:
        blockers.append("v1404_physical_join_extra_nonzero")

    row_profile = v1405.get("row_profile") or {}

    if row_profile.get("row_count") != EXPECTED_ROWS:
        blockers.append(
            f"v1405_row_count_not_965:{row_profile.get('row_count')}"
        )

    null_field_evidence = {}

    for target in TARGET_NULL_PATHS:
        prof = get_profile(v1405, target)

        valid = (
            prof.get("present_count") == 0
            and prof.get("null_count") == EXPECTED_ROWS
            and prof.get("unique_value_count") == 0
            and prof.get("authority_term_value_hit_count") == 0
        )

        null_field_evidence[target] = {
            "valid_inert_null_field": valid,
            "present_count": prof.get("present_count"),
            "null_count": prof.get("null_count"),
            "unique_value_count": prof.get("unique_value_count"),
            "authority_term_value_hit_count":
                prof.get("authority_term_value_hit_count"),
        }

        if not valid:
            blockers.append(
                f"flagged_field_not_inert_null:{target}"
            )

    provenance_prof = get_profile(v1405, PROVENANCE_PATH)
    top_values = provenance_prof.get("top_values") or []

    provenance_only_none = (
        provenance_prof.get("present_count") == EXPECTED_ROWS
        and provenance_prof.get("null_count") == 0
        and provenance_prof.get("type_counts") == {"string": EXPECTED_ROWS}
        and provenance_prof.get("unique_value_count") == 1
        and len(top_values) == 1
        and top_values[0].get("value_json") == '"none"'
        and top_values[0].get("count") == EXPECTED_ROWS
        and provenance_prof.get("authority_term_value_hit_count") == 0
    )

    if not provenance_only_none:
        blockers.append(
            "provenance_strategy_family_logic_not_uniform_none"
        )

    producer_semantics = [
        direct_producer_semantics(path)
        for path in producer_paths
    ]

    if not any(
        rec["explicit_strategy_family_logic_none_assignment"]
        for rec in producer_semantics
    ):
        blockers.append(
            "no_direct_opportunity_producer_explicit_none_assignment"
        )

    for rec in producer_semantics:
        if rec["explicit_strategy_family_logic_used_true"]:
            blockers.append(
                "producer_sets_strategy_family_logic_used_true:"
                + rec["path"]
            )

        if rec["non_none_strategy_family_logic_literals"]:
            blockers.append(
                "producer_contains_non_none_strategy_family_logic:"
                + rec["path"]
                + ":"
                + ",".join(
                    rec["non_none_strategy_family_logic_literals"]
                )
            )

        if rec["eligibility_or_selector_term_hit_count"] != 0:
            blockers.append(
                "producer_contains_strategy_eligibility_or_selector_terms:"
                + rec["path"]
            )

    tracker = tracker_semantics(tracker_path)

    if tracker["explicit_true_literal"]:
        blockers.append(
            "tracker_synthesizes_strategy_family_logic_used_true"
        )

    if tracker["gating_or_selection_reference_count"] != 0:
        blockers.append(
            "tracker_uses_strategy_family_logic_as_gate_or_selector"
        )

    opportunity_before = snapshot(opportunity_path)
    opportunity_after = snapshot(opportunity_path)

    if opportunity_before != opportunity_after:
        blockers.append("opportunity_changed_during_v1406")

    ready = not blockers

    clearance = {
        "artifact_type":
            "signalforge_opportunity_strategy_family_authority_clearance",
        "runtime_version":
            VERSION,
        "status":
            "CLEARED_NO_LIVE_STRATEGY_FAMILY_AUTHORITY"
            if ready
            else "BLOCKED",
        "v1404_false_positive":
            ready,
        "flagged_paths": {
            **null_field_evidence,
            PROVENANCE_PATH: {
                "valid_uniform_none_provenance":
                    provenance_only_none,
                "present_count":
                    provenance_prof.get("present_count"),
                "unique_value_count":
                    provenance_prof.get("unique_value_count"),
                "top_values":
                    top_values,
            },
        },
        "producer_semantics":
            producer_semantics,
        "tracker_semantics":
            tracker,
        "interpretation": {
            "matrix_metadata_strategy_family":
                "INERT_NULL_CONTEXT_FIELD",
            "strategy_family_bias":
                "INERT_NULL_CONTEXT_FIELD",
            "provenance_strategy_family_logic":
                "EXPLICIT_NONE_PROVENANCE",
            "strategy_family_eligibility_authority":
                False if ready else None,
            "strategy_family_selection_authority":
                False if ready else None,
            "construction_authority":
                False if ready else None,
            "opportunity_role":
                "CHARACTERIZATION_CONTEXT",
        },
        "opportunity_rebuild_required":
            False if ready else None,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    clearance_path = (
        out_dir
        / "opportunity_strategy_family_authority_clearance_v1406.json"
    )
    write_json(clearance_path, clearance)

    result = {
        "artifact_type":
            "signalforge_opportunity_strategy_family_authority_clearance_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V1404_STRATEGY_FAMILY_BLOCKER_CLEARED_NO_LIVE_OPPORTUNITY_AUTHORITY"
            if ready
            else "OPPORTUNITY_STRATEGY_FAMILY_AUTHORITY_CLEARANCE_BLOCKED"
        ),
        "v1404_false_positive":
            ready,
        "matrix_metadata_strategy_family_inert_null":
            null_field_evidence[
                TARGET_NULL_PATHS[0]
            ]["valid_inert_null_field"],
        "strategy_family_bias_inert_null":
            null_field_evidence[
                TARGET_NULL_PATHS[1]
            ]["valid_inert_null_field"],
        "provenance_strategy_family_logic_uniform_none":
            provenance_only_none,
        "direct_opportunity_producer_count":
            len(producer_semantics),
        "producer_non_none_strategy_family_logic_count":
            sum(
                len(rec["non_none_strategy_family_logic_literals"])
                for rec in producer_semantics
            ),
        "producer_strategy_eligibility_selector_hit_count":
            sum(
                rec["eligibility_or_selector_term_hit_count"]
                for rec in producer_semantics
            ),
        "tracker_strategy_family_gate_count":
            tracker["gating_or_selection_reference_count"],
        "strategy_family_eligibility_authority":
            False if ready else None,
        "strategy_family_selection_authority":
            False if ready else None,
        "construction_authority":
            False if ready else None,
        "opportunity_role":
            "CHARACTERIZATION_CONTEXT",
        "opportunity_rebuild_required":
            False if ready else None,
        "forecast_mutation":
            False,
        "opportunity_mutation":
            False,
        "workflow_mutation":
            False,
        "clearance_manifest":
            str(clearance_path),
        "clearance_manifest_sha256":
            sha256_file(clearance_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "REVALIDATE_CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_WITH_SEMANTIC_CLEARANCE"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1406_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "opportunity_strategy_family_authority_clearance_result_v1406.json"
    )
    write_json(result_path, result)

    print(
        "--- Opportunity strategy-family authority clearance "
        "v1.0.406 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"v1404_false_positive:             {ready}")
    print(
        "matrix_metadata_strategy_family_inert_null:"
        f"{result['matrix_metadata_strategy_family_inert_null']}"
    )
    print(
        "strategy_family_bias_inert_null:  "
        f"{result['strategy_family_bias_inert_null']}"
    )
    print(
        "provenance_strategy_family_logic_uniform_none:"
        f"{result['provenance_strategy_family_logic_uniform_none']}"
    )
    print(
        "producer_non_none_strategy_family_logic_count:"
        f"{result['producer_non_none_strategy_family_logic_count']}"
    )
    print(
        "producer_strategy_eligibility_selector_hit_count:"
        f"{result['producer_strategy_eligibility_selector_hit_count']}"
    )
    print(
        "tracker_strategy_family_gate_count:"
        f"{result['tracker_strategy_family_gate_count']}"
    )
    print(
        "strategy_family_eligibility_authority:"
        f"{result['strategy_family_eligibility_authority']}"
    )
    print(
        "strategy_family_selection_authority:"
        f"{result['strategy_family_selection_authority']}"
    )
    print(
        "construction_authority:           "
        f"{result['construction_authority']}"
    )
    print(
        "opportunity_role:                 "
        "CHARACTERIZATION_CONTEXT"
    )
    print(
        "opportunity_rebuild_required:     "
        f"{result['opportunity_rebuild_required']}"
    )
    print("forecast_mutation:                False")
    print("opportunity_mutation:             False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"clearance_manifest:                {clearance_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
