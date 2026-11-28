"""Execute qualifying signals against Alpaca's paper trading API only."""

import hashlib
import http.client
import json
import os
import re
import sys
import time
from collections import deque
from datetime import date, datetime, time as datetime_time, timedelta
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from paper_signals import load_signals


PAPER_HOST = "paper-api.alpaca.markets"
ORDER_PREFIX = "swingbot-v1-"
CENT = Decimal("0.01")


class TradingError(Exception):
    pass


def number(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise TradingError("Alpaca returned an invalid numeric value.") from exc
    if not result.is_finite():
        raise TradingError("Alpaca returned an invalid numeric value.")
    return result


class PaperAPI:
    def __init__(self, key, secret):
        self.request_times = deque()
        self.headers = {
            "APCA-API-KEY-ID": key,
            "APCA-API-SECRET-KEY": secret,
            "Content-Type": "application/json",
        }

    def request(self, method, path, params=None, body=None, allow_not_found=False):
        while True:
            now = time.monotonic()
            while self.request_times and now - self.request_times[0] >= 60:
                self.request_times.popleft()
            if len(self.request_times) < 150:
                break
            time.sleep(max(0, 60 - (now - self.request_times[0])))
        self.request_times.append(now)
        if params:
            path += "?" + urlencode(params)
        connection = http.client.HTTPSConnection(PAPER_HOST, timeout=30)
        try:
            connection.request(
                method, path,
                body=json.dumps(body) if body is not None else None,
                headers=self.headers,
            )
            response = connection.getresponse()
            raw = response.read()
            if response.status == 404 and allow_not_found:
                return None
            if not 200 <= response.status < 300:
                raise TradingError(f"Alpaca request failed (HTTP {response.status}).")
            return json.loads(raw)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise TradingError("Alpaca request failed or returned invalid JSON.") from exc
        finally:
            connection.close()

    def get(self, path, params=None, allow_not_found=False):
        return self.request("GET", path, params=params, allow_not_found=allow_not_found)

    def submit(self, order):
        return self.request("POST", "/v2/orders", body=order)


def previous_session(api, clock):
    if clock.get("is_open") is not True:
        raise TradingError("The regular market is closed; no orders were submitted.")
    try:
        now = datetime.fromisoformat(clock["timestamp"].replace("Z", "+00:00"))
        if now.tzinfo is None:
            raise ValueError("Missing timezone")
        today = now.astimezone(ZoneInfo("America/New_York")).date()
    except (KeyError, TypeError, ValueError) as exc:
        raise TradingError("The market clock has an invalid timestamp.") from exc
    calendar = api.get("/v2/calendar", {
        "start": (today - timedelta(days=14)).isoformat(),
        "end": today.isoformat(),
    })
    if not isinstance(calendar, list):
        raise TradingError("The market calendar has an invalid format.")
    try:
        sessions = {date.fromisoformat(item["date"]): item for item in calendar}
    except (KeyError, TypeError, ValueError) as exc:
        raise TradingError("The market calendar has an invalid date.") from exc
    previous = [session for session in sessions if session < today]
    if not previous or today not in sessions:
        raise TradingError("Could not establish the previous market session.")
    session = max(previous)
    try:
        close = datetime_time.fromisoformat(sessions[session]["close"])
        session_close = datetime.combine(session, close, tzinfo=ZoneInfo("America/New_York"))
        today_open = datetime_time.fromisoformat(sessions[today]["open"])
        session_open = datetime.combine(today, today_open, tzinfo=ZoneInfo("America/New_York"))
        today_close = datetime_time.fromisoformat(sessions[today]["close"])
        cutoff = datetime.combine(today, today_close, tzinfo=ZoneInfo("America/New_York")) - timedelta(minutes=5)
    except (KeyError, TypeError, ValueError) as exc:
        raise TradingError("The market calendar has an invalid close time.") from exc
    return session, session_close, session_open, cutoff


def ensure_order_window(api, cutoff):
    clock = api.get("/v2/clock")
    try:
        timestamp = datetime.fromisoformat(clock["timestamp"].replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            raise ValueError("Missing timezone")
        local_timestamp = timestamp.astimezone(ZoneInfo("America/New_York"))
        if clock["is_open"] is not True or local_timestamp.date() != cutoff.date() or local_timestamp >= cutoff:
            raise TradingError("The safe regular-session order window has closed.")
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise TradingError("The market clock has an invalid format.") from exc


def fill_ownership(api):
    quantities = {}
    foreign = set()
    orders = {}
    seen = set()
    token = None
    while True:
        params = {"direction": "asc", "page_size": 100}
        if token:
            params["page_token"] = token
        page = api.get("/v2/account/activities/FILL", params)
        if not isinstance(page, list):
            raise TradingError("Fill history has an invalid format.")
        for fill in page:
            try:
                activity_id = fill["id"]
                symbol = fill["symbol"]
                order_id = fill["order_id"]
                side = fill["side"]
                qty = number(fill["qty"])
            except (KeyError, TypeError) as exc:
                raise TradingError("Fill history is incomplete.") from exc
            if not isinstance(activity_id, str) or activity_id in seen:
                raise TradingError("Fill history pagination is inconsistent.")
            if not isinstance(symbol, str) or not isinstance(order_id, str) or side not in ("buy", "sell") or qty <= 0:
                raise TradingError("Fill history contains an invalid trade.")
            seen.add(activity_id)
            if order_id not in orders:
                orders[order_id] = api.get("/v2/orders/" + order_id)
            order = orders[order_id]
            if not isinstance(order, dict) or order.get("symbol") != symbol or order.get("side") != side:
                raise TradingError("A fill could not be reconciled to its order.")
            client_id = order.get("client_order_id")
            if not isinstance(client_id, str):
                raise TradingError("An order is missing its client ID.")
            expected_suffix = hashlib.sha256(symbol.encode("utf-8")).hexdigest()[:16]
            pattern = re.escape(ORDER_PREFIX) + r"\d{8}-" + expected_suffix
            if re.fullmatch(pattern, client_id):
                quantities[symbol] = quantities.get(symbol, Decimal(0)) + (qty if side == "buy" else -qty)
            else:
                foreign.add(symbol)
        if len(page) < 100:
            break
        next_token = page[-1]["id"]
        if next_token == token:
            raise TradingError("Fill history pagination did not advance.")
        token = next_token
    return quantities, foreign


def client_order_id(session_date, symbol):
    digest = hashlib.sha256(symbol.encode("utf-8")).hexdigest()[:16]
    return f"{ORDER_PREFIX}{session_date:%Y%m%d}-{digest}"


def submit_order(api, order, cutoff):
    ensure_order_window(api, cutoff)
    result = api.submit(order)
    if not isinstance(result, dict) or not result.get("id") or (
        result.get("client_order_id") != order["client_order_id"]
        or result.get("symbol") != order["symbol"]
        or result.get("side") != order["side"]
        or not isinstance(result.get("status"), str)
        or result["status"] in ("rejected", "canceled", "expired", "suspended", "stopped")
    ):
        raise TradingError("An order was not acknowledged as active; check Alpaca before retrying.")


def trade(api, signal_path):
    clock = api.get("/v2/clock")
    if not isinstance(clock, dict):
        raise TradingError("The market clock has an invalid format.")
    if clock.get("is_open") is False:
        print("Regular market is closed; no orders submitted.")
        return 0, 0, 0
    session, session_close, session_open, cutoff = previous_session(api, clock)
    signals = load_signals(signal_path, session, session_close, session_open)
    account = api.get("/v2/account")
    if not isinstance(account, dict) or account.get("status") != "ACTIVE" or (
        account.get("trading_blocked") is not False
        or account.get("account_blocked") is not False
        or account.get("trade_suspended_by_user") is True
    ):
        raise TradingError("The paper account is not active and unblocked.")
    equity, cash, buying_power = (number(account.get(field)) for field in ("equity", "cash", "buying_power"))
    if equity <= 0:
        raise TradingError("Paper account equity must be positive.")

    open_orders = api.get("/v2/orders", {"status": "open", "limit": 1})
    if not isinstance(open_orders, list) or open_orders:
        raise TradingError("Open orders exist or could not be checked; no new orders were submitted.")
    positions = api.get("/v2/positions")
    if not isinstance(positions, list):
        raise TradingError("Positions have an invalid format.")
    held = {}
    gross = Decimal(0)
    for position in positions:
        try:
            symbol = position["symbol"]
            qty = number(position["qty"])
            value = number(position["market_value"])
        except (KeyError, TypeError) as exc:
            raise TradingError("Position data is incomplete.") from exc
        if not isinstance(symbol, str) or symbol in held or qty == 0:
            raise TradingError("Position data is invalid.")
        held[symbol] = (qty, value)
        gross += abs(value)
    owned, foreign = fill_ownership(api)
    budget = max(Decimal(0), min(equity * Decimal("0.75") - gross, cash, buying_power))
    per_order = equity * Decimal("0.01")
    per_ticker = equity * Decimal("0.05")

    sold = bought = skipped = 0
    for signal in sorted(signals, key=lambda s: (s["direction"] != "DOWN", -s["score"], s["ticker"])):
        symbol = signal["ticker"]
        if not re.fullmatch(r"[A-Z][A-Z0-9.]{0,14}", symbol):
            raise TradingError("A signal has an unsupported ticker.")
        qty, value = held.get(symbol, (Decimal(0), Decimal(0)))
        bot_qty = owned.get(symbol, Decimal(0))
        if symbol in foreign or qty < 0 or bot_qty < 0 or qty != bot_qty:
            skipped += 1
            continue
        if signal["direction"] == "DOWN" and qty <= 0:
            skipped += 1
            continue
        amount = min(per_order, per_ticker - abs(value), budget).quantize(CENT, rounding=ROUND_DOWN)
        if signal["direction"] == "UP" and amount < Decimal("1"):
            skipped += 1
            continue
        order_id = client_order_id(session, symbol)
        if api.get("/v2/orders:by_client_order_id", {"client_order_id": order_id}, allow_not_found=True) is not None:
            skipped += 1
            continue
        order = {"symbol": symbol, "type": "market", "time_in_force": "day", "client_order_id": order_id}
        if signal["direction"] == "DOWN":
            order.update({"side": "sell", "qty": str(qty)})
            submit_order(api, order, cutoff)
            sold += 1
        else:
            asset = api.get("/v2/assets/" + symbol)
            if not isinstance(asset, dict) or asset.get("status") != "active" or (
                asset.get("tradable") is not True or asset.get("fractionable") is not True
            ):
                skipped += 1
                continue
            order.update({"side": "buy", "notional": str(amount)})
            submit_order(api, order, cutoff)
            budget -= amount
            bought += 1
    return bought, sold, skipped


def main():
    key = os.environ.get("ALPACA_API_KEY")
    secret = os.environ.get("ALPACA_SECRET_KEY")
    if not key or not secret:
        print("Missing paper API credentials.", file=sys.stderr)
        return 1
    try:
        bought, sold, skipped = trade(PaperAPI(key, secret), "docs/data.json")
    except (TradingError, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Paper trading stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Paper orders submitted: {bought} buys, {sold} sells; {skipped} signals skipped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
