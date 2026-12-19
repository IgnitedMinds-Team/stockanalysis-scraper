import os
import unittest
from unittest.mock import patch
from full_exchange import collect_exchange

class TestFullExchange(unittest.TestCase):
    def run_fixture(self, exchange, effects, size=2101):
        calls=[]
        def execute():
            calls.append((os.environ['OFFSET'],os.environ['COLLECTION_ID']))
            err=effects[len(calls)-1]
            if err: raise err
        env={'EXCHANGE':exchange,'MODE':'full','US_DATA_PROVIDER':'sec','COLLECTION_ID':'refresh-1','US_UNIVERSE_PATH':'fixture'}
        with patch.dict(os.environ,env,clear=True),patch('full_exchange.Path.read_bytes',return_value=b''),patch('full_exchange.universe',return_value=[{'exchange':exchange}]*size) as u,patch('full_exchange.run',side_effect=execute),patch('full_exchange.time.sleep'):
            ok=collect_exchange()
            u.assert_called_once_with(b'',exchange)
        return ok,calls

    def test_isolated_stable_retry_ids_and_full_range(self):
        for ex in ('NYSE','NASDAQ'):
            ok,calls=self.run_fixture(ex,[SystemExit(1),None,None,None])
            self.assertTrue(ok)
            self.assertEqual(calls,[(str(o),f'{ex.lower()}-refresh-1-g{o}') for o in (0,0,1000,2000)])

    def test_failed_group_does_not_skip_later_groups(self):
        ok,calls=self.run_fixture('NYSE',[SystemExit(1)]*3+[None,None])
        self.assertFalse(ok)
        self.assertEqual([o for o,_ in calls],['0','0','0','1000','2000'])

    def test_empty_exchange_fails_closed(self):
        with self.assertRaises(ValueError): self.run_fixture('NYSE',[],0)

    def test_all_exchange_is_rejected(self):
        with self.assertRaises(ValueError): self.run_fixture('All',[])
