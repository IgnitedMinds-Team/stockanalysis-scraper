import unittest
from edgar import native_financial_evidence, annual_facts

class NativeCurrencyTest(unittest.TestCase):
    def test_eur_is_not_usd(self):
        fact={"val":123,"start":"2024-01-01","end":"2024-12-31","filed":"2025-03-01","form":"20-F","fp":"FY","accn":"0000000001-25-000001"}
        body={"facts":{"ifrs-full":{"Revenue":{"units":{"EUR":[fact]}}}}}
        self.assertEqual(annual_facts(body),{})
        self.assertEqual(native_financial_evidence(body)["EUR"]["annual"]["2024-12-31"]["Total Revenue"]["unit"],"EUR")

    def test_accounting_transition(self):
        def fact(year,value):
            return {"val":value,"start":f"{year}-01-01","end":f"{year}-12-31","filed":f"{year+1}-03-01","form":"20-F","fp":"FY","accn":"0000000001-25-000001"}
        def tag(year,value): return {"units":{"JPY":[fact(year,value)]}}
        body={"facts":{"us-gaap":{"Revenues":tag(2020,100),"NetIncomeLoss":tag(2020,10)},"ifrs-full":{"Revenue":tag(2024,200),"ProfitLossAttributableToOwnersOfParent":tag(2024,20)}}}
        result=native_financial_evidence(body)["JPY"]
        self.assertEqual(result["taxonomy"],"ifrs-full")
        self.assertEqual(list(result["annual"]),["2024-12-31"])
