import unittest
from datetime import date
from cover_shares import cover_shares

class CoverSharesTests(unittest.TestCase):
    def test_exact_single_issuer_non_dimensional_share_fact(self):
        filing={"form":"10-Q","filed":"2026-11-03","source":"https://www.sec.gov/Archives/edgar/data/123/000000012326000001/report.htm"}
        html='<xbrli:context id="c"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000123</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2026-10-25</xbrli:instant></xbrli:period></xbrli:context><xbrli:unit id="u"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit><ix:nonFraction name="dei:EntityCommonStockSharesOutstanding" contextRef="c" unitRef="u" scale="3" format="ixt:num-dot-decimal">1,234</ix:nonFraction>'
        now=date(2026,12,20)
        self.assertEqual(cover_shares(html,filing,123,now)["value"],1234000)
        self.assertIsNone(cover_shares(html.replace("0000000123</","0000000124</"),filing,123,now))
        self.assertIsNone(cover_shares(html.replace("</xbrli:entity>","<xbrli:segment></xbrli:segment></xbrli:entity>"),filing,123,now))
        self.assertIsNone(cover_shares(html.replace("xbrli:shares","iso4217:USD"),filing,123,now))
        self.assertIsNone(cover_shares(html,filing,123,date(2027,7,1)))
        self.assertIsNone(cover_shares(html+html[html.index("<ix:nonFraction"):].replace("1,234","5,678"),filing,123,now))
