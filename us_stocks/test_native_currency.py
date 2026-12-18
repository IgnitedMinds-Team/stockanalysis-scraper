import unittest
from edgar import native_financial_evidence, annual_facts

class NativeCurrencyTest(unittest.TestCase):
    def test_eur_is_not_usd(self):
        fact={"val":123,"start":"2024-01-01","end":"2024-12-31","filed":"2025-03-01","form":"20-F","fp":"FY","accn":"0000000001-25-000001"}
        body={"facts":{"ifrs-full":{"Revenue":{"units":{"EUR":[fact]}}}}}
        self.assertEqual(annual_facts(body),{})
        self.assertEqual(native_financial_evidence(body)["EUR"]["annual"]["2024-12-31"]["Total Revenue"]["unit"],"EUR")
