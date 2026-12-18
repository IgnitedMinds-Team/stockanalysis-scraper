import unittest, tempfile, json
from pathlib import Path
from recovery import coverage_rows

class CoverageRefresh(unittest.TestCase):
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
