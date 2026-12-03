from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.workflow.historical_replay import historical_volume_budget_v100 as budget


class HistoricalVolumeBudgetTests(unittest.TestCase):
    def test_baseline_is_reporting_only_and_external_space_loss_does_not_block(self) -> None:
        floor = budget.DEFAULT_MINIMUM_FREE_BYTES
        with patch.object(budget.shutil, "disk_usage", return_value=SimpleNamespace(total=400 * budget.GIB, free=220 * budget.GIB)):
            state = budget.capture(Path("C:\\campaign"))
        with patch.object(budget.shutil, "disk_usage", return_value=SimpleNamespace(total=400 * budget.GIB, free=160 * budget.GIB)):
            updated = budget.check(state, Path("C:\\campaign"), operation="STAGE_BOUNDARY", reserve_bytes=40 * budget.GIB)
        self.assertEqual(60 * budget.GIB, updated["peak_free_space_loss_bytes"])
        self.assertEqual(floor, updated["minimum_free_bytes"])
        self.assertEqual(120 * budget.GIB, updated["projected_free_after_reservation_bytes"])
        self.assertNotIn("maximum_growth_bytes", updated)
        self.assertNotIn("budget_remaining_bytes", updated)

    def test_reservation_pauses_before_breaching_75_gib_floor(self) -> None:
        floor = budget.DEFAULT_MINIMUM_FREE_BYTES
        with patch.object(budget.shutil, "disk_usage", return_value=SimpleNamespace(total=300 * budget.GIB, free=200 * budget.GIB)):
            state = budget.capture(Path("C:\\campaign"))
        with patch.object(budget.shutil, "disk_usage", return_value=SimpleNamespace(total=300 * budget.GIB, free=floor + 10)):
            with self.assertRaisesRegex(budget.VolumeBudgetExceeded, "MINIMUM_VOLUME_FREE"):
                budget.check(state, Path("C:\\campaign"), operation="DATE_START", reserve_bytes=11)
        self.assertEqual("STORAGE_PAUSED_MINIMUM_FREE_FLOOR", state["last_check_status"])
        self.assertEqual(floor + 10, state["last_free_bytes"])
        self.assertEqual(11, state["last_reservation_bytes"])

    def test_changed_volume_identity_is_rejected(self) -> None:
        with patch.object(budget.shutil, "disk_usage", return_value=SimpleNamespace(total=300 * budget.GIB, free=200 * budget.GIB)):
            state = budget.capture(Path("C:\\campaign"))
            with self.assertRaisesRegex(budget.VolumeBudgetExceeded, "VOLUME_IDENTITY_CHANGED"):
                budget.check(state, Path("D:\\campaign"), operation="RESUME")

    def test_floor_cannot_be_overridden(self) -> None:
        with self.assertRaisesRegex(budget.VolumeBudgetExceeded, "MUST_REMAIN_75_GIB"):
            budget.capture(Path("C:\\campaign"), minimum_free_bytes=74 * budget.GIB)


if __name__ == "__main__":
    unittest.main()
