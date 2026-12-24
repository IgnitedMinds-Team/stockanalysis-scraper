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
if __name__=='__main__':unittest.main()
