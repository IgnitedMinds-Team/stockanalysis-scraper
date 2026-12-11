#!/usr/bin/env python3
"""Refresh Recycling exclusively from verified Screener company pages."""
import datetime, difflib, html, json, os, re, time, urllib.request, urllib.error
from pathlib import Path
from bs4 import BeautifulSoup
ROOT=Path(".")
PATHS=[ROOT/"original-screener-stocks.json",ROOT/"data/investments-2026-10-16.json"]
records=json.loads(PATHS[0].read_text())
recycling=[r for r in records if r.get("theme")=="Recycling"]
assert len(recycling)>=85
report={"time_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"theme":"Recycling","total":len(recycling),"refreshed":0,"failed":0,"failures":[],"verified_urls":0,"details":[]}
def norm(s):
    s=html.unescape(str(s)).lower().replace("&","and")
    s=re.sub(r"\b(limited|ltd|india|industries|company|co|private|pvt)\b","",s)
    return re.sub(r"[^a-z0-9]","",s)
def number(s):
    s=str(s).strip().replace(",","").replace("₹","").replace("%","").replace("Rs.","").replace("−","-")
    if not s or s in {"-","--","—","NA","N/A"}:return None
    neg=s.startswith("(") and s.endswith(")")
    s=s.strip("() ")
    if s.endswith("Cr."):s=s[:-3].strip()
    try:return -float(s) if neg else float(s)
    except ValueError:return None
def fetch(url):
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/123.0 Safari/537.36","Accept":"text/html,application/xhtml+xml"})
    with urllib.request.urlopen(req,timeout=40) as resp:return resp.read().decode("utf-8","replace")
def parse_table(soup, section, labels):
    sec=soup.find(id=section)
    if not sec:return {}
    table=sec.find("table")
    if not table:return {}
    heads=[x.get_text(" ",strip=True) for x in table.select("thead th")]
    if not heads:
        first=table.find("tr")
        heads=[x.get_text(" ",strip=True) for x in first.find_all(["th","td"])] if first else []
    results={}
    for row in table.select("tbody tr"):
        cells=row.find_all(["th","td"])
        if len(cells)<2:continue
        label=cells[0].get_text(" ",strip=True).replace("+","").strip().lower()
        key=next((k for name,k in labels.items() if label==name or label.startswith(name+" ")),None)
        if not key:continue
        vals=[number(c.get_text(" ",strip=True)) for c in cells[1:]]
        results[key]=[{"period":h,"value":v} for h,v in zip(heads[1:],vals) if re.match(r"^(Mar|Jun|Sep|Dec)\s+\d{4}$",h) and v is not None]
    return results
def parse_page(page,record):
    soup=BeautifulSoup(page,"html.parser")
    h=soup.find("h1")
    title=h.get_text(" ",strip=True) if h else (soup.title.get_text(" ",strip=True) if soup.title else "")
    n1,n2=norm(record["company"]),norm(title)
    score=difflib.SequenceMatcher(None,n1,n2).ratio()
    if score<0.59 and not (len(n1)>3 and n1 in n2) and not (len(n2)>3 and n2 in n1):
        raise ValueError("Company name mismatch: "+title[:90])
    out={}
    top=soup.find(id="top")
    overview=top or soup
    text=overview.get_text(" ",strip=True)[:4000]
    matchers={"market_cap":r"Market Cap\s*₹?\s*([\d,\.]+)\s*Cr", "pe":r"Stock P/E\s*([\d,.]+)","roce":r"ROCE\s*([\-\d,.]+)\s*%","roe":r"ROE\s*([\-\d,.]+)\s*%"}
    for key,rx in matchers.items():
        m=re.search(rx,text,re.I)
        if m:out[key]=number(m.group(1))
    # Screener's overview reports Current Price and High / Low (52-week range).
    # Only publish an observation when all three values are parsed together.
    price_match=re.search(r"Current Price\\s*₹?\\s*([\\d,.]+)",text,re.I)
    range_match=re.search(r"High\\s*/\\s*Low\\s*₹?\\s*([\\d,.]+)\\s*/\\s*([\\d,.]+)",text,re.I)
    if price_match and range_match:
        price,high,low=number(price_match.group(1)),number(range_match.group(1)),number(range_match.group(2))
        if all(v is not None for v in (price,high,low)) and low>0 and low<=price*1.3 and high>=low:
            out.update({"price_last":price,"high_52w":high,"low_52w":low,
                        "price_52w_source_url":record["screener_url"],
                        "price_52w_checked_at":datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")})
    annual=parse_table(soup,"profit-loss",{"sales":"sales_history","net profit":"profit_history","opm %":"opm_history","eps in rs":"eps_history"})
    for k,v in annual.items():
        out[k]=v
    for hist,metric in [("sales_history","sales"),("profit_history","net_profit"),("opm_history","opm"),("eps_history","eps")]:
        if hist in out:
            vals=[z for z in out[hist] if z["period"].startswith("Mar ")]
            if vals:out[metric]=vals[-1]["value"]
            for ix,z in enumerate(vals[-5:],1):
                suffix=["sales","profit","opm","eps"][["sales_history","profit_history","opm_history","eps_history"].index(hist)]
                out[f"{suffix}_y{ix}"]=z["value"];out[f"{suffix}_year{ix}"]=z["period"]
    ratios=parse_table(soup,"ratios",{"roe %":"roe_history","roce %":"roce_history"})
    out.update(ratios)
    sh=parse_table(soup,"shareholding",{"promoters":"promoter_holding_history","fiis":"fii_holding_history","diis":"dii_holding_history","public":"public_holding_history"})
    out.update(sh)
    for hist,metric in [("promoter_holding_history","promoter_holding"),("fii_holding_history","fii_holding"),("dii_holding_history","dii_holding"),("public_holding_history","public_holding")]:
        if sh.get(hist):out[metric]=sh[hist][-1]["value"]
    required=["sales_history","profit_history","opm_history"]
    if not all(out.get(k) for k in required):
        raise ValueError("Required annual P&L sections absent; not marking as refreshed")
    return out,title
for record in recycling:
    name=record["company"];url=record.get("screener_url")
    if not url:
        report["failed"]+=1;report["failures"].append({"company":name,"error":"Screener URL missing"});continue
    success=False
    alternatives=[url]
    if url.endswith("/consolidated/"):alternatives.append(url.replace("/consolidated/","/"))
    elif url.endswith("/") and "/consolidated/" not in url:alternatives.append(url+"consolidated/")
    for attempt in range(3):
        try:
            effective_url=alternatives[min(attempt,len(alternatives)-1)]
            page=fetch(effective_url)
            fields,title=parse_page(page,record)
            record.update(fields)
            record["screener_url"]=effective_url
            record["source"]="Screener.in: "+effective_url
            record["as_of"]=report["time_utc"][:10]
            record["verification_status"]="Annual financial statements imported and issuer name checked"
            record["source_discovery_status"]="Screener URL verified"
            report["refreshed"]+=1;report["verified_urls"]+=1
            report["details"].append({"company":name,"result":"success","metrics":len(fields),"page_company":title})
            print("SUCCESS",name,len(fields),flush=True);success=True
            break
        except Exception as e:
            error=str(e)
            if attempt<2:time.sleep((attempt+1)*4)
    if not success:
        report["failed"]+=1
        record["verification_status"]="Import failed — prior metrics retained, freshness not verified"
        report["failures"].append({"company":name,"error":error[:200]})
        report["details"].append({"company":name,"result":"failed","error":error[:200]})
        print("FAILED",name,error[:100],flush=True)
    time.sleep(float(os.environ.get("REQUEST_DELAY_SECONDS","1.7")))
lookup={x["company"]:x for x in recycling}
for path in PATHS:
    current=json.loads(path.read_text())
    merged=[lookup.get(x["company"],x) if x.get("theme")=="Recycling" else x for x in current]
    path.write_text(json.dumps(merged,ensure_ascii=False,separators=(",",":")))
(ROOT/"data/recycling-refresh-status.json").write_text(json.dumps(report,indent=2))
print(json.dumps({k:v for k,v in report.items() if k not in ("details","failures")}),flush=True)

# Retry requested: 2026-10-29; workflow push trigger.
