"""Archive the signals produced by one scheduled analysis run."""

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


def parse_instant(value):
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if instant.tzinfo is None:
            raise ValueError("Missing timezone")
        return instant.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("Invalid observation timestamp.") from exc


def archive(data_path, output_dir, started_at, run_id, attempt):
    started = parse_instant(started_at)
    if not re.fullmatch(r"\d+", run_id) or not re.fullmatch(r"\d+", attempt):
        raise ValueError("A numeric GitHub run ID and attempt are required.")
    with open(data_path, encoding="utf-8") as file:
        payload = json.load(file)
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Expected an indicator data array.")
    rows = []
    for row in payload["data"]:
        if not isinstance(row, dict):
            raise ValueError("Indicator data contains an invalid row.")
        observed = row.get("data_observed_at_utc")
        if observed and parse_instant(observed) >= started:
            rows.append(row)
    if not rows:
        raise ValueError("The scheduled analysis did not publish any newly observed signals.")
    captured = datetime.now(timezone.utc)
    if any(parse_instant(row["data_observed_at_utc"]) > captured for row in rows):
        raise ValueError("An observation timestamp is in the future.")
    snapshot = {
        "analysis_started_at_utc": started.isoformat(),
        "archived_at_utc": captured.isoformat(),
        "github_run_id": run_id,
        "github_run_attempt": attempt,
        "data": rows,
    }
    encoded = json.dumps(snapshot, allow_nan=False, separators=(",", ":")) + "\n"
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{run_id}-{attempt}.json"
    with path.open("x", encoding="utf-8") as file:
        file.write(encoded)
    return path, len(rows)


def main():
    try:
        path, count = archive(
            "docs/data.json", "research/snapshots",
            os.environ["ANALYSIS_STARTED_AT"], os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"],
        )
    except (KeyError, OSError, TypeError, ValueError) as exc:
        print(f"Snapshot archive failed: {exc}", file=sys.stderr)
        return 1
    print(f"Archived {count} indicator rows to {path}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
