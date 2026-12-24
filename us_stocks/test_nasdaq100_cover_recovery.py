import unittest
from nasdaq100_cover_recovery import extract_cover_shares
F={'filed':'2026-11-01','source':'https://www.sec.gov/Archives/edgar/data/1/000000000126000001/file.htm'}
HTML='<xbrli:context id="c"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2026-10-25</xbrli:instant></xbrli:period></xbrli:context><xbrli:unit id="u"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit><ix:nonNumeric name="dei:TradingSymbol">TEST</ix:nonNumeric><ix:nonNumeric name="dei:Security12bTitle">Common stock</ix:nonNumeric><ix:nonNumeric name="dei:SecurityExchangeName">NASDAQ</ix:nonNumeric><ix:nonFraction name="dei:EntityCommonStockSharesOutstanding" contextRef="c" unitRef="u" scale="3">1,234</ix:nonFraction>'
class TestCover(unittest.TestCase):
 def test_fact(self):self.assertEqual(extract_cover_shares(HTML,1,'TEST',F)['value'],1234000)
 def test_refuse(self):
  for change in [HTML.replace('Common stock','Class A Common stock'),HTML.replace('TEST','OTHER'),HTML.replace('</xbrli:entity>','<xbrli:segment><xbrldi:explicitMember>ClassA</xbrldi:explicitMember></xbrli:segment></xbrli:entity>'),HTML.replace('0000000001','0000000002')]:self.assertIsNone(extract_cover_shares(change,1,'TEST',F))
if __name__=='__main__':unittest.main()
