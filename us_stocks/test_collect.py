import io, unittest
import openpyxl
from collect import universe, clean

class TestUniverse(unittest.TestCase):
    def test_duplicates_and_exchange(self):
        w=openpyxl.Workbook()
        s=w.active;s.title="NASDAQ"
        s.append(["INFORMATION TECHNOLOGY — 2 stocks"])
        header=["Ticker","Company Name","Currency","Country","Exchange"]
        s.append(header);s.append(["AAPL","APPLE INC","USD","US","NASDAQ"])
        s.append(["AAPL","APPLE INC","USD","US","NASDAQ"])
        s.append(["FINANCIALS — 1 stocks",None,None,None,None])
        s.append(header);s.append(["IBM","IBM","USD","US","NASDAQ"])
        t=w.create_sheet("NYSE");t.append(["INFORMATION TECHNOLOGY — 1 stocks"])
        t.append(header);t.append(["IBM","IBM","USD","US","NYSEFLOOR"])
        b=io.BytesIO();w.save(b)
        rows=universe(b.getvalue(),"All")
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[0]["sector"],"INFORMATION TECHNOLOGY")
        self.assertEqual(rows[1]["sector"],"FINANCIALS")
        self.assertFalse(rows[0]["cross_exchange_conflict"])
        self.assertTrue(rows[1]["cross_exchange_conflict"])
        nyse=universe(b.getvalue(),"NYSE")
        self.assertEqual(len(nyse),1)
        self.assertEqual(nyse[0]["exchange"],"NYSE")
        self.assertTrue(nyse[0]["cross_exchange_conflict"])
    def test_nonfinite(self):
        self.assertIsNone(clean(float("nan")))
