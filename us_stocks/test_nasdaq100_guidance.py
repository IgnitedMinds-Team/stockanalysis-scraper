import unittest
from datetime import date
from nasdaq100_guidance import extract
TODAY=date(2026,12,24)
class Guidance(unittest.TestCase):
 def test_explicit_range(self):
  r=extract("<p>For fiscal year 2027, we expect GAAP diluted earnings per share in the range of $4.00 to $6.00.</p>",TODAY,True)
  self.assertEqual((r["eps_low"],r["eps_high"],r["basis"],r["fiscal_year"]),(4,6,"GAAP",2027))
 def test_adjusted(self):
  r=extract("<p>We expect full-year 2026 adjusted EPS of $3.50.</p>",TODAY,True)
  self.assertEqual(r["basis"],"Adjusted/non-GAAP")
 def test_false_positives(self):
  for s in ["Fiscal year 2026 GAAP EPS of $5.00 was reported.","We expect fiscal year 2027 quarterly GAAP EPS of $1.00.","We expect fiscal year 2027 GAAP EPS of $-1.00.","We expect fiscal year 2027 GAAP EPS of $0.00.","We expect GAAP EPS of $1.00.","We expect fiscal year 2027 GAAP EPS of $2 and $3. We expect fiscal year 2027 GAAP EPS of $5."]:
   self.assertIsNone(extract("<p>"+s+"</p>",TODAY,True),s)
 def test_ambiguous_currency(self):
  self.assertIsNone(extract("<p>We expect fiscal year 2027 GAAP EPS of $3.00.</p>",TODAY,False))
  self.assertIsNotNone(extract("<p>We expect fiscal year 2027 GAAP EPS of US$3.00.</p>",TODAY,False))
if __name__=="__main__":unittest.main()
