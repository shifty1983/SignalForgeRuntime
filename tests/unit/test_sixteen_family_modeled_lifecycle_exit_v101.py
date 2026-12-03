import json
import unittest
from pathlib import Path

from tools.workflow.research_v2 import replay_sixteen_family_modeled_lifecycle_exit_v101 as replay
from signalforge.runtime.historical_replay.package_limit_modeled_fill_research_v100 import package_quote, scenario_limit, classify, SCENARIOS

ROOT = Path.cwd()


class ModeledLifecycleExitTests(unittest.TestCase):
    def test_reverse_package_reverses_all_leg_actions_and_signed_midpoint(self):
        parent = None; obs = None; session = None
        candidate_files = sorted((replay.P563 / "date_partitions_v100").glob("*/candidate_evidence.jsonl"))
        sessions = replay.read_jsonl(replay.P565 / "candidate_session_observations_v100.jsonl")
        session_index = {(row["candidate_key"], row["observation_session"]): row for row in sessions}
        for path in candidate_files:
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                c = json.loads(line)
                family = c["candidate_identity"]["strategy_family"]
                if family in replay.FOUR_FAMILIES:
                    continue
                key = c["candidate_identity"]["candidate_key"]
                row = next((v for (candidate_key, _), v in session_index.items()
                            if candidate_key == key and v.get("candidate_mark_status") == "COMPLETE_PACKAGE_MARK"), None)
                if row is not None:
                    parent, obs, session = c["parent_candidate"], row, row["observation_session"]
                    break
            if parent:
                break
        self.assertIsNotNone(parent)
        close, quotes = replay._closing_quotes(parent, obs, session)
        original_mid = float(obs["signed_midpoint_mark_premium_units"])
        self.assertAlmostEqual(close["midpoint"], -original_mid, places=8)
        self.assertEqual(len(quotes), len(parent["legs"]))
        self.assertEqual(len({q["source_row_sha256"] for q in quotes}), len(quotes))

    def test_accepted_limit_definitions_remain_separate_scenarios(self):
        quote = {"bid": 1.0, "ask": 2.0, "midpoint": 1.5}
        self.assertEqual(scenario_limit(quote, SCENARIOS["MARKETABLE"]), 2.0)
        self.assertEqual(scenario_limit(quote, SCENARIOS["MIDPOINT"]), 1.5)
        self.assertEqual(scenario_limit(quote, SCENARIOS["INSIDE_25"]), 1.75)
        self.assertEqual(scenario_limit(quote, SCENARIOS["INSIDE_50"]), 1.5)
        self.assertEqual(scenario_limit(quote, SCENARIOS["INSIDE_75"]), 1.25)
        self.assertEqual(len(replay.EXIT_SCENARIOS), 5)

    def test_expiration_is_not_classified_as_an_ordinary_exit(self):
        item = {
            "entry_reference_status": "HYPOTHETICAL_D1_SCENARIO_REFERENCE_NOT_FILL",
            "modeled_entry_reference_premium_units": 1.25,
        }
        parent = {"legs": [{"contract_id": "X|2026-01-05|call|10", "expiration": "2026-01-05"}]}
        got = replay._classify_attempt(item, {}, None, None, parent, "2026-01-05", "MARKETABLE")
        self.assertEqual(got["status"], "EXPIRATION_BOUNDARY_UNRESOLVED")
        self.assertEqual(got["expired_or_due_contracts"], ["X|2026-01-05|call|10"])

    def test_missing_entry_cannot_become_completed_modeled_trade(self):
        item = {"entry_reference_status": "NO_HYPOTHETICAL_D1_ENTRY_CLASSIFICATION", "modeled_entry_reference_premium_units": None}
        got = replay._classify_attempt(item, {}, None, None, {"legs": []}, "2026-01-06", "MIDPOINT")
        self.assertEqual(got, {"status": "NO_HYPOTHETICAL_ENTRY_REFERENCE"})

    def test_package_limit_classifier_preserves_no_fill(self):
        next_quote = {"bid": 1.4, "ask": 1.8, "midpoint": 1.6}
        self.assertEqual(classify(next_quote, 1.3, False, True), "MODELED_NO_FILL")
        self.assertEqual(classify(next_quote, 1.6, False, True), "MODELED_INSIDE_SPREAD_FILL_ASSUMED")
        self.assertEqual(classify(next_quote, 1.8, False, True), "MODELED_MARKETABLE_AT_D1_SNAPSHOT")


if __name__ == "__main__":
    unittest.main()
