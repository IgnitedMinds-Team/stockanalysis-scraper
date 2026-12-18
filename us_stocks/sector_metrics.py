"""Conservative, issuer-reported sector metrics from public SEC inline XBRL.
No segment, subsidiary, per-share, adjusted/same-store or inferred values.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
import math
import re

# (sector, tag local name, unit, period type). Exact aliases only.
RULES={
    "nim":("bank",{"netinterestmargin","netinterestmarginratio","netyieldoninterestearningassets"},"percent","duration"),
    "cet1_ratio":("bank",{"commonequitytieronecapitalratio","commonequitytier1capitalratio"},"percent","instant"),
    "nonperforming_loan_ratio":("bank",{"nonperformingloanstototalloansratio","nonperformingloansratio"},"percent","instant"),
    "combined_ratio":("insurance",{"combinedratio"},"percent","duration"),
    "underwriting_profit":("insurance",{"underwritingprofit","underwritingincome","underwritinggainloss"},"currency","duration"),
    "ffo":("reit",{"fundsfromoperations","fundsfromoperationsavailabletocommonstockholders","fundsfromoperationsavailabletocommonshareholders"},"currency","duration"),
    "affo":("reit",{"adjustedfundsfromoperations","adjustedfundsfromoperationsavailabletocommonstockholders","adjustedfundsfromoperationsavailabletocommonshareholders"},"currency","duration"),
    "noi":("reit",{"netoperatingincome"},"currency","duration"),
}
def sector(sic):
    if re.fullmatch(r"60\d{2}",sic or ""): return "bank"
    if re.fullmatch(r"63\d{2}",sic or ""): return "insurance"
    if sic=="6798": return "reit"
    return None

class Inline(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.contexts={};self.units={};self.facts=[];self.active=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if self.active is None:
            if tag in ("xbrli:context","xbrli:unit","ix:nonfraction"):
                self.active={"tag":tag,"attrs":a,"children":{},"text":[],"stack":[tag],"invalid":False}
            return
        x=self.active
        # Nested numeric facts and excluded content are not safe to interpret.
        if tag in ("ix:nonfraction","ix:exclude","xbrldi:explicitmember","xbrldi:typedmember","xbrli:segment","xbrli:scenario","xbrli:divide"):
            x["invalid"]=True
        if tag not in ("br","img","hr","meta","input","link","wbr"):
            x["stack"].append(tag)
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs);self.handle_endtag(tag)
    def handle_data(self,data):
        if self.active:
            x=self.active;x["text"].append(data)
            if x["stack"]:
                x["children"].setdefault(x["stack"][-1],[]).append(data)
    def handle_endtag(self,tag):
        if not self.active:return
        x=self.active
        if tag==x["tag"]:
            a=x["attrs"];children={k:"".join(v).strip() for k,v in x["children"].items()}
            if not x["invalid"]:
                if tag=="xbrli:context" and a.get("id"):
                    self.contexts[a["id"]]=children
                elif tag=="xbrli:unit" and a.get("id"):
                    self.units[a["id"]]=children.get("xbrli:measure","")
                elif tag=="ix:nonfraction":
                    self.facts.append((a,"".join(x["text"]).strip()))
            self.active=None
        elif tag in x["stack"]:
            while x["stack"][-1]!=tag:x["stack"].pop()
            x["stack"].pop()

def parse_number(a,text):
    if a.get("continuedat") or a.get("xsi:nil") in ("true","1"):return None
    fmt=a.get("format","").split(":")[-1].lower()
    if fmt not in ("","num-dot-decimal","numdotdecimal","num-dot-decimal-in","numdotdecimalin"):return None
    raw=text.replace(",","").replace(" ","").replace("\u00a0","")
    if not re.fullmatch(r"\d+(?:\.\d+)?",raw):return None
    try:
        scale=int(a.get("scale","0"))
        if not -12<=scale<=12 or a.get("sign","") not in ("","-"):return None
        value=float(Decimal(raw)*Decimal(10)**scale*(-1 if a.get("sign")=="-" else 1))
        return value if math.isfinite(value) else None
    except (InvalidOperation,ValueError,OverflowError):return None

def extract(html,cik,sic,filing):
    group=sector(sic)
    if not group:return {}
    parser=Inline();parser.feed(html);parser.close()
    candidates={}
    for a,text in parser.facts:
        tag=a.get("name","")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+",tag):continue
        local=tag.split(":")[-1].lower()
        ctx=parser.contexts.get(a.get("contextref"),{})
        if not ctx.get("xbrli:identifier","").isdigit() or int(ctx["xbrli:identifier"])!=cik:continue
        unit=parser.units.get(a.get("unitref"))
        start=ctx.get("xbrli:startdate");end=ctx.get("xbrli:enddate") or ctx.get("xbrli:instant")
        if end!=filing["end"]:continue
        try:days=(date.fromisoformat(end)-date.fromisoformat(start)).days if start else None
        except (ValueError,TypeError):continue
        for key,(family,tags,kind,ptype) in RULES.items():
            if family!=group or local not in tags:continue
            if ptype=="instant" and (start or not ctx.get("xbrli:instant")):continue
            if ptype=="duration" and (days is None or not (300<=days<=430 if filing["annual"] else 70<=days<=110)):continue
            if kind=="percent":
                if unit!="xbrli:pure":continue
                output_unit="percent"
            else:
                if not re.fullmatch(r"iso4217:[A-Z]{3}",unit or ""):continue
                output_unit=unit.split(":")[-1]
            v=parse_number(a,text)
            if v is None:continue
            if kind=="percent":
                v=round(v*100,10)
                if not (-50<=v<=100 if key=="nim" else 0<=v<=500 if key=="combined_ratio" else 0<=v<=100):continue
            item={"value":v,"unit":output_unit,"tag":tag,"start":start,"end":end,"filed":filing["filed"],"accession":filing["accession"],"source":filing["source"],"basis":"issuer_reported_inline_xbrl","scope":"consolidated"}
            candidates.setdefault(key,[]).append(item)
    # Reject conflicting observations; never prefer arbitrary dimensions, variants or values.
    return {k:v[0] for k,v in candidates.items() if len({(x["value"],x["unit"],x["start"],x["end"]) for x in v})==1}

def selected_filings(sub,cik):
    recent=sub.get("filings",{}).get("recent",{})
    out={}
    for form,filed,acc,doc,end in zip(*(recent.get(k,[]) for k in ("form","filingDate","accessionNumber","primaryDocument","reportDate"))):
        annual=form in ("10-K","20-F","40-F")
        if not annual and form!="10-Q":continue
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.html?",doc,re.I):continue
        try:
            if not date.fromisoformat(end)<=date.fromisoformat(filed)<=date.today():continue
        except (TypeError,ValueError):continue
        item=dict(annual=annual,filed=filed,accession=acc,end=end,source=f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-','')}/{doc}")
        if annual not in out or (end,filed)>(out[annual]["end"],out[annual]["filed"]):out[annual]=item
    return list(out.values())

# Reviewed historical disclosures only. Exact CIK, accession and date; never
# roll forward or extrapolate. The source is part of the stored evidence.
REVIEWED={
    (19617,"0001628280-26-008131","2025-12-31"):(
        ("nim",2.50,"percent","Net yield on interest-earning assets (taxable-equivalent)","2025-01-01","jpm-20251231.htm"),
        ("cet1_ratio",14.6,"percent","Firm CET1 standardized ratio",None,"jpm-20251231.htm"),
    ),
    (726728,"0000726728-26-000011","2025-12-31"):(
        ("ffo",3860323000,"USD","FFO available to common stockholders","2025-01-01","o-20251231.htm"),
        ("affo",3885898000,"USD","AFFO available to common stockholders","2025-01-01","o-20251231.htm"),
    ),
    (80661,"0000080661-26-000086","2025-12-31"):(
        ("combined_ratio",87.4,"percent","Total underwriting operations combined ratio","2025-01-01","pgr-20251231_d2.htm"),
        ("underwriting_margin",12.6,"percent","Total underwriting operations margin","2025-01-01","pgr-20251231_d2.htm"),
    ),
}

def reviewed(cik,filing):
    if not filing["annual"]:return {}
    return {key:dict(value=value,unit=unit,tag=label,start=start,end=filing["end"],filed=filing["filed"],
        accession=filing["accession"],source=f"https://www.sec.gov/Archives/edgar/data/{cik}/{filing['accession'].replace('-','')}/{doc}",
        basis="reviewed_filing_disclosure",scope="consolidated")
        for key,value,unit,label,start,doc in REVIEWED.get((cik,filing["accession"],filing["end"]),())}
