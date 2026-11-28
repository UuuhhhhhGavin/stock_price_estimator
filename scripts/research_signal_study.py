"""Exploratory, time-split signal study using the existing published snapshots."""

import argparse
import bisect
import json
import math
import statistics
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


NY = ZoneInfo("America/New_York")
# Scheduled NYSE full-day closures: https://www.nyse.com/markets/hours-calendars
NYSE_HOLIDAYS = {
    2026: {(1, 1), (1, 19), (2, 16), (4, 3), (5, 25), (6, 19), (7, 3), (9, 7), (11, 26), (12, 25)},
    2027: {(1, 1), (1, 18), (2, 15), (3, 26), (5, 31), (6, 18), (7, 5), (9, 6), (11, 25), (12, 24)},
    2028: {(1, 17), (2, 21), (4, 14), (5, 29), (6, 19), (7, 4), (9, 4), (11, 23), (12, 25)},
}


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def prepare(rows, as_of):
    snapshots = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("The data array contains a non-object row.")
        try:
            recorded_day = date.fromisoformat(row["date"][:10])
            expiry = date.fromisoformat(row["analyzed option expiration"][:10])
            logged = datetime.fromisoformat(row["logged_at"])
            ticker = row["ticker"]
        except (KeyError, TypeError, ValueError):
            continue
        if logged.tzinfo is not None or not isinstance(ticker, str) or not ticker:
            continue
        logged_ny = logged.replace(tzinfo=timezone.utc).astimezone(NY)
        day = logged_ny.date()
        if day.year not in NYSE_HOLIDAYS:
            raise ValueError(f"No verified NYSE holiday calendar is available for {day.year}.")
        if (
            day.weekday() >= 5
            or (day.month, day.day) in NYSE_HOLIDAYS[day.year]
            or recorded_day not in (day, logged.date())
            or logged_ny.time() < time(16)
        ):
            continue
        price = row.get("current_price")
        if not finite_number(price) or price <= 0 or expiry <= day:
            continue
        key = (ticker, day, expiry)
        previous = snapshots.get(key)
        if previous is not None and logged == previous["logged"]:
            raise ValueError(f"Ambiguous duplicate observation for {ticker} on {day}.")
        if previous is None or logged > previous["logged"]:
            snapshots[key] = {"row": row, "day": day, "expiry": expiry, "logged": logged, "ticker": ticker}

    daily = {}
    for item in snapshots.values():
        key = (item["ticker"], item["day"])
        previous = daily.get(key)
        if previous is None or item["logged"] > previous["logged"]:
            daily[key] = item
        elif item["logged"] == previous["logged"] and item["row"]["current_price"] != previous["row"]["current_price"]:
            raise ValueError(f"Ambiguous daily price for {item['ticker']} on {item['day']}.")
    history = defaultdict(list)
    for (ticker, day), item in daily.items():
        history[ticker].append((day, item["row"]["current_price"]))
    for series in history.values():
        series.sort()

    prepared = []
    for item in snapshots.values():
        row, day = item["row"], item["day"]
        values = [row.get(k) for k in ("sentiment_score", "iv_skew", "pcr_volume", "expected_price", "realized_price")]
        if item["expiry"] >= as_of or not all(finite_number(value) for value in values):
            continue
        score, _, _, expected, realized = values
        if not 0 <= score <= 1 or expected <= 0 or realized <= 0:
            continue
        series = history[item["ticker"]]
        dates = [entry[0] for entry in series]
        latest = day - timedelta(days=21)
        earliest = day - timedelta(days=35)
        index = bisect.bisect_right(dates, latest) - 1
        if index < 0 or dates[index] < earliest:
            continue
        prepared.append({
            "ticker": item["ticker"], "day": day, "expiry": item["expiry"], "score": score,
            "momentum_up": row["current_price"] > series[index][1],
            "pdf_up": expected > row["current_price"],
            "return": realized / row["current_price"] - 1,
        })
    return prepared


def summarize(rows, predicate, cost_bps):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["day"], row["expiry"])].append(row)
    days = defaultdict(list)
    day_picks = defaultdict(int)
    selected_count = 0
    for (day, _), group in groups.items():
        selected = [row for row in group if predicate(row)]
        if not selected:
            continue
        selected_count += len(selected)
        day_picks[day] += len(selected)
        candidate = statistics.mean(row["return"] for row in selected)
        benchmark = statistics.mean(row["return"] for row in group)
        win = statistics.mean(row["return"] > cost_bps / 10000 for row in selected)
        horizon = statistics.mean((row["expiry"] - row["day"]).days for row in selected)
        days[day].append((candidate, benchmark, win, horizon))
    if not days:
        return None
    by_day = {
        day: tuple(statistics.mean(group[i] for group in groups) for i in range(4))
        for day, groups in days.items()
    }
    gross = statistics.mean(value[0] for value in by_day.values())
    matched = statistics.mean(value[1] for value in by_day.values())
    net_wins = statistics.mean(value[2] for value in by_day.values())
    monthly = defaultdict(list)
    monthly_picks = defaultdict(int)
    for day, value in by_day.items():
        month = day.strftime("%Y-%m")
        monthly[month].append(value[0] - value[1])
        monthly_picks[month] += day_picks[day]
    return {
        "picks": selected_count,
        "days": len(by_day),
        "gross_pct": gross * 100,
        "net_pct": (gross - cost_bps / 10000) * 100,
        "net_win_pct": net_wins * 100,
        "horizon_days": statistics.mean(value[3] for value in by_day.values()),
        "matched_pct": matched * 100,
        "excess_pct": (gross - matched) * 100,
        "net_excess_pct": (gross - cost_bps / 10000 - matched) * 100,
        "monthly_excess_pct": {
            month: statistics.mean(values) * 100 for month, values in sorted(monthly.items())
        },
        "monthly": [
            {"month": month, "gross_excess_pct": statistics.mean(values) * 100,
             "dates": len(values), "picks": monthly_picks[month]}
            for month, values in sorted(monthly.items())
        ],
    }


def study(rows, split, cost_bps, as_of):
    if not finite_number(cost_bps) or cost_bps < 0:
        raise ValueError("The round-trip cost must be a non-negative finite number.")
    prepared = prepare(rows, as_of)
    periods = {
        "development": [row for row in prepared if row["day"] < split and row["expiry"] < split],
        "holdout": [row for row in prepared if row["day"] >= split],
    }
    rules = {
        "high_sentiment": lambda row: row["score"] >= 0.70,
        "high_and_positive_momentum": lambda row: row["score"] >= 0.70 and row["momentum_up"],
        "high_and_pdf_up": lambda row: row["score"] >= 0.70 and row["pdf_up"],
    }
    return {
        name: {
            "eligible_rows": len(period),
            "first_day": min((row["day"] for row in period), default=None),
            "last_day": max((row["day"] for row in period), default=None),
            "rules": {rule: summarize(period, predicate, cost_bps) for rule, predicate in rules.items()},
        }
        for name, period in periods.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="docs/data.json")
    parser.add_argument("--split", default="2026-09-01", help="First holdout signal date (YYYY-MM-DD)")
    parser.add_argument("--cost-bps", type=float, default=10, help="Illustrative round-trip cost in basis points")
    args = parser.parse_args()
    try:
        split = date.fromisoformat(args.split)
        with open(args.data, encoding="utf-8") as file:
            payload = json.load(file)
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ValueError("Expected a JSON object with a data array.")
        as_of = date.fromisoformat(payload["lastUpdated"][:10])
        results = study(payload["data"], split, args.cost_bps, as_of)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Study failed: {exc}", file=sys.stderr)
        return 1
    print("EXPLORATORY SNAPSHOT-TO-EXPIRY STUDY; not a portfolio or executable-fill backtest")
    print("Assumes historical logged_at is UTC and maps it to the NYSE date; timestamps and fills are unverified.")
    print(f"Holdout begins {split}; development outcomes overlapping the split are excluded.")
    print(f"Only expirations before dataset update {as_of} are evaluated.")
    print(f"Illustrative round-trip cost: {args.cost_bps:g} bps; benchmark is gross.")
    for period, result in results.items():
        print(f"\n{period}: {result['eligible_rows']} common-eligible rows, "
              f"{result['first_day']} to {result['last_day']}")
        for rule, metrics in result["rules"].items():
            if metrics is None:
                print(f"  {rule}: no eligible observations")
                continue
            print(f"  {rule}: picks={metrics['picks']} dates={metrics['days']} "
                  f"gross={metrics['gross_pct']:+.3f}% net={metrics['net_pct']:+.3f}% "
                  f"net_win={metrics['net_win_pct']:.1f}% "
                  f"avg_horizon={metrics['horizon_days']:.1f} calendar days "
                  f"matched_universe_gross={metrics['matched_pct']:+.3f}% "
                  f"gross_excess={metrics['excess_pct']:+.3f}% "
                  f"net_excess_vs_gross={metrics['net_excess_pct']:+.3f}%")
            print("    monthly excess:", ", ".join(
                f"{month} {value:+.3f}%" for month, value in metrics["monthly_excess_pct"].items()
            ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
