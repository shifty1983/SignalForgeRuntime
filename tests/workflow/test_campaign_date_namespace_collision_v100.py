from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as single
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch


class CampaignDateNamespaceCollisionTests(unittest.TestCase):
    def setUp(self):
        # current_run inherits restricted Windows ACLs on some workstations.
        # Use the OS temp root so the fixture can create and clean its own files.
        self.temp = tempfile.TemporaryDirectory(prefix="sf-date-collision-")
        self.base = Path(self.temp.name).resolve()
        self.operator_root = self.base / "operator_historical_runs"
        self.operator_root.mkdir()
        self.campaign = self.operator_root / "campaign"
        self.campaign.mkdir()
        self.destination = self.campaign / "run_2025-08-18"

    def tearDown(self):
        self.temp.cleanup()

    def _prior(self, name="run_2025-08-18_stage02_13", *, ledger=True):
        root = self.operator_root / name
        root.mkdir()
        if ledger:
            (root / "workflow_ledger_v100.json").write_text(
                '{"decision_date":"2025-08-18"}\n', encoding="ascii"
            )
        return root

    def test_completed_incompatible_prior_is_verified_but_kept_separate(self):
        prior = self._prior()
        old_ledger = {"decision_date": "2025-08-18", "run_root": str(prior),
                      "status": "COMPLETE_VERIFIED", "active_process": None,
                      "source_identity": {"sources": {"orchestrator": "old"}}}
        with patch.object(single, "RUNS_ROOT", self.operator_root), \
                patch.object(batch, "_operator_date_run_candidates", return_value=[prior]), \
                patch.object(single, "_read_ledger", return_value=old_ledger), \
                patch.object(single, "_verify_completed") as verify, \
                patch.object(single, "process_is_same", return_value=False):
            accepted = batch._verify_no_external_date_run_conflict("2025-08-18", self.destination)
        self.assertEqual(accepted, [prior])
        verify.assert_called_once_with(old_ledger)
        self.assertFalse(self.destination.exists())
        self.assertTrue(prior.exists())

    def test_incomplete_prior_run_blocks_separate_execution(self):
        prior = self._prior()
        ledger = {"decision_date": "2025-08-18", "run_root": str(prior),
                  "status": "INTERRUPTED", "active_process": None}
        with patch.object(single, "RUNS_ROOT", self.operator_root), \
                patch.object(batch, "_operator_date_run_candidates", return_value=[prior]), \
                patch.object(single, "_read_ledger", return_value=ledger), \
                self.assertRaisesRegex(batch.BatchError, "DATE_PRIOR_OPERATOR_RUN_NOT_COMPLETE"):
            batch._verify_no_external_date_run_conflict("2025-08-18", self.destination)
        self.assertFalse(self.destination.exists())

    def test_live_prior_process_blocks_even_with_complete_ledger(self):
        prior = self._prior()
        ledger = {"decision_date": "2025-08-18", "run_root": str(prior),
                  "status": "COMPLETE_VERIFIED", "active_process": {"pid": 42, "creation_filetime": 1}}
        with patch.object(single, "RUNS_ROOT", self.operator_root), \
                patch.object(batch, "_operator_date_run_candidates", return_value=[prior]), \
                patch.object(single, "_read_ledger", return_value=ledger), \
                patch.object(single, "process_is_same", return_value=True), \
                self.assertRaisesRegex(batch.BatchError, "DATE_PRIOR_OPERATOR_RUN_ACTIVE"):
            batch._verify_no_external_date_run_conflict("2025-08-18", self.destination)

    def test_missing_ledger_or_output_reference_fails_closed(self):
        prior = self._prior(ledger=False)
        with patch.object(single, "RUNS_ROOT", self.operator_root), \
                patch.object(batch, "_operator_date_run_candidates", return_value=[prior]), \
                self.assertRaisesRegex(batch.BatchError, "DATE_PRIOR_OPERATOR_RUN_EVIDENCE_INCOMPLETE"):
            batch._verify_no_external_date_run_conflict("2025-08-18", self.destination)

        (prior / "workflow_ledger_v100.json").write_text("fixture ledger\n", encoding="ascii")
        ledger = {"decision_date": "2025-08-18", "run_root": str(prior),
                  "status": "COMPLETE_VERIFIED", "active_process": None}
        with patch.object(single, "RUNS_ROOT", self.operator_root), \
                patch.object(batch, "_operator_date_run_candidates", return_value=[prior]), \
                patch.object(single, "_read_ledger", return_value=ledger), \
                patch.object(single, "_verify_completed", side_effect=single.WorkflowError("COMPLETED_STAGE_OUTPUT_CHANGED:2")), \
                self.assertRaisesRegex(batch.BatchError, "DATE_PRIOR_OPERATOR_RUN_OUTPUTS_UNVERIFIED"):
            batch._verify_no_external_date_run_conflict("2025-08-18", self.destination)

    def test_legacy_duplicate_check_is_scoped_and_restored(self):
        original = single.RUNS_ROOT
        with patch.object(single, "RUNS_ROOT", self.operator_root):
            prior = self._prior()
            self.assertEqual(single._existing_date_run("2025-08-18"), prior)
            with batch._single_date_run_namespace(self.campaign):
                self.assertEqual(single.RUNS_ROOT.resolve(), self.campaign.resolve())
                self.assertIsNone(single._existing_date_run("2025-08-18"))
            self.assertEqual(single.RUNS_ROOT.resolve(), self.operator_root.resolve())
        self.assertEqual(single.RUNS_ROOT, original)

    def test_campaign_namespace_must_be_direct_child_of_operator_root(self):
        nested = self.campaign / "nested"
        nested.mkdir()
        with patch.object(single, "RUNS_ROOT", self.operator_root), \
                self.assertRaisesRegex(batch.BatchError, "CAMPAIGN_RUN_NAMESPACE_DEPTH_INVALID"):
            with batch._single_date_run_namespace(nested):
                self.fail("invalid namespace was accepted")

    def test_transition_output_snapshot_matches_duplicate_marker_ownership(self):
        marker = str((self.base / "stage.COMPLETE.json").resolve())
        ledger = {"stages": {
            "9": {"status": "COMPLETE_VERIFIED", "outputs": [
                {"path": marker, "bytes": 11, "sha256": "a" * 64}], "error": None},
            "10": {"status": "COMPLETE_VERIFIED", "outputs": [
                {"path": marker, "bytes": 11, "sha256": "a" * 64}], "error": None},
        }}
        outputs, stage_outputs = batch._transition_progress_outputs(ledger)
        self.assertEqual(len(outputs), 1)
        self.assertEqual(outputs[0]["stage"], 10)
        self.assertEqual(len(stage_outputs), 2)


if __name__ == "__main__":
    unittest.main()
