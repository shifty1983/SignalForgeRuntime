"""Repeat package 559's bounded scenario replay in an isolated scratch tree."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timezone

from tools.workflow.owner_authorization import d1_package_limit_owner_acceptance_session_v100 as owner

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "artifacts/current_run/559_d1_package_limit_modeled_fill_research_v100"
BASE = ROOT / "artifacts/current_run/515_bounded_eod_limit_feasibility_v100"
OUT_ROOT = ROOT / "artifacts/current_run/560_prepare_d1_package_limit_owner_acceptance_v100"
RUNNER_REL = Path("tools/workflow/research_v2/run_bounded_d1_package_limit_research_v100.py")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    decisions = owner.verify_decisions()
    if any(row["decision"] != "APPROVE" for row in decisions.values()):
        raise SystemExit("POST_ACCEPTANCE_REPLAY_BLOCKED: both owner decisions must independently APPROVE")
    evidence = owner.verify_evidence(ROOT)
    expected = evidence["manifest"]["source_release"]["source_paths"]
    for rel in expected:
        if sha(ROOT / rel) != evidence["files"][rel]:
            raise SystemExit("POST_ACCEPTANCE_REPLAY_BLOCKED: source hash changed: " + rel)

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    scratch = OUT_ROOT / ("r_" + run_id)
    input_dir = scratch / "artifacts/current_run/515_bounded_eod_limit_feasibility_v100"
    input_dir.mkdir(parents=True, exist_ok=False)
    for name in ("bounded_candidate_limit_observations_v100.jsonl", "result_v100.json"):
        shutil.copyfile(BASE / name, input_dir / name)
    if sha(input_dir / "bounded_candidate_limit_observations_v100.jsonl") != evidence["manifest"]["candidate_input_sha256"]:
        raise SystemExit("POST_ACCEPTANCE_REPLAY_BLOCKED: copied bounded input hash mismatch")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + str(ROOT / "src")
    command = [sys.executable, "-B", str(ROOT / RUNNER_REL)]
    proc = subprocess.run(command, cwd=scratch, env=env, capture_output=True, text=True, check=False)
    (scratch / "replay_console.txt").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    if proc.returncode != 0:
        raise SystemExit("POST_ACCEPTANCE_REPLAY_FAILED:" + proc.stderr.strip())

    replay = scratch / "artifacts/current_run/559_d1_package_limit_modeled_fill_research_v100"
    expected_candidates = PACKAGE / "candidate_scenarios_v100.jsonl"
    actual_candidates = replay / "candidate_scenarios_v100.jsonl"
    if sha(actual_candidates) != sha(expected_candidates):
        raise SystemExit("POST_ACCEPTANCE_REPLAY_BLOCKED: deterministic scenario output mismatch")
    result = json.loads((replay / "result_v100.json").read_text(encoding="utf-8"))
    required = {"candidate_count": 96, "scenario_count": 480, "parent_universe_preserved": 119832184,
                "decision": "D1_PACKAGE_LIMIT_MODELED_FILL_RESEARCH_READY", "activation_status": "PREPARED_NOT_AUTHORIZED"}
    for key, value in required.items():
        if result.get(key) != value:
            raise SystemExit("POST_ACCEPTANCE_REPLAY_BLOCKED: result invariant mismatch: " + key)
    report = {"artifact_type": "postaccepted_d1_package_limit_bounded_replay_v100",
              "decision": "POSTACCEPTED_BOUNDED_REPLAY_REPRODUCED",
              "owner_decision_ids": {k: v["decision_id"] for k, v in decisions.items()},
              "input_sha256": sha(input_dir / "bounded_candidate_limit_observations_v100.jsonl"),
              "scenario_output_sha256": sha(actual_candidates),
              "accepted_scenario_output_sha256": sha(expected_candidates),
              "candidate_count": 96, "scenario_count": 480, "parent_universe_preserved": 119832184,
              "scratch_output_dir": str(replay.relative_to(scratch)),
              "production_or_full_universe_authorized": False}
    (scratch / "postacceptance_replay_verification_v100.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
