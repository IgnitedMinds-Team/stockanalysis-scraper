import unittest
from datetime import datetime, timezone
from nasdaq100_finviz_history import candle_history

CSV = "Date,Open,High,Low,Close,Volume\n12/22/2026,98,101,97,100,1234\n12/23/2026,100,103,99,102,1234\n12/24/2026,102,105,101,104,1234\n12/28/2026,104,106,103,105,1234\n"
ROW = {"ticker": "AAPL", "cik": 320193, "as_of": "2026-12-24", "independent_close": 104}
NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)

class HistoryTest(unittest.TestCase):
    def test_completed_dates_and_schema(self):
        result = candle_history(CSV, ROW, "approved", NOW)
        self.assertEqual(len(result["prices"]), 3)
        self.assertEqual(result["prices"][-1]["Date"], "2026-12-24")
        self.assertEqual(result["verified_close"], 104)
        self.assertEqual(result["currency"], "USD")

    def test_reject_wrong_close(self):
        with self.assertRaises(ValueError):
            candle_history(CSV, {**ROW, "independent_close": 110}, "approved", NOW)

    def test_reject_bad_candle(self):
        with self.assertRaises(ValueError):
            candle_history(CSV.replace("102,105,101,104", "102,100,101,104"), ROW, "approved", NOW)

    def test_reject_duplicate(self):
        with self.assertRaises(ValueError):
            candle_history(CSV + "12/24/2026,102,105,101,104,1234\n", ROW, "approved", NOW)

if __name__ == "__main__":
    unittest.main()
