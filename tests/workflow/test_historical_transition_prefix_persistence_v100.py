from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch


class HistoricalTransitionPrefixPersistenceTests(unittest.TestCase):
    """Regression against a disposable copy of the interrupted campaign metadata."""

    def setUp(self):
        configured_root = os.environ.get("SIGNALFORGE_V106_CAMPAIGN_ROOT")
        if not configured_root:
            self.skipTest("set SIGNALFORGE_V106_CAMPAIGN_ROOT for the stopped-campaign case")
        self.source_root = Path(configured_root).resolve()
        self.temp = tempfile.TemporaryDirectory(prefix="sf-v106-prefix-")
        self.copy_root = Path(self.temp.name)
        self.progress_path = self.source_root / "batch_progress_v100.json"
        self.transition_path = self.source_root / batch.RUNTIME_TRANSITION_V106_FILENAME
        self.parent_path = self.source_root / batch.RUNTIME_TRANSITION_V104_FILENAME
        for source in (self.progress_path, self.transition_path, self.parent_path):
            if source.is_symlink() or not source.is_file():
                self.fail(f"required campaign evidence missing or linked: {source.name}")
        self.progress = json.loads(self.progress_path.read_text(encoding="utf-8"))
        self.transition = batch._read_transition_v106(self.source_root)
        self.parent = batch._read_transition_v104(self.source_root)
        self.plan = {"campaign_dates": [{"date": row["date"]} for row in self.progress["dates"]]}
        (self.copy_root / "batch_progress_v100.json").write_text(
            json.dumps(self.progress, sort_keys=True), encoding="utf-8"
        )
        (self.copy_root / batch.RUNTIME_TRANSITION_V106_FILENAME).write_text(
            json.dumps(self.transition, sort_keys=True), encoding="utf-8"
        )
        (self.copy_root / batch.RUNTIME_TRANSITION_V104_FILENAME).write_text(
            json.dumps(self.parent, sort_keys=True), encoding="utf-8"
        )

    def tearDown(self):
        if hasattr(self, "temp"):
            self.temp.cleanup()

    def test_historical_v106_prefix_survives_later_completed_dates(self):
        progress_copy = json.loads((self.copy_root / "batch_progress_v100.json").read_text(encoding="utf-8"))
        transition_copy = json.loads((self.copy_root / batch.RUNTIME_TRANSITION_V106_FILENAME).read_text(encoding="utf-8"))
        activation, evidence = batch._validate_historically_bound_transition_prefix(
            transition_copy, self.plan, progress_copy,
            self.parent["completed_prefix_evidence"],
            "CAMPAIGN_RUNTIME_TRANSITION_V106_COMPLETED_PREFIX_INVALID",
        )
        self.assertEqual(activation, "2025-08-18")
        self.assertEqual(len(evidence), 530)
        self.assertEqual(evidence[-1]["date"], "2025-08-15")
        self.assertEqual(progress_copy["last_completed_date"], "2025-12-10")
        self.assertEqual(progress_copy["active_date"], "2025-12-11")

    def test_tampered_v106_prefix_is_rejected_even_if_redigested(self):
        transition_copy = json.loads((self.copy_root / batch.RUNTIME_TRANSITION_V106_FILENAME).read_text(encoding="utf-8"))
        transition_copy["completed_prefix_evidence"][0]["source_manifest_sha256"] = "0" * 64
        transition_copy["completed_prefix_evidence_canonical_sha256"] = batch._canonical_sha(
            transition_copy["completed_prefix_evidence"]
        )
        with self.assertRaisesRegex(batch.BatchError, "CAMPAIGN_RUNTIME_TRANSITION_V106_COMPLETED_PREFIX_INVALID"):
            batch._validate_historically_bound_transition_prefix(
                transition_copy, self.plan, self.progress,
                self.parent["completed_prefix_evidence"],
                "CAMPAIGN_RUNTIME_TRANSITION_V106_COMPLETED_PREFIX_INVALID",
            )

    def test_interrupted_activation_date_is_not_promoted_to_complete(self):
        progress_copy = copy.deepcopy(self.progress)
        date_row = next(row for row in progress_copy["dates"] if row["date"] == "2025-12-11")
        self.assertEqual(date_row["status"], "INTERRUPTED")
        self.assertEqual(len(date_row.get("outputs", [])), 0)
        self.assertFalse(all(value == "COMPLETE_VERIFIED" for value in date_row["stage_statuses"].values()))

    def test_new_transition_prefix_remains_valid_after_later_dates_complete(self):
        activation = "2025-12-11"
        transition_copy = copy.deepcopy(self.transition)
        later_rows = [row for row in self.progress["dates"]
                      if "2025-08-18" <= row["date"] < activation]
        evidence = list(transition_copy["completed_prefix_evidence"])
        evidence.extend({
            "date": row["date"],
            "source_manifest_sha256": row["source_manifest_sha256"],
            "source_payload_identity": row["source_payload_identity"],
        } for row in later_rows)
        transition_copy.update({
            "activation_date": activation,
            "activation_date_index": len(evidence),
            "completed_prefix_count": len(evidence),
            "completed_prefix_last_date": evidence[-1]["date"],
            "completed_prefix_evidence": evidence,
            "completed_prefix_evidence_canonical_sha256": batch._canonical_sha(evidence),
        })
        first_activation, _ = batch._validate_historically_bound_transition_prefix(
            transition_copy, self.plan, self.progress,
            self.parent["completed_prefix_evidence"],
            "CAMPAIGN_RUNTIME_TRANSITION_V107_COMPLETED_PREFIX_INVALID",
        )
        self.assertEqual(first_activation, activation)

        later_progress = copy.deepcopy(self.progress)
        completed = next(row for row in later_progress["dates"] if row["date"] == activation)
        completed["status"] = "COMPLETE_VERIFIED"
        completed["stage_statuses"] = {stage: "COMPLETE_VERIFIED" for stage in completed["stage_statuses"]}
        later_activation, _ = batch._validate_historically_bound_transition_prefix(
            transition_copy, self.plan, later_progress,
            self.parent["completed_prefix_evidence"],
            "CAMPAIGN_RUNTIME_TRANSITION_V107_COMPLETED_PREFIX_INVALID",
        )
        self.assertEqual(later_activation, activation)


if __name__ == "__main__":
    unittest.main()
