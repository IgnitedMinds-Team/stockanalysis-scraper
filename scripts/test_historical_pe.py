import unittest
from datetime import date,timedelta
from historical_pe import historical_pe_fields, historical_multiple_fields

class HistoricalPETests(unittest.TestCase):
    def setUp(self):
        self.end=date(2026,12,17)
        self.rows=[[(self.end-timedelta(weeks=i)).isoformat(),20+i%3] for i in range(522)]
    def test_complete(self):
        r=historical_pe_fields(self.rows,self.end)
        self.assertEqual(len(r),4)
        self.assertEqual(r["median_pe_10y"]["value"],21)
    def test_short_history(self):
        self.assertEqual(set(historical_pe_fields(self.rows[:262],self.end)),{"median_pe_3y","median_pe_5y"})
    def test_missing_values(self):
        rows=[[d,None if i%2 else v] for i,(d,v) in enumerate(self.rows)]
        self.assertEqual(historical_pe_fields(rows,self.end),{})
    def test_duplicate_and_future(self):
        self.assertEqual(historical_pe_fields(self.rows+[self.rows[0]],self.end),{})
        self.assertEqual(historical_pe_fields(self.rows+[["2026-12-18",20]],self.end),{})
    def test_gap(self):
        self.assertEqual(historical_pe_fields(self.rows[:50]+self.rows[60:],self.end),{})
    def test_invalid_values_not_zero(self):
        rows=[[d,0 if i%10==0 else v] for i,(d,v) in enumerate(self.rows)]
        self.assertEqual(len(historical_pe_fields(rows,self.end)),4)

    def test_alternative_metrics(self):
        for metric,label in [('pb','P/B'),('ev_ebitda','EV/EBITDA'),('ps','P/S')]:
            fields=historical_multiple_fields(self.rows,self.end,metric)
            self.assertEqual(len(fields),4)
            self.assertEqual(fields[f'median_{metric}_10y']['value'],21)
            self.assertEqual(fields[f'median_{metric}_10y']['label'],f'Median {label} 10 years')
            self.assertEqual(fields[f'median_{metric}_10y']['metric'],metric)
            self.assertEqual(len(historical_multiple_fields(self.rows[:262],self.end,metric)),2)
        self.assertEqual(historical_multiple_fields(self.rows,self.end,'unknown'),{})

if __name__=="__main__":
    unittest.main()
