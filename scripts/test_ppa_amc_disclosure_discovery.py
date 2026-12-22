import datetime as dt
import unittest
from ppa_amc_disclosure_discovery import candidates, discover, SYMBOLS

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

if __name__ == "__main__":
    unittest.main()
