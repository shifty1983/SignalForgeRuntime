import unittest
import datetime as dt

from tools.workflow.research_v2.run_date_stratified_d1_package_limit_research_v100 import (
    ACCEPTED, CAMPAIGN, choose_dates, tie_score,
)


class DateStratifiedSelectionTests(unittest.TestCase):
    def test_endpoint_spaced_date_strata(self):
        rows = []
        for era, count, offset in ((ACCEPTED, 443, 0), (CAMPAIGN, 788, 3)):
            for i in range(count):
                day = dt.date(2000 + offset, 1, 1) + dt.timedelta(days=i)
                rows.append({"date": day.isoformat(), "provenance_class": era, "ordinal": i})
        selected = choose_dates(rows)
        self.assertEqual(len(selected), 12)
        self.assertEqual(sum(x["provenance_class"] == ACCEPTED for x in selected), 6)
        self.assertEqual(sum(x["provenance_class"] == CAMPAIGN for x in selected), 6)

    def test_hash_selection_is_deterministic_and_candidate_bound(self):
        self.assertEqual(tie_score("2024-01-02", "long_call", "k1"),
                         tie_score("2024-01-02", "long_call", "k1"))
        self.assertNotEqual(tie_score("2024-01-02", "long_call", "k1"),
                            tie_score("2024-01-02", "long_call", "k2"))


if __name__ == "__main__":
    unittest.main()
