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
            puts=[c.args[0] for c in call.call_args_list if c.args[0].get_method()=="PUT" and "/portfolio-partials/" in c.args[0].full_url]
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
            progress=next(c.args[0] for c in call.call_args_list if c.args[0].get_method()=="PUT" and "/portfolio-progress/" in c.args[0].full_url)
            summary=json.loads(base64.b64decode(json.loads(progress.data)["content"]))
            self.assertEqual(summary["processed"],1)
            self.assertEqual(summary["failed"],1)

    def check_phased_company_workload(self,total):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        m=self.module
        m.companies=[{"ticker":f"SYN{i:02d}","isin":"","url":f"https://www.screener.in/company/SYN{i:02d}/"} for i in range(total)]
        visits=[]
        checkpoints=[]
        chart_visits=[]
        counts={}
        class Locator:
            first=None
            def __init__(self,selector):
                self.selector=selector
                self.first=self
            async def count(self):return 0
            async def wait_for(self,**kwargs):pass
            async def evaluate_all(self,*args):return [["ROE","20"],["PEG Ratio","1"],["Industry PE","20"],["Debt to equity","0.1"]]
            async def all_text_contents(self):return []
        class Page:
            url=""
            async def goto(self,url,**kwargs):
                self.url=url
                ticker=url.split("/")[4]
                visits.append(ticker)
                counts[ticker]=counts.get(ticker,0)+1
                # Six issuers fail both reporting routes on their first sweep.
                status=503 if int(ticker[3:])>=total-6 and counts[ticker]<=2 else 200
                return SimpleNamespace(status=status,headers={})
            def locator(self,selector):return Locator(selector)
            async def evaluate(self,script):
                if "flatMap(id" in script:
                    return [{"id":"profit-loss","headers":["","Mar 2025","Mar 2026"],"rows":[["Sales","10","20"],["Net Profit","1","2"],["EPS in Rs","1","2"]]}]
                if "data-ppa-keypoints-expand" in script:return False
                return []
            async def close(self):pass
        class Context:
            async def new_page(self):return Page()
        browser=SimpleNamespace(new_context=AsyncMock(return_value=Context()),close=AsyncMock())
        playwright=MagicMock()
        playwright.__aenter__=AsyncMock(return_value=SimpleNamespace(chromium=SimpleNamespace(launch=AsyncMock(return_value=browser))))
        playwright.__aexit__=AsyncMock(return_value=False)
        async def pe(page):
            chart_visits.append((page.url.split("/")[4],len(set(visits))))
            return {"median_pe_3y":15}
        def checkpoint(processed,available,failed,records=None,phase="core",research_processed=0):
            checkpoints.append((processed,available,failed,phase,research_processed))
        with patch.object(m,"async_playwright",return_value=playwright),patch.object(m,"publish_progress",side_effect=checkpoint),patch.object(m,"financial_source_quality",return_value=(1,1,1,1)),patch.object(m,"collect_historical_pe",side_effect=pe),patch.object(m,"collect_alternative_medians",new=AsyncMock(return_value={})),patch.object(m.asyncio,"sleep",new=AsyncMock()):
            asyncio.run(m.main())
        result=json.loads((m.root/"data/portfolio-results"/(self.rid+".json")).read_text())
        self.assertEqual(len(result["records"]),total)
        self.assertEqual(result["coverage"]["available"],total)
        self.assertEqual(result["coverage"]["unavailable"],0)
        self.assertTrue(all(r["financial_source_current"] for r in result["records"]))
        self.assertEqual(len(chart_visits),total)
        self.assertTrue(all(n==total for _,n in chart_visits))
        core_visits=visits[:-len(chart_visits)]
        self.assertEqual(set(core_visits[:total-6]),{f"SYN{i:02d}" for i in range(total-6)})
        self.assertTrue(all(core_visits.count(f"SYN{i:02d}")==1 for i in range(total-6)))
        self.assertTrue(all(core_visits.count(f"SYN{i:02d}")==3 for i in range(total-6,total)))
        self.assertTrue(any(p[3]=="retry" for p in checkpoints))
        self.assertEqual(checkpoints[-1][:4],(total,total,0,"publishing"))

    def test_phased_47_company_workload(self):self.check_phased_company_workload(47)
    def test_phased_90_company_workload(self):self.check_phased_company_workload(90)

    def test_resume_identity_matched_checkpoint(self):
        m=self.module
        folder=m.root/"data/portfolio-partials";folder.mkdir(parents=True)
        record={"ticker":"TEST","isin":"","status":"Available","source":"https://www.screener.in/company/TEST/","checked":m.stamp(),"tables":[{"id":"profit-loss"}],"financial_source_current":True}
        path=folder/(self.rid+".json")
        path.write_text(json.dumps({"request_id":self.rid,"records":[record]}))
        self.assertEqual(m.recover_checkpoint(),[record])
        record["source"]="https://www.screener.in/company/OTHER/"
        path.write_text(json.dumps({"request_id":self.rid,"records":[record]}))
        self.assertEqual(m.recover_checkpoint(),[None])

    def test_bounded_policy_wiring(self):
        import inspect
        source=inspect.getsource(self.module.main)
        self.assertIn("deadline=loop.time()+min(38*60,max(24*60,len(companies)*24))",source)
        self.assertIn("max_attempts=3",source)
        self.assertIn("attempt<max_attempts",source)
        self.assertIn("chart_deadline=min(research_deadline,loop.time()+20)",source)
        self.assertIn("progress.send(finalized,available,finalized-available,results",source)
        self.assertIn("asyncio.timeout",source)

if __name__=="__main__":
    unittest.main()

