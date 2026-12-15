import json
import tempfile
import unittest
from pathlib import Path
from partition_market_cap_datasets import partition, load_shards

class PartitionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "market-cap"
        self.root.mkdir()
        self.output = self.root.parent / "output"
        self.rows = [[1,"Large","L","L",1,"Large Cap"],[2,"Mid","M","M",1,"Mid Cap"],[3,"Small","S","S",1,"Small Cap"]]
        self.put("universe.json", self.rows)
        self.put("index.json", ["financials-001.json"])
        self.put("financials-001.json", {"L":{"value":1},"M":{"value":2},"S":{"value":3},"X":{"value":4}})
        self.mid = {"M":{"value":9}, **{f"SUP{i}":{"value":i} for i in range(272)}}
        self.put("midcap-refresh-index.json", {"total":273,"files":["midcap-refresh-000.json"]})
        self.put("midcap-refresh-000.json", self.mid)
        self.put("round3-research.json", {"L":{"news":[]},"S":{"news":[]}})
        self.put("listed.json", {"listed":{"L":["L","NSE"],"S":["S","BSE"]}})
    def put(self, name, value):
        (self.root / name).write_text(json.dumps(value))
    def records(self, category):
        root = self.output / category
        index = json.loads((root / "index.json").read_text())
        records = load_shards(root, index["files"])
        self.assertEqual(len(records), index["total"])
        return records
    def test_partition_and_preserve_sources(self):
        before = {p.name:p.read_bytes() for p in self.root.iterdir()}
        counts = partition(self.root, self.output)
        self.assertEqual(counts["mid-cap"]["financial_records"],273)
        self.assertEqual(self.records("large-cap"),{"L":{"value":1}})
        self.assertEqual(self.records("small-cap"),{"S":{"value":3}})
        self.assertEqual(self.records("mid-cap"),self.mid)
        self.assertEqual(json.loads((self.output/"unclassified-legacy.json").read_text()),{"X":{"value":4}})
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()})
        with self.assertRaises(FileExistsError):
            partition(self.root,self.output)
    def test_conflicting_duplicate(self):
        self.put("index.json",["financials-001.json","financials-002.json"])
        self.put("financials-002.json",{"L":{"value":99}})
        with self.assertRaises(ValueError):
            partition(self.root,self.output)
        self.assertFalse(self.output.exists())
    def test_bad_manifest(self):
        self.put("midcap-refresh-index.json",{"total":274,"files":["midcap-refresh-000.json"]})
        with self.assertRaises(ValueError):
            partition(self.root,self.output)
        self.assertFalse(self.output.exists())
    def test_conflicting_membership(self):
        self.put("universe.json",self.rows+[[4,"Large","L","L",1,"Small Cap"]])
        with self.assertRaises(ValueError):
            partition(self.root,self.output)
        self.assertFalse(self.output.exists())
    def test_path_traversal(self):
        self.put("index.json",["../outside.json"])
        with self.assertRaises(ValueError):
            partition(self.root,self.output)
        self.assertFalse(self.output.exists())

if __name__ == "__main__":
    unittest.main()
