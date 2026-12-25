import unittest
from nasdaq100_inline_financials import extract_annual,extract_quarterly_eps,merge_missing_annual,has_contiguous_quarterly_eps
F={'form':'10-K','filed':'2026-03-01','source':'https://www.sec.gov/Archives/edgar/data/1/000000000126000001/file.htm'}
HTML='<xbrli:context id="d"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context><xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit><xbrli:unit id="eps"><xbrli:divide><xbrli:unitNumerator><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unitNumerator><xbrli:unitDenominator><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unitDenominator></xbrli:divide></xbrli:unit><ix:nonFraction name="us-gaap:NetIncomeLoss" contextRef="d" unitRef="usd" scale="6">25</ix:nonFraction><ix:nonFraction name="us-gaap:EarningsPerShareDiluted" contextRef="d" unitRef="eps" sign="-">1.25</ix:nonFraction>'
class TestAnnualInline(unittest.TestCase):
 def test_extract(self):
  r=extract_annual(HTML,1,F)['2025-12-31']
  self.assertEqual(r['Net Income']['value'],25000000);self.assertEqual(r['Diluted EPS']['value'],-1.25)
 def test_refuse_and_merge(self):
  self.assertEqual(extract_annual(HTML.replace('0000000001','0000000002'),1,F),{})
  self.assertEqual(extract_annual(HTML.replace('</xbrli:entity>','<xbrli:segment/></xbrli:entity>'),1,F),{})
  r=extract_annual(HTML,1,F);annual={'2025-12-31':{'Net Income':{'value':1}}}
  self.assertEqual(merge_missing_annual(annual,r),1);self.assertEqual(annual['2025-12-31']['Net Income']['value'],1)
 def test_direct_quarterly_eps(self):
  q=HTML.replace('2025-01-01','2025-10-01')
  result=extract_quarterly_eps(q,1,F)
  self.assertEqual(result['2025-12-31']['Diluted EPS']['value'],-1.25)
  self.assertNotIn('Net Income',result['2025-12-31'])
  self.assertEqual(extract_quarterly_eps(HTML,1,F),{})
  self.assertEqual(extract_annual(q,1,F),{})
  self.assertEqual(extract_quarterly_eps(q.replace('</xbrli:entity>','<xbrli:segment/></xbrli:entity>'),1,F),{})
  self.assertEqual(extract_quarterly_eps(q.replace('0000000001','0000000002'),1,F),{})
  self.assertEqual(extract_quarterly_eps(q,1,{**F,'form':'8-K'}),{})
 def test_contiguous(self):
  quarters={}
  for start,end in [('2025-01-01','2025-03-31'),('2025-04-01','2025-06-30'),('2025-07-01','2025-09-30'),('2025-10-01','2025-12-31')]:
   quarters.update(extract_quarterly_eps(HTML.replace('2025-01-01',start).replace('2025-12-31',end),1,F))
  self.assertTrue(has_contiguous_quarterly_eps(quarters))
  quarters['2025-12-31']['Diluted EPS']['derivation']='difference'
  self.assertFalse(has_contiguous_quarterly_eps(quarters))
if __name__=='__main__':unittest.main()

