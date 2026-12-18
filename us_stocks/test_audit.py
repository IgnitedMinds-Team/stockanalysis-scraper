import base64,gzip,json,tempfile,unittest
from pathlib import Path
from openpyxl import Workbook
from audit import audit

class AuditTests(unittest.TestCase):
    def test_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            w=Workbook();s=w.active;s.title="NASDAQ"
            s.append(["Symbol","Exchange","Company Name"])
            s.append(["AAA","NASDAQ","Example"])
            s.append(["BBB","NASDAQ","Missing"])
            w.save(root/"universe.xlsx")
            def put(path,data):
                p=root/path;p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text(json.dumps(data))
            r={"identity":{"exchange":"NASDAQ","ticker":"AAA"},"identityVerified":True,"lastIdentityStatus":"ok","secEvidence":{"status":"ok","annual":{"2024":{"Total Revenue":{"value":0}},"2025":{"Total Revenue":{"value":2}}}}}
            put("index.json",{"version":2,"shards":["NASDAQ/00"]})
            raw=json.dumps({"version":2,"records":[r]}).encode()
            put("index/NASDAQ/00.json",{"version":2,"encoding":"gzip-base64","data":base64.b64encode(gzip.compress(raw)).decode()})
            put("records/NASDAQ/414141.json",r)
            put("checkpoints/example.json",{"completed":["NASDAQ|AAA"],"failed":["NASDAQ|BBB"]})
            a=audit(root)
            self.assertEqual(a["universe"],2)
            self.assertEqual(a["stored"],1)
            self.assertEqual(a["missing_record"],1)
            self.assertEqual(a["checkpoint_unresolved"],1)
            self.assertEqual(a["annual_Total_Revenue_two_periods"],1)
