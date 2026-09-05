
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.424"

WORKFLOW_REL = Path("workflow/current")

STAGE_STATUS_REL = WORKFLOW_REL / "signalforge_current_stage_status.json"
WORKFLOW_JSON_REL = WORKFLOW_REL / "signalforge_current_workflow.json"
PROVENANCE_REL = WORKFLOW_REL / "signalforge_current_provenance_manifest.json"
LOCK_REL = WORKFLOW_REL / "CURRENT_WORKFLOW.lock.json"
README_REL = WORKFLOW_REL / "README.md"
DECISIONS_REL = WORKFLOW_REL / "DECISIONS.md"

V1423_OUT_REL = Path(
    "artifacts/current_run/"
    "06_construction_search_foundation_workflow_closure_v1423"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_construction_stage_status_exact_binding_reconciliation_v1424"
)

EXPECTED_CANDIDATE_PATHS = ("stages[6]", "stages[7]")

FOUNDATION_TERMS = (
    "construction",
    "search",
    "bounded",
    "forecast",
    "opportunity",
    "request",
    "contract",
    "option",
    "structure",
)

DOWNSTREAM_TERMS = (
    "execution",
    "fill",
    "portfolio",
    "order",
    "handoff",
    "sizing",
)

LEGACY_TERMS = (
    "strategy_family_eligibility",
    "strategy family eligibility",
    "stage04",
    "stage05",
    "cartesian",
    "legacy",
    "historical construction",
)

CURRENT_NEXT_GATE = (
    "DECLARE_PRESPECIFIED_HARD_SEARCH_CAP_POLICY_FROM_V1422_DISTRIBUTIONS"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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


def stringify(obj: Any) -> str:
    return json.dumps(
        obj,
        sort_keys=True,
        default=str,
        ensure_ascii=False,
    )


def scalar_fields(obj: Any) -> dict[str, Any]:
    out = {}

    if not isinstance(obj, dict):
        return out

    for key, value in obj.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            out[str(key)] = value

    return out


def find_construction_candidates(stages: Any) -> list[dict[str, Any]]:
    candidates = []

    if isinstance(stages, list):
        for idx, item in enumerate(stages):
            if not isinstance(item, dict):
                continue

            text = stringify(item).lower()

            if "construction" not in text:
                continue

            candidates.append({
                "path": f"stages[{idx}]",
                "index": idx,
                "record": item,
            })

    elif isinstance(stages, dict):
        for key, item in stages.items():
            if not isinstance(item, dict):
                continue

            text = (
                str(key).lower()
                + "\n"
                + stringify(item).lower()
            )

            if "construction" not in text:
                continue

            candidates.append({
                "path": f"stages.{key}",
                "index": key,
                "record": item,
            })

    return candidates


def term_hits(text: str, terms: tuple[str, ...]) -> list[str]:
    low = text.lower()
    return [
        term
        for term in terms
        if term in low
    ]


def score_candidate(
    candidate: dict[str, Any],
    supporting_text: str,
) -> dict[str, Any]:
    record = candidate["record"]
    record_text = stringify(record).lower()

    foundation_hits = term_hits(
        record_text,
        FOUNDATION_TERMS,
    )
    downstream_hits = term_hits(
        record_text,
        DOWNSTREAM_TERMS,
    )
    legacy_hits = term_hits(
        record_text,
        LEGACY_TERMS,
    )

    exact_search_phrase = (
        "construction/search" in record_text
        or "construction search" in record_text
    )

    explicit_current_gate = (
        CURRENT_NEXT_GATE.lower() in record_text
    )

    status = None
    if isinstance(record, dict):
        raw = record.get("status")
        if isinstance(raw, str):
            status = raw

    # Supporting workflow references are weak secondary evidence only.
    path_token = candidate["path"].lower()
    support_count = supporting_text.lower().count(
        path_token
    )

    score = 0

    # Strong positive evidence.
    if exact_search_phrase:
        score += 100
    if explicit_current_gate:
        score += 100
    if "search" in foundation_hits:
        score += 30
    if "bounded" in foundation_hits:
        score += 20
    if "forecast" in foundation_hits:
        score += 10
    if "opportunity" in foundation_hits:
        score += 10
    if "request" in foundation_hits:
        score += 10

    # ACTIVE_UPDATE is compatible with the intended current Construction layer.
    if status == "ACTIVE_UPDATE":
        score += 25

    # Downstream stages should not be selected as Construction foundation.
    score -= 15 * len(downstream_hits)

    # Legacy/old-stage references reduce confidence.
    score -= 10 * len(legacy_hits)

    # Very weak corroboration.
    score += min(support_count, 5)

    return {
        "path": candidate["path"],
        "index": candidate["index"],
        "score": score,
        "status": status,
        "foundation_hits": foundation_hits,
        "downstream_hits": downstream_hits,
        "legacy_hits": legacy_hits,
        "exact_construction_search_phrase": exact_search_phrase,
        "contains_expected_next_gate": explicit_current_gate,
        "workflow_path_reference_count": support_count,
        "scalar_fields": scalar_fields(record),
        "record": record,
    }


def read_supporting_text(paths: list[Path]) -> str:
    chunks = []

    for path in paths:
        if not path.is_file():
            continue

        try:
            chunks.append(
                path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            )
        except Exception:
            continue

    return "\n".join(chunks)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    stage_status_path = repo / STAGE_STATUS_REL
    workflow_json_path = repo / WORKFLOW_JSON_REL
    provenance_path = repo / PROVENANCE_REL
    lock_path = repo / LOCK_REL
    readme_path = repo / README_REL
    decisions_path = repo / DECISIONS_REL

    for label, path in (
        ("stage status", stage_status_path),
        ("workflow JSON", workflow_json_path),
        ("provenance manifest", provenance_path),
        ("workflow lock", lock_path),
        ("workflow README", readme_path),
        ("workflow decisions", decisions_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    stage_doc = read_json(stage_status_path)
    stages = stage_doc.get("stages")

    candidates = find_construction_candidates(stages)

    blockers = []

    if len(candidates) != 2:
        blockers.append(
            f"construction_candidate_count_not_2:{len(candidates)}"
        )

    candidate_paths = tuple(
        rec["path"]
        for rec in candidates
    )

    if set(candidate_paths) != set(EXPECTED_CANDIDATE_PATHS):
        blockers.append(
            "construction_candidate_paths_changed:"
            + ",".join(candidate_paths)
        )

    # Confirm the failed v1423 never promoted its closure marker/doc.
    closure_doc = (
        repo
        / WORKFLOW_REL
        / "CONSTRUCTION_SEARCH_FOUNDATION_CLOSURE.md"
    )

    if closure_doc.exists():
        blockers.append(
            f"v1423_closure_doc_unexpectedly_present:{closure_doc}"
        )

    for path in (
        workflow_json_path,
        stage_status_path,
        provenance_path,
        lock_path,
    ):
        text = path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )

        if "construction_search_foundation_closure_v1423" in text:
            blockers.append(
                f"v1423_marker_unexpectedly_promoted:{path.name}"
            )

    supporting_text = read_supporting_text([
        workflow_json_path,
        provenance_path,
        lock_path,
        readme_path,
        decisions_path,
    ])

    scored = [
        score_candidate(
            candidate,
            supporting_text,
        )
        for candidate in candidates
    ]

    ranked = sorted(
        scored,
        key=lambda rec: (
            -rec["score"],
            rec["path"],
        ),
    )

    selected = None

    if not blockers and len(ranked) == 2:
        top = ranked[0]
        second = ranked[1]

        # Require a real semantic margin rather than selecting by index.
        if (
            top["score"] >= 40
            and top["score"] - second["score"] >= 20
        ):
            selected = top
        else:
            blockers.append(
                "construction_stage_semantic_margin_insufficient:"
                f"{top['path']}={top['score']}:"
                f"{second['path']}={second['score']}"
            )

    # Extra safety: never bind a stage that looks primarily downstream.
    if selected is not None:
        if len(selected["downstream_hits"]) > len(
            selected["foundation_hits"]
        ):
            blockers.append(
                "selected_stage_looks_downstream_not_construction:"
                + selected["path"]
            )
            selected = None

    ready = not blockers and selected is not None

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest = {
        "artifact_type":
            "signalforge_construction_stage_status_exact_binding_reconciliation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CONSTRUCTION_STAGE_STATUS_EXACT_PATH_RECONCILED_READY_FOR_V1423_CLOSURE"
            if ready
            else "CONSTRUCTION_STAGE_STATUS_EXACT_BINDING_RECONCILIATION_BLOCKED"
        ),
        "workflow_authorities": {
            "stage_status": {
                "path":
                    str(stage_status_path.resolve()),
                "sha256":
                    sha256_file(stage_status_path),
            },
            "workflow": {
                "path":
                    str(workflow_json_path.resolve()),
                "sha256":
                    sha256_file(workflow_json_path),
            },
            "provenance": {
                "path":
                    str(provenance_path.resolve()),
                "sha256":
                    sha256_file(provenance_path),
            },
            "lock": {
                "path":
                    str(lock_path.resolve()),
                "sha256":
                    sha256_file(lock_path),
            },
        },
        "v1423_partial_promotion_detected":
            False if not any(
                blocker.startswith(
                    "v1423_"
                )
                for blocker in blockers
            )
            else True,
        "construction_candidate_count":
            len(candidates),
        "candidate_paths":
            candidate_paths,
        "candidates":
            scored,
        "selected_stage_path": (
            selected["path"]
            if selected
            else None
        ),
        "selected_stage_index": (
            selected["index"]
            if selected
            else None
        ),
        "selected_stage_score": (
            selected["score"]
            if selected
            else None
        ),
        "selected_stage_status": (
            selected["status"]
            if selected
            else None
        ),
        "selection_semantics": {
            "index_based_selection":
                False,
            "heuristic_contains_construction_only":
                False,
            "semantic_score_with_margin":
                True,
            "required_min_score":
                40,
            "required_margin":
                20,
            "downstream_stage_rejection":
                True,
        },
        "workflow_mutation":
            False,
        "stage_status_mutation":
            False,
        "construction_foundation_status_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "RERUN_CONSTRUCTION_SEARCH_FOUNDATION_CLOSURE_WITH_EXACT_STAGE_PATH"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1424_BLOCKERS"
        ),
    }

    manifest_path = (
        out_dir
        / "construction_stage_status_exact_binding_reconciliation_v1424.json"
    )
    write_json(
        manifest_path,
        manifest,
    )

    result = {
        "artifact_type":
            "signalforge_construction_stage_status_exact_binding_reconciliation_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            manifest["decision"],
        "construction_candidate_count":
            len(candidates),
        "candidate_paths":
            list(candidate_paths),
        "selected_stage_path":
            manifest["selected_stage_path"],
        "selected_stage_index":
            manifest["selected_stage_index"],
        "selected_stage_score":
            manifest["selected_stage_score"],
        "selected_stage_status":
            manifest["selected_stage_status"],
        "v1423_partial_promotion_detected":
            manifest[
                "v1423_partial_promotion_detected"
            ],
        "workflow_mutation":
            False,
        "stage_status_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "manifest":
            str(manifest_path),
        "manifest_sha256":
            sha256_file(manifest_path),
        "next_gate":
            manifest["next_gate"],
    }

    result_path = (
        out_dir
        / "construction_stage_status_exact_binding_reconciliation_result_v1424.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- Construction stage-status exact binding reconciliation "
        "v1.0.424 ---"
    )
    print(
        f"is_ready:                         "
        f"{ready}"
    )
    print(
        f"decision:                         "
        f"{result['decision']}"
    )
    print(
        f"construction_candidate_count:     "
        f"{len(candidates)}"
    )
    print(
        f"candidate_paths:                  "
        f"{list(candidate_paths)}"
    )
    print(
        "v1423_partial_promotion_detected: "
        f"{result['v1423_partial_promotion_detected']}"
    )

    print()
    print("--- Construction stage candidates ---")

    for rec in ranked:
        print(
            f"{rec['path']}: "
            f"score={rec['score']} "
            f"status={rec['status']} "
            f"foundation_hits={rec['foundation_hits']} "
            f"downstream_hits={rec['downstream_hits']} "
            f"legacy_hits={rec['legacy_hits']}"
        )
        print(
            "  scalar_fields="
            + json.dumps(
                rec["scalar_fields"],
                sort_keys=True,
                default=str,
            )
        )

    print()
    print(
        f"selected_stage_path:              "
        f"{result['selected_stage_path']}"
    )
    print(
        f"selected_stage_index:             "
        f"{result['selected_stage_index']}"
    )
    print(
        f"selected_stage_score:             "
        f"{result['selected_stage_score']}"
    )
    print(
        f"selected_stage_status:            "
        f"{result['selected_stage_status']}"
    )
    print("workflow_mutation:                False")
    print("stage_status_mutation:            False")
    print(
        f"blocker_count:                     "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(
        f"manifest:                          "
        f"{manifest_path}"
    )
    print(
        f"next_gate:                         "
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                          "
        f"{result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
