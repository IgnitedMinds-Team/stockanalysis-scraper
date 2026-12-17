import unittest
from datetime import datetime, timezone
from edgar import annual_facts, recent_filings, Edgar
from research import news_records, safe_url
from unittest.mock import patch

class TestSEC(unittest.TestCase):
    def test_exact_exchange_identity(self):
        agent=Edgar("Test test@example.com")
        agent.index=[{"ticker":"ABC","exchange":"Nasdaq","cik":1},{"ticker":"ABC","exchange":"NYSE","cik":2}]
        self.assertEqual(agent.cik({"ticker":"ABC","exchange":"NASDAQ"}),1)
        self.assertEqual(agent.cik({"ticker":"ABC","exchange":"NYSE"}),2)
        self.assertIsNone(agent.cik({"ticker":"XYZ","exchange":"NYSE"}))
    def test_annual_facts(self):
        base={"start":"2023-01-01","end":"2023-12-31","filed":"2024-02-01","form":"10-K","fp":"FY","accn":"0000000001-24-000001","val":100}
        restated=dict(base,filed="2024-03-01",val=105)
        quarter=dict(base,start="2023-10-01",val=25)
        data={"facts":{"us-gaap":{"Revenues":{"units":{"USD":[base,restated,quarter]}}}}}
        out=annual_facts(data)
        self.assertEqual(out["2023-12-31"]["Total Revenue"]["value"],105)
    def test_filing_link(self):
        sub={"filings":{"recent":{"form":["10-K","BAD"],"filingDate":["2024-02-01","2024-02-02"],"accessionNumber":["0000000001-24-000001","bad"],"primaryDocument":["annual.htm","../bad"]}}}
        rows=recent_filings(sub,1)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["source"],"https://www.sec.gov/Archives/edgar/data/1/000000000124000001/annual.htm")

class TestResearch(unittest.TestCase):
    def test_safe_urls(self):
        self.assertIsNone(safe_url("http://example.com"))
        self.assertIsNone(safe_url("https://user:pass@example.com"))
        self.assertEqual(safe_url("https://example.com/a"),"https://example.com/a")
    def test_news_filter(self):
        now=datetime(2025,2,1,tzinfo=timezone.utc)
        valid={"title":"Company raises guidance","link":"https://example.com/a","providerPublishTime":int(now.timestamp())}
        stale=dict(valid,link="https://example.com/b",providerPublishTime=0)
        future=dict(valid,link="https://example.com/c",providerPublishTime=int(now.timestamp())+1)
        rows=news_records([valid,valid,stale,future],now)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["sentiment"],"Unassessed")
    def test_nested_yahoo_record(self):
        now=datetime(2025,2,1,tzinfo=timezone.utc)
        item={"content":{"title":"Earnings date","canonicalUrl":{"url":"https://example.com/a"},"pubDate":"2025-01-31T12:00:00Z","provider":{"displayName":"Example"}}}
        rows=news_records([item],now)
        self.assertEqual(rows[0]["publisher"],"Example")
