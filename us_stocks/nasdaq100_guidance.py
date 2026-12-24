"""Conservative issuer EPS guidance from SEC-filed earnings releases.
No analyst estimates, Yahoo scraping, quarterly extrapolation or historical EPS substitution.
"""
import base64, gzip, json, os, re, sys, time
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

BASE="https://www.sec.gov/Archives/edgar/data/"
YEAR=re.compile(r"\b(?:full[ -]year|fiscal(?:[ -]year)?|FY)\s*(20\d{2})\b|\b(20\d{2})\s*(?:full[ -]year|fiscal[ -]year|outlook|guidance|forecast)\b",re.I)
EXPECT=re.compile(r"\b(?:expect(?:s|ed)?|anticipat(?:e|es|ed)|project(?:s|ed)?|guidance|outlook|forecast(?:s|ed)?|target(?:s|ed)?|reaffirm(?:s|ed)?|rais(?:e|es|ed)|lower(?:s|ed)?)\b",re.I)
EPS=re.compile(r"\b(?P<basis>non[ -]GAAP|adjusted|GAAP)\s+(?:diluted\s+)?(?:earnings(?:\s*\(loss\))?\s+per\s+(?:diluted\s+)?share|EPS)\b(?:\s*\(EPS\))?",re.I)
VALUE=re.compile(r"^\s*(?:is\s+|of\s+|to\s+be\s+|to\s+range\s+from\s+|is\s+expected\s+to\s+be\s+|will\s+be\s+|at\s+|in\s+the\s+range\s+of\s+|range\s+of\s+|approximately\s+|between\s+|from\s+|:|\s)*\s*(?:US\s*\$|\$)\s*(\d+(?:\.\d{1,4})?)(?:\s*(?:to|and|[-–—])\s*(?:US\s*\$|\$)\s*(\d+(?:\.\d{1,4})?))?(?!\d|\.\d)",re.I)
BAD=re.compile(r"\b(?:quarter(?:ly)?|Q[1-4]|three months|previous(?:ly)?|prior guidance|withdraw(?:n|s)?|suspend(?:ed|s)?|not providing)\b",re.I)
EXHIBIT=re.compile(r"(?:ex(?:hibit)?[-_. ]?99|99[-_.]?1|earnings|press[-_.]?release|results|release).*\.html?$",re.I)
class Blocks(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.parts=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"):self.skip+=1
        if tag in ("p","div","li","br","tr","h1","h2","h3"):self.parts.append("\n")
    def handle_endtag(self,tag):
        if tag in ("script","style"):self.skip=max(0,self.skip-1)
        if tag in ("p","div","li","tr","h1","h2","h3"):self.parts.append("\n")
        elif tag in ("td","th"):self.parts.append(" ")
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)
def extract(html, today, usd_reporting):
    parser=Blocks();parser.feed(html)
    candidates=[]
    lines=[" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    lines=[line for line in lines if line]
    context=None
    for i,line in enumerate(lines):
        if len(line)>1800:
            context=None
            continue
        years={int(v) for m in YEAR.finditer(line) for v in m.groups() if v}
        explicit=bool(years and EXPECT.search(line))
        # A standalone short, unambiguous year/guidance heading may establish
        # context for adjacent table rows. Never carry it across a quarterly
        # or historical heading, competing year, or unrelated prose.
        if len(years)==1 and len(line)<100 and explicit and not EPS.search(line) and not BAD.search(line):
            context=(next(iter(years)),i)
        if BAD.search(line) or len(years)>1 or (context and years and context[0] not in years):
            context=None
        if not explicit:
            if not context or i-context[1]>5 or years or not EPS.search(line):continue
            years={context[0]}
        if len(years)!=1:continue
        year=next(iter(years))
        if not today.year<=year<=today.year+2:continue
        for match in EPS.finditer(line):
            before=line[max(0,match.start()-170):match.start()]
            after=line[match.end():match.end()+120]
            if BAD.search(before) or re.search(r"\b(?:was|were|had|previous)\s+(?:expected|forecast|projected)\b",before,re.I):continue
            if explicit and not EXPECT.search(before) and not re.search(r"\b(?:is expected|will be|to range from)\b",after,re.I):continue
            # For heading-based rows, only accept one metric and one complete
            # value/range. Reject multiple-column comparisons or qualifiers.
            if not explicit and (len(list(EPS.finditer(line)))!=1 or len(before)>25):continue
            val=VALUE.match(after)
            if not val:continue
            if not usd_reporting and not re.search(r"US\s*\$",val.group(0),re.I):continue
            low=float(val[1]);high=float(val[2] or val[1])
            if not 0<low<=high<10000:continue
            tail=after[val.end():].lstrip()
            if re.match(r"(?:from|versus|compared|previously|in the prior|per cent|to|and)\b|[%–—-]|(?:US\s*)?\$",tail,re.I):continue
            if not explicit and tail.strip(" .;,:"):continue
            basis="GAAP" if match["basis"].upper()=="GAAP" else "Adjusted/non-GAAP"
            candidates.append((year,basis,low,high))
    unique=set(candidates)
    if not unique:return None
    # Prefer nearest upcoming fiscal year, GAAP. Ambiguous values fail closed.
    year=min(x[0] for x in unique)
    nearest=[x for x in unique if x[0]==year]
    gaap=[x for x in nearest if x[1]=="GAAP"]
    pool=gaap or nearest
    if len(pool)!=1:return None
    year,basis,low,high=pool[0]
    return dict(fiscal_year=year,basis=basis,eps_low=low,eps_high=high,currency="USD")

def decode(path):
    p=json.loads(path.read_text())
    return json.loads(gzip.decompress(base64.b64decode(p["data"]))) if p.get("encoding")=="gzip-base64" else p

def roster(root, approved):
    manifest=decode(root/"manifest.json")
    if manifest.get("count")!=93 or not isinstance(manifest.get("parts"),list) or manifest["parts"]!=[f"part-{i}.json" for i in range(len(manifest["parts"]))]:raise ValueError("Invalid 93-stock snapshot")
    records=[r for p in manifest["parts"] for r in decode(root/p)["records"]]
    if len(records)!=93 or {r["identity"]["ticker"] for r in records}!=set(approved) or len(set(approved))!=93:raise ValueError("Roster mismatch")
    return records

def latest_guidance(agent,record,today):
    identity=record["identity"];e=record["result"]["sec_evidence"];cik=int(e["cik"])
    if e.get("status")!="ok" or e.get("ticker")!=identity["ticker"] or e.get("exchange")!=identity["exchange"] or identity["exchange"]!="NASDAQ":return None
    sub=agent.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    if int(sub.get("cik",-1))!=cik:return None
    # Require exact current SEC ticker/exchange identity.
    if not any(agent.ticker_key(t)==identity["ticker"] and agent.exchange_key(ex)==identity["exchange"] for t,ex in zip(sub.get("tickers",[]),sub.get("exchanges",[]))):return None
    recent=sub.get("filings",{}).get("recent",{})
    items=recent.get("items",[]);checked=0
    for i,(form,published,accession) in enumerate(zip(recent.get("form",[]),recent.get("filingDate",[]),recent.get("accessionNumber",[]))):
        if form not in ("8-K","6-K") or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",accession):continue
        if not (today-timedelta(days=180)<=date.fromisoformat(published)<=today):continue
        if form=="8-K" and i<len(items) and items[i] and not any(x in items[i] for x in ("2.02","7.01")):continue
        checked+=1
        if checked>6:break
        folder=f"{BASE}{cik}/{accession.replace('-','')}/"
        index=agent.get(folder+"index.json")
        names=[x.get("name","") for x in index.get("directory",{}).get("item",[]) if isinstance(x,dict)]
        exhibits=[n for n in names if re.fullmatch(r"[A-Za-z0-9_.-]+",n) and EXHIBIT.search(n)]
        primary=recent.get("primaryDocument",[])
        if i<len(primary) and re.fullmatch(r"[A-Za-z0-9_.-]+",primary[i]) and primary[i] not in exhibits:exhibits.append(primary[i])
        # Only the newest qualifying release with a verifiable outlook is used.
        candidates=[]
        for n in exhibits[:8]:
            source=folder+n
            result=extract(agent.get_document(source),today,bool(e.get("annual")))
            if result:candidates.append(dict(result,ticker=identity["ticker"],exchange=identity["exchange"],cik=cik,published=published,source=source))
        if candidates:
            if len({(r["fiscal_year"],r["basis"],r["eps_low"],r["eps_high"]) for r in candidates})!=1:return None
            return candidates[0]
        if exhibits and form=="8-K" and i<len(items) and "2.02" in items[i]:return None
    return None

def main(root,approved_path):
    from edgar import Edgar
    from market import collect_quotes
    import requests
    root=Path(root);approved=json.loads(Path(approved_path).read_text());records=roster(root,approved)
    agent=Edgar(os.environ["SEC_USER_AGENT"]);today=datetime.now(timezone.utc).date()
    results=[];failed=0;failed_tickers=set()
    for i,r in enumerate(records,1):
        try:
            result=latest_guidance(agent,r,today)
            if result:results.append(result)
        except Exception:failed+=1;failed_tickers.add(r['identity']['ticker'])
        print(f"GUIDANCE_PROGRESS {i}/93 found={len(results)} errors={failed}",flush=True)
    # Do not silently erase usable evidence on a partial network failure.
    if failed>10:raise RuntimeError("Too many issuer collection errors; retain prior snapshot")
    path=root/"issuer-guidance.json";prior=decode(path) if path.exists() else {"records":[]}
    by={r["ticker"]:r for r in prior.get("records",[]) if r.get("ticker") in failed_tickers and date.fromisoformat(r["published"])>=today-timedelta(days=180)}
    by.update({r["ticker"]:r for r in results})
    path.write_text(json.dumps({"version":1,"collected_at":datetime.now(timezone.utc).isoformat(),"records":sorted(by.values(),key=lambda x:x["ticker"])},allow_nan=False,separators=(",",":"))+"\n")
    print(f"GUIDANCE_DONE assessed=93 new={len(results)} retained={len(by)} errors={failed}",flush=True)
    # Refresh the theme quote evidence only, never replace shared exchange data.
    try:
        with requests.Session() as session:snapshot=collect_quotes(session)
        snapshot["records"]=[q for q in snapshot["records"] if q["exchange"]=="NASDAQ" and q["ticker"] in approved]
        verified=root/"market-verified.json";old=decode(verified) if verified.exists() else {}
        if snapshot["split_checked"] and snapshot["records"] and snapshot["as_of"]>=old.get("as_of",""):
            verified.write_text(json.dumps(snapshot,allow_nan=False,separators=(",",":"))+"\n")
        print(f"NASDAQ100_MARKET covered={len(snapshot['records'])} split_checked={int(snapshot['split_checked'])}",flush=True)
    except Exception as exc:print("NASDAQ100_MARKET_ERROR="+type(exc).__name__,flush=True)
if __name__=="__main__":
    try:main(*sys.argv[1:])
    except Exception as exc:
        print("GUIDANCE_ERROR="+type(exc).__name__,flush=True);raise SystemExit(1) from None
