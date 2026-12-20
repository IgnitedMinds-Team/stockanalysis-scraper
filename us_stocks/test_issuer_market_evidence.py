import unittest
from edgar import issuer_market_evidence

class IssuerMarketEvidenceTest(unittest.TestCase):
    def test_dated_observations(self):
        x={"val":100,"end":"2024-12-31","filed":"2025-02-20","form":"10-K","accn":"0000000001-25-000001"}
        body={"facts":{"dei":{"EntityCommonStockSharesOutstanding":{"units":{"shares":[x]}},"EntityPublicFloat":{"units":{"USD":[dict(x,val=2000)]}}}}}
        result=issuer_market_evidence(body)
        self.assertEqual(result["shares_outstanding"]["value"],100)
        self.assertEqual(result["public_float"]["value"],2000)
        self.assertNotIn("market_cap",result)
        body["facts"]["dei"]["EntityCommonStockSharesOutstanding"]["units"]["shares"].append(dict(x,val=200))
        self.assertNotIn("shares_outstanding",issuer_market_evidence(body))

    def test_balance_sheet_shares_fallback_and_ambiguity(self):
        x={"val":100,"end":"2024-12-31","filed":"2025-02-20","form":"10-K","accn":"0000000001-25-000001"}
        body={"facts":{"us-gaap":{"CommonStockSharesOutstanding":{"units":{"shares":[x]}}}}}
        self.assertEqual(issuer_market_evidence(body)["shares_outstanding"]["tag"],"CommonStockSharesOutstanding")
        body["facts"]["dei"]={"EntityCommonStockSharesOutstanding":{"units":{"shares":[x,dict(x,val=200)]}}}
        self.assertNotIn("shares_outstanding",issuer_market_evidence(body))
        self.assertTrue(issuer_market_evidence(body)["shares_ambiguous"])

    def test_retains_earlier_observations(self):
        earlier={"val":100,"end":"2026-09-30","filed":"2026-10-25","form":"10-Q","accn":"0000000001-26-000001"}
        later=dict(earlier,val=110,end="2026-11-30",filed="2026-12-01")
        result=issuer_market_evidence({"facts":{"dei":{"EntityCommonStockSharesOutstanding":{"units":{"shares":[earlier,later]}}}}})
        self.assertEqual(result["shares_outstanding"]["value"],110)
        self.assertEqual([x["value"] for x in result["share_observations"]],[110,100])
