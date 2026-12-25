"""Offline import of an explicitly authorized Finviz market-data delivery.
No HTTP access or publication. Input is a normalized, dated delivery provided
under written permission covering collection, storage, display and exports.
"""
import json
import math
import os
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from nasdaq100_guidance import roster

SOURCE = "https://finviz.com/"
FIELDS = ("close", "market_cap", "shares_outstanding", "trailing_pe", "eps_ttm",
          "forward_pe", "eps_next_year", "eps_growth_3_5y", "peg", "debt_to_equity",
          "institutional_holding", "insider_holding")

def validate(data, records, permission, now):
    if not permission or not permission.strip():
        raise ValueError("Written Finviz permission required")
    if data.get("version") != 1 or data.get("source") != SOURCE or data.get("permission_ref") != permission:
        raise ValueError("Permission/source mismatch")
    day = date.fromisoformat(data["as_of"])
    collected = datetime.fromisoformat(data["collected_at"].replace("Z", "+00:00"))
    if day.isoformat() != data["as_of"] or not 0 <= (now.date()-day).days <= 7 or collected.tzinfo is None or collected.date() < day or collected > now:
        raise ValueError("Stale or future delivery")
    identities = {r["identity"]["ticker"]: r for r in records}
    if len(identities) != 93 or len(data["records"]) != 93:
        raise ValueError("Exact 93-stock roster required")
    seen = set()
    clean = []
    for r in data["records"]:
        t = r["ticker"]
        if t in seen or t not in identities:
            raise ValueError("Duplicate or unknown security")
        seen.add(t)
        i = identities[t]["identity"]
        e = identities[t]["result"]["sec_evidence"]
        if (r["exchange"] != "NASDAQ" or i["exchange"] != "NASDAQ" or e["status"] != "ok"
            or e["ticker"] != t or e["exchange"] != "NASDAQ" or type(r["cik"]) is not int
            or r["cik"] < 1 or r["cik"] != int(e["cik"]) or r["as_of"] != data["as_of"]
            or r["currency"] != "USD"):
            raise ValueError("Identity/currency/date mismatch")
        if any(v is not None and (type(v) not in (int,float) or not math.isfinite(v)) for v in (r[k] for k in FIELDS)):
            raise ValueError("Invalid metric")
        clean.append({k:r[k] for k in ("ticker","exchange","cik","currency","as_of",*FIELDS)})
    return {**{k:data[k] for k in ("version","source","permission_ref","as_of","collected_at")},
            "records": sorted(clean,key=lambda r:r["ticker"])}

def stage(root, records, data, permission, now):
    clean = validate(data, records, permission, now)
    path = Path(root) / "finviz-market.json"
    if path.exists():
        old = json.loads(path.read_text())
        if old.get("as_of","") > clean["as_of"] or (old.get("as_of")==clean["as_of"] and old.get("collected_at","") > clean["collected_at"]):
            raise ValueError("Older snapshot would overwrite fresh evidence")
    f = tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False,encoding="utf-8")
    try:
        with f:
            json.dump(clean,f,allow_nan=False,separators=(",",":"))
            f.write("\n")
        os.replace(f.name,path)
    finally:
        if os.path.exists(f.name): os.unlink(f.name)
    return {k:sum(r[k] is not None for r in clean["records"]) for k in FIELDS}

def main(root, approved_path, input_path):
    permission = os.environ.get("US_FINVIZ_PERMISSION_REF")
    if not permission: raise ValueError("Written Finviz permission required; import disabled")
    records=roster(Path(root),json.loads(Path(approved_path).read_text()))
    print("FINVIZ_STAGED_COVERAGE",json.dumps(stage(root,records,json.loads(Path(input_path).read_text()),permission,datetime.now(timezone.utc))))

if __name__ == "__main__":
    main(*sys.argv[1:])
