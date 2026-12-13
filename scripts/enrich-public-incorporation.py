"""Registration-free incorporation lookup from public NSE issuer profiles.
Accept only explicit incorporation fields with a matching symbol and CIN year.
Never use listing date, founding claims or CIN year alone as incorporation date.
"""
import json, re, sys, time, urllib.request, urllib.parse, urllib.error, http.cookiejar
from pathlib import Path
from datetime import datetime, date
from collections import defaultdict

BASE = "https://www.nseindia.com"
def norm(s):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\bltd\.?\b", "limited", str(s or ""), flags=re.I).lower())
def parse_date(s):
    if not isinstance(s,str): return None
    for fmt in ("%Y-%m-%d","%d-%b-%Y","%d-%m-%Y","%d/%m/%Y","%d %b %Y","%d-%B-%Y"):
        try:
            d=datetime.strptime(s.strip(),fmt).date()
            if date(1800,1,1)<=d<=date.today(): return d.isoformat()
        except ValueError: pass
    return None
def profile_record(payload,symbol,name,isin=None):
    info=payload.get("info") or {}
    meta=payload.get("metadata") or {}
    profile=payload.get("companyProfile") or {}
    if not all(isinstance(x,dict) for x in (info,meta,profile)): return None
    if str(info.get("symbol") or meta.get("symbol") or "").upper()!=symbol: return None
    actual_isin=info.get("isin") or meta.get("isin")
    if isin and actual_isin and isin!=actual_isin: return None
    if norm(info.get("companyName") or meta.get("companyName"))!=norm(name) and not (isin and isin==actual_isin): return None
    fields={}
    for part in (info,meta,profile,payload):
        for k,v in part.items():
            fields.setdefault(re.sub(r"[^a-z]","",k.lower()),v)
    cin=str(fields.get("cin") or fields.get("corporateidentificationnumber") or "").upper().strip()
    if not re.fullmatch(r"[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}",cin): return None
    d=parse_date(fields.get("dateofincorporation") or fields.get("incorporationdate") or fields.get("companyregistrationdate"))
    if not d or cin[8:12]!=d[:4]: return None
    return {"cin":cin,"established_date":d,"established_year":int(d[:4])}
def main(root):
    path=root/"data/company-milestones.json"
    payload=json.loads(path.read_text())
    companies=payload["companies"]
    stocks=json.loads((root/"original-screener-stocks.json").read_text())
    by_symbol={v["ticker"]:v for v in companies.values() if v.get("ticker")}
    by_name=defaultdict(list)
    for n,v in companies.items(): by_name[norm(n)].append(v)
    opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    opener.addheaders=[("User-Agent","EquiSight/1.0 (public company metadata research)"),("Accept","application/json, text/html"),("Referer",BASE+"/")]
    try:
        with opener.open(BASE,timeout=15) as f: f.read(1024)
    except (OSError,ValueError):
        print("NSE public profile access unavailable; leaving incorporation records unchanged.")
        return
    attempted=set(); updated=0; denied=0; no_evidence=0
    for row in stocks:
        symbol=str(row.get("ticker") or "").upper()
        if not symbol or symbol in attempted: continue
        name=row["company"]; matches=by_name[norm(name)]
        v=by_symbol.get(symbol) or (matches[0] if len(matches)==1 else None)
        if v and (v.get("established_date") or v.get("established_year")): continue
        if v and v.get("ticker",symbol)!=symbol: continue
        attempted.add(symbol)
        url=BASE+"/api/quote-equity?"+urllib.parse.urlencode({"symbol":symbol})
        try:
            with opener.open(url,timeout=15) as f: data=json.load(f)
        except urllib.error.HTTPError as e:
            if e.code in (401,403,429):
                denied+=1
                print("NSE access restricted or rate limited; stopping profile lookups.")
                break
            continue
        except (OSError,ValueError): continue
        evidence=profile_record(data,symbol,name,(v or {}).get("isin") or row.get("isin"))
        if evidence:
            if v is not None and v.get("cin") and v["cin"]!=evidence["cin"]: continue
            if v is None:
                if name in companies: continue
                v=companies[name]={"ticker":symbol}
            v.update(evidence,established_source=url)
            by_symbol[symbol]=v
            updated+=1
        else: no_evidence+=1
        if len(attempted)%25==0: print("Profile lookups:",len(attempted),"updated:",updated,flush=True)
        time.sleep(1)
    if updated:
        payload["as_of"]=date.today().isoformat()
        path.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n")
    print("Public profile lookups:",len(attempted),"updated:",updated,"without explicit evidence:",no_evidence,"restricted:",denied)
if __name__=="__main__":
    main(Path(sys.argv[1]))
