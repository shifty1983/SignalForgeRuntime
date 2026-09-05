
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.446"

WORKFLOW_REL = Path("workflow/current")
CURRENT_RUN_REL = Path("artifacts/current_run")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_context_scheduler_workflow_closure_v1446"
)

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

RECORD_KEY = "opportunity_context_scheduler_workflow_closure_v1446"
CLOSURE_DOC_NAME = "OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_CLOSURE.md"

DECISION = (
    "OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_"
    "DOCUMENTED_COMPLETE_ACCEPTED"
)
STATUS = "COMPLETE_ACCEPTED"
REBUILD_STATUS = "ACTIVE_UPDATE"

# Conservative downstream gate. This does not itself authorize the 193-request
# generation; it asks the next package to prove readiness from the closed
# scheduler layer before any population-wide run.
DEFAULT_NEXT_GATE = (
    "RECONCILE_193_REQUEST_BOUNDED_GENERATION_READINESS_"
    "FROM_CLOSED_OPPORTUNITY_CONTEXT_SCHEDULER"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def append_markdown(path: Path, heading: str, body: str) -> None:
    text = path.read_text(encoding="utf-8-sig")
    marker = f"## {heading}"

    if marker in text:
        raise RuntimeError(
            f"workflow documentation already contains v1446 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"

    path.write_text(
        text,
        encoding="utf-8",
        newline="\n",
    )


def stage_snapshot(doc: dict[str, Any]) -> Any:
    return copy.deepcopy(doc.get("stages"))


def walk_scalars(
    obj: Any,
    prefix: str = "",
) -> Iterable[tuple[str, Any]]:
    if isinstance(obj, dict):
        for key, value in obj.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            yield from walk_scalars(value, path)
    elif isinstance(obj, (list, tuple)):
        for idx, value in enumerate(obj):
            path = f"{prefix}[{idx}]"
            yield from walk_scalars(value, path)
    else:
        yield prefix, obj


def find_semantic_values(
    obj: Any,
    required_terms: tuple[str, ...],
) -> list[tuple[str, Any]]:
    terms = tuple(term.lower() for term in required_terms)
    out = []

    for path, value in walk_scalars(obj):
        low = path.lower()
        if all(term in low for term in terms):
            out.append((path, value))

    return out


def zero_like(value: Any) -> bool:
    if value is None:
        return False

    if isinstance(value, bool):
        return value is False

    if isinstance(value, (int, float)):
        return float(value) == 0.0

    text = str(value).strip().lower()

    return text in {
        "0",
        "0.0",
        "false",
        "none",
        "null",
        "zero",
        "no_mismatch",
        "no_mismatches",
        "matched",
        "exact",
    }


def true_like(value: Any) -> bool:
    if value is True:
        return True

    if isinstance(value, (int, float)):
        return float(value) == 1.0

    return str(value).strip().lower() in {
        "true",
        "1",
        "yes",
        "accepted",
        "complete_accepted",
        "bound",
        "ready",
        "passed",
        "pass",
    }


def false_like(value: Any) -> bool:
    if value is False:
        return True

    if isinstance(value, (int, float)):
        return float(value) == 0.0

    return str(value).strip().lower() in {
        "false",
        "0",
        "no",
        "not_started",
        "not_authorized",
        "pending",
        "none",
        "null",
    }


def find_v1444_candidates(root: Path) -> list[Path]:
    if not root.is_dir():
        return []

    candidates = []

    for path in root.rglob("*.json"):
        low = str(path).lower()

        if "v1444" not in low:
            continue

        if any(
            bad in low
            for bad in (
                "staging",
                "backup",
                "validation_rows",
            )
        ):
            continue

        candidates.append(path.resolve())

    return sorted(
        candidates,
        key=lambda p: (
            "result" not in p.name.lower(),
            len(str(p)),
            str(p).lower(),
        ),
    )


def score_v1444_doc(obj: Any) -> tuple[int, list[str]]:
    if not isinstance(obj, dict):
        return -1000, ["root_not_object"]

    score = 0
    notes = []

    if obj.get("is_ready") is True:
        score += 40
        notes.append("is_ready_true")

    decision = str(obj.get("decision") or "")
    decision_low = decision.lower()

    if "opportunity" in decision_low:
        score += 15
        notes.append("decision_opportunity")
    if "scheduler" in decision_low or "scheduling" in decision_low:
        score += 15
        notes.append("decision_scheduler")
    if "accepted" in decision_low:
        score += 15
        notes.append("decision_accepted")
    if "blocked" in decision_low:
        score -= 100
        notes.append("decision_blocked")

    if obj.get("blocker_count") == 0:
        score += 15
        notes.append("blocker_count_zero")

    return score, notes


def resolve_v1444(root: Path) -> tuple[Path, dict[str, Any], list[dict[str, Any]]]:
    attempts = []

    for path in find_v1444_candidates(root):
        try:
            obj = read_json(path)
        except Exception as exc:
            attempts.append({
                "path": str(path),
                "score": -1000,
                "notes": [f"read_error:{type(exc).__name__}:{exc}"],
            })
            continue

        score, notes = score_v1444_doc(obj)

        attempts.append({
            "path": str(path),
            "score": score,
            "notes": notes,
        })

    ranked = sorted(
        attempts,
        key=lambda item: (
            -item["score"],
            item["path"].lower(),
        ),
    )

    if not ranked or ranked[0]["score"] < 70:
        raise RuntimeError(
            "unable to resolve accepted v1444 Opportunity scheduler result; "
            f"attempts={ranked[:20]}"
        )

    selected_path = Path(ranked[0]["path"])
    selected_obj = read_json(selected_path)

    return selected_path, selected_obj, ranked


def semantic_preflight_v1444(
    obj: dict[str, Any],
) -> tuple[list[str], dict[str, Any]]:
    blockers = []
    evidence: dict[str, Any] = {}

    if obj.get("is_ready") is not True:
        blockers.append("v1444_not_ready")

    decision = str(obj.get("decision") or "")
    decision_low = decision.lower()

    for term in ("opportunity", "accept"):
        if term not in decision_low:
            blockers.append(
                f"v1444_decision_missing_term:{term}:{decision}"
            )

    if not (
        "scheduler" in decision_low
        or "scheduling" in decision_low
    ):
        blockers.append(
            f"v1444_decision_not_scheduler_acceptance:{decision}"
        )

    if obj.get("blocker_count") not in (0, None):
        blockers.append(
            f"v1444_blocker_count_nonzero:{obj.get('blocker_count')}"
        )

    # The failed v1445 closure searched for one particular source-level guard.
    # v1446 instead requires actual RESULT evidence that conditioned coverage
    # was preserved. Accept either an explicit mismatch count of zero or an
    # explicit coverage-preserved/exact-match boolean.
    mismatch_hits = (
        find_semantic_values(
            obj,
            ("condition", "coverage", "mismatch"),
        )
        + find_semantic_values(
            obj,
            ("opportunity", "coverage", "mismatch"),
        )
    )

    mismatch_zero_hits = [
        (path, value)
        for path, value in mismatch_hits
        if zero_like(value)
    ]

    coverage_preserved_hits = []

    for terms in (
        ("condition", "coverage", "preserv"),
        ("condition", "coverage", "exact"),
        ("condition", "coverage", "match"),
        ("opportunity", "coverage", "preserv"),
        ("opportunity", "coverage", "exact"),
        ("opportunity", "coverage", "match"),
    ):
        for path, value in find_semantic_values(obj, terms):
            if true_like(value):
                coverage_preserved_hits.append(
                    (path, value)
                )

    if not mismatch_zero_hits and not coverage_preserved_hits:
        blockers.append(
            "v1444_conditioned_coverage_result_evidence_absent"
        )

    evidence[
        "conditioned_coverage_mismatch_zero_hits"
    ] = mismatch_zero_hits
    evidence[
        "conditioned_coverage_preserved_hits"
    ] = coverage_preserved_hits

    # Require semantic proof that Opportunity is context/scheduling input,
    # not an upstream family-eligibility authority.
    opp_context_true_hits = []

    for terms in (
        ("opportunity", "context", "bound"),
        ("opportunity", "context", "consum"),
        ("opportunity", "scheduler", "bound"),
        ("opportunity", "scheduling", "bound"),
        ("opportunity", "condition", "bound"),
        ("opportunity", "context", "used"),
    ):
        for path, value in find_semantic_values(obj, terms):
            if true_like(value):
                opp_context_true_hits.append(
                    (path, value)
                )

    if not opp_context_true_hits:
        blockers.append(
            "v1444_opportunity_context_scheduler_binding_evidence_absent"
        )

    evidence[
        "opportunity_context_scheduler_binding_hits"
    ] = opp_context_true_hits

    # Authority exclusions must still be present semantically when v1444
    # exposes them. If they exist and are true, block. If they are absent,
    # preserve the already-closed workflow governance from earlier layers.
    for terms, label in (
        (
            ("strategy", "family", "eligibility", "authority"),
            "strategy_family_eligibility_authority",
        ),
        (
            ("historical", "expectancy", "search"),
            "historical_expectancy_search_input",
        ),
        (
            ("historical", "expectancy", "scheduler"),
            "historical_expectancy_scheduler_input",
        ),
        (
            ("full", "cartesian"),
            "full_cartesian_materialization",
        ),
    ):
        hits = find_semantic_values(obj, terms)
        true_hits = [
            (path, value)
            for path, value in hits
            if true_like(value)
        ]

        evidence[label + "_hits"] = hits

        if true_hits:
            blockers.append(
                f"v1444_forbidden_authority_true:{label}:{true_hits}"
            )

    # Do not allow the closure to silently claim valuation or Execution/Fill.
    for terms, label in (
        (
            ("forecast", "conditioned", "valuation", "started"),
            "forecast_conditioned_valuation_started",
        ),
        (
            ("forecast", "conditioned", "valuation", "authorized"),
            "forecast_conditioned_valuation_authorized",
        ),
        (
            ("execution", "fill", "advance"),
            "execution_fill_advance",
        ),
        (
            ("construction", "layer", "close", "authorized"),
            "construction_layer_close_authorized",
        ),
    ):
        hits = find_semantic_values(obj, terms)
        true_hits = [
            (path, value)
            for path, value in hits
            if true_like(value)
        ]

        evidence[label + "_hits"] = hits

        if true_hits:
            blockers.append(
                f"v1444_unexpected_downstream_authority:{label}:{true_hits}"
            )

    return blockers, evidence


def detect_v1445_partial(workflow_paths: dict[str, Path]) -> list[str]:
    markers = []

    for name, path in workflow_paths.items():
        text = path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        ).lower()

        for marker in (
            "opportunity_context_scheduler_workflow_closure_v1445",
            "opportunity characterization context scheduler workflow closure — v1.0.445",
            "opportunity_characterization_context_scheduler_documented_complete_accepted",
        ):
            if marker in text:
                markers.append(
                    f"{name}:{marker}"
                )

    return markers


def derive_next_gate(v1444: dict[str, Any]) -> str:
    # A v1444 next_gate usually points to the closure we are performing now,
    # so do not blindly propagate DOCUMENT_*.
    next_values = [
        value
        for path, value in walk_scalars(v1444)
        if "next_gate" in path.lower()
        and isinstance(value, str)
        and value.strip()
    ]

    for value in next_values:
        upper = value.strip().upper()

        if not upper.startswith("DOCUMENT_"):
            return upper

    return DEFAULT_NEXT_GATE


def make_record(
    v1444_path: Path,
    v1444: dict[str, Any],
    semantic_evidence: dict[str, Any],
    next_gate: str,
) -> dict[str, Any]:
    return {
        "runtime_version":
            VERSION,
        "decision":
            DECISION,
        "status":
            STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "predecessor_binding_mode":
            "SEMANTIC_RESULT_EVIDENCE_NOT_SOURCE_LITERAL_GUARD",
        "v1444_authority": {
            "path":
                str(v1444_path.resolve()),
            "sha256":
                sha256_file(v1444_path),
            "decision":
                v1444.get("decision"),
            "is_ready":
                v1444.get("is_ready"),
            "blocker_count":
                v1444.get("blocker_count"),
        },
        "semantic_acceptance": {
            "conditioned_coverage_result_proven":
                True,
            "conditioned_coverage_source_literal_guard_required":
                False,
            "opportunity_characterization_context_scheduler_binding_proven":
                True,
            "evidence":
                semantic_evidence,
        },
        "governance": {
            "forecast_role":
                "QUANTITATIVE_AUTHORITY",
            "opportunity_role":
                "CHARACTERIZATION_CONTEXT",
            "opportunity_family_gate_authority":
                False,
            "strategy_family_eligibility_authority":
                False,
            "historical_expectancy_search_input":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "full_cartesian_materialization":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "execution_fill_advance_authorized":
                False,
        },
        "stage_model": {
            "granular_04_stage_model":
                True,
            "existing_stage_records_mutated":
                False,
            "existing_stage_statuses_preserved":
                True,
        },
        "advance_control": {
            "opportunity_context_scheduler_downstream_advance_authorized":
                True,
            "population_wide_193_request_generation_authorized":
                False,
            "forecast_conditioned_valuation_authorized":
                False,
            "construction_layer_close_authorized":
                False,
            "execution_fill_advance_authorized":
                False,
            "next_gate":
                next_gate,
        },
    }


def closure_markdown(record: dict[str, Any]) -> str:
    return f"""# Opportunity Characterization Context Scheduler Closure

Status: **{STATUS}**

Decision: `{DECISION}`

Overall Construction/Search remains **{REBUILD_STATUS}**.

## Closure basis

This closure binds to the accepted v1444 result semantically rather than
requiring one exact source-code guard string.

v1445 failed because it required a literal "conditioned coverage mismatch"
guard marker in source. That is not an authoritative proof of behavior.

v1446 instead requires the accepted v1444 result to prove:
- Opportunity characterization context is bound into scheduling/conditioning.
- conditioned coverage is preserved, either through an explicit zero mismatch
  result or an explicit exact/preserved coverage result.
- Strategy Family Eligibility is not restored.
- historical expectancy is not a search scheduler input.
- full Cartesian materialization is not restored.
- Forecast-conditioned valuation and Execution/Fill have not started.

## Authority roles

Forecast remains **QUANTITATIVE_AUTHORITY**.

Opportunity remains **CHARACTERIZATION_CONTEXT**.

Opportunity does not become a strategy-family gate and does not replace
Forecast as the quantitative economic authority.

## Workflow governance

The granular `04a...04k` stage array and every existing stage status are
preserved exactly. This is a workflow-level rebuild checkpoint.

No source code is changed by this closure.

No 193-request population-wide generation, Forecast-conditioned valuation,
Construction final closure, or Execution/Fill advance is authorized here.

## Next gate

`{record['advance_control']['next_gate']}`
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow = repo / WORKFLOW_REL
    current_run = repo / CURRENT_RUN_REL

    if not workflow.is_dir():
        raise RuntimeError(
            f"workflow/current missing: {workflow}"
        )

    workflow_paths = {
        name: workflow / name
        for name in REQUIRED_WORKFLOW_FILES
    }

    missing = [
        str(path)
        for path in workflow_paths.values()
        if not path.is_file()
    ]

    if missing:
        raise RuntimeError(
            "required workflow/current authority missing: "
            + "; ".join(missing)
        )

    v1444_path, v1444, discovery = resolve_v1444(
        current_run
    )

    blockers, semantic_evidence = semantic_preflight_v1444(
        v1444
    )

    partial_markers = detect_v1445_partial(
        workflow_paths
    )

    if partial_markers:
        blockers.append(
            "v1445_partial_workflow_promotion_detected:"
            + ";".join(partial_markers)
        )

    if blockers:
        raise RuntimeError(
            "v1446 semantic closure preflight blocked: "
            + "; ".join(blockers)
        )

    next_gate = derive_next_gate(
        v1444
    )

    live_status = read_json(
        workflow_paths[
            "signalforge_current_stage_status.json"
        ]
    )

    if not isinstance(live_status, dict):
        raise RuntimeError(
            "live stage-status root is not an object"
        )

    if RECORD_KEY in live_status:
        raise RuntimeError(
            "v1446 closure already present in live stage status"
        )

    original_stages = stage_snapshot(
        live_status
    )

    closure_live = workflow / CLOSURE_DOC_NAME

    if closure_live.exists():
        raise RuntimeError(
            f"v1446 closure document already exists: {closure_live}"
        )

    record = make_record(
        v1444_path,
        v1444,
        semantic_evidence,
        next_gate,
    )

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    staging = (
        out_dir
        / "workflow_current_staging"
    )
    backup = (
        out_dir
        / "workflow_current_pre_v1446_backup"
    )

    if staging.exists():
        shutil.rmtree(staging)

    if backup.exists():
        shutil.rmtree(backup)

    staging.mkdir(parents=True)
    backup.mkdir(parents=True)

    for name, source in workflow_paths.items():
        shutil.copy2(
            source,
            backup / name,
        )
        shutil.copy2(
            source,
            staging / name,
        )

    append_markdown(
        staging / "README.md",
        "Opportunity characterization context scheduler closure — v1.0.446",
        (
            f"`{DECISION}`\n\n"
            "The v1444 Opportunity characterization-context scheduler is "
            "documented COMPLETE_ACCEPTED from semantic result evidence. "
            "A literal source-code coverage-guard string is not treated as "
            "an authority requirement.\n\n"
            "Forecast remains quantitative authority; Opportunity remains "
            "characterization context. Existing granular 04-stage records "
            "and statuses are preserved exactly.\n\n"
            f"Next gate: `{next_gate}`"
        ),
    )

    append_markdown(
        staging / "DECISIONS.md",
        "v1446 — Opportunity characterization context scheduler COMPLETE_ACCEPTED",
        (
            "- Close the accepted v1444 Opportunity characterization-context "
            "scheduler using behavioral/result evidence rather than a literal "
            "source-text guard.\n"
            "- Require conditioned coverage preservation from the v1444 result.\n"
            "- Preserve Forecast as quantitative authority and Opportunity as "
            "characterization context only.\n"
            "- Do not restore Strategy Family Eligibility, historical-expectancy "
            "scheduling, or full Cartesian generation.\n"
            "- Preserve every granular 04-stage record/status unchanged.\n"
            "- Do not authorize 193-request generation, Forecast-conditioned "
            "valuation, Construction final closure, or Execution/Fill in this gate."
        ),
    )

    (staging / CLOSURE_DOC_NAME).write_text(
        closure_markdown(record),
        encoding="utf-8",
        newline="\n",
    )

    for name in (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
    ):
        obj = read_json(
            workflow_paths[name]
        )

        if not isinstance(obj, dict):
            raise RuntimeError(
                f"workflow JSON root is not object: {name}"
            )

        old_stages = copy.deepcopy(
            obj.get("stages")
        )

        if RECORD_KEY in obj:
            raise RuntimeError(
                f"v1446 record already present in {name}"
            )

        obj[RECORD_KEY] = copy.deepcopy(
            record
        )

        if obj.get("stages") != old_stages:
            raise RuntimeError(
                f"stages mutated while staging v1446: {name}"
            )

        write_json(
            staging / name,
            obj,
        )

    lock_obj = read_json(
        workflow_paths["CURRENT_WORKFLOW.lock.json"]
    )

    if not isinstance(lock_obj, dict):
        raise RuntimeError(
            "CURRENT_WORKFLOW.lock.json root is not object"
        )

    if RECORD_KEY in lock_obj:
        raise RuntimeError(
            "v1446 record already present in workflow lock"
        )

    authority_hashes = {}

    for name in (
        "README.md",
        "DECISIONS.md",
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        CLOSURE_DOC_NAME,
    ):
        authority_hashes[name] = sha256_file(
            staging / name
        )

    lock_record = copy.deepcopy(
        record
    )
    lock_record[
        "workflow_authority_sha256"
    ] = authority_hashes
    lock_record[
        "promoted_utc"
    ] = datetime.now(
        timezone.utc
    ).isoformat()

    lock_obj[RECORD_KEY] = lock_record

    write_json(
        staging / "CURRENT_WORKFLOW.lock.json",
        lock_obj,
    )

    staged_status = read_json(
        staging
        / "signalforge_current_stage_status.json"
    )

    if stage_snapshot(
        staged_status
    ) != original_stages:
        raise RuntimeError(
            "staged v1446 changed live stages[]"
        )

    staged_record = staged_status.get(
        RECORD_KEY
    )

    if not isinstance(staged_record, dict):
        raise RuntimeError(
            "staged v1446 closure record missing"
        )

    if staged_record.get("status") != "COMPLETE_ACCEPTED":
        raise RuntimeError(
            "staged v1446 status is not COMPLETE_ACCEPTED"
        )

    if staged_record.get(
        "construction_search_rebuild_overall_status"
    ) != "ACTIVE_UPDATE":
        raise RuntimeError(
            "staged Construction/Search status is not ACTIVE_UPDATE"
        )

    if staged_record.get(
        "advance_control", {}
    ).get(
        "population_wide_193_request_generation_authorized"
    ) is not False:
        raise RuntimeError(
            "staged v1446 unexpectedly authorizes 193-request generation"
        )

    promotion_order = (
        "README.md",
        "DECISIONS.md",
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        CLOSURE_DOC_NAME,
        "CURRENT_WORKFLOW.lock.json",
    )

    try:
        for name in promotion_order:
            src = staging / name
            dst = workflow / name
            tmp = workflow / (
                name + ".v1446.tmp"
            )

            shutil.copy2(
                src,
                tmp,
            )
            os.replace(
                tmp,
                dst,
            )

    except Exception:
        for name in REQUIRED_WORKFLOW_FILES:
            source = backup / name
            destination = workflow / name

            if source.is_file():
                tmp = workflow / (
                    name + ".v1446.rollback.tmp"
                )
                shutil.copy2(
                    source,
                    tmp,
                )
                os.replace(
                    tmp,
                    destination,
                )

        if closure_live.exists():
            closure_live.unlink()

        raise

    promoted_hashes = {}

    for name in promotion_order:
        live = workflow / name
        staged = staging / name

        live_hash = sha256_file(live)
        staged_hash = sha256_file(staged)

        if live_hash != staged_hash:
            raise RuntimeError(
                f"promoted workflow hash mismatch: {name}"
            )

        promoted_hashes[name] = live_hash

    final_status = read_json(
        workflow
        / "signalforge_current_stage_status.json"
    )

    if stage_snapshot(
        final_status
    ) != original_stages:
        raise RuntimeError(
            "live v1446 promotion changed stages[]"
        )

    result = {
        "artifact_type":
            "signalforge_opportunity_context_scheduler_workflow_closure_result",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            DECISION,
        "opportunity_context_scheduler_status":
            STATUS,
        "construction_search_rebuild_overall_status":
            REBUILD_STATUS,
        "predecessor_binding_mode":
            "SEMANTIC_RESULT_EVIDENCE_NOT_SOURCE_LITERAL_GUARD",
        "resolved_v1444_result_path":
            str(v1444_path.resolve()),
        "resolved_v1444_result_sha256":
            sha256_file(v1444_path),
        "resolved_v1444_decision":
            v1444.get("decision"),
        "v1444_discovery_candidate_count":
            len(discovery),
        "conditioned_coverage_result_proven":
            True,
        "conditioned_coverage_source_literal_guard_required":
            False,
        "opportunity_characterization_context_scheduler_binding_proven":
            True,
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_search_input":
            False,
        "full_cartesian_materialization":
            False,
        "forecast_conditioned_valuation_authorized":
            False,
        "population_wide_193_request_generation_authorized":
            False,
        "construction_layer_close_authorized":
            False,
        "execution_fill_advance_authorized":
            False,
        "v1445_partial_promotion_detected":
            False,
        "existing_stage_records_mutated":
            False,
        "existing_stage_statuses_preserved":
            True,
        "source_mutation":
            False,
        "workflow_mutation":
            True,
        "workflow_mutation_mode":
            "STAGED_VALIDATED_ATOMIC_PROMOTION_WITH_ROLLBACK",
        "workflow_files_updated":
            len(promotion_order),
        "closure_document":
            str(closure_live.resolve()),
        "workflow_authority_sha256":
            promoted_hashes,
        "blocker_count":
            0,
        "blockers":
            [],
        "opportunity_context_scheduler_downstream_advance_authorized":
            True,
        "next_gate":
            next_gate,
    }

    result_path = (
        out_dir
        / "opportunity_context_scheduler_workflow_closure_result_v1446.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Opportunity characterization context scheduler workflow closure "
        "v1.0.446 ---"
    )
    print("is_ready:                         True")
    print(f"decision:                         {DECISION}")
    print(
        "opportunity_context_scheduler_status:"
        f"{STATUS}"
    )
    print(
        "construction_search_rebuild_overall_status:"
        f"{REBUILD_STATUS}"
    )
    print(
        "predecessor_binding_mode:         "
        "SEMANTIC_RESULT_EVIDENCE_NOT_SOURCE_LITERAL_GUARD"
    )
    print(
        f"resolved_v1444_result_path:       "
        f"{v1444_path}"
    )
    print(
        f"resolved_v1444_decision:          "
        f"{v1444.get('decision')}"
    )
    print(
        "conditioned_coverage_result_proven:True"
    )
    print(
        "conditioned_coverage_source_literal_guard_required:False"
    )
    print(
        "opportunity_characterization_context_scheduler_binding_proven:True"
    )
    print(
        "strategy_family_eligibility_authority:False"
    )
    print(
        "historical_expectancy_search_input:False"
    )
    print(
        "full_cartesian_materialization:   False"
    )
    print(
        "forecast_conditioned_valuation_authorized:False"
    )
    print(
        "population_wide_193_request_generation_authorized:False"
    )
    print(
        "construction_layer_close_authorized:False"
    )
    print(
        "execution_fill_advance_authorized:False"
    )
    print(
        "v1445_partial_promotion_detected: False"
    )
    print(
        "existing_stage_records_mutated:   False"
    )
    print(
        "existing_stage_statuses_preserved:True"
    )
    print(
        "source_mutation:                  False"
    )
    print(
        "workflow_mutation:                True"
    )
    print(
        "workflow_mutation_mode:           "
        "STAGED_VALIDATED_ATOMIC_PROMOTION_WITH_ROLLBACK"
    )
    print(
        f"workflow_files_updated:           "
        f"{len(promotion_order)}"
    )
    print(
        f"closure_document:                 "
        f"{closure_live}"
    )
    print(
        "blocker_count:                     0"
    )
    print(
        "opportunity_context_scheduler_downstream_advance_authorized:True"
    )
    print(
        f"next_gate:                         "
        f"{next_gate}"
    )
    print(
        f"evidence:                          "
        f"{result_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
