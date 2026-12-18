import json,tempfile,unittest
from pathlib import Path
from recovery import recovery_rows

class RecoveryTests(unittest.TestCase):
    def test_select_only_unhealthy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            rows=[{"exchange":"NASDAQ","ticker":x} for x in ("GOOD","BAD","FAIL","MISS")]
            for row,verified,status in zip(rows,[True,False,True],["ok","identity_unverified","failed"]):
                p=root/"records"/"NASDAQ"/(row["ticker"].encode().hex()+".json")
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text(json.dumps({"identity":row,"identityVerified":verified,"lastIdentityStatus":"ok" if verified else "identity_unverified","lastRefreshStatus":status}))
            expected=rows[1:]
            self.assertEqual(recovery_rows(rows,root),expected)
            self.assertEqual(recovery_rows(rows,root),expected)
