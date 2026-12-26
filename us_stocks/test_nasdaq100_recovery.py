import copy,re,tempfile,unittest
from datetime import date
from pathlib import Path
from nasdaq100_guidance import extract,decode
from nasdaq100_market import collect_target_market
from nasdaq100_recovery import merge_periods,enrich,write_shard

TODAY=date(2026,12,24)
TICKERS=["T"+str(i) for i in range(93)]

class Market(unittest.TestCase):
 def mock(self,missing=False,bad_count=False):
  def q(_,sql):
   if "AS latest" in sql:return [{"latest":"2026-12-23"}]
   ts=re.findall(r"'(T\d+)'",sql)
   if "FROM ohlcv" in sql:
    return [dict(act_symbol=t,listing_exchange="NASDAQ",security_name=t+" Common Stock",close="50",volume="100",last_seen="2026-12-23",date="2026-12-23",is_etf="0",is_test_issue="0") for t in ts if not(missing and t=="T0")]
   if "GROUP BY" in sql:return [{"act_symbol":"T0","n":"1","last_split":"2026-01-01"}] if "T0" in ts else []
   if "COUNT(*)" in sql:return [{"n":str(2 if bad_count and "T0" in ts else int("T0" in ts))}]
   raise AssertionError(sql)
  return q
 def test_exact_roster(self):
  r=collect_target_market(None,TICKERS,TODAY,self.mock())
  self.assertEqual(len(r["records"]),93)
  self.assertTrue(r["split_checked"])
  self.assertEqual(r["records"][0]["last_split"],"2026-01-01")
 def test_incomplete(self):
  for opt in ({"missing":True},{"bad_count":True}):
   with self.assertRaises(ValueError):collect_target_market(None,TICKERS,TODAY,self.mock(**opt))
 def test_no_sql_injection(self):
  with self.assertRaises(ValueError):collect_target_market(None,["A'"]+TICKERS[1:],TODAY,self.mock())

class Guidance(unittest.TestCase):
 def test_heading_table(self):
  r=extract("<h2>Fiscal 2027 outlook</h2><table><tr><td>Adjusted diluted EPS</td><td>$4.10 to $4.30</td></tr></table>",TODAY,True)
  self.assertEqual((r["eps_low"],r["eps_high"]),(4.1,4.3))
 def test_context_abstention(self):
  for text in ("<h2>Fiscal 2027 outlook</h2><h3>Quarterly guidance</h3><p>Adjusted EPS $4.10</p>","<h2>2027 outlook</h2><p>Adjusted EPS $4.10 $4.30</p>","<h2>2027 outlook</h2><p>Previously expected adjusted EPS $4.10</p>"):
   self.assertIsNone(extract(text,TODAY,True))
 def test_expanded_prose(self):
  self.assertEqual(extract("<p>For fiscal 2027, we expect adjusted EPS to range from $2.00 to $2.10.</p>",TODAY,True)["eps_high"],2.1)

class Evidence(unittest.TestCase):
 def test_old_periods_preserved(self):
  old={"2025-12-31":{"Revenue":{"filed":"2026-01-01","value":12},"EPS":{"filed":"2026-01-01","value":-1}}}
  new={"2025-12-31":{"Revenue":{"filed":"2026-02-01","value":13}}}
  m=merge_periods(old,new,6)
  self.assertEqual(m["2025-12-31"]["EPS"]["value"],-1)
  self.assertEqual(m["2025-12-31"]["Revenue"]["value"],13)
  self.assertEqual(old["2025-12-31"]["Revenue"]["value"],12)
 def test_identity_change_rejected(self):
  record={"identity":{"ticker":"T0","exchange":"NASDAQ"},"result":{"sec_evidence":{"cik":1}}}
  class Agent:
   def collect(self,row):return {"status":"ok","cik":2,"ticker":"T0","exchange":"NASDAQ"}
  with self.assertRaises(ValueError):enrich(record,Agent())
 def test_enrichment(self):
  prior={"status":"ok","cik":1,"ticker":"T0","exchange":"NASDAQ","annual":{"2025-12-31":{"EPS":{"value":-1,"filed":"2026-02-01"}}},"quarterly":{}}
  rec={"identity":{"ticker":"T0","exchange":"NASDAQ"},"result":{"provider":"SEC EDGAR","status":"ok","sec_evidence":prior}}
  class Agent:
   last_facts={};last_submissions={}
   def collect(self,row):return {**prior,"annual":{}}
  def p(*args):return {"version":1,"cik":1,"currency":"USD","annual":{"2025-12-31":{"returns":{"proof":1}}}}
  def r(*args,**kwargs):return {"version":1,"cik":1,"ticker":"T0","status":"ok","ownership":{}}
  new,a,b=enrich(rec,Agent(),r,p)
  self.assertTrue(a and b)
  self.assertEqual(new["result"]["sec_evidence"]["annual"],prior["annual"])
  self.assertIn("metric_precision",new["result"]["sec_evidence"])
  self.assertIn("sec_research",new["result"]["sec_evidence"])
 def test_shard_roundtrip(self):
  data={"version":2,"records":[{"text":"x"*210000}]}
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"part-0.json";write_shard(p,data);self.assertEqual(decode(p),data)
if __name__=="__main__":unittest.main()

class ROEPrecision(unittest.TestCase):
 def test_same_filing_parent_equity(self):
  from precision import annual_proofs
  d='2025-12-31';prior='2024-12-31';start='2025-01-01';base={'form':'10-K','filed':'2026-02-01','accn':'0000000001-26-000001'}
  facts={'NetIncomeLoss':{'units':{'USD':[{**base,'start':start,'end':d,'val':-5}]}},'StockholdersEquity':{'units':{'USD':[{**base,'end':d,'val':100},{**base,'end':prior,'val':80}]}}}
  p=annual_proofs(facts,'USD',[d]);self.assertEqual(p[d]['roe']['prior_equity']['value'],80)
  facts['StockholdersEquity']['units']['USD'][1]['accn']='0000000001-26-000002'
  self.assertNotIn('roe',annual_proofs(facts,'USD',[d]).get(d,{}))
