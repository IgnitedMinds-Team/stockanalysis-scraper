"""Discover missing SEC ticker mappings without treating name matches as proof."""
from datetime import date,timedelta
from html.parser import HTMLParser
import re
from collections import defaultdict

# Discovery hints only: verification still requires current exchange directory
# and SEC submissions or the exact security pair on a recent filing.
REVIEWED={("NYSE","BIPC"):1788348}
FORMS={"10-K","10-K/A","10-Q","10-Q/A","20-F","20-F/A","40-F","40-F/A","8-K","6-K"}
def name_key(value):
    s=re.sub(r"[^A-Z0-9]+"," ",str(value or "").upper()).split()
    if any(w in s for w in ("CLASS","COMMON","ORDINARY","DEPOSITARY","EXCHANGEABLE","SUBORDINATE","PREFERRED")):
        i=min(s.index(w) for w in ("CLASS","COMMON","ORDINARY","DEPOSITARY","EXCHANGEABLE","SUBORDINATE","PREFERRED") if w in s)
        s=s[:i]
    while s and s[-1] in {"INC","INCORPORATED","CORP","CORPORATION","CO","COMPANY","LTD","LIMITED","PLC","LP","LLC","A","B"}:s.pop()
    return " ".join(s)

def master_candidates(raw):
    found=defaultdict(set)
    for line in raw.splitlines():
        p=line.split("|")
        if len(p)!=5 or not p[0].isdigit() or p[2] not in FORMS:continue
        name=name_key(p[1])
        if name:found[name].add(int(p[0]))
    return found

class ListingCover(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.context=None;self.identifier=None;self.contexts={};self.fact=None;self.facts=defaultdict(lambda:defaultdict(set))
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="xbrli:context":self.context=a.get("id")
        elif tag=="xbrli:identifier" and self.context and a.get("scheme") in ("http://www.sec.gov/CIK","https://www.sec.gov/CIK"):self.identifier=[]
        elif tag=="ix:nonnumeric" and a.get("name","").lower() in ("dei:tradingsymbol","dei:securityexchangename","dei:entitycentralindexkey") and a.get("contextref") and a.get("xsi:nil")!="true" and not a.get("continuedat"):
            self.fact=(a["contextref"],a["name"].lower(),[])
    def handle_data(self,data):
        if self.identifier is not None:self.identifier.append(data)
        if self.fact:self.fact[2].append(data)
    def handle_endtag(self,tag):
        if tag=="xbrli:identifier" and self.identifier is not None:
            self.contexts[self.context]="".join(self.identifier).strip();self.identifier=None
        elif tag=="xbrli:context":self.context=None
        elif tag=="ix:nonnumeric" and self.fact:
            ctx,tagname,values=self.fact;self.facts[ctx][tagname].add(" ".join("".join(values).split()));self.fact=None

def cover_matches(html,cik,ticker,exchange,ticker_key,exchange_key):
    p=ListingCover();p.feed(html)
    if not any(set(x.lstrip("0") for x in f.get("dei:entitycentralindexkey",[]))=={str(cik)}
               and p.contexts.get(ctx,"").lstrip("0")==str(cik) for ctx,f in p.facts.items()):return False
    return any(p.contexts.get(ctx,"").lstrip("0")==str(cik)
               and {ticker_key(x) for x in f.get("dei:tradingsymbol",[])}=={ticker}
               and {exchange_key(x) for x in f.get("dei:securityexchangename",[])}=={exchange}
               for ctx,f in p.facts.items())

def exact_pair(agent,sub,ticker,exchange):
    return any(agent.ticker_key(t)==ticker and agent.exchange_key(e)==exchange for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[])))

def recent_cover(agent,sub,cik,ticker,exchange):
    # A conflicting explicit US listing is not overridden by an older filing.
    if any(agent.ticker_key(t)==ticker and agent.exchange_key(e) in ("NYSE","NASDAQ") and agent.exchange_key(e)!=exchange
           for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[]))):return None
    recent=sub.get("filings",{}).get("recent",{})
    docs=[]
    for form,day,acc,doc in zip(*(recent.get(k,[]) for k in ("form","filingDate","accessionNumber","primaryDocument"))):
        if form not in FORMS or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc) or not re.fullmatch(r"[A-Za-z0-9_.-]+",doc):continue
        try:filed=date.fromisoformat(day)
        except (ValueError,TypeError):continue
        if not date.today()-timedelta(days=430)<=filed<=date.today():continue
        docs.append((filed,form,acc,doc))
    # Prefer newest periodic reports: a historical/other security filing cannot
    # establish the current listing when a newer periodic cover contradicts it.
    periodic=sorted((d for d in docs if d[1] not in ("8-K","6-K")),reverse=True)
    for filed,form,acc,doc in periodic[:1]:
        source=f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-','')}/{doc}"
        if cover_matches(agent.get_document(source),cik,ticker,exchange,agent.ticker_key,agent.exchange_key):
            return {"method":"directory_and_sec_cover","source":source,"filed":filed.isoformat()}
    return None

def resolve(agent,row,known_cik=None):
    ticker=agent.ticker_key(row["ticker"]);exchange=agent.exchange_key(row["exchange"])
    if row.get("cross_exchange_conflict") or exchange not in ("NASDAQ","NYSE"):return None
    if not hasattr(agent,"listing_directories"):
        from identity_review import live_directories
        agent.listing_directories=live_directories()
    listings=[v for k,v in agent.listing_directories[exchange].items() if agent.ticker_key(k)==ticker]
    if len(listings)!=1 or listings[0]["etf"]:return None
    listing=listings[0]
    names={name_key(listing["name"]),name_key((row.get("source") or {}).get("company name"))}-{""}
    candidates=set()
    hint=REVIEWED.get((exchange,ticker))
    if hint:candidates.add(hint)
    for x in agent.index or []:
        if name_key(x.get("name") or x.get("title")) in names:candidates.add(int(x["cik"]))
    for x in agent.alternative_index or []:
        if name_key(x.get("title")) in names:candidates.add(int(x["cik_str"]))
    if not candidates and known_cik is None:
        if not hasattr(agent,"master_name_index"):
            today=date.today();q=(today.month-1)//3+1
            prev=(today.year,q-1) if q>1 else (today.year-1,4)
            master_index=defaultdict(set)
            for year,quarter in ((today.year,q),prev):
                raw=agent.get_master_index(year,quarter)
                for name,ids in master_candidates(raw).items():master_index[name].update(ids)
            agent.master_name_index=master_index
        for name in names:candidates.update(agent.master_name_index.get(name,set()))
    if known_cik is not None:candidates={known_cik}
    if not candidates or len(candidates)>5:return None
    accepted=[]
    for cik in sorted(candidates):
        sub=agent.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        if str(sub.get("cik","")).lstrip("0")!=str(cik):continue
        proof={"method":"directory_and_sec_submissions","source":f"https://data.sec.gov/submissions/CIK{cik:010d}.json"} if exact_pair(agent,sub,ticker,exchange) else recent_cover(agent,sub,cik,ticker,exchange)
        if proof:accepted.append((cik,sub,proof))
    return accepted[0] if len(accepted)==1 else None


def batch_requires_failure(errors, completed, reviewed, total, recovery_mode):
    """Review-only batches are not transport failures, but remain unresolved."""
    return bool(errors or (not completed and not (recovery_mode and reviewed==total)))
