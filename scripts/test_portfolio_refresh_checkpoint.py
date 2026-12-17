import base64
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)
        self.rid="00000000-0000-4000-8000-000000000001"
        folder=root/"data/portfolio-requests"
        folder.mkdir(parents=True)
        (folder/(self.rid+".json")).write_text(json.dumps({"companies":[{"ticker":"TEST","isin":"","url":"https://www.screener.in/company/TEST/"}]}))
        env={"REQUEST_ID":self.rid,"SCREENER_AUTOMATION_AUTHORIZED":"true","SCREENER_PLAYWRIGHT_STATE_B64":base64.b64encode(b'{"cookies":[]}').decode(),"PRIVATE_REPO_TOKEN":"synthetic"}
        spec=importlib.util.spec_from_file_location("refresh_fixture",Path(__file__).with_name("refresh-portfolio-financials.py"))
        self.module=importlib.util.module_from_spec(spec)
        with patch.dict(os.environ,env),patch.object(sys,"argv",["refresh",str(root)]):
            spec.loader.exec_module(self.module)
        self.env=env
    def test_checkpoint_retains_available_records(self):
        records=[{"ticker":"TEST","isin":"","status":"Available","ratios":[["ROE",20]]}]
        response=MagicMock()
        response.__enter__.return_value.read.return_value=b'{"sha":"fixture"}'
        with patch.dict(os.environ,self.env),patch.object(self.module.urllib.request,"urlopen",return_value=response) as call:
            for _ in range(2):
                self.module.publish_progress(1,1,0,records)
            puts=[c.args[0] for c in call.call_args_list if c.args[0].get_method()=="PUT"]
            self.assertEqual(len(puts),2)
            for req in puts:
                body=json.loads(req.data)
                payload=json.loads(base64.b64decode(body["content"]))
                self.assertEqual(payload["records"],records)
                self.assertEqual(body["branch"],"portfolio-runtime-data")
                self.assertEqual(payload["request_id"],self.rid)
    def test_unavailable_records_not_exported_in_checkpoint(self):
        response=MagicMock()
        response.__enter__.return_value.read.return_value=b'{"sha":"fixture"}'
        with patch.dict(os.environ,self.env),patch.object(self.module.urllib.request,"urlopen",return_value=response) as call:
            self.module.publish_progress(1,0,1,[{"status":"Unavailable"}])
            payload=json.loads(base64.b64decode(json.loads(call.call_args.args[0].data)["content"]))
            self.assertEqual(payload["records"],[])
            self.assertEqual(payload["processed"],1)
            self.assertEqual(payload["failed"],1)
    def test_bounded_policy_wiring(self):
        import inspect
        source=inspect.getsource(self.module.main)
        self.assertIn("deadline=loop.time()+24*60",source)
        self.assertIn("max_attempts=3",source)
        self.assertIn("attempt<max_attempts",source)
        self.assertIn("chart_deadline=min(research_deadline,loop.time()+20)",source)
        self.assertIn("publish_progress,finalized,available,finalized-available,results",source)

if __name__=="__main__":
    unittest.main()
