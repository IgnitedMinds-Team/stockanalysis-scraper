import unittest
from datetime import datetime, timezone

from nasdaq100_finviz_elite import NoVerifiedRows, make_snapshot, sector_valuations

NOW = datetime(2026, 12, 26, tzinfo=timezone.utc)
DAY = "2026-12-24"
HEADER = "Ticker,Exchange,Price,P/E,Forward P/E,Market Cap,EPS (ttm),Institutional Ownership,Return on Equity"
ROW = "AAPL,NASDAQ,345.67,25,22,5020000,13.83,65.2%,41.4%"


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{"identity": {"ticker": "AAPL"}, "result": {"sec_evidence": {
            "status": "ok", "ticker": "AAPL", "exchange": "NASDAQ", "cik": 320193}}}]
        self.market = {"version": 2, "split_checked": True, "as_of": DAY, "records": [
            {"ticker": "AAPL", "exchange": "NASDAQ", "as_of": DAY, "close": 345.67,
             "security_name": "Apple common stock"}]}

    def collect(self, csv_text):
        return make_snapshot(csv_text, self.rows, self.market, "test-only", NOW)

    def test_scales_millions_and_leaves_unreported_eps_forecast_empty(self):
        snapshot, summary = self.collect(HEADER + "\n" + ROW)
        row = snapshot["records"][0]
        self.assertEqual(row["market_cap"], 5_020_000_000_000)
        self.assertEqual(row["institutional_holding"], 65.2)
        self.assertEqual(row["roe"], 41.4)
        self.assertIsNone(row["eps_next_year"])
        self.assertEqual(summary["matched"], 1)

    def test_sector_pe_joins_the_vendor_sector_name(self):
        sectors = sector_valuations("Name,P/E\nTechnology,24.5\nEnergy,-")
        for sector, expected in [(" Technology ", 24.5), ("Energy", None), ("Unknown", None)]:
            with self.subTest(sector=sector):
                snapshot, summary = make_snapshot(
                    HEADER + ",Sector\n" + ROW + "," + sector, self.rows,
                    self.market, "test-only", NOW, sectors,
                )
                self.assertEqual(snapshot["records"][0].get("sector_pe"), expected)
                self.assertEqual(summary["sector_pe"], int(expected is not None))
        with self.assertRaisesRegex(ValueError, "duplicate sector"):
            sector_valuations("Name,P/E\nTechnology,24.5\ntechnology,24.6")

    def test_zero_match_summary_distinguishes_empty_export_and_price_exclusions(self):
        mismatched_row = ROW.replace("345.67", "300")
        for market, csv_text, returned, reason in [
            (self.market, HEADER, 0, None),
            (self.market, HEADER + "\n" + mismatched_row, 1, "price_mismatch"),
            (self.market, HEADER + "\n" + ROW.replace("345.67", "-"), 1, "missing_finviz_price"),
            ({**self.market, "records": []}, HEADER + "\n" + ROW, 1, "missing_independent_close"),
        ]:
            with self.subTest(reason=reason):
                with self.assertRaises(NoVerifiedRows) as caught:
                    make_snapshot(csv_text, self.rows, market, "test-only", NOW)
                summary = caught.exception.summary
                self.assertEqual(summary["returned"], returned)
                self.assertEqual(summary["unreturned"], 1 - returned)
                self.assertEqual(summary["matched"], 0)
                self.assertEqual(summary["returned_fields"]["forward_pe"], returned)
                self.assertEqual(summary["fields"]["forward_pe"], 0)
                self.assertEqual(sum(summary["excluded"].values()), returned)
                if reason:
                    self.assertEqual(summary["excluded"][reason], 1)

    def test_finviz_nasd_alias_still_requires_sec_and_price_validation(self):
        nasd_row = ROW.replace("NASDAQ", " nasd ")
        snapshot, summary = self.collect(HEADER + "\n" + nasd_row)
        self.assertEqual(snapshot["records"][0]["exchange"], "NASDAQ")
        self.assertEqual(summary["exchange_labels"], {"NASD": 1})
        with self.assertRaises(NoVerifiedRows) as caught:
            self.collect(HEADER + "\n" + nasd_row.replace("345.67", "300"))
        self.assertEqual(caught.exception.summary["excluded"]["price_mismatch"], 1)
        self.rows[0]["result"]["sec_evidence"]["exchange"] = "NYSE"
        with self.assertRaises(NoVerifiedRows) as caught:
            self.collect(HEADER + "\n" + nasd_row)
        self.assertEqual(caught.exception.summary["excluded"]["identity"], 1)

    def test_reports_only_known_exchange_labels(self):
        for label, expected in [("NYSE", "NYSE"), ("unrecognized label", "other"), ("", "missing")]:
            with self.subTest(label=label), self.assertRaises(NoVerifiedRows) as caught:
                self.collect(HEADER + "\n" + ROW.replace("NASDAQ", label))
            self.assertEqual(caught.exception.summary["exchange_labels"], {expected: 1})
            self.assertEqual(caught.exception.summary["excluded"]["exchange"], 1)

    def test_rejects_login_page_duplicate_ticker_and_unmatched_prices(self):
        for text, message in [
            ("<html>Log in</html>", "expected CSV"),
            (HEADER + "\n" + ROW + "\n" + ROW, "duplicate"),
            (HEADER + "\n" + ROW.replace("345.67", "300"), "No Finviz rows"),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.collect(text)

    def test_declines_other_listings_and_stale_dates(self):
        with self.assertRaisesRegex(ValueError, "No Finviz rows"):
            self.collect(HEADER + "\n" + ROW.replace("NASDAQ", "NYSE"))
        self.market["as_of"] = "2026-12-15"
        with self.assertRaisesRegex(ValueError, "stale"):
            self.collect(HEADER + "\n" + ROW)
