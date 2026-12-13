"""Fetch exact company master matches from the government OGD API."""
import csv, json, os, re, sys, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path
from collections import defaultdict

RESOURCE = "4dbe5667-7b6b-41d7-82af-211562424d9a"
BASE = "https://api.data.gov.in/resource/" + RESOURCE
def legal(s):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\bltd\.?\b", "limited", str(s or ""), flags=re.I).lower())
def fetch(key, field, value):
    query = urllib.parse.urlencode({"api-key":key,"format":"json","limit":100,"filters["+field+"]":value})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(BASE+"?"+query, timeout=30) as f:
                obj=json.load(f)
            if not isinstance(obj.get("records"),list):
                raise SystemExit("Unexpected OGD API response; check configuration.")
            if int(obj.get("total",len(obj["records"])))>len(obj["records"]):
                return []
            return obj["records"]
        except (urllib.error.URLError, TimeoutError, ValueError):
            if attempt==2: raise SystemExit("OGD API request failed; check API key, availability or limits.")
            time.sleep(2**attempt)
def main(root, output):
    key=os.environ.get("DATA_GOV_API_KEY","")
    if not key: raise SystemExit("Missing DATA_GOV_API_KEY repository secret.")
    stocks=json.loads((root/"original-screener-stocks.json").read_text())
    companies=json.loads((root/"data/company-milestones.json").read_text())["companies"]
    by_ticker={v["ticker"]:v for v in companies.values() if v.get("ticker")}
    by_name=defaultdict(list)
    for n,v in companies.items(): by_name[legal(n)].append(v)
    queries=set()
    for r in stocks:
        if not r.get("ticker"): continue
        name=r["company"]
        matches=by_name[legal(name)]
        v=by_ticker.get(r["ticker"]) or (matches[0] if len(matches)==1 else {})
        if v.get("established_date") or v.get("established_year"): continue
        if v.get("cin"): queries.add(("CIN",v["cin"].upper()))
        else:
            name=re.sub(r"\bltd\.?\b","LIMITED",name,flags=re.I).upper()
            name=re.sub(r"\s+"," ",name).strip().rstrip(".")
            queries.add(("CompanyName",name))
    fields=["CIN","CompanyName","CompanyRegistrationdate_date"]
    found={}
    for i,(field,value) in enumerate(sorted(queries),1):
        for r in fetch(key,field,value):
            if all(r.get(x) for x in fields):
                found[tuple(r[x] for x in fields)]= {x:r[x] for x in fields}
        if i%25==0: print("Lookups completed:",i,"/",len(queries),flush=True)
        time.sleep(.2)
    with open(output,"w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=fields)
        writer.writeheader()
        writer.writerows(found.values())
    print("MCA lookups:",len(queries),"candidate records:",len(found))
if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
