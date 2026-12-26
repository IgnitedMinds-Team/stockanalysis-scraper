import unittest
from datetime import datetime,timezone
from nasdaq100_finnhub import normalize,collect,collect_peers,sec_probe,refresh_peer_quotes
NOW=datetime(2026,12,25,12,tzinfo=timezone.utc)
def record(t="MSFT"):
    return {"identity":{"ticker":t,"exchange":"NASDAQ"},"result":{"sec_evidence":{"status":"ok","ticker":t,"exchange":"NASDAQ","cik":1}}}
def response():
    return {"profile":("ok",{"ticker":"MSFT","currency":"USD","exchange":"NASDAQ","marketCapitalization":1000,"shareOutstanding":10}),
            "metrics":("ok",{"symbol":"MSFT","metric":{"peTTM":20,"epsTTM":5,"forwardPE":15,"pegTTM":1.2,"totalDebt/totalEquityAnnual":0,"operatingMarginAnnual":-5}}),
            "quote":("ok",{"c":100,"t":NOW.timestamp()})}
class Test(unittest.TestCase):
    def test_valid(self):
        r,s=normalize(record(),response(),NOW)
        self.assertEqual(s,"ok");self.assertEqual(r["market_cap"],1e9);self.assertEqual(r["trailing_pe"],20);self.assertEqual(r["debt_to_equity"],0);self.assertEqual(r["opm_annual"],-5)
    def test_wrong_identity(self):
        r=response();r["profile"][1]["exchange"]="NYSE"
        self.assertIsNone(normalize(record(),r,NOW)[0])
    def test_bad_metrics(self):
        r=response();r["metrics"][1]["metric"]["peTTM"]=200
        r["profile"][1]["marketCapitalization"]=100
        x,_=normalize(record(),r,NOW);self.assertIsNone(x["trailing_pe"]);self.assertIsNone(x["market_cap"])
    def test_future_and_unverified(self):
        r=response();r["quote"][1]["t"]+=10
        self.assertIsNone(normalize(record(),r,NOW)[0])
        self.assertIsNone(normalize({"identity":{"ticker":"MSFT","exchange":"NASDAQ"}},response(),NOW)[0])
    def test_permission_and_roster(self):
        with self.assertRaises(ValueError):collect(None,[],"",NOW)
        with self.assertRaises(ValueError):collect(None,[],"approved",NOW)
    def test_identity_diagnostics_and_cross_exchange_peer(self):
        r=response();r["profile"][1]["exchange"]="NYSE"
        self.assertEqual(normalize(record(),r,NOW)[1],"profile_exchange_mismatch")
        peer=record();peer["identity"]["exchange"]="NYSE";peer["result"]["sec_evidence"]["exchange"]="NYSE"
        self.assertEqual(normalize(peer,r,NOW)[0]["exchange"],"NYSE")
        class Client:
            def get(self,name,ticker):return r[name]
        p={"ticker":"MSFT","exchange":"NYSE","cik":1,"sic":"1234","independent_close":100,"independent_as_of":"2026-12-25"}
        self.assertEqual(len(collect_peers(Client(),[p],NOW,set())),1)
        self.assertEqual(collect_peers(Client(),[{**p,"independent_close":80}],NOW,set()),[])
        with self.assertRaises(ValueError):collect_peers(Client(),[p],NOW,{"MSFT"})
    def test_exact_session_refresh_and_diagnostics(self):
        p={"ticker":"MSFT","exchange":"NASDAQ","cik":1,"sic":"1234","independent_close":80,"independent_as_of":"2026-12-18"}
        def query(session,sql):
            self.assertIn("o.date='2026-12-25'",sql)
            return [{"act_symbol":"MSFT","security_name":"Common Stock","listing_exchange":"NASDAQ","is_etf":"0","is_test_issue":"0","last_seen":"2026-12-25","date":"2026-12-25","close":"100","volume":"20"}]
        refreshed=refresh_peer_quotes(None,[p],"2026-12-25",query)
        self.assertEqual(refreshed[0]["independent_close"],100)
        class Client:
            def get(self,name,ticker):return response()[name]
        states={}
        self.assertEqual(len(collect_peers(Client(),refreshed,NOW,set(),states)),1)
        self.assertEqual(states,{"ok":1})
        states={}
        self.assertEqual(collect_peers(Client(),[p],NOW,set(),states),[])
        self.assertEqual(states,{"session_mismatch":1})
        states={}
        self.assertEqual(collect_peers(Client(),refresh_peer_quotes(None,[p],"2026-12-25",lambda *_:[]),NOW,set(),states),[])
        self.assertEqual(states,{"independent_close_unavailable":1})
if __name__=="__main__":unittest.main()
