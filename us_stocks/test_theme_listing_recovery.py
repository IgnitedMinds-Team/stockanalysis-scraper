import unittest
from datetime import datetime,timezone
from theme_listing_recovery import collect, qnc_directory_match

class Agent:
    def __init__(self,exchange):self.exchange=exchange
    def get(self,url):
        if "submissions" in url:return {"cik":"2106613","tickers":["QNC"],"exchanges":[self.exchange],"filings":{"recent":{}}}
        return {"cik":2106613,"facts":{}}

class TestListingRecovery(unittest.TestCase):
    def test_exact_venue_and_conflict(self):
        registry={"QNC":{"cik":2106613,"exchange":"NYSE AMERICAN"}}
        updated=collect(registry,"quantum-computing",Agent("NYSE American"))
        self.assertEqual(updated["records"][0]["status"],"verified")
        self.assertEqual(updated["records"][0]["evidence"]["cik"],2106613)
        self.assertEqual(collect(registry,"quantum-computing",Agent("NYSE"),directory=lambda:False)["records"][0]["status"],"conflict")
        self.assertEqual(collect(registry,"quantum-computing",None)["records"][0]["status"],"reviewed")
        self.assertNotIn("evidence",collect(registry,"quantum-computing",None)["records"][0])

    def test_generic_nyse_resolved_only_by_reviewed_venue(self):
        registry={"QNC":{"cik":2106613,"exchange":"NYSE AMERICAN"}}
        result=collect(registry,"quantum-computing",Agent("NYSE"),directory=lambda:True)["records"][0]
        self.assertEqual(result["status"],"verified")
        self.assertEqual(result["venue_resolution"],"nasdaq_trader_nyse_american")
        self.assertEqual(collect(registry,"quantum-computing",Agent("NASDAQ"),directory=lambda:True)["records"][0]["status"],"conflict")
        header="ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\n"
        data="QNC|Quantum eMotion Corp. Common Shares|A|QNC|N|100|N|QNC\nFile Creation Time: 1231202621:00|||||||\n"
        self.assertTrue(qnc_directory_match(header+data))
        self.assertFalse(qnc_directory_match(header+data.replace("|A|","|N|")))
