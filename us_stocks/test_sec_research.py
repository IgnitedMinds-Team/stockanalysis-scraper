import unittest
from sec_research import parse_document,filings
from datetime import date
class Research(unittest.TestCase):
    def setUp(self):
        self.f={"form":"DEF 14A","filed":"2026-03-01","source":"https://www.sec.gov/Archives/edgar/data/1/000000000126000001/proxy.htm"}
    def test_explicit_aggregate_only(self):
        html="<table><tr><td>All directors and executive officers as a group (12 people)</td><td>1000</td><td>3.5%</td></tr><tr><td>Largest institutional holder</td><td>5%</td></tr></table>"
        o,_=parse_document(html,self.f,True)
        self.assertEqual(o["insider_holding"]["value"],3.5)
        self.assertNotIn("institutional_holding",o)
        self.assertEqual(parse_document(html,self.f,False)[0],{})
    def test_ambiguous_and_inequality_withheld(self):
        for value in ["&lt;1%","1% 2%","approximately 2%"]:
            html=f"<tr><td>All directors and executive officers as a group</td><td>{value}</td></tr>"
            self.assertEqual(parse_document(html,self.f,True)[0],{})
    def test_filing_excerpts_not_assessments(self):
        f={**self.f,"form":"10-K"}
        _,e=parse_document("<p>Our order backlog at fiscal year-end was $400 million and remains subject to cancellation and other risks.</p>",f,True)
        self.assertIn("order_book",e)
        self.assertNotIn("kind",e["order_book"][0])
    def test_filing_date_and_source(self):
        sub={"filings":{"recent":{"form":["DEF 14A","10-K"],"filingDate":["2026-01-01","2027-01-01"],"accessionNumber":["0000000001-26-000001","0000000001-27-000001"],"primaryDocument":["proxy.htm","annual.htm"]}}}
        x=filings(sub,1,date(2026,12,19))
        self.assertEqual(len(x),1)
        self.assertTrue(x[0]["source"].endswith("/proxy.htm"))
