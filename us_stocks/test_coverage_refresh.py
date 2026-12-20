import unittest, tempfile, json, os
from unittest.mock import patch
from pathlib import Path
from recovery import coverage_rows

class CoverageRefresh(unittest.TestCase):
    def setUp(self):
        # Financial-scope tests must not inherit the collection job's runtime scope.
        scope=patch.dict(os.environ,{"US_COVERAGE_SCOPE":"financial"})
        scope.start()
        self.addCleanup(scope.stop)

    def test_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            rows=[dict(exchange="NASDAQ",ticker=t) for t in ("AAA","BBB","CCC")]
            fields=("Total Revenue","Net Income","Basic EPS","Operating Cash Flow","Total Assets")
            periods={d:{f:{"value":1} for f in fields} for d in ("2024-12-31","2025-12-31")}
            for i,row in enumerate(rows):
                p=root/"records"/"NASDAQ"/(row["ticker"].encode().hex()+".json")
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text(json.dumps(dict(identity=row,identityVerified=i!=2,lastIdentityStatus="ok",secEvidence={"annual":periods,"quarterly":periods if i==0 else {}})))
            self.assertEqual(coverage_rows(rows,root),[rows[1]])

    def test_native_currency_and_diluted_eps_do_not_trigger_unnecessary_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            row=dict(exchange="NYSE",ticker="DIL")
            p=root/"records"/"NYSE"/("DIL".encode().hex()+".json")
            p.parent.mkdir(parents=True)
            fields=("Total Revenue","Net Income","Diluted EPS","Operating Cash Flow","Total Assets")
            facts={period:{f:{"value":12} for f in fields} for period in ("2024-12-31","2025-12-31")}
            data=dict(identity=row,identityVerified=True,lastIdentityStatus="ok",
                      secEvidence={"native_financial_evidence":{"EUR":{"annual":facts,"quarterly":facts}}})
            p.write_text(json.dumps(data))
            self.assertEqual(coverage_rows([row],root),[])
            data["secEvidence"]["native_financial_evidence"]["EUR"]["annual"]={}
            p.write_text(json.dumps(data))
            self.assertEqual(coverage_rows([row],root),[row])
            data["secEvidence"]["issuer_is_fund"]=True
            p.write_text(json.dumps(data))
            self.assertEqual(coverage_rows([row],root),[])

    def test_share_scope_only_missing_single_security(self):
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);rows=[dict(exchange="NYSE",ticker=t) for t in ("STALE","GOOD","MULTI","AMB")]
            for row in rows:
                t=row["ticker"];p=root/"records"/"NYSE"/(t.encode().hex()+".json")
                p.parent.mkdir(parents=True,exist_ok=True)
                evidence={"single_listed_security":t!="MULTI","shares_ambiguous":t=="AMB","shares_outstanding":{"end":"2026-09-30" if t=="GOOD" else "2025-01-01","filed":"2026-10-25","value":100,"unit":"shares","tag":"EntityCommonStockSharesOutstanding","accession":"0000000001-26-000001"}}
                p.write_text(json.dumps(dict(identity=row,identityVerified=True,lastIdentityStatus="ok",secEvidence={"issuer_market_evidence":evidence})))
            with patch.dict(os.environ,{"US_COVERAGE_SCOPE":"shares","US_COVERAGE_AS_OF":"2026-12-18"}):
                self.assertEqual(coverage_rows(rows,root),[rows[0]])

    def test_share_history_at_quote_date(self):
        from datetime import date
        from recovery import select_share
        good={"end":"2026-10-25","filed":"2026-11-05","value":100,"unit":"shares","tag":"EntityCommonStockSharesOutstanding","accession":"0000000001-26-000001"}
        future=dict(good,end="2026-12-18",filed="2026-12-19",value=200)
        evidence={"shares_outstanding":future,"share_observations":[good]}
        quote={"split_checked":True,"split_coverage_start":"2020-01-01","last_split":None}
        self.assertEqual(select_share(evidence,date(2026,12,18),quote),good)
        self.assertIsNone(select_share(evidence,date(2026,12,18),dict(quote,last_split="2026-11-01")))
        evidence["share_observations"].append(dict(good,value=101))
        self.assertIsNone(select_share(evidence,date(2026,12,18),quote))
