import unittest
from theme_finviz_refresh import collect
HEADER="Ticker,Exchange,Price,P/E,Forward P/E,Market Cap,EPS (ttm),Sector\n"
class TestThemeRefresh(unittest.TestCase):
    def run_collect(self,roster,payload):
        progress=[]
        result=collect(roster,"test","approved","quantum-computing","11111111-1111-4111-8111-111111111111",progress.append,load=lambda *_: HEADER+payload,groups={"technology":25})
        return result,progress
    def test_partial_and_progress(self):
        roster=[{"ticker":"IBM","identity":{"exchange":"NYSE","cik":51143}},{"ticker":"IONQ","identity":{"exchange":"NYSE","cik":1824920}},{"ticker":"QNT","identity":None}]
        result,progress=self.run_collect(roster,"IBM,NYSE,200,20,19,10000,10,Technology\nQNT,NASD,10,10,8,100,1,Technology\n")
        self.assertEqual(result["records"][0]["market_cap"],10_000_000_000)
        self.assertEqual(result["records"][0]["sector_pe"],25)
        self.assertEqual(set(result["failed_tickers"]),{"IONQ","QNT"})
        self.assertEqual((progress[-1]["processed"],progress[-1]["updated"],progress[-1]["failed"]),(3,1,2))
    def test_exchange_mismatch_and_duplicates(self):
        roster=[{"ticker":"IBM","identity":{"exchange":"NYSE","cik":51143}}]
        with self.assertRaises(ValueError): self.run_collect(roster,"IBM,NASD,200,20,19,10000,10,Technology\n")
        with self.assertRaises(ValueError): self.run_collect(roster,"IBM,NYSE,200,20,19,10000,10,Technology\nIBM,NYSE,200,20,19,10000,10,Technology\n")
    def test_missing_data_does_not_publish(self):
        with self.assertRaises(ValueError): self.run_collect([{"ticker":"IBM","identity":None}],"")
if __name__=="__main__": unittest.main()
