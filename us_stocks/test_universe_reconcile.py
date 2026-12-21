import json,unittest,tempfile
from pathlib import Path
from datetime import date
from universe_reconcile import parse_directory,classify,validate_manifest,collection_rows
class ReconciliationTests(unittest.TestCase):
    def test_full_directory_recognizes_other_market_and_alias(self):
        raw="ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Test Issue|NASDAQ Symbol\nABC-A|Company Class A|P|ABC.A|N|N|ABC-A\nFile Creation Time: 1221202603:00||||||\n"
        rows,day=parse_directory(raw,"OTHER",date(2026,12,21))
        self.assertEqual(rows["ABC.A"][0][0],"OTHER:P")
        self.assertEqual(day,"2026-12-21")
        with self.assertRaises(ValueError):parse_directory(raw,"OTHER",date(2027,1,1))
    def test_absence_not_delisting_and_conflicts_preserved(self):
        row={"exchange":"NYSE","ticker":"ABC"}
        self.assertEqual(classify(row,{}, {},set(),set())[0],"no_current_listing_evidence")
        self.assertEqual(classify(row,{}, {},{"ABC"},set())[0],"absent_but_conflicting_evidence")
        self.assertEqual(classify(row,{}, {},set(),{("NYSE","ABC")})[0],"absent_but_conflicting_evidence")
        self.assertEqual(classify(row,{"identityVerified":True},{},set(),set())[0],"verified_preserve")
        self.assertEqual(classify(row,{},{"ABC":[("NASDAQ","Company",False)]},set(),set())[0],"other_exchange")
    def test_reversible_manifest_and_verified_guard(self):
        rows=[{"exchange":"NYSE","ticker":"ABC","source":{}},{"exchange":"NYSE","ticker":"DEF","source":{}},{"exchange":"NYSE","ticker":"SAFE","source":{}}]
        m={"version":1,"snapshot_ref":"a"*40,"excluded":[{"exchange":"NYSE","ticker":"ABC","reason":"no_current_listing_evidence"},{"exchange":"NYSE","ticker":"DEF","reason":"verified_exchange_migration","target_exchange":"NASDAQ"},{"exchange":"NYSE","ticker":"SAFE","reason":"outside_supported_exchange"}]}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"index.json").write_text(json.dumps({"reconciliation":m}))
            p=root/"records"/"NYSE";p.mkdir(parents=True)
            (p/("SAFE".encode().hex()+".json")).write_text(json.dumps({"identityVerified":True}))
            self.assertEqual([(r["exchange"],r["ticker"]) for r in collection_rows(rows,root,"All")],[("NYSE","SAFE"),("NASDAQ","DEF")])
            self.assertEqual([r["ticker"] for r in collection_rows(rows,root,"NASDAQ")],["DEF"])
            (root/"index.json").write_text("{}")
            self.assertEqual(len(collection_rows(rows,root,"All")),3)
        with self.assertRaises(ValueError):validate_manifest(dict(m,excluded=m["excluded"]*2))
