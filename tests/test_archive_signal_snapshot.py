import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from archive_signal_snapshot import archive


class ArchiveTests(unittest.TestCase):
    def test_only_new_observations_are_captured_once(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            data.write_text(json.dumps({"data": [
                {"ticker": "OLD", "data_observed_at_utc": "2025-01-01T21:00:00+00:00"},
                {"ticker": "NEW", "data_observed_at_utc": "2025-01-02T21:00:01+00:00"},
            ]}), encoding="utf-8")
            args = (data, Path(directory) / "snapshots", "2025-01-02T21:00:00Z", "123", "1")
            path, count = archive(*args)
            self.assertEqual(count, 1)
            snapshot = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual([row["ticker"] for row in snapshot["data"]], ["NEW"])
            with self.assertRaises(FileExistsError):
                archive(*args)

    def test_missing_new_data_fails_instead_of_archiving_old_data(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            data.write_text(json.dumps({"data": [
                {"data_observed_at_utc": "2025-01-01T21:00:00Z"},
            ]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "newly observed"):
                archive(data, directory, "2025-01-02T21:00:00Z", "123", "1")


if __name__ == "__main__":
    unittest.main()
