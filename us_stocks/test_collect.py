import io, unittest
import openpyxl
from collect import universe, clean

class TestUniverse(unittest.TestCase):
    def test_duplicates_and_exchange(self):
        w=openpyxl.Workbook()
        s=w.active;s.title="NASDAQ"
        s.append(["Symbol","Exchange"]);s.append(["AAPL","NASDAQ"]);s.append(["AAPL","NASDAQ"])
        s.append(["IBM","NYSEFLOOR"])
        t=w.create_sheet("NYSE");t.append(["Symbol","Exchange"]);t.append(["IBM","NYSE"])
        b=io.BytesIO();w.save(b)
        self.assertEqual(len(universe(b.getvalue(),"All")),2)
        self.assertEqual(len(universe(b.getvalue(),"NYSE")),1)
    def test_nonfinite(self):
        self.assertIsNone(clean(float("nan")))
