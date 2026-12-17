import datetime
import unittest
from financial_source_policy import financial_source_quality, financial_periods

TODAY=datetime.date(2026,12,17)

def statements(annual, quarterly, labels=("Sales +","Net Profit +","EPS in Rs")):
    return [{"id":"profit-loss","headers":["",*annual,"TTM"],"rows":[[label,*([1]*len(annual)),1] for label in labels]},
            {"id":"quarters","headers":["",*quarterly],"rows":[["Sales +",*([1]*len(quarterly))]]}]

class FinancialSourcePolicyTests(unittest.TestCase):
    def test_telogica_reporting_periods(self):
        stale=statements(["Mar 2019","Mar 2020"],["Sep 2020","Dec 2020"])
        current=statements(["Mar 2025","Mar 2026"],["Jun 2026","Sep 2026"])
        self.assertEqual(financial_source_quality(stale,TODAY)[:3],(0,0,1))
        self.assertEqual(financial_source_quality(current,TODAY)[:3],(1,1,1))
        self.assertGreater(financial_source_quality(current,TODAY),financial_source_quality(stale,TODAY))
    def test_incomplete_standalone(self):
        incomplete=statements(["Mar 2026"],["Sep 2026"],("Sales +","Net Profit +"))
        self.assertEqual(financial_source_quality(incomplete,TODAY)[:3],(0,1,0))
    def test_current_quarter_does_not_rescue_ancient_annual(self):
        self.assertEqual(financial_source_quality(statements(["Mar 2020"],["Sep 2026"]),TODAY)[0],0)
    def test_future_and_undated_periods_ignored(self):
        self.assertEqual(financial_periods({"headers":["","Mar 2027","TTM","Feb 2024"]},TODAY),[datetime.date(2024,2,29)])
    def test_missing_tables(self):
        self.assertEqual(financial_source_quality([],TODAY)[:3],(0,0,0))
if __name__=="__main__":
    unittest.main()
