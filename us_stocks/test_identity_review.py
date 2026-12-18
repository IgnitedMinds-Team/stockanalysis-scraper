import unittest
from identity_review import directory,classify

class DirectoryTests(unittest.TestCase):
    def test_directory(self):
        nas=directory("Symbol|Security Name|Test Issue|ETF\nAAA|Example|N|N\nETF|Fund|N|Y\nTEST|Test|Y|N\n","NASDAQ")
        ny=directory("ACT Symbol|Security Name|Exchange|ETF|Test Issue\nBBB|Example|N|N|N\nCCC|Other|P|N|N\n","NYSE")
        d={"NASDAQ":nas,"NYSE":ny}
        self.assertEqual(classify("AAA","NASDAQ",d),"listed_non_etf")
        self.assertEqual(classify("ETF","NASDAQ",d),"listed_etf")
        self.assertEqual(classify("BBB","NASDAQ",d),"other_exchange_directory")
        self.assertEqual(classify("CCC","NYSE",d),"absent_from_directory")
        self.assertNotIn("TEST",nas)
