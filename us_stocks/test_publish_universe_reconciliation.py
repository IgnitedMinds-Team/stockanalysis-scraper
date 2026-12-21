import json,tempfile,unittest
from pathlib import Path
from publish_universe_reconciliation import approved,prepare,SNAPSHOT

class PublishReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        rows=[{"identity":{"exchange":"NYSE","ticker":"Q"+str(i)},"identityVerified":False} for i in range(5075)]
        target={"identity":{"exchange":"NASDAQ","ticker":"Q0"},"identityVerified":True,"lastIdentityStatus":"ok","secEvidence":{"cik":"123"}}
        rows.extend([target,{"identity":{"exchange":"NASDAQ","ticker":"OTHER"},"identityVerified":True}])
        self.rows=rows
        self.index={"version":2,"shards":["test"],"other":"preserve"}
        self.write("index.json",self.index)
        self.write("index/test.json",{"version":2,"records":rows})
        for row in [rows[0],rows[1],target]:
            identity=row["identity"]
            self.write("records/"+identity["exchange"]+"/"+identity["ticker"].encode().hex()+".json",row)
        self.plan={"version":1,"snapshot_ref":SNAPSHOT,"excluded":[{"exchange":"NYSE","ticker":"Q0","reason":"verified_exchange_duplicate","target_exchange":"NASDAQ"},{"exchange":"NYSE","ticker":"Q1","reason":"no_current_listing_evidence"}]}
    def write(self,path,value):
        p=self.root/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(value))
    def test_exact_approved_digest_required(self):
        with self.assertRaises(ValueError):approved(self.plan)
    def test_only_index_metadata_added(self):
        self.assertEqual(prepare(self.root,self.plan),dict(self.index,reconciliation=self.plan))
        self.assertEqual(json.loads((self.root/"index.json").read_text()),self.index)
    def test_verified_record_cannot_be_excluded(self):
        self.rows[0]["identityVerified"]=True
        self.write("index/test.json",{"version":2,"records":self.rows})
        with self.assertRaises(ValueError):prepare(self.root,self.plan)
    def test_missing_verified_target_rejected(self):
        self.rows[-2]["identityVerified"]=False
        self.write("index/test.json",{"version":2,"records":self.rows})
        with self.assertRaises(ValueError):prepare(self.root,self.plan)
    def test_existing_reconciliation_rejected(self):
        self.write("index.json",dict(self.index,reconciliation=self.plan))
        with self.assertRaises(ValueError):prepare(self.root,self.plan)

if __name__=="__main__":unittest.main()
