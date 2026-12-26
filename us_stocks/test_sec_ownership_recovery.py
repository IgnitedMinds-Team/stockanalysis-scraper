import unittest
from sec_research import parse_document
FILING={'form':'DEF 14A','filed':'2026-04-15','source':'https://www.sec.gov/Archives/edgar/data/1/000000000126000001/proxy.htm'}
class TestOwnershipRecovery(unittest.TestCase):
 def test_bound_and_label(self):
  html='<table><tr><td>All current directors and executive officers as a group (15 persons)</td><td>1,234</td><td>&lt; 1%</td></tr></table>'
  o,_=parse_document(html,FILING,True)
  self.assertEqual(o['insider_holding']['upper'],1)
  self.assertIsNone(o['insider_holding']['value'])
 def test_ambiguity(self):
  html='<table><tr><td>All directors and executive officers as a group</td><td>1%</td><td>5%</td></tr></table>'
  self.assertEqual(parse_document(html,FILING,True)[0],{})
  self.assertEqual(parse_document(html,FILING,False)[0],{})
 def test_exact(self):
  html='<table><tr><td>All directors and named executive officers as a group (12 people)</td><td>100</td><td>4.5%</td></tr></table>'
  self.assertEqual(parse_document(html,FILING,True)[0]['insider_holding']['value'],4.5)
 def test_explicit_footnote_with_percent_of_class_header(self):
  html='<table><tr><th>Holder</th><th>Shares</th><th>Percent of class</th></tr><tr><td>All directors and executive officers as a group</td><td>100</td><td>*</td></tr></table><p>* Less than 1%.</p>'
  self.assertEqual(parse_document(html,FILING,True)[0]['insider_holding']['upper'],1)
  self.assertEqual(parse_document(html.replace('Percent of class','Voting power'),FILING,True)[0],{})
  self.assertEqual(parse_document(html+'<p>* Less than 5%.</p>',FILING,True)[0],{})
 def test_annual_aligned_percent_column(self):
  f={**FILING,"form":"10-K"}
  html='<table><tr><th>Holder</th><th>Shares</th><th>Percent of class</th></tr><tr><td>All directors and executive officers as a group</td><td>100</td><td>4.5</td></tr></table>'
  self.assertEqual(parse_document(html,f,True)[0]["insider_holding"]["value"],4.5)
  self.assertEqual(parse_document(html.replace("Percent of class","Voting power"),f,True)[0],{})
  self.assertEqual(parse_document(html,f,False)[0],{})
 def test_business_description_stays_factual(self):
  f={**FILING,"form":"10-K"}
  _,q=parse_document("<p>Item 1. Business</p><p>We develop and manufacture industrial components for customers in multiple geographic regions.</p>",f,True)
  self.assertIn("description",q);self.assertNotIn("kind",q["description"][0])
if __name__=='__main__':unittest.main()
