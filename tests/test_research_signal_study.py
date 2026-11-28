import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import research_signal_study as research


def row(day, price, *, logged=None, expiry="2026-08-14", **extra):
    result = {
        "date": day, "logged_at": logged or f"{day} 22:00:00", "ticker": "AAA",
        "analyzed option expiration": expiry, "current_price": price,
        "expected_price": price * 1.02, "realized_price": price * 1.05,
        "sentiment_score": 0.8, "iv_skew": 0.1, "pcr_volume": 0.5,
    }
    result.update(extra)
    return result


class SignalStudyTests(unittest.TestCase):
    def test_momentum_uses_only_prior_observations_in_21_to_35_day_window(self):
        data = [
            row("2026-06-01", 100, realized_price=None),
            row("2026-07-01", 110),
            row("2026-07-20", 1, realized_price=None),
        ]
        result = research.prepare(data, date(2026, 11, 28))
        july = next(item for item in result if item["day"] == date(2026, 7, 1))
        self.assertTrue(july["momentum_up"])

    def test_maps_utc_midnight_to_ny_session_and_excludes_holidays(self):
        data = [
            row("2026-08-12", 100, realized_price=None),
            row("2026-09-12", 110, logged="2026-09-12 00:30:00", expiry="2026-09-18"),
            row("2026-09-07", 100, expiry="2026-09-18"),
        ]
        result = research.prepare(data, date(2026, 11, 28))
        self.assertEqual([item["day"] for item in result], [date(2026, 9, 11)])

    def test_excludes_unmatured_outcomes_and_intraday_logs(self):
        data = [
            row("2026-06-01", 100, realized_price=None),
            row("2026-07-01", 110, logged="2026-07-01 19:00:00"),
            row("2026-07-02", 110, expiry="2026-11-28"),
        ]
        self.assertEqual(research.prepare(data, date(2026, 11, 28)), [])

    def test_calendar_supports_2027_and_excludes_its_holidays(self):
        data = [
            row("2026-12-21", 100, expiry="2027-01-08", realized_price=None),
            row("2027-01-18", 110, expiry="2027-01-29"),
            row("2027-01-19", 110, expiry="2027-01-29"),
        ]
        result = research.prepare(data, date(2027, 2, 1))
        self.assertEqual([item["day"] for item in result], [date(2027, 1, 19)])

    def test_purges_development_labels_that_overlap_holdout(self):
        prepared = [
            {"day": date(2026, 8, 10), "expiry": date(2026, 8, 31)},
            {"day": date(2026, 8, 20), "expiry": date(2026, 9, 4)},
            {"day": date(2026, 9, 1), "expiry": date(2026, 9, 11)},
        ]
        with patch.object(research, "prepare", return_value=prepared), \
             patch.object(research, "summarize", return_value=None):
            result = research.study([], date(2026, 9, 1), 10, date(2026, 11, 28))
        self.assertEqual(result["development"]["eligible_rows"], 1)
        self.assertEqual(result["holdout"]["eligible_rows"], 1)

    def test_matched_return_and_illustrative_cost(self):
        rows = [
            {"day": date(2026, 9, 3), "expiry": date(2026, 9, 11), "return": 0.02, "score": 0.8},
            {"day": date(2026, 9, 3), "expiry": date(2026, 9, 11), "return": -0.01, "score": 0.2},
        ]
        result = research.summarize(rows, lambda item: item["score"] >= 0.7, 10)
        self.assertAlmostEqual(result["gross_pct"], 2.0)
        self.assertAlmostEqual(result["net_pct"], 1.9)
        self.assertAlmostEqual(result["matched_pct"], 0.5)
        self.assertAlmostEqual(result["excess_pct"], 1.5)
        self.assertAlmostEqual(result["net_excess_pct"], 1.4)


if __name__ == "__main__":
    unittest.main()
