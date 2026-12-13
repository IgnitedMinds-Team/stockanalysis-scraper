"""Discover incorporation evidence from public regulatory documents without a key.
Search results are discovery only. Require explicit dated evidence in fetched text,
a nearby matching legal name and CIN year, or two independent regulatory sources.
"""
import json,re,sys,time,urllib.parse
from collections import defaultdict
from datetime import datetime,date
from pathlib import Path
import requests
import pdfplumber
from bs4 import BeautifulSoup
from ddgs import DDGS
import io

DOMAINS=("sebi.gov.in","nseindia.com","bseindia.com","mca.gov.in")
def norm(s):
    return re.sub(r"[^a-z0-9]","",re.sub(r"\bltd\.?\b","limited",str(s or ""),flags=re.I).lower())
def official(url):
    p=urllib.parse.urlparse(url)
    return p.scheme=="https" and any(p.hostname==d or (p.hostname or "").endswith("."+d) for d in DOMAINS)
def extract(text,name,known_cin=""):
    text=re.sub(r"\s+"," ",text)
    # Require the complete legal name near the incorporation statement.
    namekey=norm(name)
    if len(namekey)<12:return []
    dates=[]
    pattern=r"\b(?:was\s+)?incorporated\s+(?:(?:as|under|in|at)\s+[^.;]{1,140}?\s+)?on\s+(\d{1,2}(?:st|nd|rd|th)?[ /.-]+(?:[A-Za-z]{3,9}|\d{1,2})[ ,/.-]+\d{4}|[A-Za-z]{3,9}\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})"
    for m in re.finditer(pattern,text,re.I):
        nearby=text[max(0,m.start()-220):m.end()+100]
        # Require the issuer itself as the grammatical subject immediately before the verb.
        prefix=text[max(0,m.start()-220):m.start()]
        legal_name=re.sub(r"\bltd\.?\b","limited",name,flags=re.I)
        tokens=re.findall(r"[A-Za-z0-9]+",legal_name)
        subject=r"[\s.,&()\-]+".join(re.escape(t) if t.lower()!="limited" else r"(?:limited|ltd\.?)" for t in tokens)
        if not re.search(r"\b"+subject+r"\s*(?:\(\s*[\"']?the company[\"']?\s*\))?\s*$",prefix,re.I):continue
        if re.search(r"\b(subsidiar\w*|joint venture|associate company|acquisition|acquired|promoter group)\b",prefix[-100:],re.I):continue
        raw=re.sub(r"(?<=\d)(st|nd|rd|th)\b","",m.group(1),flags=re.I).replace(",","")
        d=None
        for fmt in ("%d %B %Y","%d %b %Y","%B %d %Y","%b %d %Y","%d-%m-%Y","%d/%m/%Y","%d.%m.%Y","%d-%B-%Y","%d-%b-%Y"):
            try:d=datetime.strptime(raw,fmt).date();break
            except ValueError:pass
        if not d or not date(1800,1,1)<=d<=date.today():continue
        if known_cin and known_cin[8:12]!=str(d.year):continue
        dates.append((d.isoformat(),nearby[:500]))
    return dates
def document(url):
    if not official(url):return ""
    try:
        # No redirects to non-regulatory sites; limit downloads.
        with requests.get(url,timeout=(8,20),stream=True,allow_redirects=False,headers={"User-Agent":"EquiSight public corporate filing research"}) as r:
            if r.status_code!=200:return ""
            data=bytearray()
            for chunk in r.iter_content(65536):
                data.extend(chunk)
                if len(data)>20*1024*1024:return ""
            if data.startswith(b"%PDF"):
                with pdfplumber.open(io.BytesIO(data)) as pdf:
                    return "\n".join(p.extract_text() or "" for p in pdf.pages[:15])
            return BeautifulSoup(data,"html.parser").get_text(" ",strip=True)
    except Exception:return ""
def main(root):
    path=root/"data/company-milestones.json"
    payload=json.loads(path.read_text())
    companies=payload["companies"]
    stocks=json.loads((root/"original-screener-stocks.json").read_text())
    by_symbol={v["ticker"]:v for v in companies.values() if v.get("ticker")}
    by_name=defaultdict(list)
    for n,v in companies.items():by_name[norm(n)].append(v)
    seen=set(); updated=0; attempted=0; errors=0
    for row in sorted(stocks,key=lambda r: r.get("theme") not in ("Railways","Manufacturing PLI")):
        symbol=str(row.get("ticker") or "").upper()
        name=row["company"]
        if not symbol or symbol in seen:continue
        seen.add(symbol)
        matches=by_name[norm(name)]
        v=by_symbol.get(symbol) or (matches[0] if len(matches)==1 else None)
        if v and (v.get("established_date") or v.get("established_year")):continue
        if v and v.get("ticker",symbol)!=symbol:continue
        if attempted>=60:break
        attempted+=1
        cin=(v or {}).get("cin","")
        evidence=defaultdict(dict)
        for domain in DOMAINS[:3]:
            try:
                results=DDGS(timeout=12).text(f'"{name}" "incorporated on" site:{domain}',max_results=3)
            except Exception:
                errors+=1
                if errors>=5:break
                continue
            for hit in results or []:
                url=hit.get("href","")
                if not official(url):continue
                for d,quote in extract(document(url),name,cin):
                    evidence[d][url]=quote
            time.sleep(1)
        if errors>=5:
            print("Search service unavailable; stopping after repeated failures.")
            break
        # Reject conflicting dates. A known CIN is corroboration only when present in the record.
        if len(evidence)==1:
            d,sources=next(iter(evidence.items()))
            hosts={urllib.parse.urlparse(u).hostname for u in sources}
            roots={domain for domain in DOMAINS if any(h==domain or h.endswith("."+domain) for h in hosts if h)}
            if len(roots)>=2:
                if v is None:
                    if name in companies:continue
                    v=companies[name]={"ticker":symbol}
                v.update(established_date=d,established_year=int(d[:4]),established_source=next(iter(sources)),established_sources=list(sources),established_evidence=next(iter(sources.values())))
                by_symbol[symbol]=v
                updated+=1
        if attempted%10==0:print("Research attempts:",attempted,"updated:",updated,flush=True)
    if updated:
        payload["as_of"]=date.today().isoformat()
        path.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n")
    print("Regulatory research attempted:",attempted,"updated:",updated,"search errors:",errors)
if __name__=="__main__":main(Path(sys.argv[1]))
