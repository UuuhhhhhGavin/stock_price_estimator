import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import stock_analyzer


class MarketDownloadTests(unittest.TestCase):
    def test_retries_all_nan_response_then_returns_data(self):
        empty = pd.DataFrame({"Close": [np.nan]})
        valid = pd.DataFrame({"Close": [100.0]})
        with patch.object(stock_analyzer.yf, "download", side_effect=[empty, valid]) as download, \
                patch.object(stock_analyzer.time, "sleep") as sleep:
            result = stock_analyzer.bulk_get_history(["AAPL"], retries=2, delay=1)
        pd.testing.assert_frame_equal(result, valid)
        self.assertEqual(download.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_aborts_after_failed_chunk_instead_of_requesting_remaining_tickers(self):
        with patch.object(stock_analyzer.yf, "download", return_value=pd.DataFrame()) as download, \
                patch.object(stock_analyzer.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "No price data for chunk 1"):
                stock_analyzer.bulk_get_history(["AAPL", "MSFT"], chunk_size=1, retries=2)
        self.assertEqual(download.call_count, 2)

    def test_main_stops_when_tracking_fails(self):
        with patch.object(sys, "argv", ["stock_analyzer.py"]), \
                patch.object(stock_analyzer, "run_tracking", return_value=None), \
                patch.object(stock_analyzer, "run_indicator") as indicator:
            with self.assertRaisesRegex(SystemExit, "refusing to publish stale analysis"):
                stock_analyzer.main()
        indicator.assert_not_called()

    def test_tracking_reuses_history_for_current_price_and_context(self):
        columns = pd.MultiIndex.from_product([["Close", "Open", "High", "Low"], ["AAPL"]])
        history = pd.DataFrame(
            [[99, 98, 100, 97], [101, 100, 102, 99]],
            index=pd.to_datetime(["2026-12-17", "2026-12-18"]), columns=columns,
        )
        with patch.object(stock_analyzer, "bulk_get_history", return_value=history) as download, \
                patch.object(stock_analyzer, "get_market_context", return_value={}), \
                patch.object(stock_analyzer.yf, "Ticker"), \
                patch.object(stock_analyzer, "get_options_chain",
                             return_value=(None, None, None, ["2026-12-25", "2027-01-01"])), \
                patch.object(stock_analyzer, "analyze_ticker", return_value={"ticker": "AAPL"}) as analyze, \
                patch.object(stock_analyzer.time, "sleep"):
            result = stock_analyzer.run_tracking("unused.xlsx", save=False, ticker_subset=["AAPL"])
        download.assert_called_once_with(["AAPL"], period="6mo")
        self.assertEqual(len(analyze.call_args.args[2]), 1)
        self.assertEqual(len(analyze.call_args.kwargs["context"]["long_hist"]), 2)
        self.assertEqual(result.iloc[0]["market_bar_date"], "2026-12-18")
        self.assertEqual(result.iloc[0]["market_bar_high"], 102)


if __name__ == "__main__":
    unittest.main()
