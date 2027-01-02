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

from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import json
from nasdaq100_finviz_history import main
from nasdaq100_finviz_elite import make_snapshot, NoVerifiedRows
from nasdaq100_market import collect_target_market
from datetime import date

class RecoveryTest(unittest.TestCase):
    def test_chart_only_depositary_share_exact_listing_and_close(self):
        records = [{"identity":{"ticker":"PDD"},"result":{"sec_evidence":{"status":"ok","ticker":"PDD","exchange":"NASDAQ","cik":"1737806"}}}]
        market = {"version":2,"split_checked":True,"as_of":"2026-12-24","records":[{"ticker":"PDD","exchange":"NASDAQ","as_of":"2026-12-24","close":104,"security_name":"PDD Holdings - American Depositary Shares"}]}
        csv = "Ticker,Exchange,Price,P/E,Forward P/E\nPDD,NASD,104,10,9\n"
        with self.assertRaises(NoVerifiedRows):
            make_snapshot(csv,records,market,"approved",NOW)
        snap,_ = make_snapshot(csv,records,market,"approved",NOW,history_security_types=True)
        self.assertEqual(snap["records"][0]["ticker"],"PDD")
        with self.assertRaises(NoVerifiedRows):
            make_snapshot(csv.replace("104","105"),records,market,"approved",NOW,history_security_types=True)
        with self.assertRaises(NoVerifiedRows):
            make_snapshot(csv.replace("NASD","NYSE"),records,market,"approved",NOW,history_security_types=True)
        market["records"][0]["security_name"]="PDD Depositary Shares Preferred"
        with self.assertRaises(NoVerifiedRows):
            make_snapshot(csv,records,market,"approved",NOW,history_security_types=True)

    def test_history_collection_fails_before_download_if_independent_close_is_stale(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); approved=root/"approved.json";approved.write_text(json.dumps(["AAPL"]))
            with patch.dict("os.environ",{"US_FINVIZ_PERMISSION_REF":"approved","FINVIZ_API_TOKEN":"fixture"}), patch("nasdaq100_finviz_history.roster",return_value=[]), patch("nasdaq100_finviz_history.collect_target_market",return_value={"as_of":"2026-12-24"}) as independent, patch("nasdaq100_finviz_history.fetch") as download:
                with self.assertRaisesRegex(ValueError,"expected completed session"):
                    main(root,approved,root/"out","2026-12-31")
                self.assertEqual(independent.call_args.kwargs["today"],date(2027,1,1))
                self.assertFalse(independent.call_args.kwargs["require_complete"])
                download.assert_not_called()

    def test_partial_chart_quote_mode_does_not_weaken_financial_coverage_requirement(self):
        tickers=["T"+str(i) for i in range(93)]
        def query(_,sql):
            if "date AS latest" in sql:return [{"latest":"2026-12-31"}]
            if "FROM ohlcv o JOIN" in sql:
                return [{"act_symbol":t,"security_name":"Example - Common Stock","listing_exchange":"NASDAQ","is_etf":"0","is_test_issue":"0","last_seen":"2026-12-31","date":"2026-12-31","close":"100","volume":"123"} for t in tickers[1:] if "'"+t+"'" in sql]
            if "COUNT(*) AS n" in sql and "GROUP BY" not in sql:return [{"n":0}]
            return []
        with self.assertRaisesRegex(ValueError,"Incomplete 93"):
            collect_target_market(None,tickers,date(2027,1,1),query)
        self.assertEqual(len(collect_target_market(None,tickers,date(2027,1,1),query,require_complete=False)["records"]),92)
