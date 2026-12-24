import unittest
from datetime import date
from nasdaq100_consensus import collect
class TestConsensus(unittest.TestCase):
    def setUp(self):
        self.records=[{'identity':{'ticker':f'T{i:02}','exchange':'NASDAQ'},'result':{'sec_evidence':{'status':'ok','ticker':f'T{i:02}','exchange':'NASDAQ','cik':i+1}}} for i in range(93)]
    def query(self,s,sql):
        if 'MAX(' in sql:return [{'latest':'2026-12-20'}]
        return [{'date':'2026-12-20','act_symbol':r['identity']['ticker'],'period':'Next Year','period_end_date':'2027-12-31','consensus':'2.00','count':'3','low':'1.00','high':'3.00'} for r in self.records if "'"+r['identity']['ticker']+"'" in sql]
    def test_collection(self):
        x=collect(None,self.records,date(2026,12,24),self.query);self.assertEqual(len(x['records']),93);self.assertEqual(x['records'][0]['periods']['Next Year']['eps'],2)
    def test_partial_refused(self):
        def partial(s,q):return self.query(s,q) if 'MAX(' in q else []
        with self.assertRaises(ValueError):collect(None,self.records,date(2026,12,24),partial)
if __name__=='__main__':unittest.main()
