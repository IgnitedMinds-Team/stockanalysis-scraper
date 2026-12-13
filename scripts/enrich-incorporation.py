"""Import official MCA company-master CSVs, matching unique legal names or CINs.
Usage: python enrich-incorporation.py PRIVATE_ROOT CSV [CSV ...]
No data is published when the source schema is invalid.
"""
import csv, json, re, sys
from pathlib import Path
from datetime import datetime, date
from collections import defaultdict

SOURCE = "https://data.gov.in/catalog/company-master-data"
def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())
def legal(s):
    s = re.sub(r"\bltd\.?\b", "limited", str(s or ""), flags=re.I)
    return norm(s)
def parse_date(s):
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d/%b/%Y"):
        try:
            d = datetime.strptime(s.strip(), fmt).date()
            if date(1800,1,1) <= d <= date.today(): return d.isoformat()
        except ValueError: pass
    return None

def run(root, files):
    path = root / "data/company-milestones.json"
    payload = json.loads(path.read_text())
    companies = payload["companies"]
    stocks = json.loads((root / "original-screener-stocks.json").read_text())
    wanted = {legal(r["company"]) for r in stocks if r.get("ticker")}
    wanted.update(legal(n) for n in companies)
    by_name = defaultdict(set)
    by_cin = defaultdict(set)
    wanted_cins = {str(v.get("cin","")).upper() for v in companies.values() if v.get("cin")}
    for file in files:
        with open(file, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            fields = {norm(n):n for n in reader.fieldnames or []}
            def col(*opts):
                return next((fields[x] for x in opts if x in fields),None)
            name = col("companyname","nameofcompany","company")
            cin = col("cin","corporateidentificationnumber","corporateidentitynumber")
            registered = col("dateofregistration","dateofincorporation","registrationdate","incorporationdate","companyregistrationdate","companyregistrationdatedate")
            if not all((name,cin,registered)): raise ValueError("Unsupported MCA CSV schema")
            for r in reader:
                k = legal(r[name])
                c = r[cin].strip().upper()
                if k not in wanted and c not in wanted_cins: continue
                d = parse_date(r[registered])
                if not d or not re.fullmatch(r"[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}",c): continue
                if c[8:12] != d[:4]: continue
                by_name[k].add((c,d))
                by_cin[c].add((c,d))
    by_ticker = {v["ticker"]:v for v in companies.values() if v.get("ticker")}
    by_legal = defaultdict(list)
    for n,v in companies.items(): by_legal[legal(n)].append(v)
    updated=0
    for r in stocks:
        symbol = r.get("ticker")
        if not symbol: continue
        name = r["company"]
        matches = by_legal[legal(name)]
        v = by_ticker.get(symbol)
        if v is None and len(matches)==1: v=matches[0]
        if v is not None and (v.get("established_date") or v.get("established_year")): continue
        candidates = by_cin.get(v.get("cin","").upper(),set()) if v and v.get("cin") else by_name[legal(name)]
        if len(candidates)!=1: continue
        c,d=next(iter(candidates))
        if v is not None and v.get("ticker",symbol)!=symbol: continue
        if v is None:
            if name in companies: continue
            v=companies[name]={}
        v.update(ticker=symbol,cin=c,established_date=d,established_year=int(d[:4]),established_source=SOURCE)
        by_ticker[symbol]=v
        updated+=1
    if updated:
        payload["as_of"]=date.today().isoformat()
        path.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n")
    print("Incorporation records updated:",updated)
if __name__=="__main__":
    if len(sys.argv)<3: raise SystemExit(__doc__)
    run(Path(sys.argv[1]),sys.argv[2:])
