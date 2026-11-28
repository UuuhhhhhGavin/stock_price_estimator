"""Generate the dashboard's research and snapshot coverage data."""

import argparse
import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from archive_signal_snapshot import parse_instant
from research_signal_study import NY, finite_number, study

RULE_LABELS = {
    "high_sentiment": "HIGH sentiment",
    "high_and_positive_momentum": "HIGH + positive momentum",
    "high_and_pdf_up": "HIGH + upward PDF",
}


def observation_key(row):
    ticker = row.get("ticker")
    observed = row.get("data_observed_at_utc")
    expiry = row.get("analyzed option expiration")
    if not isinstance(ticker, str) or not ticker or not observed or not isinstance(expiry, str):
        return None
    try:
        return ticker, parse_instant(observed).isoformat(), date.fromisoformat(expiry[:10])
    except ValueError:
        return None


def snapshot_tracking(rows, snapshot_dir, as_of):
    outcomes = {}
    for row in rows:
        key = observation_key(row)
        if key is not None:
            if key in outcomes:
                raise ValueError("Current data has duplicate observation keys.")
            outcomes[key] = row

    files = sorted(Path(snapshot_dir).glob("*.json"))
    unique = {}
    latest = None
    latest_rows = 0
    for path in files:
        with path.open(encoding="utf-8") as file:
            snapshot = json.load(file)
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("data"), list):
            raise ValueError(f"Invalid research snapshot: {path.name}.")
        try:
            archived = parse_instant(snapshot.get("archived_at_utc"))
        except ValueError as exc:
            raise ValueError(f"Invalid archive timestamp in {path.name}.") from exc
        if latest is None or archived > latest:
            latest = archived
            latest_rows = len(snapshot["data"])
        for row in snapshot["data"]:
            if not isinstance(row, dict):
                raise ValueError(f"Invalid snapshot row in {path.name}.")
            key = observation_key(row)
            if key is None:
                raise ValueError(f"Invalid observation key in {path.name}.")
            if parse_instant(key[1]) > archived:
                raise ValueError(f"Observation occurs after its archive in {path.name}.")
            if key not in unique or archived < unique[key][0]:
                unique[key] = (archived, row)

    price_bars = option_times = high_up = 0
    monthly = defaultdict(list)
    for key, (archived, row) in unique.items():
        values = [row.get("market_bar_" + field) for field in ("open", "high", "low")]
        if (all(finite_number(value) and value > 0 for value in values)
                and finite_number(row.get("current_price")) and row["current_price"] > 0
                and isinstance(row.get("market_bar_date"), str)):
            try:
                date.fromisoformat(row["market_bar_date"][:10])
                price_bars += 1
            except ValueError:
                pass
        try:
            observed = parse_instant(row.get("data_observed_at_utc"))
            option = parse_instant(row.get("option_observed_at_utc"))
            if observed <= option <= archived:
                option_times += 1
        except ValueError:
            pass
        if row.get("indicator_reliability") != "HIGH" or row.get("indicator_direction") != "UP":
            continue
        if archived.astimezone(NY).date() >= key[2]:
            continue
        high_up += 1
        current = outcomes.get(key)
        price = row.get("current_price")
        realized = current.get("realized_price") if current else None
        current_price = current.get("current_price") if current else None
        if (key[2] >= as_of or not finite_number(price) or price <= 0
                or not finite_number(current_price) or not math.isclose(price, current_price, rel_tol=1e-9)
                or not finite_number(realized) or realized <= 0):
            continue
        month = archived.astimezone(NY).strftime("%Y-%m")
        monthly[month].append((realized / price - 1) * 100)

    return {
        "snapshot_runs": len(files),
        "observations": len(unique),
        "complete_price_bars": price_bars,
        "option_request_timestamps": option_times,
        "latest_snapshot_utc": latest.isoformat() if latest else None,
        "latest_run_rows": latest_rows,
        "high_up_observations": high_up,
        "resolved_high_up": sum(len(values) for values in monthly.values()),
        "monthly_high_up": [
            {"month": month, "observations": len(values),
             "win_pct": sum(value > 0 for value in values) / len(values) * 100,
             "mean_return_pct": sum(values) / len(values)}
            for month, values in sorted(monthly.items())
        ],
    }


def generate(data_path, snapshot_dir, output_path, split, cost_bps):
    with open(data_path, encoding="utf-8") as file:
        payload = json.load(file)
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Expected an indicator data array.")
    rows = payload["data"]
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError("Indicator data contains an invalid row.")
    as_of = date.fromisoformat(payload["lastUpdated"][:10])
    tracking = snapshot_tracking(rows, snapshot_dir, as_of)
    try:
        results = study(rows, split, cost_bps, as_of)
        strategies = [
            {"key": key, "label": RULE_LABELS.get(key, key.replace("_", " "))}
            for key in results["holdout"]["rules"]
        ]
        research = {"status": "available", "strategies": strategies, "results": results}
    except ValueError as exc:
        print(f"Research study unavailable: {exc}", file=sys.stderr)
        research = {"status": "unavailable", "message": str(exc)}
    result = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "data_as_of": as_of.isoformat(),
        "methodology": {"split_date": split.isoformat(), "round_trip_cost_bps": cost_bps},
        "historical_study": research,
        "tracking": tracking,
    }
    encoded = json.dumps(result, allow_nan=False, default=lambda value: value.isoformat(), indent=2)
    Path(output_path).write_text(encoded + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="docs/data.json")
    parser.add_argument("--snapshots", default="research/snapshots")
    parser.add_argument("--output", default="docs/research.json")
    parser.add_argument("--split", default="2026-09-01")
    parser.add_argument("--cost-bps", type=float, default=10)
    args = parser.parse_args()
    try:
        split = date.fromisoformat(args.split)
        if not finite_number(args.cost_bps) or args.cost_bps < 0:
            raise ValueError("Cost must be a non-negative finite number.")
        generate(args.data, args.snapshots, args.output, split, args.cost_bps)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Research data generation failed: {exc}", file=sys.stderr)
        return 1
    print(f"Generated {args.output}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
