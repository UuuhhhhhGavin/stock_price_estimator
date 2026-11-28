import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import stock_analyzer
from convert_excel_to_json import convert_excel_to_json


class SignalConfidenceTests(unittest.TestCase):
    def test_classification_keeps_trading_signals_without_fixed_probabilities(self):
        frame = pd.DataFrame({
            "iv_skew": [1, 2, 3, 4], "pcr_volume": [1, 2, 3, 4],
            "ATM IV": [0.4] * 4, "expected_std_pct": [0.1] * 4,
            "current_price": [100] * 4, "expected_price": [101] * 4,
        })
        result = stock_analyzer.compute_quant_signals(frame)
        self.assertEqual(list(result["strategy_recommendation"]),
                         ["BULLISH FLOW", "BULLISH FLOW", "PREMIUM HARVEST", "BEARISH FLOW"])
        self.assertEqual(list(result["indicator_direction"]), ["UP", "UP", "NEUTRAL", "DOWN"])
        self.assertTrue(result["indicator_confidence"].isna().all())
        self.assertTrue(result["calibrated_win_rate"].isna().all())

    def test_save_clears_legacy_confidence_for_all_rows(self):
        frame = pd.DataFrame({
            "indicator_confidence": [74.6, 60.6],
            "calibrated_win_rate": [0.746, 0.606],
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.xlsx"
            stock_analyzer.save_indicator_columns(frame, [{
                "row_index": 0, "direction": "UP", "confidence": None,
            }], str(path))
            stored = pd.read_excel(path)
        self.assertTrue(stored["indicator_confidence"].isna().all())
        self.assertTrue(stored["calibrated_win_rate"].isna().all())

    def test_missing_expected_move_does_not_invent_a_target(self):
        frame = pd.DataFrame({
            "iv_skew": [1, 2], "pcr_volume": [1, 2],
            "ATM IV": [0.2, 0.2], "expected_std_pct": [np.nan, np.nan],
            "current_price": [100, 100], "expected_price": [101, 101],
        })
        result = stock_analyzer.compute_quant_signals(frame)
        self.assertIn("Target move: unavailable", result.iloc[0]["actionable_setup"])

    def test_option_net_pnl_is_unavailable_without_actual_fees(self):
        frame = pd.DataFrame({
            "ticker": ["AAA"], "date": [pd.Timestamp("2026-01-01")],
            "current_price": [100], "expected_price": [101], "expected_std": [5],
            "realized_price": [102], "mfe_pct": [1], "realized_vol": [0.2],
            "sim_long_option_pnl": [2], "sim_long_option_net_pnl_per_contract": [199.35],
        })
        result = stock_analyzer.update_trade_outcomes(frame)
        self.assertEqual(result.loc[0, "sim_long_option_pnl"], 2)
        self.assertTrue(pd.isna(result.loc[0, "sim_long_option_net_pnl_per_contract"]))

    def test_converter_hides_legacy_values_and_does_not_rank_unavailable_confidence(self):
        frame = pd.DataFrame({
            "date": [pd.Timestamp("2026-11-25")], "ticker": ["AAA"],
            "realized_price": [np.nan], "pdf_directional_correct": [np.nan],
            "strategy_recommendation": ["PREMIUM HARVEST"],
            "indicator_direction": ["NEUTRAL"], "indicator_reliability": ["HIGH"],
            "indicator_confidence": [74.6], "calibrated_win_rate": [0.746],
            "sim_long_option_net_pnl_per_contract": [12.5],
            "sentiment_score": [0.5], "expected_std_pct": [0.1],
            "current_price": [100], "ATM IV": [0.4],
            "analyzed option expiration": [pd.Timestamp("2026-12-04")],
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.xlsx"
            frame.to_excel(path, index=False)
            with patch("convert_excel_to_json.run_zscore_analysis", return_value={}), \
                    patch("convert_excel_to_json.run_accuracy_analysis", return_value={}):
                result = convert_excel_to_json(str(path), directory)
            payload = json.loads(Path(result).read_text())
        self.assertIsNone(payload["data"][0]["indicator_confidence"])
        self.assertIsNone(payload["data"][0]["calibrated_win_rate"])
        self.assertIsNone(payload["data"][0]["sim_long_option_net_pnl_per_contract"])
        self.assertIsNone(payload["summary"]["top_premium_harvest_picks"][0]["confidence"])
        self.assertEqual(payload["summary"]["top_confident_predictions"], [])

    def test_positive_confidence_filter_reports_unavailable(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            stock_analyzer.display_indicator_results(pd.DataFrame([{"confidence": None}]), 60)
        self.assertIn("Confidence filtering is unavailable", output.getvalue())


if __name__ == "__main__":
    unittest.main()
