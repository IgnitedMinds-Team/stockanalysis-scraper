import contextlib
import io
import unittest
from finnhub_pilot import Client, ENDPOINTS, TICKERS, inspect, run

class Tests(unittest.TestCase):
    def fixture(self,ticker='MSFT'):
        return {
            'profile':('ok',{'ticker':ticker,'exchange':'NASDAQ NMS - GLOBAL MARKET','currency':'USD','marketCapitalization':1000,'shareOutstanding':10}),
            'metrics':('ok',{'symbol':ticker,'metric':{'peTTM':10,'peNormalizedAnnual':12,'forwardPeRatio':8,'pegRatio':1,'totalDebt/totalEquityQuarterly':0,'heldPercentInsiders':False,'roeTTM':25,'exampleUnknownField':1}}),
            'quote':('ok',{'c':100,'t':1780000000}),
            'eps_estimates':('not_entitled',{}),
            'ownership_list':('ok',{'symbol':ticker,'ownership':[{'name':'PRIVATE_FIXTURE_HOLDER','share':123}]})}
    def test_select_known_fields_without_data(self):
        row=inspect('MSFT',self.fixture())
        self.assertTrue(row['profile_identity_matched'])
        self.assertEqual(row['field_candidates']['trailing_pe_candidates'],['peTTM'])
        self.assertEqual(row['field_candidates']['peg_candidates'],['pegRatio'])
        self.assertEqual(row['field_candidates']['debt_equity_candidates'],['totalDebt/totalEquityQuarterly'])
        self.assertEqual(row['field_candidates']['insider_pct_candidates'],[])
        self.assertEqual(row['field_candidates']['institutional_pct_candidates'],[])
        self.assertEqual(row['field_candidates']['shareholder_list_records'],['ownership'])
        self.assertEqual(row['endpoints']['eps_estimates'],'not_entitled')
        self.assertNotIn('exampleUnknownField',str(row))
        self.assertNotIn('123',str(row))
    def test_identity_fail_closed(self):
        row=inspect('NVDA',self.fixture())
        self.assertFalse(row['profile_identity_matched'])
        self.assertTrue(all(not v for v in row['field_candidates'].values()))
    def test_annual_not_trailing(self):
        responses=self.fixture()
        responses['metrics'][1]['metric'].pop('peTTM')
        self.assertEqual(inspect('MSFT',responses)['field_candidates']['trailing_pe_candidates'],[])
    def test_50_requests_and_redacted_summary(self):
        fixture=self.fixture
        class Mock:
            def __init__(self):self.calls=[]
            def get(self,name,ticker):
                self.calls.append((name,ticker));return fixture(ticker)[name]
        client=Mock(); sink=io.StringIO()
        with contextlib.redirect_stdout(sink):run(client)
        self.assertEqual(len(client.calls),len(TICKERS)*len(ENDPOINTS))
        self.assertIn('FINNHUB_PILOT_SUMMARY',sink.getvalue())
        self.assertNotIn('PRIVATE_FIXTURE_HOLDER',sink.getvalue())
    def test_missing_secret(self):
        with self.assertRaises(ValueError):Client('')
    def test_stop_on_unauthorized(self):
        class Mock:
            def get(self,*args):return 'authentication_failed',{}
        with self.assertRaises(RuntimeError):run(Mock())
