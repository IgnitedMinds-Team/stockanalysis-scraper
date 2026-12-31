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
    def test_retry_uses_only_failed_and_preserves_prior_observation(self):
        roster=[{"ticker":"IBM","identity":{"exchange":"NYSE","cik":51143}},{"ticker":"IONQ","identity":{"exchange":"NYSE","cik":1824920}},{"ticker":"QNT","identity":None}]
        first,_=self.run_collect(roster,"IBM,NYSE,200,20,19,10000,10,Technology\n")
        batches=[]
        def load(batch,token):
            batches.append(batch)
            return HEADER+"IONQ,NYSE,40,20,19,100,2,Technology\n"
        progress=[]
        result=collect(roster,"test","approved","quantum-computing","22222222-2222-4222-8222-222222222222",progress.append,load=load,groups={},prior=first,retry_from=first["request_id"])
        self.assertEqual(batches,[["IONQ","QNT"]])
        self.assertEqual(result["records"][0],{**first["records"][0],"collected_at":first["collected_at"]})
        self.assertEqual(result["failed_tickers"],["QNT"])
        self.assertEqual((progress[-1]["processed"],progress[-1]["updated"],progress[-1]["failed"]),(3,2,1))
        with self.assertRaises(ValueError):
            collect(roster,"test","approved","quantum-computing","22222222-2222-4222-8222-222222222222",progress.append,load=load,groups={},prior=first,retry_from="wrong")
    def test_nyse_american_is_not_nyse(self):
        roster=[{"ticker":"QNC","identity":{"exchange":"NYSE AMERICAN","cik":2106613}}]
        result,_=self.run_collect(roster,"QNC,AMEX,1.3,0,0,100,0,Technology\n")
        self.assertEqual(result["records"][0]["exchange"],"NYSE AMERICAN")
        with self.assertRaises(ValueError): self.run_collect(roster,"QNC,NYSE,1.3,0,0,100,0,Technology\n")
if __name__=="__main__": unittest.main()

