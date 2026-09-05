from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

VERSION = "1.0.66"
DECISION_DATE = "2026-08-27"

STAGE_ROOT_REL = Path("artifacts/current_run/04_strategy_family_eligibility")
SUMMARY_REL = STAGE_ROOT_REL / "strategy_family_eligibility_stage_summary.json"

CONTRACT_REL = Path("workflow/current/workflow_contract.json")
LEDGER_REL = Path("workflow/current/workflow_ledger.md")
MANIFEST_REL = Path("artifacts/current_run/workflow_manifest.json")

STAGE04_ACCEPTED_THROUGH = "04_strategy_family_eligibility"
NEXT_GATE = "RUN_05_CONSTRUCTION"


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


def normalize(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").strip().lower()).strip("_")


def stage_kind_from_text(text: Any) -> str | None:
    n = normalize(text)
    if (
        ("04" in n or "strategy_family" in n)
        and "eligib" in n
    ):
        return "04"
    if (
        ("05" in n or "construction" in n)
        and "construction" in n
    ):
        return "05"
    return None


def walk_stage_updates(obj: Any, path: tuple[str, ...] = ()) -> dict[str, int]:
    counts = {"04": 0, "05": 0}

    if isinstance(obj, dict):
        # A stage may be identified either by its parent key or by one of its fields.
        identity_values = list(path[-1:]) + [
            obj.get(k)
            for k in (
                "id",
                "stage",
                "stage_id",
                "name",
                "label",
                "workflow_stage",
                "stage_name",
            )
            if k in obj
        ]
        kind = next(
            (k for v in identity_values if (k := stage_kind_from_text(v))),
            None,
        )

        if kind:
            # Update only status-like fields that already exist, otherwise add status.
            status_keys = [
                k
                for k in (
                    "status",
                    "state",
                    "workflow_status",
                    "stage_status",
                )
                if k in obj
            ]
            if not status_keys:
                status_keys = ["status"]

            target = "ACCEPTED" if kind == "04" else "NEXT"
            for key in status_keys:
                obj[key] = target

            if kind == "04":
                # Preserve/add accepted physical evidence without overwriting unrelated fields.
                obj["decision_date"] = DECISION_DATE
                obj["decision"] = "FEATURE_NATIVE_STRATEGY_FAMILY_ELIGIBILITY_READY"
                obj["artifact_root"] = str(STAGE_ROOT_REL).replace("\\", "/")
            counts[kind] += 1

        for key, value in list(obj.items()):
            child = walk_stage_updates(value, path + (str(key),))
            counts["04"] += child["04"]
            counts["05"] += child["05"]

    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            child = walk_stage_updates(value, path + (str(i),))
            counts["04"] += child["04"]
            counts["05"] += child["05"]

    return counts


def set_top_level_gate_fields(obj: dict[str, Any]) -> int:
    changes = 0

    aliases = {
        "accepted_through": STAGE04_ACCEPTED_THROUGH,
        "accepted_through_stage": STAGE04_ACCEPTED_THROUGH,
        "accepted_through_stage_id": STAGE04_ACCEPTED_THROUGH,
        "current_accepted_through": STAGE04_ACCEPTED_THROUGH,
        "next_gate": NEXT_GATE,
        "next_workflow_gate": NEXT_GATE,
        "next_stage_gate": NEXT_GATE,
    }

    for key, value in aliases.items():
        if key in obj:
            obj[key] = value
            changes += 1

    # These are the canonical fields used by the current tracker. Add them only
    # if none of their aliases were present.
    if not any(k in obj for k in ("accepted_through", "accepted_through_stage", "accepted_through_stage_id", "current_accepted_through")):
        obj["accepted_through"] = STAGE04_ACCEPTED_THROUGH
        changes += 1
    if not any(k in obj for k in ("next_gate", "next_workflow_gate", "next_stage_gate")):
        obj["next_gate"] = NEXT_GATE
        changes += 1

    obj["last_acceptance_decision"] = "WORKFLOW_TRACKER_ADVANCED_THROUGH_04"
    obj["last_acceptance_stage"] = STAGE04_ACCEPTED_THROUGH
    obj["last_acceptance_decision_date"] = DECISION_DATE
    return changes + 3


def validate_stage(repo: Path) -> tuple[dict[str, Any], dict[str, str]]:
    summary_path = repo / SUMMARY_REL
    if not summary_path.is_file():
        raise RuntimeError(f"Stage 04 summary missing: {summary_path}")

    s = read_json(summary_path)

    required = {
        "is_ready": True,
        "decision": "FEATURE_NATIVE_STRATEGY_FAMILY_ELIGIBILITY_READY",
        "decision_date": DECISION_DATE,
        "symbol_count": 193,
        "strategy_count": 10,
        "strategy_evaluation_count": 1930,
        "family_eligibility_row_count": 193,
        "duplicate_candidate_key_count": 0,
    }
    failures = []
    for key, expected in required.items():
        if s.get(key) != expected:
            failures.append(f"{key}:{s.get(key)!r}!={expected!r}")

    if int(s.get("candidate_basis_row_count") or 0) <= 0:
        failures.append("candidate_basis_row_count_zero")
    if int(s.get("decision_rows_with_candidate") or 0) <= 0:
        failures.append("decision_rows_with_candidate_zero")
    if (s.get("option_state_counts") or {}) != {"ready": 193}:
        failures.append(f"option_state_counts:{s.get('option_state_counts')!r}")

    policy = s.get("policy") or {}
    if policy.get("economic_score_hard_gate") is not False:
        failures.append("economic_score_hard_gate_not_false")
    if policy.get("execution_feasibility_hard_gate") is not True:
        failures.append("execution_feasibility_hard_gate_not_true")
    if policy.get("legacy_candidate_generation_used") is not False:
        failures.append("legacy_candidate_generation_used_not_false")

    if s.get("blockers"):
        failures.append(f"summary_blockers:{s.get('blockers')!r}")

    outputs = {
        "feature_rows": repo / STAGE_ROOT_REL / "signalforge_current_feature_native_rows_v1.jsonl",
        "family_eligibility_rows": repo / STAGE_ROOT_REL / "signalforge_feature_native_strategy_family_eligibility_v1.jsonl",
        "candidate_basis_rows": repo / STAGE_ROOT_REL / "signalforge_feature_native_strategy_candidate_basis_v1.jsonl",
    }
    hashes: dict[str, str] = {}
    for label, path in outputs.items():
        if not path.is_file() or path.stat().st_size == 0:
            failures.append(f"missing_or_empty_output:{label}:{path}")
        else:
            hashes[label] = sha256_file(path)

    if failures:
        raise RuntimeError(
            "Stage 04 physical acceptance gate failed:\n  " + "\n  ".join(failures)
        )

    return s, hashes


def update_ledger(text: str) -> tuple[str, dict[str, int]]:
    lines = text.splitlines()
    counts = {"04": 0, "05": 0, "accepted_through": 0, "next_gate": 0}

    for i, line in enumerate(lines):
        low = normalize(line)

        if ("04" in low or "strategy_family" in low) and "eligib" in low:
            if re.search(r"\b(NEXT|WAITING|PENDING|RUNNING|READY|ACCEPTED)\b", line, re.I):
                lines[i] = re.sub(
                    r"\b(NEXT|WAITING|PENDING|RUNNING|READY|ACCEPTED)\b",
                    "ACCEPTED",
                    line,
                    count=1,
                    flags=re.I,
                )
                counts["04"] += 1

        elif ("05" in low or "construction" in low) and "construction" in low:
            if re.search(r"\b(NEXT|WAITING|PENDING|RUNNING|READY|ACCEPTED)\b", line, re.I):
                lines[i] = re.sub(
                    r"\b(NEXT|WAITING|PENDING|RUNNING|READY|ACCEPTED)\b",
                    "NEXT",
                    line,
                    count=1,
                    flags=re.I,
                )
                counts["05"] += 1

        if re.search(r"accepted\s*through", line, re.I):
            prefix = line.split(":", 1)[0] if ":" in line else "accepted through"
            lines[i] = f"{prefix}: {STAGE04_ACCEPTED_THROUGH}"
            counts["accepted_through"] += 1

        if re.search(r"next\s*gate", line, re.I):
            prefix = line.split(":", 1)[0] if ":" in line else "next gate"
            lines[i] = f"{prefix}: {NEXT_GATE}"
            counts["next_gate"] += 1

    if counts["04"] == 0 or counts["05"] == 0:
        raise RuntimeError(
            "ledger stage rows not found safely; "
            f"04_matches={counts['04']} 05_matches={counts['05']}"
        )

    if counts["accepted_through"] == 0:
        lines.append(f"accepted through: {STAGE04_ACCEPTED_THROUGH}")
        counts["accepted_through"] = 1
    if counts["next_gate"] == 0:
        lines.append(f"next gate: {NEXT_GATE}")
        counts["next_gate"] = 1

    return "\n".join(lines) + "\n", counts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    args = ap.parse_args()
    repo = args.repo.resolve()

    contract_path = repo / CONTRACT_REL
    ledger_path = repo / LEDGER_REL
    manifest_path = repo / MANIFEST_REL

    for p in (contract_path, ledger_path, manifest_path):
        if not p.is_file():
            raise RuntimeError(f"required tracker surface missing: {p}")

    summary, hashes = validate_stage(repo)

    contract = read_json(contract_path)
    manifest = read_json(manifest_path)
    ledger_text = ledger_path.read_text(encoding="utf-8-sig")

    # Work on copies; nothing is written until every surface can be updated.
    new_contract = copy.deepcopy(contract)
    new_manifest = copy.deepcopy(manifest)

    contract_stage_counts = walk_stage_updates(new_contract)
    manifest_stage_counts = walk_stage_updates(new_manifest)

    if contract_stage_counts["04"] == 0 or contract_stage_counts["05"] == 0:
        raise RuntimeError(
            "workflow_contract stage identification incomplete: "
            f"{contract_stage_counts}"
        )
    if manifest_stage_counts["04"] == 0 or manifest_stage_counts["05"] == 0:
        raise RuntimeError(
            "workflow_manifest stage identification incomplete: "
            f"{manifest_stage_counts}"
        )

    set_top_level_gate_fields(new_contract)
    set_top_level_gate_fields(new_manifest)

    acceptance_evidence = {
        "runtime_version": VERSION,
        "stage": STAGE04_ACCEPTED_THROUGH,
        "decision": summary["decision"],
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
        "output_sha256": hashes,
        "summary_path": str(SUMMARY_REL).replace("\\", "/"),
        "summary_sha256": sha256_file(repo / SUMMARY_REL),
    }
    new_contract["stage_04_acceptance_evidence"] = acceptance_evidence
    new_manifest["stage_04_acceptance_evidence"] = acceptance_evidence

    new_ledger, ledger_counts = update_ledger(ledger_text)

    # Atomic writes only after all validation/update preparation succeeds.
    atomic_json(contract_path, new_contract)
    atomic_text(ledger_path, new_ledger)
    atomic_json(manifest_path, new_manifest)

    print("--- Stage 04 tracker acceptance compact ---")
    print("04 Eligibility:       ACCEPTED")
    print("05 Construction:      NEXT")
    print(f"candidate basis rows: {summary['candidate_basis_row_count']}")
    print(f"candidate symbols:    {summary['decision_rows_with_candidate']}")
    print(f"accepted through:     {STAGE04_ACCEPTED_THROUGH}")
    print(f"next gate:            {NEXT_GATE}")
    print("contract:             updated")
    print("ledger:               updated")
    print("manifest:             updated")
    print("decision:             WORKFLOW_TRACKER_ADVANCED_THROUGH_04")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
