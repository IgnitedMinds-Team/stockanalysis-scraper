"""Public SEC holdings-based reference prices, not CMP. Streaming bulk ZIP reader.
Uses 2023+ 13F dollar values, report dates, distinct institutional filers,
and common-equity identity evidence from N-PORT and SEC exchange index.
"""
import csv, io, json, math, os, re, statistics, sys, tempfile, time, zipfile
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
import requests

SEC_INDEX="https://www.sec.gov/files/company_tickers_exchange.json"
FORM13F="https://www.sec.gov/files/datastandardsinnovation/data/form-13f-data-sets/01sep2026-30nov2026_form13f.zip"
NPORT="https://www.sec.gov/files/dera/data/form-n-port-data-sets/2026q3_nport.zip"
REPORT_DATE="2026-09-30"
def as_date(v):
    for fmt in ("%Y-%m-%d","%d-%b-%Y","%m/%d/%Y"):
        try:return datetime.strptime(v or "",fmt).date()
        except (ValueError,TypeError):pass
    return None

def name_key(v):
    words=re.findall(r"[A-Z0-9]+",str(v or "").upper())
    while words and words[-1] in {"INC","INCORPORATED","CORP","CORPORATION","CO","COMPANY","LTD","LIMITED","PLC","COM","COMMON","STOCK"}:words.pop()
    return "".join(words)

def ticker_key(v):return str(v or "").upper().strip().replace("-",".")

def valid_cusip(v):
    if not re.fullmatch(r"[A-Z0-9]{9}",v or ""):return False
    total=0
    for i,c in enumerate(v[:8]):
        d=int(c) if c.isdigit() else ord(c)-55
        d*=1+(i%2);total+=d//10+d%10
    return v[-1].isdigit() and (10-total%10)%10==int(v[-1])

def number(v):
    try:
        n=float(v)
        return n if math.isfinite(n) and n>0 else None
    except (ValueError,TypeError,OverflowError):return None

def rows(z,table):
    candidates=[f for f in z.namelist() if Path(f).name.lower()==table.lower()+".tsv"]
    if len(candidates)!=1:raise ValueError("Missing or duplicate SEC table: "+table)
    with z.open(candidates[0]) as f:
        yield from csv.DictReader(io.TextIOWrapper(f,encoding="utf-8-sig",errors="strict",newline=""),delimiter="\t")

def download(session,url,path):
    # Only exact SEC bulk releases; one stream, bounded size, no API key.
    if url not in (FORM13F,NPORT):raise ValueError("Unapproved SEC ZIP")
    time.sleep(.25)
    with session.get(url,timeout=(30,120),stream=True) as resp:
        resp.raise_for_status()
        total=0
        with open(path,"wb") as out:
            for chunk in resp.iter_content(1024*1024):
                total+=len(chunk)
                if total>1_000_000_000:raise ValueError("SEC ZIP too large")
                out.write(chunk)
    if not zipfile.is_zipfile(path):raise ValueError("Invalid archive")

def index_issuers(payload):
    by_name=defaultdict(list);by_cik=defaultdict(set)
    for r in (dict(zip(payload["fields"],x)) for x in payload["data"]):
        t=ticker_key(r["ticker"]);cik=int(r["cik"])
        by_cik[cik].add(t)
        if r["exchange"] not in ("NYSE","NASDAQ","Nasdaq"):continue
        by_name[name_key(r["name"])].append((cik,t,r["exchange"].upper()))
    # Exclude multiple listed symbols (including multiple classes, units or bonds).
    return {n:set(items).pop() for n,items in by_name.items() if n and len(set(items))==1 and len(by_cik[items[0][0]])==1}

def nport_observations(z,issuers,target):
    # N-PORT provides CUSIP plus issuer name and occasionally an explicit ticker.
    filings={}
    for r in rows(z,"SUBMISSION"):
        d,f=as_date(r.get("REPORT_DATE")),as_date(r.get("FILING_DATE"))
        if d and f and d<=target and (target-d).days<=180 and d<=f<=date.today():
            filings[r["ACCESSION_NUMBER"]]=(d,f)
    registrant={r["ACCESSION_NUMBER"]:str(int(r["CIK"])) for r in rows(z,"REGISTRANT") if str(r.get("CIK","")).isdigit()}
    # Exact name, US-domiciled common stock, long share holding, USD, level-1 if supplied.
    mapped=defaultdict(set);candidates={}
    for r in rows(z,"FUND_REPORTED_HOLDING"):
        a=r.get("ACCESSION_NUMBER"); d=filings.get(a)
        key=issuers.get(name_key(r.get("ISSUER_NAME")))
        c=r.get("ISSUER_CUSIP","").upper()
        if not d or not key or a not in registrant or not valid_cusip(c) or not c or r.get("ASSET_CAT") not in ("EC","Equity-common","EQUITY-COMMON") or r.get("UNIT") not in ("NS","SH","Number of shares") or r.get("CURRENCY_CODE")!="USD" or r.get("PAYOFF_PROFILE") not in ("Long","LONG","L") or r.get("INVESTMENT_COUNTRY")!="US" or r.get("IS_RESTRICTED_SECURITY")!="N" or r.get("FAIR_VALUE_LEVEL") not in ("1",None,""):continue
        qty,val=number(r.get("BALANCE")),number(r.get("CURRENCY_VALUE"))
        if not qty or not val or qty<100:continue
        hid=r.get("HOLDING_ID")
        if not hid:continue
        candidates[hid]=(key,c,d,a,registrant[a],qty,val)
    # A reported ticker/ISIN must agree when present (US ISIN embeds its CUSIP).
    rejected=set()
    for r in rows(z,"IDENTIFIERS"):
        h=r.get("HOLDING_ID");candidate=candidates.get(h)
        if not candidate:continue
        key,c,*_=candidate
        t=ticker_key(r.get("IDENTIFIER_TICKER"));isin=(r.get("IDENTIFIER_ISIN") or "").upper()
        if (t and t!=key[1]) or (isin and (not isin.startswith("US") or isin[2:11]!=c)):rejected.add(h)
    obs=defaultdict(dict);conflicts=set()
    for h,(key,c,(d,f),a,reg,qty,val) in candidates.items():
        if h in rejected:continue
        mapped[key].add(c)
        k=(c,d);filer=("NPORT",reg);old=obs[k].get(filer)
        if old and abs(old["value"]/old["shares"]-val/qty)>max(.02,val/qty*.001):conflicts.add((k,filer))
        if not old or qty>old["shares"]:obs[k][filer]=dict(source="NPORT",filer=reg,accession=a,filed=f.isoformat(),shares=qty,value=val)
    for k,filer in conflicts:obs[k].pop(filer,None)
    unique={k:next(iter(v)) for k,v in mapped.items() if len(v)==1}
    collisions=defaultdict(set)
    for k,c in unique.items():collisions[c].add(k)
    return {k:c for k,c in unique.items() if len(collisions[c])==1},obs

def form13f_observations(z,allowed,target):
    submissions={}; amended=set()
    for r in rows(z,"SUBMISSION"):
        d,f=as_date(r.get("PERIODOFREPORT")),as_date(r.get("FILING_DATE"))
        if d==target and d.year>=2023 and f and d<=f<=date.today() and r.get("SUBMISSIONTYPE") in ("13F-HR","13F-HR/A") and str(r.get("CIK","")).isdigit():
            submissions[r["ACCESSION_NUMBER"]]=(str(int(r["CIK"])),f)
            if r["SUBMISSIONTYPE"]=="13F-HR/A":amended.add(str(int(r["CIK"])))
    # Exclude amended filers entirely for this initial conservative implementation.
    amended|={submissions[r["ACCESSION_NUMBER"]][0] for r in rows(z,"COVERPAGE") if r.get("ACCESSION_NUMBER") in submissions and r.get("ISAMENDMENT") in ("Y","1","true","TRUE")}
    obs=defaultdict(dict);conflicts=set()
    for r in rows(z,"INFOTABLE"):
        c=r.get("CUSIP","").upper();a=r.get("ACCESSION_NUMBER");s=submissions.get(a)
        if c not in allowed or not s or s[0] in amended or r.get("SSHPRNAMTTYPE")!="SH" or (r.get("PUTCALL") or "").strip() or not re.fullmatch(r"(COM(?:MON)?(?: STOCK)?|CL [A-Z]|CLASS [A-Z]|SHS|ORD(?:INARY)? SHS|COMMON SHARES|COM NEW|COM CL [A-Z])",r.get("TITLEOFCLASS","").strip().upper()):continue
        qty,val=number(r.get("SSHPRNAMT")),number(r.get("VALUE"))
        if not qty or not val or qty<100:continue
        reg,f=s;key=(c,target);k=("13F",reg)
        item=dict(source="13F",filer=reg,accession=a,filed=f.isoformat(),shares=qty,value=val)
        previous=obs[key].get(k)
        if previous and abs(previous["value"]/previous["shares"]-val/qty)>max(.02,val/qty*.001):conflicts.add((key,k))
        if not previous or qty>previous["shares"]:obs[key][k]=item
    for key,k in conflicts:obs[key].pop(k,None)
    return obs

def consensus(entries):
    # Count distinct registrant CIKs across both forms. One observation per filer.
    unique={}
    for x in entries:
        price=x["value"]/x["shares"]
        if not .01<=price<=1_000_000:continue
        old=unique.get(x["filer"])
        if old is None or x["shares"]>old["shares"]:unique[x["filer"]]=x
    observations=list(unique.values())
    if len(observations)<3:return None
    prices=[x["value"]/x["shares"] for x in observations]
    mid=statistics.median(prices);tol=max(.02,mid*.001)
    agree=[x for x in observations if abs(x["value"]/x["shares"]-mid)<=tol]
    if len(agree)<3 or len(agree)/len(observations)<.8:return None
    agree.sort(key=lambda x:x["shares"],reverse=True)
    # Retain up to 5 witnesses, with recalculable values rather than a bare price.
    proof=agree[:5];value=round(statistics.median(x["value"]/x["shares"] for x in proof),4)
    return dict(price=value,observations=proof,total_filers=len(observations),agreeing_filers=len(agree))

def build(index,nport,form13f,target):
    mapping,nobs=nport_observations(nport,index_issuers(index),target)
    fobs=form13f_observations(form13f,set(mapping.values()),target)
    out={}; dates_by_cusip=defaultdict(set)
    for code,d in nobs:dates_by_cusip[code].add(d)
    for (cik,ticker,exchange),c in mapping.items():
        # Latest eligible date only, never roll a previous-quarter value forward.
        dates=sorted(dates_by_cusip[c]|({target} if (c,target) in fobs else set()),reverse=True)
        for d in dates:
            entries=[*nobs.get((c,d),{}).values(),*fobs.get((c,d),{}).values()]
            result=consensus(entries)
            if result:
                out[f"{exchange}|{ticker}"]={**result,"cik":cik,"ticker":ticker,"exchange":exchange,"cusip":c,"as_of":d.isoformat(),"currency":"USD","basis":"SEC holdings-implied historical price","source_urls":[FORM13F,NPORT]}
                break
    return out

def main():
    agent=os.environ["SEC_USER_AGENT"]
    if "@" not in agent:raise ValueError("SEC contact required")
    with requests.Session() as session,tempfile.TemporaryDirectory() as tmp:
        session.headers.update({"User-Agent":agent})
        response=session.get(SEC_INDEX,timeout=60);response.raise_for_status();index=response.json()
        fp,np=Path(tmp)/"13f.zip",Path(tmp)/"nport.zip"
        download(session,FORM13F,fp);download(session,NPORT,np)
        with zipfile.ZipFile(np) as n,zipfile.ZipFile(fp) as f:result=build(index,n,f,date.fromisoformat(REPORT_DATE))
        Path(sys.argv[1]).write_text(json.dumps(result,separators=(",",":")))
        print(json.dumps({"reference_prices":len(result),"report_cutoff":REPORT_DATE}))
        if not result:raise RuntimeError("No verified reference prices")
if __name__=="__main__":main()
