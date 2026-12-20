"""Conservative single-security SEC inline-XBRL cover-share recovery."""
import re
from datetime import date,timedelta
from decimal import Decimal,InvalidOperation
from html.parser import HTMLParser
from sec_research import filings

class Cover(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.contexts={};self.units={};self.facts=[];self.context=None;self.unit=None;self.fact=None;self.capture=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="xbrli:context":
            self.context={"id":a.get("id"),"dimension":False}
        elif self.context is not None:
            if tag in ("xbrldi:explicitmember","xbrldi:typedmember","xbrli:segment","xbrli:scenario"):
                self.context["dimension"]=True
            if tag in ("xbrli:identifier","xbrli:instant","xbrli:startdate","xbrli:enddate"):
                self.capture=(tag,[])
                if tag=="xbrli:identifier":self.context["scheme"]=a.get("scheme")
        elif tag=="xbrli:unit":
            self.unit={"id":a.get("id"),"measures":[]}
        elif self.unit is not None:
            if tag=="xbrli:measure":self.capture=(tag,[])
            if tag=="xbrli:divide":self.unit["invalid"]=True
        elif tag=="ix:nonfraction" and a.get("name","").lower()=="dei:entitycommonstocksharesoutstanding":
            self.fact={"attrs":a,"text":[]}
    def handle_data(self,data):
        if self.capture:self.capture[1].append(data)
        elif self.fact is not None:self.fact["text"].append(data)
    def handle_endtag(self,tag):
        if self.capture and self.capture[0]==tag:
            value="".join(self.capture[1]).strip()
            if self.context is not None:self.context[tag]=value
            elif self.unit is not None:self.unit["measures"].append(value)
            self.capture=None
        if tag=="xbrli:context" and self.context is not None:
            c=self.context;self.contexts[c["id"]]=c;self.context=None
        if tag=="xbrli:unit" and self.unit is not None:
            u=self.unit;self.units[u["id"]]=u;self.unit=None
        if tag=="ix:nonfraction" and self.fact is not None:
            self.facts.append(self.fact);self.fact=None

def cover_shares(html,filing,cik,now=None):
    now=now or date.today()
    if filing.get("form") not in {"10-K","10-K/A","10-Q","20-F","40-F"}:return None
    match=re.fullmatch(r"https://www\.sec\.gov/Archives/edgar/data/"+str(cik)+r"/(\d{18})/[A-Za-z0-9_.-]+",filing.get("source",""))
    if not match:return None
    try:filed=date.fromisoformat(filing["filed"])
    except (ValueError,TypeError,KeyError):return None
    if not now-timedelta(days=120)<=filed<=now:return None
    parser=Cover();parser.feed(html)
    candidates=[]
    for f in parser.facts:
        a=f["attrs"];c=parser.contexts.get(a.get("contextref"),{});u=parser.units.get(a.get("unitref"),{})
        if c.get("dimension") or c.get("scheme")!="http://www.sec.gov/CIK" or str(c.get("xbrli:identifier","")).lstrip("0")!=str(cik):continue
        if c.get("xbrli:startdate") or c.get("xbrli:enddate") or u.get("invalid") or u.get("measures")!=["xbrli:shares"]:continue
        if a.get("sign") or a.get("xsi:nil")=="true" or a.get("format","").lower().split(":")[-1] not in ("","num-dot-decimal","numdotdecimal"):continue
        try:
            end=date.fromisoformat(c["xbrli:instant"]);scale=int(a.get("scale","0"))
            raw="".join(f["text"]).strip()
            if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?",raw) or not -6<=scale<=9:continue
            val=Decimal(raw.replace(",",""))*Decimal(10)**scale
            if not now-timedelta(days=120)<=end<=filed or val<=0 or val!=val.to_integral_value() or val>10**14:continue
        except (ValueError,TypeError,KeyError,InvalidOperation):continue
        acc=match[1];candidates.append({"value":int(val),"unit":"shares","tag":"EntityCommonStockSharesOutstanding","end":end.isoformat(),"filed":filed.isoformat(),"accession":acc[:10]+"-"+acc[10:12]+"-"+acc[12:],"source":filing["source"]})
    if not candidates:return None
    latest=max(x["end"] for x in candidates);recent=[x for x in candidates if x["end"]==latest]
    return recent[0] if len({x["value"] for x in recent})==1 else None

def recover_cover(edgar,evidence,sub,now=None):
    now=now or date.today();m=evidence.get("issuer_market_evidence") or {}
    if not m.get("single_listed_security") or m.get("shares_ambiguous"):return None
    for key in ("shares_outstanding","balance_sheet_shares"):
        try:
            x=m.get(key) or {};end=date.fromisoformat(x["end"])
            if now-timedelta(days=120)<=end<=now:return None
        except (KeyError,ValueError,TypeError):pass
    cik=evidence["cik"]
    docs=[f for f in filings(sub,cik,now) if f["form"] in {"10-K","10-K/A","10-Q","20-F","40-F"} and date.fromisoformat(f["filed"])>=now-timedelta(days=120)][:3]
    for f in docs:
        try:
            result=cover_shares(edgar.get_document(f["source"]),f,cik,now)
            if result:return result
        except Exception:continue
    return None
