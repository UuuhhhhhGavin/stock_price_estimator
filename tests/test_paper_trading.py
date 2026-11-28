import json
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import alpaca_paper_trader as trader
from paper_signals import load_signals


SESSION = date(2026, 11, 25)
CLOSE = datetime(2026, 11, 25, 16, tzinfo=ZoneInfo("America/New_York"))
OPEN = datetime(2026, 11, 27, 9, 30, tzinfo=ZoneInfo("America/New_York"))


def signal(ticker, direction="UP", score=0.9, **overrides):
    row = {
        "ticker": ticker,
        "date": "2026-11-25",
        "logged_at": "2026-11-25 23:00:00",
        "data_observed_at_utc": "2026-11-25T21:30:00+00:00",
        "option_observed_at_utc": "2026-11-25T21:31:00+00:00",
        "market_bar_date": "2026-11-25",
        "analyzed option expiration": "2026-12-04",
        "realized_price": None,
        "indicator_reliability": "HIGH",
        "indicator_direction": direction,
        "sentiment_score": score,
    }
    row.update(overrides)
    return row


class SignalTests(unittest.TestCase):
    def load(self, rows):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.json"
            path.write_text(json.dumps({"data": rows}), encoding="utf-8")
            return load_signals(path, SESSION, CLOSE, OPEN)

    def test_selects_latest_verified_signals_in_score_order(self):
        rows = [
            signal("AAA", score=0.8),
            signal("AAA", direction="DOWN", score=0.2, logged_at="2026-11-25 23:01:00"),
            signal("BBB", score=0.9),
            signal("CCC", indicator_reliability="MODERATE"),
            signal("DDD", direction="NEUTRAL"),
            signal("EEE", market_bar_date="2026-11-24"),
            signal("FFF", **{"analyzed option expiration": "2026-11-26"}),
        ]
        self.assertEqual(self.load(rows), [
            {"ticker": "BBB", "direction": "UP", "score": 0.9},
            {"ticker": "AAA", "direction": "DOWN", "score": 0.2},
        ])

    def test_stale_intraday_and_unverified_data_do_not_trade(self):
        for row in (
            signal("AAA", data_observed_at_utc="2026-11-25T20:30:00+00:00"),
            signal("AAA", market_bar_date="2026-11-24"),
            signal("AAA", data_observed_at_utc=None),
            signal("AAA", data_observed_at_utc="2026-11-24T21:30:00+00:00"),
            signal("AAA", option_observed_at_utc="2026-11-27T15:00:00+00:00"),
            signal("AAA", option_observed_at_utc=None),
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.load([row])

    def test_duplicate_signal_timestamp_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.load([signal("AAA"), signal("AAA", direction="DOWN")])


class FakeAPI:
    def __init__(self):
        self.account = {
            "status": "ACTIVE", "account_blocked": False, "trading_blocked": False,
            "equity": "10000", "cash": "10000", "buying_power": "10000",
        }
        self.clock = {"is_open": True, "timestamp": "2026-11-27T15:15:00Z"}
        self.calendar = [
            {"date": "2026-11-25", "open": "09:30", "close": "16:00"},
            {"date": "2026-11-27", "open": "09:30", "close": "13:00"},
        ]
        self.positions = []
        self.fills = []
        self.orders = {}
        self.open_orders = []
        self.existing = set()
        self.submitted = []

    def get(self, path, params=None, allow_not_found=False):
        if path == "/v2/clock":
            return self.clock
        if path == "/v2/calendar":
            return self.calendar
        if path == "/v2/account":
            return self.account
        if path == "/v2/orders":
            return self.open_orders
        if path == "/v2/positions":
            return self.positions
        if path == "/v2/account/activities/FILL":
            return self.fills
        if path == "/v2/orders:by_client_order_id":
            return {} if params["client_order_id"] in self.existing else None
        if path.startswith("/v2/orders/"):
            return self.orders[path.rsplit("/", 1)[1]]
        if path.startswith("/v2/assets/"):
            return {"status": "active", "tradable": True, "fractionable": True}
        raise AssertionError(path)

    def submit(self, order):
        self.submitted.append(order)
        return {
            "id": "test-order", "status": "new", "symbol": order["symbol"],
            "side": order["side"], "client_order_id": order["client_order_id"],
        }

    def add_fill(self, symbol, qty, *, bot=True, side="buy"):
        order_id = f"order-{len(self.fills)}"
        self.fills.append({
            "id": f"fill-{len(self.fills)}", "symbol": symbol, "qty": str(qty),
            "side": side, "order_id": order_id,
        })
        self.orders[order_id] = {
            "symbol": symbol, "side": side,
            "client_order_id": trader.client_order_id(SESSION, symbol) if bot else "manual",
        }


class TradingTests(unittest.TestCase):
    def run_trade(self, api, rows):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.json"
            path.write_text(json.dumps({"data": rows}), encoding="utf-8")
            return trader.trade(api, path)

    def test_sells_only_reconciled_bot_positions_and_buys_in_priority_order(self):
        api = FakeAPI()
        api.positions = [
            {"symbol": "SELL", "qty": "2", "market_value": "200"},
            {"symbol": "MANUAL", "qty": "3", "market_value": "300"},
        ]
        api.add_fill("SELL", 2)
        api.add_fill("MANUAL", 3, bot=False)
        result = self.run_trade(api, [
            signal("LOW", score=0.71), signal("TOP", score=0.95),
            signal("SELL", direction="DOWN", score=0.2),
            signal("MANUAL", direction="DOWN", score=0.1),
        ])
        self.assertEqual(result, (2, 1, 1))
        self.assertEqual([o["symbol"] for o in api.submitted], ["SELL", "TOP", "LOW"])
        self.assertEqual(api.submitted[0]["qty"], "2")
        self.assertEqual(api.submitted[1]["notional"], "100.00")
        self.assertTrue(all(o["type"] == "market" and o["time_in_force"] == "day" for o in api.submitted))

    def test_caps_incremental_buys_and_orders_highest_score_first(self):
        api = FakeAPI()
        api.positions = [
            {"symbol": "TOP", "qty": "4", "market_value": "480"},
            {"symbol": "OTHER", "qty": "70", "market_value": "6920"},
        ]
        api.add_fill("TOP", 4)
        self.run_trade(api, [signal("LOW", score=0.71), signal("TOP", score=0.95)])
        self.assertEqual([(o["symbol"], o["notional"]) for o in api.submitted],
                         [("TOP", "20.00"), ("LOW", "80.00")])

    def test_open_orders_and_blocked_account_stop_before_submitting(self):
        for change in ("open", "blocked"):
            api = FakeAPI()
            if change == "open":
                api.open_orders = [{"id": "open"}]
            else:
                api.account["trading_blocked"] = True
            with self.subTest(change=change), self.assertRaises(trader.TradingError):
                self.run_trade(api, [signal("AAA")])
            self.assertEqual(api.submitted, [])

    def test_prior_order_and_mismatched_position_are_skipped(self):
        api = FakeAPI()
        api.positions = [{"symbol": "AAA", "qty": "2", "market_value": "200"}]
        api.add_fill("AAA", 1)
        api.existing.add(trader.client_order_id(SESSION, "BBB"))
        self.assertEqual(self.run_trade(api, [signal("AAA", direction="DOWN"), signal("BBB")]), (0, 0, 2))
        self.assertEqual(api.submitted, [])

    def test_fill_history_paginates_and_requires_matching_bot_order_id(self):
        api = FakeAPI()
        for _ in range(101):
            api.add_fill("AAA", 1)
        api.orders["order-100"]["client_order_id"] = trader.ORDER_PREFIX + "not-a-bot-order"
        original_get = api.get
        with patch.object(api, "get") as get:
            get.side_effect = lambda path, params=None, allow_not_found=False: (
                api.fills[:100] if not params.get("page_token") else api.fills[100:]
            ) if path == "/v2/account/activities/FILL" else original_get(path, params, allow_not_found)
            owned, foreign = trader.fill_ownership(api)
        self.assertEqual(owned["AAA"], 100)
        self.assertEqual(foreign, {"AAA"})

    def test_closed_market_submits_nothing(self):
        api = FakeAPI()
        api.clock["is_open"] = False
        self.assertEqual(trader.trade(api, "not-needed.json"), (0, 0, 0))
        self.assertEqual(api.submitted, [])

    def test_orders_stop_before_early_close(self):
        api = FakeAPI()
        api.clock["timestamp"] = "2026-11-27T17:56:00Z"
        with self.assertRaisesRegex(trader.TradingError, "order window"):
            self.run_trade(api, [signal("AAA")])
        self.assertEqual(api.submitted, [])

    def test_rejected_order_stops_the_run(self):
        api = FakeAPI()
        with patch.object(api, "submit", return_value={"status": "rejected"}):
            with self.assertRaisesRegex(trader.TradingError, "not acknowledged"):
                self.run_trade(api, [signal("AAA")])

    def test_endpoint_is_hardcoded_to_paper_and_does_not_follow_redirects(self):
        with patch.object(trader.http.client, "HTTPSConnection") as factory:
            response = factory.return_value.getresponse.return_value
            response.status = 302
            response.read.return_value = b""
            with self.assertRaises(trader.TradingError):
                trader.PaperAPI("key", "secret").get("/v2/account")
            factory.assert_called_once_with("paper-api.alpaca.markets", timeout=30)


if __name__ == "__main__":
    unittest.main()
