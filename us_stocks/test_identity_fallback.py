import unittest,os
from unittest.mock import patch
from datetime import date
from edgar import Edgar
from identity_fallback import cover_matches,resolve,master_candidates,batch_requires_failure

def doc(cik=1788348,symbol="BIPC",exchange="NYSE",different=False):
    a=f'<xbrli:context id="issuer"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">{cik:010d}</xbrli:identifier></xbrli:entity></xbrli:context>'
    b=a.replace('id="issuer"','id="security"')
    return a+b+f'<ix:nonNumeric name="dei:EntityCentralIndexKey" contextRef="issuer">{cik}</ix:nonNumeric><ix:nonNumeric name="dei:TradingSymbol" contextRef="security">{symbol}</ix:nonNumeric><ix:nonNumeric name="dei:SecurityExchangeName" contextRef="{"issuer" if different else "security"}">{exchange}</ix:nonNumeric>'

class Recovery(unittest.TestCase):
    def setUp(self):
        self.agent=Edgar("Test contact@example.invalid")
        self.agent.index=[];self.agent.alternative_index=[]
        self.agent.listing_directories={"NYSE":{"BIPC":{"name":"Brookfield Infrastructure Corporation Class A Shares","etf":False}},"NASDAQ":{}}
        self.row={"ticker":"BIPC","exchange":"NYSE","source":{"company name":"BROOKFIELD INFRASTRUCTURE-A"}}
        self.cik=1788348
        self.sub={"cik":self.cik,"tickers":[],"exchanges":[],"filings":{"recent":{"form":["20-F"],"filingDate":[date.today().isoformat()],"accessionNumber":["0001788348-26-000001"],"primaryDocument":["annual.htm"]}}}
        def fetch(url):
            if "/submissions/" in url:return self.sub
            if "/companyfacts/" in url:return {"cik":self.cik,"facts":{}}
            raise AssertionError(url)
        self.agent.get=fetch
        self.agent.get_document=lambda url:doc()
    def test_cover_exact_pair_and_cik(self):
        test=lambda x:cover_matches(x,self.cik,"BIPC","NYSE",self.agent.ticker_key,self.agent.exchange_key)
        self.assertTrue(test(doc()))
        self.assertFalse(test(doc(cik=1)))
        self.assertFalse(test(doc(symbol="BIP")))
        self.assertFalse(test(doc(exchange="NASDAQ")))
        self.assertFalse(test(doc(different=True)))
    def test_bipc_missing_indexes_recovers_only_with_proof(self):
        with patch.dict(os.environ,{"US_IDENTITY_FALLBACK":"1"}):
            result=self.agent.collect(self.row)
            self.assertEqual(result["status"],"ok")
            self.assertEqual(result["cik"],self.cik)
            self.assertEqual(result["identity_evidence"]["method"],"directory_and_sec_cover")
            self.assertFalse(result["issuer_market_evidence"]["single_listed_security"])
            self.agent.get_document=lambda url:doc(symbol="BIP")
            self.assertEqual(self.agent.collect(self.row)["status"],"identity_unverified")
    def test_explicit_alternate_exchange_and_etf_are_not_recovered(self):
        self.sub.update(tickers=["BIPC"],exchanges=["NASDAQ"])
        self.assertIsNone(resolve(self.agent,self.row))
        self.sub.update(tickers=[],exchanges=[])
        self.agent.listing_directories["NYSE"]["BIPC"]["etf"]=True
        self.assertIsNone(resolve(self.agent,self.row))
    def test_cross_exchange_conflict(self):
        self.assertIsNone(resolve(self.agent,dict(self.row,cross_exchange_conflict=True)))
    def test_master_index_name_is_discovery_only(self):
        index=master_candidates("CIK|Company Name|Form Type|Date Filed|Filename\n123|TEST CORP|10-K|2026-01-01|x\n456|TEST CORP|10-K|2026-01-01|y")
        self.assertEqual(index["TEST"],{123,456})
        self.agent.master_name_index=index
        self.agent.listing_directories["NYSE"]["TEST"]={"name":"Test Corporation Common Stock","etf":False}
        self.agent.get=lambda url:{"cik":int(url.split("CIK")[1].split(".")[0]),"tickers":["TEST"],"exchanges":["NYSE"]}
        self.assertIsNone(resolve(self.agent,{"exchange":"NYSE","ticker":"TEST","source":{"company name":"TEST"}}))
    def test_batch_status(self):
        self.assertFalse(batch_requires_failure(0,0,200,200,True))
        self.assertTrue(batch_requires_failure(0,0,200,200,False))
        self.assertTrue(batch_requires_failure(1,199,0,200,True))
        self.assertTrue(batch_requires_failure(0,0,199,200,True))
        self.assertFalse(batch_requires_failure(0,1,199,200,True))

    def test_existing_ticker_index_with_missing_submissions_pair_uses_same_cik_only(self):
        self.agent.index=[{"ticker":"BIPC","exchange":"NYSE","cik":self.cik,"name":"Brookfield Infrastructure Corp"}]
        with patch.dict(os.environ,{"US_IDENTITY_FALLBACK":"1"}):
            self.assertEqual(self.agent.collect(self.row)["identity_evidence"]["method"],"directory_and_sec_cover")
            self.sub.update(tickers=["BIPC"],exchanges=["NASDAQ"])
            self.assertEqual(self.agent.collect(self.row)["status"],"identity_unverified")

    def test_preview_identity_only_never_uses_conflicting_companyfacts(self):
        self.agent.index=[{"ticker":"BIPC","exchange":"NYSE","cik":self.cik,"name":"Brookfield Infrastructure Corp"}]
        self.sub.update(tickers=["BIPC"],exchanges=["NYSE"])
        self.agent.get=lambda url:self.sub if "/submissions/" in url else {"cik":999,"facts":{"us-gaap":{"Revenues":{"units":{"USD":[{"val":100}]}}}}}
        with patch.dict(os.environ,{"US_IDENTITY_ONLY_PREVIEW":"1"}):
            result=self.agent.collect(self.row)
            self.assertEqual(result["status"],"ok")
            self.assertEqual(result["financial_evidence_status"],"companyfacts_identity_mismatch")
            self.assertEqual(result["annual"],{})
        with patch.dict(os.environ,{"US_IDENTITY_ONLY_PREVIEW":"0"}):
            self.assertEqual(self.agent.collect(self.row)["status"],"identity_unverified")
