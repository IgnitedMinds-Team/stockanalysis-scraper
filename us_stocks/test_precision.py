import unittest
from precision import annual_proofs, common_ttm, COMMON

def obs(value,end="2025-12-31",start=None,acc="0000000001-26-000001",filed="2026-02-01",form="10-K"):
    return {"val":value,"end":end,"start":start,"filed":filed,"accn":acc,"form":form}
def tax(items):return {k:{"units":{"USD":v}} for k,v in items.items()}
class PrecisionTests(unittest.TestCase):
    def test_complete_debt_same_filing_and_no_missing_components(self):
        items={"StockholdersEquity":[obs(100)],"LongTermDebt":[obs(30)],"ShortTermBorrowings":[obs(10)]}
        proof=annual_proofs(tax(items),"USD",["2025-12-31"])["2025-12-31"]["borrowings"]
        self.assertEqual(sum(f["value"] for f in proof["components"]),40)
        del items["ShortTermBorrowings"]
        self.assertEqual(annual_proofs(tax(items),"USD",["2025-12-31"]),{})
        items["ShortTermBorrowings"]=[obs(10,acc="0000000001-26-000002")]
        self.assertEqual(annual_proofs(tax(items),"USD",["2025-12-31"]),{})
    def test_roce_common_filing_with_prior_balance(self):
        items={"IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest":[obs(20,start="2025-01-01")],"InterestExpense":[obs(5,start="2025-01-01")],"Assets":[obs(200),obs(180,end="2024-12-31")],"LiabilitiesCurrent":[obs(50),obs(40,end="2024-12-31")]}
        self.assertIn("returns",annual_proofs(tax(items),"USD",["2025-12-31"])["2025-12-31"])
        items["LiabilitiesCurrent"][1]["accn"]="0000000001-26-000002"
        self.assertEqual(annual_proofs(tax(items),"USD",["2025-12-31"]),{})
    def test_common_earnings_ytd_same_filing_not_eps(self):
        items={COMMON:[obs(100,start="2025-01-01"),obs(30,end="2026-03-31",start="2026-01-01",filed="2026-05-01",acc="0000000001-26-000002",form="10-Q"),obs(20,end="2025-03-31",start="2025-01-01",filed="2026-05-01",acc="0000000001-26-000002",form="10-Q")]}
        p=common_ttm(tax(items));self.assertEqual(p["annual"]["value"]+p["current_ytd"]["value"]-p["prior_ytd"]["value"],110)
        items[COMMON][2]["accn"]="0000000001-26-000003";self.assertIsNone(common_ttm(tax(items)))


    def test_explicit_noncurrent_debt_with_leases(self):
        items={"StockholdersEquity":[obs(100)],"DebtCurrent":[obs(15)],"LongTermDebtAndFinanceLeaseObligationsNoncurrent":[obs(25)]}
        proof=annual_proofs(tax(items),"USD",["2025-12-31"])["2025-12-31"]["borrowings"]
        self.assertEqual(sum(f["value"] for f in proof["components"]),40)
