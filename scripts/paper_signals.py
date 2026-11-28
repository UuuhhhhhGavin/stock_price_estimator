"""Select the previous market session's existing indicator signals."""

import json
import math
from datetime import date, datetime
from zoneinfo import ZoneInfo


def load_signals(path, session_date, session_close, session_open):
    with open(path, encoding="utf-8") as file:
        payload = json.load(file)
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Indicator data has an unexpected format.")

    latest = {}
    for row in payload["data"]:
        if not isinstance(row, dict):
            raise ValueError("Indicator data contains an invalid row.")
        observed_text = row.get("data_observed_at_utc")
        if not observed_text:
            continue
        try:
            observed = datetime.fromisoformat(observed_text.replace("Z", "+00:00"))
            if observed.tzinfo is None:
                raise ValueError("Missing timezone")
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Indicator data has an invalid observation timestamp.") from exc
        local_observed = observed.astimezone(ZoneInfo("America/New_York"))
        if local_observed.date() != session_date or observed < session_close:
            continue
        if row.get("market_bar_date") != session_date.isoformat():
            continue
        option_text = row.get("option_observed_at_utc")
        if not option_text:
            continue
        try:
            option_observed = datetime.fromisoformat(option_text.replace("Z", "+00:00"))
            if option_observed.tzinfo is None:
                raise ValueError("Missing timezone")
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Indicator data has an invalid option observation timestamp.") from exc
        if not observed <= option_observed < session_open:
            continue
        ticker = row.get("ticker")
        if not isinstance(ticker, str) or not ticker or ticker != ticker.upper():
            raise ValueError("Indicator data contains an invalid ticker.")
        try:
            logged_at = datetime.fromisoformat(row["logged_at"])
            expiration = date.fromisoformat(str(row["analyzed option expiration"])[:10])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Indicator data has an invalid timestamp or expiration.") from exc
        previous = latest.get(ticker)
        key = (observed, logged_at)
        if previous is not None and key == previous[0]:
            raise ValueError("Indicator data contains ambiguous duplicate signals.")
        if previous is None or key > previous[0]:
            latest[ticker] = (key, expiration, row)

    if not latest:
        raise ValueError("No verified post-close indicator data exists for the previous market session.")

    signals = []
    for ticker, (_, expiration, row) in latest.items():
        if row.get("realized_price") is not None or expiration < session_open.date():
            continue
        if row.get("indicator_reliability") != "HIGH":
            continue
        direction = row.get("indicator_direction")
        if direction not in ("UP", "DOWN"):
            continue
        score = row.get("sentiment_score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError("A qualifying indicator has no valid sentiment score.")
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("A qualifying indicator has an invalid sentiment score.")
        signals.append({"ticker": ticker, "direction": direction, "score": score})
    return sorted(signals, key=lambda signal: (-signal["score"], signal["ticker"]))
