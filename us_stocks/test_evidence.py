import unittest
from datetime import datetime, timezone
from edgar import annual_facts, quarterly_facts, recent_filings, Edgar
from research import news_records, safe_url
from unittest.mock import patch

class TestSEC(unittest.TestCase):
    def test_exact_exchange_identity(self):
        agent=Edgar("Test test@example.com")
        agent.index=[{"ticker":"ABC","exchange":"Nasdaq","cik":1},{"ticker":"ABC","exchange":"NYSE","cik":2}]
        self.assertEqual(agent.cik({"ticker":"ABC","exchange":"NASDAQ"}),1)
        self.assertEqual(agent.cik({"ticker":"ABC","exchange":"NYSE"}),2)
        agent.alternative_index=[]
        with patch.object(agent,"get",side_effect=AssertionError("Unexpected network access")):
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

class TestExpandedSEC(unittest.TestCase):
    def test_periods_and_units(self):
        annual={"start":"2023-01-01","end":"2023-12-31","filed":"2024-02-01","form":"10-K","fp":"FY","accn":"0000000001-24-000001","val":100}
        quarter=dict(annual,start="2024-04-01",end="2024-06-30",filed="2024-08-01",form="10-Q",fp="Q2",val=30)
        ytd=dict(quarter,start="2024-01-01",val=55)
        q4=dict(annual,start="2023-10-01",val=28)
        instant={k:v for k,v in annual.items() if k!="start"}
        data={"facts":{"us-gaap":{
            "Revenues":{"units":{"USD":[annual,quarter,ytd,q4],"EUR":[dict(annual,val=999)]}},
            "NetCashProvidedByUsedInOperatingActivities":{"units":{"USD":[annual,ytd]}},
            "LongTermDebtNoncurrent":{"units":{"USD":[dict(instant,val=40)]}},
            "EarningsPerShareBasic":{"units":{"USD/shares":[dict(annual,val=2.5)]}}
        }}}
        a=annual_facts(data); q=quarterly_facts(data)
        self.assertEqual(a["2023-12-31"]["Total Revenue"]["value"],100)
        self.assertEqual(a["2023-12-31"]["Long Term Debt Noncurrent"]["value"],40)
        self.assertEqual(a["2023-12-31"]["Basic EPS"]["value"],2.5)
        self.assertNotIn("Short Term Borrowings",a["2023-12-31"])
        self.assertEqual(q["2024-06-30"]["Total Revenue"]["value"],30)
        self.assertEqual(q["2023-12-31"]["Total Revenue"]["value"],28)
        self.assertNotIn("Operating Cash Flow",q["2024-06-30"])
    def test_invalid_facts_excluded(self):
        base={"start":"2023-01-01","end":"2023-12-31","filed":"2024-02-01","form":"10-K","fp":"FY","accn":"0000000001-24-000001","val":100}
        data={"facts":{"us-gaap":{"Revenues":{"units":{"USD":[dict(base,val=float("nan")),dict(base,val=True),dict(base,filed="2023-01-01"),dict(base,accn="invalid")]}}}}}
        self.assertEqual(annual_facts(data),{})
