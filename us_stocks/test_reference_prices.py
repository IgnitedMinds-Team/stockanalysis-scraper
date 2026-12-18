import unittest
from datetime import date
from sec_reference_prices import consensus, valid_cusip, index_issuers
from edgar import reference_market_evidence

class ReferenceTests(unittest.TestCase):
    def test_consensus_and_disagreement(self):
        def entry(n,p):return dict(filer=str(n),shares=1000,value=p*1000)
        self.assertEqual(consensus([entry(i,333.02) for i in range(3)])['price'],333.02)
        self.assertIsNone(consensus([entry(1,100),entry(2,100),entry(3,120)]))
        self.assertIsNone(consensus([entry(1,100)]*3))
        self.assertEqual(consensus([entry(i,100) for i in range(4)]+[entry(5,200)])['price'],100)
    def test_identity(self):
        self.assertTrue(valid_cusip('037833100'))
        self.assertFalse(valid_cusip('037833101'))
        self.assertEqual(index_issuers(dict(fields=['cik','name','ticker','exchange'],data=[[320193,'Apple Inc.','AAPL','Nasdaq'],[1,'Multi Inc','A','NYSE'],[1,'Multi Inc','B','NYSE']])),{'APPLE':(320193,'AAPL','NASDAQ')})
    def test_shares_same_date_and_scope(self):
        row=dict(ticker='AAPL',exchange='NASDAQ');sub=dict(cik=320193,tickers=['AAPL'])
        ref=dict(**row,cik=320193,as_of='2025-09-30')
        fact=dict(val=100,end='2025-09-26',filed='2025-10-25',form='10-K',accn='0000320193-25-000001')
        body=dict(facts={'us-gaap':{'CommonStockSharesOutstanding':{'units':{'shares':[fact]}}}})
        idx={'NASDAQ|AAPL':ref}
        self.assertEqual(reference_market_evidence(body,sub,row,idx)['reference_shares']['value'],100)
        sub['tickers'].append('AAPL.B')
        self.assertEqual(reference_market_evidence(body,sub,row,idx),{})
        sub['tickers'].pop();fact['end']='2025-10-01'
        self.assertNotIn('reference_shares',reference_market_evidence(body,sub,row,idx))
