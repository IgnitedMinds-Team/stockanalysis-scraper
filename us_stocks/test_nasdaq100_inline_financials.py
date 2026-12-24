import unittest
from nasdaq100_inline_financials import extract_annual,merge_missing_annual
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
if __name__=='__main__':unittest.main()
