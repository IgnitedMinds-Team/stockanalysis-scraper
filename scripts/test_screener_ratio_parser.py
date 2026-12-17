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

    def test_optional_valuation_fields(self):
        values, _ = parse_ratio_rows([
            {"label": "Enterprise Value", "value": "₹ 1,23,456 Cr."},
            {"label": "EV / EBITDA", "value": "12.5x"},
            {"label": "Cash and Cash Equivalents", "value": "0 crore"},
        ])
        self.assertEqual(values["enterprise_value"]["value"], 123456)
        self.assertEqual(values["ev_ebitda"]["value"], 12.5)
        self.assertEqual(values["cash_equivalents"]["value"], 0)

    def test_optional_missing_does_not_invalidate_core(self):
        values, failures = parse_ratio_rows([
            {"label": "PEG Ratio", "value": "1.0"},
            {"label": "Industry PE", "value": "20"},
            {"label": "Debt to equity", "value": "0.5"},
        ])
        self.assertEqual(len(values), 3)
        self.assertEqual(failures, [])

    def test_amount_requires_explicit_crore_unit(self):
        values, _ = parse_ratio_rows([
            {"label": "Enterprise Value", "value": "1000"},
            {"label": "Cash and Cash Equivalents", "value": "₹ 10 lakh"},
        ])
        self.assertNotIn("enterprise_value", values)
        self.assertNotIn("cash_equivalents", values)

    def test_duplicate_ev_ebitda_is_rejected(self):
        values, _ = parse_ratio_rows([
            {"label": "EV/EBITDA", "value": "10"},
            {"label": "Enterprise Value / EBITDA", "value": "20"},
        ])
        self.assertNotIn("ev_ebitda", values)

    def test_historical_pe_medians(self):
        values, _ = parse_ratio_rows([
            {"label": "Median PE 3 years", "value": "20.5"},
            {"label": "5 Years Median P/E", "value": "25x"},
            {"label": "Median PE 7 years", "value": "30"},
            {"label": "10 Years Median P/E", "value": "35"},
        ])
        self.assertEqual([values[f"median_pe_{n}y"]["value"] for n in (3, 5, 7, 10)], [20.5, 25, 30, 35])

    def test_invalid_historical_medians(self):
        values, _ = parse_ratio_rows([
            {"label": "Median PE 3 years", "value": "20%"},
            {"label": "Median PE 5 years", "value": "-25"},
            {"label": "Median PE 7 years", "value": "0"},
            {"label": "Median PE 10 years", "value": "35 40"},
            {"label": "Median PE 2 years", "value": "20"},
        ])
        self.assertFalse(any(k.startswith("median_pe_") for k in values))

    def test_duplicate_historical_median(self):
        values, _ = parse_ratio_rows([
            {"label": "Median PE 3 years", "value": "20"},
            {"label": "3 Years Median P/E", "value": "30"},
        ])
        self.assertNotIn("median_pe_3y", values)

    def test_screener_historical_pe_labels(self):
        values, _ = parse_ratio_rows([
            {"label": f"Historical PE {n}Years", "value": str(n + 20)}
            for n in (3, 5, 7, 10)
        ])
        self.assertEqual([values[f"median_pe_{n}y"]["value"] for n in (3, 5, 7, 10)], [23, 25, 27, 30])

    def test_historical_alias_duplicate_rejected(self):
        values, _ = parse_ratio_rows([
            {"label": "Historical PE 3Years", "value": "23"},
            {"label": "Median PE 3 years", "value": "24"},
            {"label": "Historical PE 2Years", "value": "22"},
        ])
        self.assertFalse(any(k.startswith("median_pe_") for k in values))


if __name__ == "__main__":
    unittest.main()
