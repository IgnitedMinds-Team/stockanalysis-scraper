"""Public SEC issuer filing evidence. No headline-to-investment-quality inference."""
import re
from datetime import date, datetime, timezone, timedelta
from html.parser import HTMLParser

FORMS={"10-K","10-K/A","20-F","40-F","DEF 14A","8-K","6-K"}
def filings(sub,cik,now=None):
    now=now or date.today()
    recent=sub.get("filings",{}).get("recent",{})
    out=[]
    for i,(f,d,a,doc) in enumerate(zip(*(recent.get(k,[]) for k in ("form","filingDate","accessionNumber","primaryDocument")))):
        items=(recent.get("items") or [])
        items=items[i] if i<len(items) else ""
        try: day=date.fromisoformat(d)
        except (ValueError,TypeError): continue
        if f not in FORMS or not now-timedelta(days=550)<=day<=now or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",a) or not re.fullmatch(r"[A-Za-z0-9_.-]+",doc): continue
        out.append({"form":f,"filed":d,"source":f"https://www.sec.gov/Archives/edgar/data/{cik}/{a.replace('-','')}/{doc}","items":str(items or "")[:100]})
    return sorted(out,key=lambda x:x["filed"],reverse=True)
class Blocks(HTMLParser):
    """Keep row cells and paragraphs separately; discard embedded scripts/styles."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows=[];self.paragraphs=[];self.row=None;self.cell=None;self.para=None;self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","ix:hidden"):self.skip+=1
        if self.skip:return
        if tag=="tr": self.row=[]
        if tag in ("td","th") and self.row is not None:self.cell=[]
        if tag=="p":self.para=[]
    def handle_endtag(self,tag):
        if tag in ("script","style","ix:hidden"):self.skip=max(0,self.skip-1);return
        if self.skip:return
        if tag in ("td","th") and self.cell is not None and self.row is not None:
            self.row.append(clean(" ".join(self.cell)));self.cell=None
        if tag=="tr" and self.row is not None:
            if self.row:self.rows.append(self.row)
            self.row=None;self.cell=None
        if tag=="p" and self.para is not None:
            p=clean(" ".join(self.para))
            if p:self.paragraphs.append(p)
            self.para=None
    def handle_data(self,data):
        if not self.skip:
            if self.cell is not None:self.cell.append(data)
            if self.para is not None:self.para.append(data)
def clean(s):return re.sub(r"\s+"," ",s).strip()
def parse_document(html,filing,single_security):
    p=Blocks();p.feed(html)
    ownership={};excerpts={}
    # One explicit aggregate row and one exact percentage. Never add disclosed
    # large holders or treat 13F coverage as total institutional ownership.
    labels={
      "insider_holding":re.compile(r"^(?:all\s+)?(?:directors and (?:executive )?officers|executive officers and directors)(?:\s+as a group|\s*\(as a group\))(?:\s*\([^)]*\))?$",re.I),
      "institutional_holding":re.compile(r"^(?:total institutional ownership|all institutional investors|institutional investors as a group)$",re.I)}
    if filing["form"]=="DEF 14A" and single_security:
        for k,pattern in labels.items():
            found=[]
            for row in p.rows:
                if not row or not pattern.fullmatch(row[0]):continue
                raw=clean(" ".join(row[1:]))
                tokens=re.findall(r"(?<![\d.<≥≤~])\b(\d{1,3}(?:\.\d+)?)\s*%",raw)
                # Refuse <1%, multiple percentage columns and qualified values.
                if len(tokens)!=1 or len(re.findall("%",raw))!=1 or re.search(r"[<>~≤≥]|\b(?:less than|approximately|about)\b",raw,re.I):continue
                val=float(tokens[0])
                if 0<=val<=100:
                    found.append({"value":val,"source":filing["source"],"filed":filing["filed"],"form":filing["form"],"basis":"Issuer-disclosed aggregate beneficial ownership (%)","excerpt":clean(" | ".join(row))[:500]})
            if len(found)==1:ownership[k]=found[0]
    patterns={
      "competitive_advantage":r"\b(?:competitive advantage|market share|barriers to entry|exclusive license|patent portfolio)\b",
      "investments":r"\b(?:capital expenditures|capital investment|acquisition of|investment in)\b",
      "order_book":r"\b(?:order backlog|contract backlog|remaining performance obligations|firm orders)\b"}
    if filing["form"] in {"10-K","10-K/A","20-F","40-F","8-K","6-K"}:
      for k,pattern in patterns.items():
        matches=[t for t in p.paragraphs if 70<=len(t)<=1800 and re.search(pattern,t,re.I)]
        if matches:excerpts[k]=[{"source":filing["source"],"filed":filing["filed"],"form":filing["form"],"excerpt":t[:850]} for t in matches[:2]]
    return ownership,excerpts

def collect(edgar,cik,ticker,exchange,single_security,sub=None):
    sub=sub or edgar.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    if int(sub.get("cik",-1))!=cik or not any(edgar.ticker_key(t)==edgar.ticker_key(ticker) and edgar.exchange_key(e)==exchange for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[]))):
        raise ValueError("research_identity_mismatch")
    fs=filings(sub,cik)
    docs=[]
    for group in ({"DEF 14A"},{"10-K","10-K/A","20-F","40-F"},{"8-K","6-K"}):
        recent=next((x for x in fs if x["form"] in group),None)
        if recent:docs.append(recent)
    ownership={};excerpts={};failures=[]
    for f in docs:
        try:
            html=edgar.get_document(f["source"])
            o,q=parse_document(html,f,single_security)
            ownership.update(o)
            for k,v in q.items():excerpts.setdefault(k,[]).extend(v)
        except Exception as exc:
            failures.append({"form":f["form"],"error_type":type(exc).__name__})
    return {"version":1,"cik":cik,"ticker":ticker,"exchange":exchange,"status":"partial" if failures else "ok","collected_at":datetime.now(timezone.utc).isoformat(),
      "ownership":ownership,"excerpts":excerpts,"filings":fs[:20],"document_failures":failures}
