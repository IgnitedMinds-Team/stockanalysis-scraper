import unittest
from datetime import datetime,timezone
from theme_listing_recovery import collect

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
        self.assertEqual(collect(registry,"quantum-computing",Agent("NYSE"))["records"][0]["status"],"conflict")
        self.assertEqual(collect(registry,"quantum-computing",None)["records"][0]["status"],"reviewed")
        self.assertNotIn("evidence",collect(registry,"quantum-computing",None)["records"][0])
