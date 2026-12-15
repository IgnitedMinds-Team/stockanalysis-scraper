#!/usr/bin/env python3
"""Stage isolated market-cap datasets from a private EquiSight checkout.
No network, no credentials, no source modification. Output must not exist.
"""
import argparse
import json
from pathlib import Path
import tempfile
import os

CATEGORIES = {"Large Cap": "large-cap", "Mid Cap": "mid-cap", "Small Cap": "small-cap"}

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":"))+"\n", encoding="utf-8")

def load_shards(root, files):
    result = {}
    for name in files:
        if Path(name).name != name or not name.endswith(".json"):
            raise ValueError("Invalid shard filename")
        shard = read(root / name)
        if not isinstance(shard, dict):
            raise ValueError("Invalid financial shard")
        for key, value in shard.items():
            if key in result and result[key] != value:
                raise ValueError("Conflicting duplicate financial identifier")
            result[key] = value
    return result

def partition(root, output):
    if output.exists():
        raise FileExistsError("Output already exists; refusing overwrite")
    rows = read(root / "universe.json")
    membership = {}
    for row in rows:
        key, category = row[2], row[5]
        if category not in CATEGORIES:
            continue
        if key in membership and membership[key] != category:
            raise ValueError("Conflicting universe classification")
        membership[key] = category
    legacy = load_shards(root, read(root / "index.json"))
    manifest = read(root / "midcap-refresh-index.json")
    mid = load_shards(root, manifest["files"])
    if len(mid) != manifest["total"]:
        raise ValueError("Mid Cap manifest count mismatch")
    research = read(root / "round3-research.json")
    listing = read(root / "listed.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "datasets"
        stage.mkdir()
        counts = {}
        for category, slug in CATEGORIES.items():
            folder = stage / slug
            folder.mkdir()
            ids = {key for key, value in membership.items() if value == category}
            if slug == "mid-cap":
                ids |= set(mid)
            records = {key: legacy[key] for key in ids if key in legacy}
            if slug == "mid-cap":
                records.update(mid)
            files = []
            keys = sorted(records)
            for i in range(0, len(keys), 50):
                name = f"financials-{i//50:03d}.json"
                write(folder / name, {key: records[key] for key in keys[i:i+50]})
                files.append(name)
            write(folder / "index.json", {"category": category, "total": len(records), "files": files})
            write(folder / "universe.json", [row for row in rows if row[2] in ids])
            write(folder / "round3-research.json", {k:v for k,v in research.items() if k in ids})
            write(folder / "listed.json", {"listed": {k:v for k,v in listing["listed"].items() if k in ids}})
            if load_shards(folder, files) != records:
                raise ValueError("Round-trip validation failed")
            counts[slug] = {"members": len(ids), "financial_records": len(records)}
        unclassified = {k:v for k,v in legacy.items() if k not in membership and k not in mid}
        write(stage / "unclassified-legacy.json", unclassified)
        write(stage / "migration-report.json", {"categories":counts,"legacy_records":len(legacy),"midcap_refresh_records":len(mid),"unclassified_records":len(unclassified),"midcap_overlapping_other_categories":sum(membership.get(k) in ("Large Cap","Small Cap") for k in mid)})
        os.rename(stage, output)
    return counts

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market_cap_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(partition(args.market_cap_root, args.output), indent=2))
