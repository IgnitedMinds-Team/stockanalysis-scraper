import copy
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from nasdaq100_finviz import FIELDS, SOURCE, stage, validate

NOW=datetime(2026,12,25,12,tzinfo=timezone.utc)
def fixture():
    records=[]; data=[]
    for i in range(93):
        t=f'T{i}'
        records.append({'identity':{'ticker':t,'exchange':'NASDAQ'},'result':{'sec_evidence':{'ticker':t,'exchange':'NASDAQ','status':'ok','cik':i+1}}})
        data.append(dict.fromkeys(FIELDS,None)|{'ticker':t,'exchange':'NASDAQ','cik':i+1,'currency':'USD','as_of':'2026-12-24','close':100})
    return records,{'version':1,'source':SOURCE,'permission_ref':'test-only','as_of':'2026-12-24','collected_at':'2026-12-25T10:00:00Z','records':data}

class TestFinviz(unittest.TestCase):
    def test_gate_and_atomic_cache(self):
        records,data=fixture()
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError): stage(root,records,data,None,NOW)
            path=Path(root)/'finviz-market.json'
            self.assertFalse(path.exists())
            self.assertEqual(stage(root,records,data,'test-only',NOW)['close'],93)
            before=path.read_bytes()
            data['records'][0]['cik']=99
            with self.assertRaises(ValueError): stage(root,records,data,'test-only',NOW)
            self.assertEqual(path.read_bytes(),before)
    def test_bad_delivery(self):
        records,data=fixture()
        for change in (lambda d:d['records'].pop(),lambda d:d['records'].append(d['records'][0]),lambda d:d['records'][0].update(close=True),lambda d:d.update(permission_ref='wrong'),lambda d:d.update(as_of='2026-12-01')):
            x=copy.deepcopy(data);change(x)
            with self.assertRaises(ValueError):validate(x,records,'test-only',NOW)
