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
    def test_explicit_inequality_preserved_as_bound(self):
        html="<tr><td>All directors and executive officers as a group</td><td>&lt;1%</td></tr>"
        o,_=parse_document(html,self.f,True)
        self.assertIsNone(o["insider_holding"]["value"])
        self.assertEqual(o["insider_holding"]["bound"],"lt")
        self.assertEqual(o["insider_holding"]["upper"],1)
    def test_ambiguous_ownership_withheld(self):
        for value in ["1% 2%","approximately 2%"]:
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

    def test_aggregate_statements_and_split_cells(self):
        doc="""<div>Institutional investors held 61.2% of our outstanding common shares.</div>
        <tr><td></td><td>All executive officers and directors (10 persons) as a group</td><td>2.8</td><td>%</td></tr>"""
        o,_=parse_document(doc,self.f,True)
        self.assertEqual(o["institutional_holding"]["value"],61.2)
        self.assertEqual(o["insider_holding"]["value"],2.8)
        for text in ["Vanguard owned 10% of our outstanding common stock.",
                     "Institutional holders owned 65% of the float.",
                     "Institutional investors held approximately 60% of our outstanding common shares."]:
            self.assertFalse(parse_document("<div>"+text+"</div>",self.f,True)[0])

    def test_inline_div_and_recent_event_are_review_only(self):
        doc="<div>The company announced a <span>capital spending</span> program and discussed market sentiment in the fourth quarter.</div>"
        _,items=parse_document(doc,{**self.f,"form":"10-Q"},True)
        self.assertEqual(set(items),{"investments","news","sentiment"})
        self.assertNotIn("verified",items["sentiment"][0])
    def test_explicit_annual_statement_and_date(self):
        annual={**self.f,"form":"10-K"}
        doc="<p>As of February 12, 2026, institutional investors held 63.2% of our outstanding common shares.</p>"
        o,_=parse_document(doc,annual,True)
        self.assertEqual(o["institutional_holding"]["ownership_as_of"],"2026-02-12")
        self.assertEqual(o["institutional_holding"]["value"],63.2)
        self.assertFalse(parse_document(doc,annual,False)[0])
        self.assertFalse(parse_document(doc.replace("February 12","April 12"),annual,True)[0])
        self.assertFalse(parse_document("<tr><td>All institutional investors</td><td>40%</td></tr>",annual,True)[0])
