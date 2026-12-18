import unittest
from edgar import annual_facts
class IFRSCoverage(unittest.TestCase):
    def test_usd_ifrs(self):
        fact=dict(start="2023-01-01",end="2023-12-31",filed="2024-03-01",form="40-F",fp="FY",val=123,accn="0000000001-24-000001")
        body={"facts":{"ifrs-full":{"Revenue":{"units":{"USD":[fact],"EUR":[dict(fact,val=999)]}}}}}
        self.assertEqual(annual_facts(body)["2023-12-31"]["Total Revenue"]["value"],123)
        self.assertEqual(annual_facts(body)["2023-12-31"]["Total Revenue"]["unit"],"USD")
    def test_non_usd_not_mislabeled(self):
        body={"facts":{"ifrs-full":{"Revenue":{"units":{"EUR":[{}]}}}}}
        self.assertEqual(annual_facts(body),{})
