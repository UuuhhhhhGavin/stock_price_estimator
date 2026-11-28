import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generate_research_json import generate, snapshot_tracking


def sample_row(**overrides):
    row = {
        "ticker": "AAA", "date": "2026-09-09", "logged_at": "2026-09-09 22:00:00",
        "data_observed_at_utc": "2026-09-09T21:30:00+00:00",
        "option_observed_at_utc": "2026-09-09T21:35:00+00:00",
        "market_bar_date": "2026-09-09", "market_bar_open": 98,
        "market_bar_high": 102, "market_bar_low": 97, "current_price": 100,
        "analyzed option expiration": "2026-09-18",
        "indicator_direction": "UP", "indicator_reliability": "HIGH",
        "realized_price": None,
    }
    row.update(overrides)
    return row


def write_snapshot(directory, name, rows):
    path = Path(directory) / name
    path.write_text(json.dumps({
        "archived_at_utc": "2026-09-09T22:15:00+00:00", "data": rows,
    }), encoding="utf-8")


class ResearchDashboardTests(unittest.TestCase):
    def test_snapshot_coverage_and_matching_matured_outcome(self):
        with tempfile.TemporaryDirectory() as directory:
            write_snapshot(directory, "1-1.json", [sample_row()])
            current = [sample_row(realized_price=105)]
            result = snapshot_tracking(current, directory, date(2026, 10, 1))
            self.assertEqual(result["snapshot_runs"], 1)
            self.assertEqual(result["complete_price_bars"], 1)
            self.assertEqual(result["option_request_timestamps"], 1)
            self.assertEqual(result["resolved_high_up"], 1)
            self.assertEqual(result["monthly_high_up"][0]["win_pct"], 100)
            self.assertAlmostEqual(result["monthly_high_up"][0]["mean_return_pct"], 5)

    def test_changed_observation_or_unmatured_expiry_does_not_claim_outcome(self):
        with tempfile.TemporaryDirectory() as directory:
            write_snapshot(directory, "1-1.json", [sample_row()])
            current = [sample_row(current_price=101, realized_price=105)]
            self.assertEqual(snapshot_tracking(current, directory, date(2026, 10, 1))["resolved_high_up"], 0)
            current = [sample_row(realized_price=105)]
            self.assertEqual(snapshot_tracking(current, directory, date(2026, 9, 18))["resolved_high_up"], 0)

    def test_duplicate_archives_do_not_double_count_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            write_snapshot(directory, "1-1.json", [sample_row()])
            write_snapshot(directory, "2-1.json", [sample_row()])
            result = snapshot_tracking([sample_row(realized_price=105)], directory, date(2026, 10, 1))
            self.assertEqual(result["snapshot_runs"], 2)
            self.assertEqual(result["observations"], 1)
            self.assertEqual(result["resolved_high_up"], 1)

    def test_rejects_an_archive_that_predates_its_observation(self):
        with tempfile.TemporaryDirectory() as directory:
            write_snapshot(directory, "1-1.json", [
                sample_row(data_observed_at_utc="2026-09-09T23:00:00+00:00"),
            ])
            with self.assertRaisesRegex(ValueError, "after its archive"):
                snapshot_tracking([], directory, date(2026, 10, 1))

    def test_missing_snapshots_produce_explicit_empty_data(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            out = Path(directory) / "research.json"
            data.write_text(json.dumps({"lastUpdated": "2026-11-28 03:00:00", "data": []}), encoding="utf-8")
            result = generate(data, Path(directory) / "not-created", out, date(2026, 9, 1), 10)
            self.assertEqual(result["tracking"]["snapshot_runs"], 0)
            self.assertEqual(result["tracking"]["monthly_high_up"], [])
            study = json.loads(out.read_text(encoding="utf-8"))["historical_study"]
            self.assertEqual(study["status"], "available")
            self.assertEqual(study["strategies"][0], {"key": "high_sentiment", "label": "HIGH sentiment"})

    def test_unsupported_calendar_is_visible_without_losing_tracking(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            out = Path(directory) / "research.json"
            data.write_text(json.dumps({
                "lastUpdated": "2029-03-01 03:00:00",
                "data": [sample_row(date="2029-02-01", logged_at="2029-02-01 22:00:00")],
            }), encoding="utf-8")
            result = generate(data, Path(directory) / "snapshots", out, date(2026, 9, 1), 10)
            self.assertEqual(result["historical_study"]["status"], "unavailable")
            self.assertIn("2029", result["historical_study"]["message"])


if __name__ == "__main__":
    unittest.main()
