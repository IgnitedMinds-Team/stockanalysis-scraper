import unittest
from edgar import period_facts

class InterestEvidence(unittest.TestCase):
    def test_alternative_interest_tag(self):
        fact=dict(start="2024-01-01",end="2024-12-31",filed="2025-02-01",form="10-K",fp="FY",accn="0000000001-25-000001",val=25)
        body={"facts":{"us-gaap":{"InterestAndDebtExpense":{"units":{"USD":[fact]}}}}}
        self.assertIn("Interest Expense",period_facts(body)["2024-12-31"])
