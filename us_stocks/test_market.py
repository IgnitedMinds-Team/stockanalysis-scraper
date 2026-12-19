import unittest
from datetime import date
from market import quote, collect_quotes
from unittest.mock import patch
D=date(2026,12,17)
class MarketTests(unittest.TestCase):
    def row(self,symbol='AAPL'):
        return dict(act_symbol=symbol,listing_exchange='NASDAQ',security_name='Apple Inc. Common Stock',close='123.45',volume='100',last_seen='2026-12-12',date='2026-12-17',is_etf='0',is_test_issue='0')
    def test_exact_quote(self):
        self.assertEqual(quote(self.row(),D)['close'],123.45)
        for patch_row in [dict(is_etf='1'),dict(is_test_issue='1'),dict(listing_exchange='NYSE ARCA'),dict(close='NaN'),dict(volume='0'),dict(date='2026-12-16'),dict(last_seen='2025-12-12')]:
            self.assertIsNone(quote({**self.row(),**patch_row},D))
    def test_complete_paginated_quote_snapshot_and_splits(self):
        rows=[self.row(f'T{i:04}') for i in range(1000)]
        with patch('market.query',side_effect=[[{'latest':D.isoformat()}],*([rows[i:i+200] for i in range(0,1000,200)]),[],[{'act_symbol':'T0000','last_split':'2026-01-01'}],[{'n':'1'}]]),patch('market.time.sleep'):
            out=collect_quotes(None,date(2026,12,18))
        self.assertEqual(len(out['records']),1000)
        self.assertTrue(out['split_checked'])
        self.assertEqual(out['records'][0]['last_split'],'2026-01-01')
    def test_stale_session_rejected(self):
        with patch('market.query',return_value=[{'latest':'2026-12-01'}]):
            with self.assertRaises(ValueError):collect_quotes(None,date(2026,12,18))
    def test_bulk_query_failure_reduces_page_size(self):
        rows=[self.row(f'T{i:04}') for i in range(1000)]
        with patch('market.query',side_effect=[[{'latest':D.isoformat()}],ValueError('Market query unsuccessful'),*([rows[i:i+100] for i in range(0,1000,100)]),[],[],[{'n':'0'}]]) as q,patch('market.time.sleep'):
            out=collect_quotes(None,date(2026,12,18))
        self.assertEqual(len(out['records']),1000)
        self.assertTrue(q.call_args_list[1].args[1].endswith('LIMIT 200'))
        self.assertTrue(q.call_args_list[2].args[1].endswith('LIMIT 100'))
