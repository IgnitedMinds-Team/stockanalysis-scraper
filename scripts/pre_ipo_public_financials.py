"""Discover and extract conservative, source-linked public annual financial tables.
Supports HTML and text PDFs; ambiguous table layouts are deliberately skipped.
"""
import datetime, io, json, re, time, urllib.parse
from pathlib import Path
import requests
import pdfplumber
from lxml import html
from ddgs import DDGS

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/pre-ipo-public-financials.json"
TODAY=datetime.date.today().isoformat()
SESSION=requests.Session()
SESSION.headers["User-Agent"]="EquiSight public financial research/1.0"
def normalize(s):
    return re.sub(r"[^a-z0-9]","",re.sub(r"\b(?:private|pvt|limited|ltd)\b","",s.lower()))
def identity(text,names):
    text=normalize(text)
    return any(len(n)>=7 and n in text for n in names)
def read_mapping(source,key):
    start=source.index("const "+key+"=")+len("const "+key+"=")
    return json.JSONDecoder().raw_decode(source[start:])[0]
def url_clean(url):
    u=urllib.parse.urlsplit(url)
    if u.scheme!="https" or not u.hostname or u.username or u.password:return None
    if u.hostname in ("localhost","127.0.0.1") or u.hostname.endswith(".local"):return None
    if u.hostname=="www.icra.in" and u.path=="/web/viewer.html":
        target=urllib.parse.parse_qs(u.query).get("file",[""])[0]
        if target.startswith("/Rating/"):return urllib.parse.urljoin("https://www.icra.in",target)
    return urllib.parse.urldefrag(url)[0]
def sources(row,known):
    urls=list(known)
    name=row["company"]
    for query in [f'"{name}" financial revenue net profit annual report India',f'"{name}" credit rating financials FY revenue PAT India']:
        try:
            for item in DDGS(timeout=15).text(query,max_results=5):
                if item.get("href"):urls.append(item["href"])
        except Exception as e: print("Search unavailable:",type(e).__name__,flush=True)
        time.sleep(3)
    return list(dict.fromkeys(u for x in urls if (u:=url_clean(x))))[:14]
def download(url):
    with SESSION.get(url,timeout=(10,25),stream=True) as resp:
        resp.raise_for_status()
        parts=[]; size=0
        for chunk in resp.iter_content(65536):
            size+=len(chunk)
            if size>25_000_000:raise ValueError("Document too large")
            parts.append(chunk)
        return b"".join(parts),resp.url
def clean(s):return " ".join(str(s or "").split())
def number(s):
    s=clean(s).replace(",","").replace("%","").replace("₹","")
    if re.fullmatch(r"\(\d+(?:\.\d+)?\)",s):s="-"+s[1:-1]
    return float(s) if re.fullmatch(r"-?\d+(?:\.\d+)?",s) else None
def period(s):
    s=clean(s)
    m=re.fullmatch(r"(?:FY\s*|FY\s*20|FY\s*20\d{2}[-–/]|20\d{2}[-–/])(\d{2})\s*(?:\([Aa]\))?",s,re.I)
    if m:return "Mar 20"+m[1]
    m=re.fullmatch(r"(?:FY\s*|March\s*|Mar\s*|31[ ./-]0?3[ ./-])?(20\d{2})\s*(?:\([Aa]\))?",s,re.I)
    return "Mar "+m[1] if m else None
METRICS=[
    (r"(?:total operating income|operating income|operating revenue|revenue from operations|net sales|sales|revenue)","Revenue (₹ crore)",True),
    (r"(?:profit after tax|pat|net profit|net income)","Net profit (₹ crore)",True),
    (r"(?:ebitda|pbitda|pb idt|pb idta|pbidta|pbidt)","EBITDA (₹ crore)",True),
    (r"(?:ebitda margin|pb idt margin|pbidt margin|pbidta margin)","EBITDA margin",False),
    (r"(?:pat margin|net profit margin)","PAT margin",False),
    (r"(?:roce|return on capital employed)","ROCE",False),
    (r"(?:roe|return on equity)","ROE",False),
    (r"(?:debt/equity|debt / equity|debt equity ratio|debt-to-equity ratio)","Debt / equity",False),
    (r"(?:cash flow from operating activities|net cash from operating activities|operating cash flow)","Operating cash flow (₹ crore)",True),
    (r"(?:receivable days|debtor days)","Receivable days",False),
    (r"(?:inventory days)","Inventory days",False),
    (r"(?:payable days|creditor days)","Payable days",False),
    (r"(?:interest coverage|interest coverage ratio)","Interest coverage (source definition, ×)",False)]
def extract_grid(grid,context,url):
    rows=[[clean(c) for c in r] for r in grid if r]
    out=[]
    for i,header in enumerate(rows):
        if len(header)<2:continue
        dates={j:p for j,x in enumerate(header[1:],1) if (p:=period(x))}
        if not dates or len(set(dates.values()))!=len(dates):continue
        # Reject explicit interim/provisional periods; don't treat arbitrary bare years as annual without context.
        if re.search(r"\b(?:quarter|half.year|nine.month|provisional|unaudited|estimated|projected)\b", " ".join(header),re.I):continue
        near=" ".join(" ".join(r) for r in rows[max(0,i-2):i+1])+" "+context
        if not re.search(r"\b(?:annual|financial year|FY|March|audited|financial indicators|financial results)\b",near,re.I):continue
        base="Public financial table"
        if re.search(r"\bconsolidated\b",near,re.I) and not re.search(r"\bstandalone\b",near,re.I):base+=" · consolidated"
        elif re.search(r"\bstandalone\b",near,re.I) and not re.search(r"\bconsolidated\b",near,re.I):base+=" · standalone"
        for row in rows[i+1:]:
            if len(row)<2:continue
            if any(period(c) for c in row[1:]) and sum(bool(period(c)) for c in row[1:])>=len(dates):break
            label=row[0].lower().strip()
            key=re.sub(r"\s*\([^)]*\)\s*$","",label).strip(" :")
            for pattern,metric,money in METRICS:
                if not re.fullmatch(pattern,key,re.I):continue
                factor=1
                if money:
                    unit=label+" "+near
                    units=set()
                    if re.search(r"\b(?:crores?|cr\.?)\b",unit,re.I):units.add(1)
                    if re.search(r"\b(?:lakhs?|lacs?)\b",unit,re.I):units.add(.01)
                    if re.search(r"\bmillions?\b",unit,re.I):units.add(.1)
                    if len(units)!=1:continue
                    factor=units.pop()
                for j,p in dates.items():
                    if j>=len(row):continue
                    v=number(row[j])
                    if v is not None:out.append(dict(metric=metric,period=p,value=round(v*factor,6),basis=base+" · "+row[0],source=url))
    return out
def extract(url,names):
    raw,final=download(url)
    if raw.startswith(b"%PDF"):
        with pdfplumber.open(io.BytesIO(raw)) as doc:
            first=" ".join((p.extract_text() or "")[:12000] for p in doc.pages[:3])
            if not identity(first,names):return []
            out=[]
            for idx,page in enumerate(doc.pages[:180],1):
                ctx=page.extract_text() or ""
                if not re.search(r"financial|revenue|profit|operating income",ctx,re.I):continue
                # Avoid group-wide data for subsidiaries without explicit page identity.
                if not identity(ctx,names) and not identity(first[:2500],names):continue
                for grid in page.extract_tables():out.extend(extract_grid(grid,ctx,final+"#page="+str(idx)))
            return out
    doc=html.fromstring(raw)
    for node in doc.xpath("//script|//style|//nav|//footer"):node.drop_tree()
    title=" ".join(doc.xpath("//title/text()|//h1/text()|//h2/text()"))
    if not identity(title,names):return []
    out=[]
    for table in doc.xpath("//table"):
        grid=[[c.text_content() for c in tr.xpath("./th|./td")] for tr in table.xpath(".//tr")]
        caption=" ".join(table.xpath("./caption//text()"))
        previous=table.xpath("preceding::*[self::h2 or self::h3 or self::p][1]")
        ctx=caption+" "+(previous[0].text_content() if previous else "")
        out.extend(extract_grid(grid,ctx,final))
    return out
def main():
    source=(ROOT/"index.html").read_text()
    known=read_mapping(source,"companySources")
    annual=read_mapping(source,"ipoAnnualSources")
    rows=[r for r in json.loads((ROOT/"original-screener-stocks.json").read_text()) if r.get("theme")=="Precision Engineering"]
    data=json.loads(OUT.read_text()) if OUT.exists() else {}
    for i,row in enumerate(rows,1):
        name=row["company"]
        if data.get(name,{}).get("checked")==TODAY:continue
        names=[normalize(x) for x in [name]+list(row.get("workbook_aliases") or []) if isinstance(x,str)]
        urls=[v[1] for v in known.get(name,[])]+[v["url"] for v in annual.get(name,[])]
        observations=list(data.get(name,{}).get("observations",[]))
        checked=[]
        for url in sources(row,urls):
            try:
                obs=extract(url,names)
                observations.extend(obs);checked.append(url)
            except Exception as e:print(f"{name}: {type(e).__name__} {url}",flush=True)
            time.sleep(3)
        seen=set();unique=[]
        for p in observations:
            key=json.dumps(p,sort_keys=True)
            if key not in seen:seen.add(key);unique.append(p)
        data[name]=dict(checked=TODAY,status="Public observations found" if unique else "No extractable verified annual table",observations=unique,sources_checked=checked)
        tmp=OUT.with_suffix(".tmp");tmp.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")));tmp.replace(OUT)
        print(f"{i}/{len(rows)} {name}: {len(unique)} source-linked observations",flush=True)
if __name__=="__main__":main()
