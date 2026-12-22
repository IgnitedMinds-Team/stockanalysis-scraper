import datetime as dt
import unittest
from ppa_amc_disclosure_discovery import candidates, discover, SYMBOLS, bse_rows, issuer_candidates

class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.end = dt.date(2026, 12, 22)
        self.start = self.end - dt.timedelta(days=120)
        self.row = {"symbol":"SBIFUNDS","desc":"Investor Presentation","an_dt":"23-Oct-2026 17:45:00",
                    "attchmntFile":"https://nsearchives.nseindia.com/corporate/SBI.pdf"}
    def test_exact_identity_date_host_and_subject(self):
        rows = [self.row, self.row, *[{**self.row, **patch} for patch in (
            {"symbol":"SBIFUNDS-ETF"}, {"desc":"Trading window closure"}, {"an_dt":"23-Dec-2026"},
            {"an_dt":"23-Feb-2026"}, {"attchmntFile":"https://evil.example/SBI.pdf"},
            {"attchmntFile":"https://nsearchives.nseindia.com@evil.example/SBI.pdf"},
            {"attchmntFile":"http://nsearchives.nseindia.com/SBI.pdf"})]]
        result = candidates(rows, "SBIFUNDS", self.start, self.end)
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0]["reviewed"])
        self.assertNotIn("metric", result[0])
    def test_schema_or_source_failure_does_not_create_evidence(self):
        def get(symbol, *_):
            if symbol == "SBIFUNDS":
                return [self.row]
            if symbol == "HDFCAMC":
                raise OSError("timeout")
            return {"error": "invalid schema"}
        report = discover(self.end, get, lambda _: None)
        self.assertEqual(len(report["issuers"]), len(SYMBOLS))
        self.assertEqual(len(report["candidates"]), 1)
        self.assertEqual(report["issuers"]["HDFCAMC"]["status"], "unavailable")
        self.assertEqual(report["issuers"]["ICICIAMC"]["status"], "unavailable")

    def test_bse_fallback_uses_exact_exchange_code_and_file(self):
        row = {"SCRIP_CD":544829,"NEWSSUB":"Investor Presentation","NEWS_DT":"2026-10-23T12:00:00","ATTACHMENTNAME":"a.pdf"}
        data = {"Table":[row,{**row,"SCRIP_CD":123},{**row,"ATTACHMENTNAME":"../bad.pdf"}]}
        self.assertEqual(len(bse_rows(data,"SBIFUNDS")),1)
        def fail(*_):
            raise ValueError("invalid NSE JSON")
        def alternate(symbol,*_):
            return bse_rows(data,symbol)
        report = discover(self.end,fail,lambda _:None,alternate)
        self.assertEqual(report["issuers"]["SBIFUNDS"]["source"],"BSE")
        self.assertFalse(report["candidates"][0]["reviewed"])

    def test_issuer_index_never_invents_publication_date(self):
        html = '<a href="/blob/investor-relations/IR_Documents/Q2-FY27.pdf">Investor Presentation</a><a href="https://other.invalid/bad.pdf">Financial Results</a>'
        rows = issuer_candidates(html, "ICICIAMC", self.end)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["publishedDate"])
        self.assertFalse(rows[0]["reviewed"])
        self.assertNotIn("metric", rows[0])
        def fail(*_):
            raise ValueError("blocked")
        report = discover(self.end, fail, lambda _:None, fail, lambda symbol, _: rows if symbol=="ICICIAMC" else [])
        self.assertEqual(report["issuers"]["ICICIAMC"]["status"],"review_required")
        self.assertEqual(report["issuers"]["SBIFUNDS"]["status"],"unavailable")

if __name__ == "__main__":
    unittest.main()
