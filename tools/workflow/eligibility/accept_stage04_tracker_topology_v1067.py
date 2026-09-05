from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

VERSION = "1.0.67"
DECISION_DATE = "2026-08-27"

STAGE04_ID = "04_strategy_family_eligibility"
STAGE05_ID = "05_construction"
NEXT_GATE = "RUN_05_CONSTRUCTION"

STAGE_ROOT_REL = Path("artifacts/current_run/04_strategy_family_eligibility")
SUMMARY_REL = STAGE_ROOT_REL / "strategy_family_eligibility_stage_summary.json"

CONTRACT_REL = Path("workflow/current/workflow_contract.json")
LEDGER_REL = Path("workflow/current/workflow_ledger.md")
MANIFEST_REL = Path("artifacts/current_run/workflow_manifest.json")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp, path)


def atomic_text(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def validate_stage04(repo: Path) -> tuple[dict[str, Any], dict[str, str]]:
    summary_path = repo / SUMMARY_REL
    if not summary_path.is_file():
        raise RuntimeError(f"Stage 04 summary missing: {summary_path}")

    s = read_json(summary_path)
    failures: list[str] = []

    expected = {
        "is_ready": True,
        "decision": "FEATURE_NATIVE_STRATEGY_FAMILY_ELIGIBILITY_READY",
        "decision_date": DECISION_DATE,
        "symbol_count": 193,
        "strategy_count": 10,
        "strategy_evaluation_count": 1930,
        "family_eligibility_row_count": 193,
        "duplicate_candidate_key_count": 0,
    }
    for key, value in expected.items():
        if s.get(key) != value:
            failures.append(f"{key}:{s.get(key)!r}!={value!r}")

    if int(s.get("candidate_basis_row_count") or 0) <= 0:
        failures.append("candidate_basis_row_count_zero")
    if int(s.get("decision_rows_with_candidate") or 0) <= 0:
        failures.append("decision_rows_with_candidate_zero")
    if (s.get("option_state_counts") or {}) != {"ready": 193}:
        failures.append(f"option_state_counts:{s.get('option_state_counts')!r}")
    if s.get("blockers"):
        failures.append(f"summary_blockers:{s.get('blockers')!r}")

    policy = s.get("policy") or {}
    if policy.get("economic_score_hard_gate") is not False:
        failures.append("economic_score_hard_gate_not_false")
    if policy.get("execution_feasibility_hard_gate") is not True:
        failures.append("execution_feasibility_hard_gate_not_true")
    if policy.get("legacy_candidate_generation_used") is not False:
        failures.append("legacy_candidate_generation_used_not_false")

    outputs = {
        "feature_rows": repo / STAGE_ROOT_REL / "signalforge_current_feature_native_rows_v1.jsonl",
        "family_rows": repo / STAGE_ROOT_REL / "signalforge_feature_native_strategy_family_eligibility_v1.jsonl",
        "candidate_rows": repo / STAGE_ROOT_REL / "signalforge_feature_native_strategy_candidate_basis_v1.jsonl",
    }
    hashes: dict[str, str] = {}
    for name, path in outputs.items():
        if not path.is_file() or path.stat().st_size <= 0:
            failures.append(f"missing_or_empty_output:{name}")
        else:
            hashes[name] = sha256_file(path)

    if failures:
        raise RuntimeError(
            "Stage 04 physical acceptance gate failed:\n  " + "\n  ".join(failures)
        )

    return s, hashes


def normalize(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")


def identify_stage(value: Any) -> str | None:
    n = normalize(value)
    if ("strategy_family" in n and "eligib" in n) or n.startswith("04_strategy_family"):
        return "04"
    if "construction" in n and (n.startswith("05_") or n == "construction" or "stage_05" in n):
        return "05"
    return None


def update_contract_stages(obj: Any, path: tuple[str, ...] = ()) -> dict[str, int]:
    counts = {"04": 0, "05": 0}

    if isinstance(obj, dict):
        identities = list(path[-1:]) + [
            obj.get(k)
            for k in ("id", "stage", "stage_id", "name", "label", "stage_name")
            if k in obj
        ]
        kind = next((identify_stage(v) for v in identities if identify_stage(v)), None)

        if kind:
            target = "ACCEPTED" if kind == "04" else "NEXT"
            status_keys = [
                k for k in ("status", "state", "workflow_status", "stage_status")
                if k in obj
            ]
            if not status_keys:
                status_keys = ["status"]
            for key in status_keys:
                obj[key] = target

            if kind == "04":
                obj["decision"] = "FEATURE_NATIVE_STRATEGY_FAMILY_ELIGIBILITY_READY"
                obj["decision_date"] = DECISION_DATE
                obj["artifact_root"] = str(STAGE_ROOT_REL).replace("\\", "/")
            counts[kind] += 1

        for key, value in list(obj.items()):
            child = update_contract_stages(value, path + (str(key),))
            counts["04"] += child["04"]
            counts["05"] += child["05"]

    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            child = update_contract_stages(value, path + (str(i),))
            counts["04"] += child["04"]
            counts["05"] += child["05"]

    return counts


def update_gate_fields_recursive(obj: Any) -> int:
    changed = 0
    if isinstance(obj, dict):
        for key in list(obj):
            low = normalize(key)
            if low in {
                "accepted_through",
                "accepted_through_stage",
                "accepted_through_stage_id",
                "current_accepted_through",
            }:
                obj[key] = STAGE04_ID
                changed += 1
            elif low in {"next_gate", "next_workflow_gate", "next_stage_gate"}:
                obj[key] = NEXT_GATE
                changed += 1
            else:
                changed += update_gate_fields_recursive(obj[key])
    elif isinstance(obj, list):
        for value in obj:
            changed += update_gate_fields_recursive(value)
    return changed


def stage04_evidence(summary: Mapping[str, Any], hashes: Mapping[str, str], repo: Path) -> dict[str, Any]:
    return {
        "status": "accepted",
        "decision": "FEATURE_NATIVE_STRATEGY_FAMILY_ELIGIBILITY_READY",
        "decision_date": DECISION_DATE,
        "symbol_count": summary["symbol_count"],
        "strategy_count": summary["strategy_count"],
        "strategy_evaluation_count": summary["strategy_evaluation_count"],
        "family_eligibility_row_count": summary["family_eligibility_row_count"],
        "candidate_basis_row_count": summary["candidate_basis_row_count"],
        "decision_rows_with_candidate": summary["decision_rows_with_candidate"],
        "decision_rows_without_candidate": summary["decision_rows_without_candidate"],
        "duplicate_candidate_key_count": summary["duplicate_candidate_key_count"],
        "option_state_counts": summary["option_state_counts"],
        "policy": summary["policy"],
        "artifact_root": str(STAGE_ROOT_REL).replace("\\", "/"),
        "summary_sha256": sha256_file(repo / SUMMARY_REL),
        "output_sha256": dict(hashes),
        "tracker_acceptance_version": VERSION,
    }


def repair_manifest_topology(
    manifest: dict[str, Any],
    evidence: Mapping[str, Any],
) -> dict[str, Any]:
    m = copy.deepcopy(manifest)

    active = m.get("active_workflow")
    stages = m.get("stages")
    if not isinstance(active, dict):
        raise RuntimeError("workflow_manifest.active_workflow is not an object")
    if not isinstance(stages, dict):
        raise RuntimeError("workflow_manifest.stages is not an object")

    # The observed manifest is stale by one stage:
    # stages.04_construction exists while active_workflow correctly says
    # RUN_04_STRATEGY_FAMILY_ELIGIBILITY. Reindex only this bounded workflow
    # range so the manifest matches the current workflow topology.
    stale_topology = (
        "04_construction" in stages
        and STAGE04_ID not in stages
    )

    if stale_topology:
        shifted: dict[str, Any] = {}
        for key, value in stages.items():
            match = re.match(r"^(\d{2})_(.+)$", str(key))
            if match:
                number = int(match.group(1))
                suffix = match.group(2)
                if 4 <= number <= 8:
                    new_key = f"{number + 1:02d}_{suffix}"
                else:
                    new_key = str(key)
            else:
                new_key = str(key)

            if new_key in shifted:
                raise RuntimeError(
                    f"manifest topology repair collision: {key} -> {new_key}"
                )
            shifted[new_key] = value

        stages = shifted
        m["stages"] = stages

    # Refuse to continue if the expected Construction stage still cannot be
    # represented safely.
    if STAGE05_ID not in stages:
        raise RuntimeError(
            "workflow_manifest topology does not contain 05_construction after bounded repair; "
            f"stage_keys={list(stages)[:30]}"
        )

    stages[STAGE04_ID] = {
        "state": "accepted",
        "decision": evidence["decision"],
        "decision_date": DECISION_DATE,
        "candidate_basis_row_count": evidence["candidate_basis_row_count"],
        "decision_rows_with_candidate": evidence["decision_rows_with_candidate"],
        "artifact_root": evidence["artifact_root"],
    }

    construction = stages[STAGE05_ID]
    if not isinstance(construction, dict):
        construction = {"prior_value": construction}
        stages[STAGE05_ID] = construction
    construction["state"] = "next"

    active["accepted_through"] = STAGE04_ID
    active["next_gate"] = NEXT_GATE
    active["decision"] = evidence["decision"]
    active["coverage_through"] = DECISION_DATE
    active["updated_utc"] = utc_now()

    active_accepted = active.get("accepted")
    if not isinstance(active_accepted, dict):
        active_accepted = {}
        active["accepted"] = active_accepted
    active_accepted[STAGE04_ID] = dict(evidence)

    top_accepted = m.get("accepted")
    if not isinstance(top_accepted, dict):
        top_accepted = {}
        m["accepted"] = top_accepted
    top_accepted[STAGE04_ID] = dict(evidence)

    # Update compatible run_state fields if they already exist.
    run_state = m.get("run_state")
    if isinstance(run_state, dict):
        if "accepted_through" in run_state:
            run_state["accepted_through"] = STAGE04_ID
        if "next_gate" in run_state:
            run_state["next_gate"] = NEXT_GATE
        if "state" in run_state and normalize(run_state["state"]) in {
            "blocked", "waiting", "next", "ready"
        }:
            run_state["state"] = "next"

    m["updated_utc"] = utc_now()
    m["stage_04_acceptance_evidence"] = dict(evidence)
    m["tracker_topology_repair"] = {
        "version": VERSION,
        "applied": stale_topology,
        "reason": (
            "manifest_stages_were_one_position_behind_current_workflow"
            if stale_topology
            else "not_needed"
        ),
        "resulting_stage_04": STAGE04_ID,
        "resulting_stage_05": STAGE05_ID,
    }
    return m


def update_ledger(text: str) -> tuple[str, dict[str, int]]:
    lines = text.splitlines()
    counts = {"04": 0, "05": 0, "accepted_through": 0, "next_gate": 0}

    for i, line in enumerate(lines):
        low = normalize(line)

        if ("strategy_family" in low and "eligib" in low) or low.startswith("04_eligib"):
            if re.search(r"\b(NEXT|WAITING|PENDING|RUNNING|READY|ACCEPTED)\b", line, re.I):
                lines[i] = re.sub(
                    r"\b(NEXT|WAITING|PENDING|RUNNING|READY|ACCEPTED)\b",
                    "ACCEPTED",
                    line,
                    count=1,
                    flags=re.I,
                )
                counts["04"] += 1

        elif "construction" in low and ("05" in low or "stage_05" in low):
            if re.search(r"\b(NEXT|WAITING|PENDING|RUNNING|READY|ACCEPTED|BLOCKED)\b", line, re.I):
                lines[i] = re.sub(
                    r"\b(NEXT|WAITING|PENDING|RUNNING|READY|ACCEPTED|BLOCKED)\b",
                    "NEXT",
                    line,
                    count=1,
                    flags=re.I,
                )
                counts["05"] += 1

        if re.search(r"accepted\s*through", line, re.I):
            prefix = line.split(":", 1)[0] if ":" in line else "accepted through"
            lines[i] = f"{prefix}: {STAGE04_ID}"
            counts["accepted_through"] += 1

        if re.search(r"next\s*gate", line, re.I):
            prefix = line.split(":", 1)[0] if ":" in line else "next gate"
            lines[i] = f"{prefix}: {NEXT_GATE}"
            counts["next_gate"] += 1

    if counts["04"] == 0 or counts["05"] == 0:
        raise RuntimeError(
            "workflow_ledger stage identification incomplete: "
            f"04={counts['04']} 05={counts['05']}"
        )

    if counts["accepted_through"] == 0:
        lines.append(f"accepted through: {STAGE04_ID}")
    if counts["next_gate"] == 0:
        lines.append(f"next gate: {NEXT_GATE}")

    return "\n".join(lines) + "\n", counts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    args = ap.parse_args()
    repo = args.repo.resolve()

    contract_path = repo / CONTRACT_REL
    ledger_path = repo / LEDGER_REL
    manifest_path = repo / MANIFEST_REL

    for path in (contract_path, ledger_path, manifest_path):
        if not path.is_file():
            raise RuntimeError(f"required tracker surface missing: {path}")

    summary, hashes = validate_stage04(repo)
    evidence = stage04_evidence(summary, hashes, repo)

    contract = read_json(contract_path)
    manifest = read_json(manifest_path)
    ledger = ledger_path.read_text(encoding="utf-8-sig")

    new_contract = copy.deepcopy(contract)
    contract_counts = update_contract_stages(new_contract)
    if contract_counts["04"] == 0 or contract_counts["05"] == 0:
        raise RuntimeError(
            "workflow_contract stage identification incomplete: "
            f"{contract_counts}"
        )
    update_gate_fields_recursive(new_contract)
    new_contract["stage_04_acceptance_evidence"] = dict(evidence)
    new_contract["last_acceptance_decision"] = "WORKFLOW_TRACKER_ADVANCED_THROUGH_04"

    new_manifest = repair_manifest_topology(manifest, evidence)
    new_ledger, ledger_counts = update_ledger(ledger)

    # Nothing is written until all three tracker surfaces have passed validation.
    atomic_json(contract_path, new_contract)
    atomic_text(ledger_path, new_ledger)
    atomic_json(manifest_path, new_manifest)

    print("--- Stage 04 tracker topology acceptance compact ---")
    print("04 Eligibility:       ACCEPTED")
    print("05 Construction:      NEXT")
    print(f"candidate basis rows: {summary['candidate_basis_row_count']}")
    print(f"candidate symbols:    {summary['decision_rows_with_candidate']}")
    print(f"accepted through:     {STAGE04_ID}")
    print(f"next gate:            {NEXT_GATE}")
    print("contract:             updated")
    print("ledger:               updated")
    print("manifest:             updated")
    print("manifest topology:    repaired to current 04->05 sequence")
    print("decision:             WORKFLOW_TRACKER_ADVANCED_THROUGH_04")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
