from __future__ import annotations

import json
from pathlib import Path
import uuid
import unittest
from unittest.mock import patch

from tools.workflow.historical_replay import signalforge_single_operator_history_v103 as history


class August24RecoveryMoveTests(unittest.TestCase):
    def setUp(self) -> None:
        repo = Path(__file__).resolve().parents[2]
        self.base = repo / "artifacts" / "current_run" / ("_aug24_recovery_v112_" + uuid.uuid4().hex[:8])
        self.base.mkdir()
        parent = self.base
        target_parent_length = 182 - len("run_2026-08-24") - 1
        while len(str(parent.resolve())) < target_parent_length:
            parent = parent / ("d" + "x" * max(1, target_parent_length - len(str(parent.resolve())) - 1))
        self.run_root = parent / "run_2026-08-24"
        self.run_root.mkdir(parents=True)
        self.engine = self.run_root / "engine"
        self.engine.mkdir()

    def _ledger(self) -> dict:
        return {
            "decision_date": "2026-08-24", "engine_root": str(self.engine),
            "stages": {str(stage): {"stage": history.STAGE_NAMES[stage],
                                    "status": "COMPLETE_VERIFIED" if stage < 4 else "FAILED",
                                    "outputs": []} for stage in range(2, 14)},
            "recovery_actions": [],
        }

    def _seed_partial_failure(self) -> tuple[dict, dict[str, bytes], Path]:
        recovery = self.run_root / "recovery_evidence"
        prior = recovery / "stage_04_onward_a5df"
        prior.mkdir(parents=True)
        old = {
            "04_FORECAST.COMPLETE.json": b"prior forecast completion evidence\n",
            "forecast.jsonl": b"prior forecast output evidence\n",
        }
        for name, data in old.items():
            (prior / name).write_bytes(data)
        current = {
            "05_OPPORTUNITY.COMPLETE.json": b"opportunity marker from failed attempt\n",
            "opportunity.jsonl": b"opportunity rows from failed attempt\n",
            "06_CONSTRUCTION.COMPLETE.json": b"construction marker from failed attempt\n",
            "construction.jsonl": b"construction rows from failed attempt\n",
        }
        for name, data in current.items():
            (self.engine / name).write_bytes(data)
        return self._ledger(), {**old, **current}, prior

    def test_actual_shaped_partial_recovery_uses_compact_paths_and_preserves_prior_moves(self) -> None:
        ledger, payloads, prior = self._seed_partial_failure()
        with patch.object(history, "_expected_stage_outputs", return_value=[]):
            history._preserve_and_restart_from_earliest_unverified(self.run_root, ledger)

        action = next(a for a in ledger["recovery_actions"] if a.get("recovery_journal"))
        evidence = Path(action["evidence_root"])
        journal_path = Path(action["recovery_journal"])
        journal = history._read_stage_recovery_journal(journal_path, self.run_root)
        self.assertEqual("COMPLETE", journal["state"])
        self.assertLessEqual(len(str(journal_path)), 248)
        for name, data in payloads.items():
            source = prior / name if name in {"04_FORECAST.COMPLETE.json", "forecast.jsonl"} else evidence / name
            if source.parent == evidence:
                self.assertLessEqual(len(str(source)), 248)
            self.assertEqual(data, source.read_bytes())
        self.assertFalse((self.engine / "05_OPPORTUNITY.COMPLETE.json").exists())
        self.assertEqual("INTERRUPTED", ledger["stages"]["4"]["status"])
        self.assertEqual("INTERRUPTED", ledger["stages"]["13"]["status"])
        self.assertFalse((evidence / "04_FORECAST.COMPLETE.json").exists())
        action_count = len(ledger["recovery_actions"])
        with patch.object(history, "_expected_stage_outputs", return_value=[]):
            history._preserve_and_restart_from_earliest_unverified(self.run_root, ledger)
        self.assertEqual(action_count, len(ledger["recovery_actions"]))

    def test_interrupted_move_resumes_by_hash_and_does_not_duplicate_action(self) -> None:
        ledger, payloads, _prior = self._seed_partial_failure()
        original = history._write_composite_recovery_journal
        calls = 0

        def interrupt(path, value):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected journal interruption")
            original(path, value)

        with patch.object(history, "_expected_stage_outputs", return_value=[]), \
                patch.object(history, "_write_composite_recovery_journal", side_effect=interrupt):
            with self.assertRaisesRegex(OSError, "injected journal interruption"):
                history._preserve_and_restart_from_earliest_unverified(self.run_root, ledger)
        recovery = self.run_root / "recovery_evidence"
        active = history._incomplete_stage_recovery_journals(recovery)
        self.assertEqual(1, len(active))
        journal = history._read_stage_recovery_journal(active[0], self.run_root)
        history._finish_stage_recovery_journal(active[0], journal, self.run_root)
        history._record_stage_recovery_action(self.run_root, ledger, active[0], journal)
        for name, data in payloads.items():
            if name.startswith("04_") or name == "forecast.jsonl":
                continue
            self.assertEqual(data, (Path(journal["evidence_root"]) / name).read_bytes())
        count = len(ledger["recovery_actions"])
        history._record_stage_recovery_action(self.run_root, ledger, active[0], journal)
        self.assertEqual(count, len(ledger["recovery_actions"]))

    def test_changed_source_or_destination_collision_fails_closed(self) -> None:
        ledger, _payloads, _prior = self._seed_partial_failure()
        captured = {}

        def stop_after_inventory(path, value, _run_root):
            captured["path"] = path
            captured["journal"] = value
            raise OSError("stop before move")

        with patch.object(history, "_expected_stage_outputs", return_value=[]), \
                patch.object(history, "_finish_stage_recovery_journal", side_effect=stop_after_inventory):
            with self.assertRaisesRegex(OSError, "stop before move"):
                history._preserve_and_restart_from_earliest_unverified(self.run_root, ledger)
        journal = history._read_stage_recovery_journal(captured["path"], self.run_root)
        changed = self.engine / "05_OPPORTUNITY.COMPLETE.json"
        changed.write_bytes(b"altered after inventory")
        with self.assertRaisesRegex(history.WorkflowError, "SOURCE_TARGET_IDENTITY_CONFLICT"):
            history._finish_stage_recovery_journal(captured["path"], journal, self.run_root)

    def test_incomplete_journal_rejects_missing_required_move_and_path_escape(self) -> None:
        ledger, _payloads, _prior = self._seed_partial_failure()
        captured = {}

        def stop_after_inventory(path, value, _run_root):
            captured["path"] = path
            raise OSError("stop before move")

        with patch.object(history, "_expected_stage_outputs", return_value=[]), \
                patch.object(history, "_finish_stage_recovery_journal", side_effect=stop_after_inventory):
            with self.assertRaisesRegex(OSError, "stop before move"):
                history._preserve_and_restart_from_earliest_unverified(self.run_root, ledger)
        journal = history._read_stage_recovery_journal(captured["path"], self.run_root)
        (self.engine / "05_OPPORTUNITY.COMPLETE.json").unlink()
        target = Path(journal["evidence_root"]) / "05_OPPORTUNITY.COMPLETE.json"
        with self.assertRaisesRegex(history.WorkflowError, "SOURCE_TARGET_IDENTITY_CONFLICT"):
            history._finish_stage_recovery_journal(captured["path"], journal, self.run_root)
        target.write_bytes(b"different target bytes")
        with self.assertRaisesRegex(history.WorkflowError, "SOURCE_TARGET_IDENTITY_CONFLICT"):
            history._finish_stage_recovery_journal(captured["path"], journal, self.run_root)
        journal["retained_prior_evidence"][0]["path"] = str(
            self.run_root / "outside_recovery" / journal["retained_prior_evidence"][0]["name"])
        captured["path"].write_text(json.dumps(journal), encoding="utf-8")
        with self.assertRaisesRegex(history.WorkflowError, "PRIOR_EVIDENCE_ESCAPES"):
            history._read_stage_recovery_journal(captured["path"], self.run_root)


if __name__ == "__main__":
    unittest.main()
