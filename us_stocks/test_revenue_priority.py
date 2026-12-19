import unittest
from edgar import annual_facts

class RevenuePriorityTest(unittest.TestCase):
    def test_broad_revenue_precedes_contract_component(self):
        def fact(value):
            return {"units":{"USD":[{"val":value,"start":"2024-01-01","end":"2024-12-31","filed":"2025-02-20","form":"10-K","fp":"FY","accn":"0000000001-25-000001"}]}}
        body={"facts":{"us-gaap":{"Revenues":fact(3000),"RevenueFromContractWithCustomerExcludingAssessedTax":fact(129)}}}
        self.assertEqual(annual_facts(body)["2024-12-31"]["Total Revenue"]["value"],3000)
