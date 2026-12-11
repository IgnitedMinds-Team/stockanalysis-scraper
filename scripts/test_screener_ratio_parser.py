"""Offline regression tests for Screener Premium ratio extraction."""
import unittest
from screener_ratio_parser import parse_ratio_rows


class ScreenerRatioParserTests(unittest.TestCase):
    def test_exact_ratio_from_synthetic_fixture(self):
        rows = [
            {"label": "Stock P/E", "value": "40.0"},
            {"label": "PEG Ratio", "value": "0.95"},
            {"label": "Industry PE", "value": "30.0"},
            {"label": "Debt to equity", "value": "0.25"},
            {"label": "ROE 5Yr", "value": "25.0 %"},
        ]
        values, failures = parse_ratio_rows(rows)
        self.assertEqual(values["peg"]["value"], 0.95)
        self.assertEqual(values["industry_pe"]["value"], 30.0)
        self.assertEqual(values["debt_equity"]["value"], 0.25)
        self.assertFalse(any(f["metric"] == "peg" for f in failures))

    def test_missing_peg_never_borrows_a_nearby_negative_value(self):
        values, failures = parse_ratio_rows([
            {"label": "Qtr Profit Var", "value": "-40.0 %"},
            {"label": "Stock P/E", "value": "40.0"},
        ])
        self.assertNotIn("peg", values)
        self.assertTrue(any(f["metric"] == "peg" for f in failures))

    def test_ambiguous_duplicate_peg_rejected(self):
        values, failures = parse_ratio_rows([
            {"label": "PEG Ratio", "value": "0.95"},
            {"label": "PEG", "value": "-10.0"},
        ])
        self.assertNotIn("peg", values)
        self.assertTrue(any(f["metric"] == "peg" and f["matched_rows"] == 2 for f in failures))

    def test_mixed_text_rejected_not_number_searched(self):
        values, _ = parse_ratio_rows([{"label": "PEG Ratio", "value": "0.95 40.0"}])
        self.assertNotIn("peg", values)

    def test_negative_peg_kept_as_reported_for_audit(self):
        values, _ = parse_ratio_rows([{"label": "PEG Ratio", "value": "-10.0"}])
        self.assertEqual(values["peg"]["value"], -10.0)


if __name__ == "__main__":
    unittest.main()
