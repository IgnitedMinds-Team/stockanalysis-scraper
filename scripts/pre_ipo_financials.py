"""Collect verified public financial histories for the Pre-IPO directory."""
import datetime, json, re, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin, urlsplit
from difflib import SequenceMatcher
from lxml import html

root=Path(__file__).resolve().parents[1]
output=root/"data/pre-ipo-financials.json"
today=datetime.date.today().isoformat()
def norm(s):
    return re.sub(r"[^a-z0-9]","",re.sub(r"\b(?:private|pvt|limited|ltd)\b","",s.lower()))
def get(url):
    for attempt in range(3):
        try:
            with urlopen(Request(url,headers={"User-Agent":"EquiSight financial research/1.0"}),timeout=25) as response:
                return json.loads(response.read()) if "/api/company/search/" in url else html.fromstring(response.read())
        except HTTPError as e:
            if e.code!=429 or attempt==2: raise
            time.sleep(max(120*2**attempt,int(e.headers.get("Retry-After","0")) if e.headers.get("Retry-After","").isdigit() else 0))
def verified_url(row):
    name=row["company"]
    names=[name]+list(row.get("workbook_aliases") or [])
    names=[norm(x) for x in names if isinstance(x,str) and len(norm(x))>=5]
    if not names: return None
    results=get("https://www.screener.in/api/company/search/?"+urlencode({"q":name}))
    matches=[]
    for item in results if isinstance(results,list) else []:
        candidate=norm(str(item.get("name","")))
        if candidate in names:
            url=urljoin("https://www.screener.in",str(item.get("url","")))
            if urlsplit(url).netloc=="www.screener.in" and re.fullmatch(r"/company/(?:id/\d+|[A-Za-z0-9-]+)/(?:consolidated/)?",urlsplit(url).path):
                matches.append(url)
    return matches[0] if len(set(matches))==1 else None
def number(s):
    try: return float(s.replace(",","").replace("%","").replace("₹","").strip())
    except ValueError: return None
def collect(row):
    url=verified_url(row)
    if not url: return {"status":"No unique exact-name Screener match","observations":[]}
    time.sleep(6)
    doc=get(url)
    names=[norm(row["company"])]+[norm(x) for x in row.get("workbook_aliases",[]) if isinstance(x,str)]
    headings=doc.xpath("//h1")
    if not headings or norm(headings[0].text_content()) not in names:
        return {"status":"Company identity not verified","observations":[]}
    basis="Screener public "+("consolidated" if "/consolidated/" in url else "standalone")+" statements"
    out=[]
    def series(section,pattern):
        tables=doc.xpath("//*[@id=$section]//table",section=section)
        if not tables:return {}
        rows=[[" ".join(c.text_content().split()) for c in tr.xpath("./th|./td")] for tr in tables[0].xpath(".//tr")]
        if not rows:return {}
        header=rows[0]
        for r in rows[1:]:
            if r and re.fullmatch(pattern,r[0].rstrip(" +"),re.I):
                return {p:n for p,v in zip(header[1:],r[1:]) if re.fullmatch(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) 20\d{2}",p) and (n:=number(v)) is not None}
        return {}
    def add(metric,points,source_basis=basis):
        out.extend(dict(metric=metric,period=p,value=v,basis=source_basis,source=url) for p,v in points.items())
    sales=series("profit-loss",r"Sales")
    profit=series("profit-loss",r"Net Profit")
    capital=series("balance-sheet",r"(?:Equity|Share) Capital")
    reserves=series("balance-sheet",r"Reserves(?: & Surplus)?")
    borrow=series("balance-sheet",r"Borrowings")
    equity={p:capital[p]+reserves[p] for p in capital.keys() & reserves.keys()}
    add("Revenue (₹ crore)",sales);add("Net profit (₹ crore)",profit)
    add("EPS",series("profit-loss",r"EPS(?: in Rs)?\.?"))
    add("Operating margin (%)",series("profit-loss",r"OPM\s*%?"))
    add("ROCE",series("ratios",r"ROCE\s*%?"))
    add("Operating cash flow (₹ crore)",series("cash-flow",r"Cash from Operating Activity"))
    add("Debt / equity",{p:borrow[p]/equity[p] for p in borrow.keys() & equity.keys() if equity[p]>0},basis+" · borrowings / equity")
    roe={}
    for p,v in profit.items():
        prev=p[:-4]+str(int(p[-4:])-1)
        if p in equity and prev in equity and equity[p]+equity[prev]>0:roe[p]=200*v/(equity[p]+equity[prev])
    add("ROE",roe,basis+" · net profit / average equity")
    add("PAT margin",{p:100*profit[p]/sales[p] for p in profit.keys() & sales.keys() if sales[p]>0},basis+" · calculated")
    for p,v in sales.items():
        for years in (5,4,3):
            prev=p[:-4]+str(int(p[-4:])-years)
            if v>0 and sales.get(prev,0)>0:
                add("3–5 year revenue CAGR",{p:100*((v/sales[prev])**(1/years)-1)},basis+" · calculated "+str(years)+"Y");break
    for metric,pattern in [("Promoter holding (%)",r"Promoters?"),("FII holding (%)",r"FIIs?"),("DII holding (%)",r"DIIs?"),("Public holding (%)",r"Public")]:
        add(metric,series("shareholding",pattern))
    return {"status":"Available" if out else "No supported public financial histories","source":url,"observations":out}
def main():
    data=json.loads(output.read_text()) if output.exists() else {}
    rows=[r for r in json.loads((root/"original-screener-stocks.json").read_text()) if r.get("theme")=="Precision Engineering"]
    for i,row in enumerate(rows,1):
        name=row["company"]
        if data.get(name,{}).get("checked")==today:continue
        try: result=collect(row)
        except HTTPError as e:
            if e.code in (403,429):raise SystemExit("Provider paused access: HTTP "+str(e.code))
            result={"status":"HTTP "+str(e.code),"observations":[]}
        except (OSError,ValueError,TypeError) as e:
            result={"status":"Source unavailable","observations":[]}
        if not result["observations"] and data.get(name,{}).get("observations"):
            result["observations"]=data[name]["observations"]
        data[name]=dict(result,checked=today)
        tmp=output.with_suffix(".tmp")
        tmp.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")))
        tmp.replace(output)
        print(f"{i}/{len(rows)} {name}: {result['status']} ({len(result['observations'])} observations)",flush=True)
        time.sleep(6)
if __name__=="__main__":main()
