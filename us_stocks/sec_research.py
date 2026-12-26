"""Public SEC issuer filing evidence. No headline-to-investment-quality inference."""
import re
from datetime import date, datetime, timezone, timedelta
from html.parser import HTMLParser

FORMS={"10-Q","10-K","10-K/A","20-F","40-F","DEF 14A","8-K","6-K"}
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
        self.rows=[];self.paragraphs=[];self.row=None;self.cell=None;self.para=None;self.skip=0;self.blocks=[];self.tables=[];self.table_stack=[];self.row_table=None;self.row_tables=[]
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","ix:hidden"):self.skip+=1
        if self.skip:return
        if tag=="div":self.blocks.append([])
        if tag=="table":self.tables.append([]);self.table_stack.append(len(self.tables)-1)
        if tag=="tr": self.row=[];self.row_table=self.table_stack[-1] if self.table_stack else None
        if tag in ("td","th") and self.row is not None:self.cell=[]
        if tag=="p":self.para=[]
    def handle_endtag(self,tag):
        if tag in ("script","style","ix:hidden"):self.skip=max(0,self.skip-1);return
        if self.skip:return
        if tag in ("td","th") and self.cell is not None and self.row is not None:
            self.row.append(clean(" ".join(self.cell)));self.cell=None
        if tag=="tr" and self.row is not None:
            if self.row:
                self.rows.append(self.row);self.row_tables.append(self.row_table)
                if self.row_table is not None:self.tables[self.row_table].append(self.row)
            self.row=None;self.row_table=None
        if tag=="table" and self.table_stack:self.table_stack.pop();self.cell=None
        if tag=="div" and self.blocks:
            t=clean(" ".join(self.blocks.pop()))
            if t and self.row is None:self.paragraphs.append(t)
        if tag=="p" and self.para is not None:
            p=clean(" ".join(self.para))
            if p:self.paragraphs.append(p)
            self.para=None
    def handle_data(self,data):
        if not self.skip:
            if self.blocks and self.para is None and self.row is None:self.blocks[-1].append(data)
            if self.cell is not None:self.cell.append(data)
            if self.para is not None:self.para.append(data)
def clean(s):return re.sub(r"\s+"," ",s).strip()
def parse_document(html,filing,single_security):
    p=Blocks();p.feed(html)
    p.paragraphs=list(dict.fromkeys(p.paragraphs))
    ownership={};excerpts={}
    # One explicit aggregate row and one exact percentage. Never add disclosed
    # large holders or treat 13F coverage as total institutional ownership.
    labels={
      "insider_holding":re.compile(r"^(?:all\s+)?(?:current\s+)?(?:directors,? and (?:current |named )?(?:executive )?officers|(?:current |named )?(?:executive )?officers and directors)(?:\s+as a group|\s*\(as a group\)|\s+as one group)?$",re.I),
      "institutional_holding":re.compile(r"^(?:total institutional ownership|all institutional investors(?: as a group)?|institutional (?:investors|shareholders|holders) as a group)$",re.I)}
    if filing["form"] in {"DEF 14A","10-K","10-K/A","20-F","40-F"} and single_security:
        for k,pattern in labels.items():
            found=[]
            for row_index,row in enumerate(p.rows):
                row=[v for v in row if v]
                if not row:continue
                label=clean(re.sub(r"\s*\((?:\d+|\d+ (?:persons|individuals|people)|[a-z])\)\s*", " ",row[0],flags=re.I))
                label=clean(re.sub(r"\s*[¹²³⁴⁵⁶⁷⁸⁹⁰]+$", "",label))
                if not pattern.fullmatch(label):continue
                raw=clean(" ".join(row[1:]))
                tokens=re.findall(r"(?<![\d.<≥≤~])\b(\d{1,3}(?:\.\d+)?)\s*%",raw)
                # A standalone asterisk in a group row is meaningful only if
                # every explicit asterisk legend in the filing agrees.
                legends=set()
                for para in p.paragraphs:
                    legend=re.fullmatch(r"\*\s*(?:represents?|indicates?|means?)?\s*(?:less than|<)\s*(\d{1,3}(?:\.\d+)?)\s*%\.?",para,re.I)
                    if legend:legends.add(float(legend[1]))
                table=p.row_tables[row_index]
                header_rows=p.tables[table] if table is not None else []
                headers=[clean(" ".join(cells)) for cells in header_rows if not pattern.fullmatch(clean(cells[0] if cells else ""))]
                ownership_header=any(re.search(r"\b(?:percent(?:age)? of (?:class|outstanding (?:shares|common stock))|% of class)\b",h,re.I) for h in headers) and not any(re.search(r"\bvoting (?:power|rights)|public float\b",h,re.I) for h in headers)
                if filing["form"]!="DEF 14A" and (not ownership_header or any(re.search(r"\bclass [a-z0-9]+\b",h,re.I) for h in headers)):continue
                # A bare percent is valid only in an explicitly labelled,
                # unambiguous aligned ownership-percent column.
                percent_cols=set()
                for cells in header_rows:
                    if len(cells)==len(row):
                        for i,c in enumerate(cells):
                            if re.fullmatch(r"(?:percent(?:age)? of (?:class|outstanding (?:shares|common stock))|% of class)",c,re.I):percent_cols.add(i)
                if ownership_header and len(percent_cols)==1 and "%" not in raw:
                    col=next(iter(percent_cols))
                    if col==len(row)-1 and re.fullmatch(r"\d{1,3}(?:\.\d+)?",row[col]):
                        val=float(row[col])
                        if 0<=val<=100:
                            found.append({**filing,"value":val,"basis":"Issuer-disclosed aggregate beneficial ownership (%)","excerpt":clean(" | ".join(row))[:450]+"; percent of class column"})
                            continue
                if ownership_header and row[-1]=="*" and len(legends)==1 and "%" not in raw and not re.search(r"voting|float|approximately|about",raw,re.I):
                    upper=next(iter(legends))
                    if 0<upper<=100:
                        found.append({"value":None,"bound":"lt","upper":upper,"source":filing["source"],"filed":filing["filed"],"form":filing["form"],"basis":"Issuer-disclosed aggregate beneficial ownership (%)","excerpt":clean(" | ".join(row))[:450]+"; * less than "+str(upper)+"%"})
                        continue
                # Preserve exact reported inequalities separately, never replace
                # them with an invented numerical percentage. Only one percentage
                # token and no voting-power interpretation.
                bound=re.search(r"(?:<|less than)\s*(\d{1,3}(?:\.\d+)?)\s*%",raw,re.I)
                if bound and len(re.findall("%",raw))==1 and 0<float(bound[1])<=100 and not re.search(r"voting|float|approximately|about",raw,re.I):
                    found.append({"value":None,"bound":"lt","upper":float(bound[1]),"source":filing["source"],"filed":filing["filed"],"form":filing["form"],"basis":"Issuer-disclosed aggregate beneficial ownership (%)","excerpt":clean(" | ".join(row))[:500]})
                    continue
                # Refuse multiple percentage columns and qualified values.
                if len(tokens)!=1 or len(re.findall("%",raw))!=1 or re.search(r"[<>~≤≥]|\b(?:less than|approximately|about|voting|float)\b",raw,re.I):continue
                val=float(tokens[0])
                if 0<=val<=100:
                    found.append({"value":val,"source":filing["source"],"filed":filing["filed"],"form":filing["form"],"basis":"Issuer-disclosed aggregate beneficial ownership (%)","excerpt":clean(" | ".join(row))[:500]})
            # Accept explicit whole-issuer statements only. Never convert
            # voting power, a holder list or a percentage of float into ownership.
            subject=(r"(?:all )?institutional (?:investors|shareholders|holders)(?: as a group)?"
                     if k=="institutional_holding" else r"(?:all )?(?:directors and executive officers|executive officers and directors) as a group")
            statement=re.compile(r"(?:as of ([a-z]+ \d{1,2}, \d{4}), )?"+subject+
                r" (?:beneficially )?(?:own|owned|hold|held) (\d{1,3}(?:\.\d+)?)\s*% of (?:our |the (?:company.s )?)?(?:total )?outstanding common (?:stock|shares)\.?",re.I)
            for t in p.paragraphs:
                m=statement.fullmatch(t)
                if m and float(m[2])<=100:
                    record={**filing,"value":float(m[2]),"basis":"Issuer-disclosed aggregate beneficial ownership (%)","excerpt":t}
                    if m[1]:
                        try:
                            observed=datetime.strptime(m[1],"%B %d, %Y").date()
                            if observed>date.fromisoformat(filing["filed"]):continue
                            record["ownership_as_of"]=observed.isoformat()
                        except ValueError:continue
                    found.append(record)
            if len({(v["value"],v.get("bound"),v.get("upper")) for v in found})==1:ownership[k]=next((v for v in found if v.get("ownership_as_of")),found[0])
    patterns={
      "competitive_advantage":r"\b(?:competitive advantages?|competitive strengths|market position|market share|barriers to entry|exclusive license|patent portfolio)\b",
      "investments":r"\b(?:capital expenditures?|capital spending|capital investments?|acquisition of|investment in)\b",
      "order_book":r"\b(?:backlog|unfilled orders|unsatisfied performance obligations|remaining performance obligations|firm orders)\b",
      "news":r"\b(?:announced|entered into a material|completed the acquisition|reported financial results|declared a dividend)\b",
      "sentiment":r"\b(?:investor sentiment|market sentiment|analyst ratings?|credit rating downgrade|credit rating upgrade)\b"}
    if filing["form"] in {"10-Q","10-K","10-K/A","20-F","40-F","8-K","6-K"}:
      for k,pattern in patterns.items():
        matches=[t for t in p.paragraphs if 70<=len(t)<=1800 and re.search(pattern,t,re.I)]
        if matches:
            def snippet(t):
                start=max(0,re.search(pattern,t,re.I).start()-260)
                return t[start:start+850]
            excerpts[k]=[{"source":filing["source"],"filed":filing["filed"],"form":filing["form"],"excerpt":snippet(t)} for t in matches[:2]]
    if filing["form"] in {"10-K","10-K/A","20-F","40-F"}:
        for i,t in enumerate(p.paragraphs):
            if re.fullmatch(r"(?:item\s+1[. :–-]*business|business overview|overview of our business|company overview)",t,re.I):
                for candidate in p.paragraphs[i+1:i+8]:
                    if 65<=len(candidate)<=1000 and re.match(r"(?:we|our company|the company) (?:are|is|operate|operates|provide|provides|develop|develops|design|designs|manufacture|manufactures|sell|sells)\b",candidate,re.I):
                        excerpts["description"]=[{**filing,"excerpt":candidate}]
                        break
                if "description" in excerpts:break
    return ownership,excerpts

def collect(edgar,cik,ticker,exchange,single_security,sub=None,priority=False):
    sub=sub or edgar.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    if int(sub.get("cik",-1))!=cik or not any(edgar.ticker_key(t)==edgar.ticker_key(ticker) and edgar.exchange_key(e)==exchange for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[]))):
        raise ValueError("research_identity_mismatch")
    fs=filings(sub,cik)
    docs=[]
    groups=[{"DEF 14A"},{"10-K","10-K/A","20-F","40-F"},{"8-K","6-K"}]
    if priority:groups.append({"10-Q"})
    for group in groups:
        recent=next((x for x in fs if x["form"] in group),None)
        if recent:docs.append(recent)
    # Previous proxy enables historical disclosure comparison without treating
    # a change in disclosed holdings as verified buying or selling.
    previous=[x for x in fs if x["form"]=="DEF 14A" and x not in docs]
    docs.extend(previous[:1])
    if priority:
        docs.extend([x for x in fs if x["form"] in {"8-K","6-K"} and x not in docs and
                     date.fromisoformat(x["filed"])>=date.today()-timedelta(days=90)][:3])
    docs.sort(key=lambda f:f["filed"],reverse=True)
    ownership={};history={};excerpts={};failures=[];description=None
    for f in docs:
        try:
            html=edgar.get_document(f["source"])
            o,q=parse_document(html,f,single_security)
            for k,v in o.items():
                ownership.setdefault(k,v)
                history.setdefault(k,[]).append(v)
            descriptions=q.pop("description",[])
            if descriptions and description is None:description=descriptions[0]
            for k,v in q.items():excerpts[k]=(excerpts.get(k,[])+v)[:4]
        except Exception as exc:
            failures.append({"form":f["form"],"error_type":type(exc).__name__})
    return {"version":1,"cik":cik,"ticker":ticker,"exchange":exchange,"status":"partial" if failures else "ok","collected_at":datetime.now(timezone.utc).isoformat(),
      "ownership":ownership,"ownership_history":history,"description":description,"excerpts":excerpts,"filings":fs[:20],"document_failures":failures}

