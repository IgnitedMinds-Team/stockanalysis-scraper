"""Conservative, offline SEC Form 13F holdings evidence.
Accept normalized SEC dataset rows and independently reviewed dated CUSIP
mappings. Output reported shares, NOT total institutional ownership or flows.
No inferred mappings, no investment-advice signal.
"""
from collections import defaultdict
from datetime import date
import re


def summarize(rows, crosswalk, period):
    date.fromisoformat(period)
    identities={}
    ambiguous=set()
    for entry in crosswalk:
        cusip=str(entry.get("cusip","")).upper()
        if (entry.get("verified") is not True or entry.get("period")!=period
                or not re.fullmatch(r"[A-Z0-9]{9}",cusip)
                or not entry.get("source") or not entry.get("ticker")
                or entry.get("exchange") not in {"NYSE","NASDAQ"}
                or not isinstance(entry.get("cik"),int)):
            continue
        key=(entry["exchange"],entry["ticker"],entry["cik"])
        if cusip in identities and identities[cusip]!=key:ambiguous.add(cusip)
        identities[cusip]=key
    for cusip in ambiguous:identities.pop(cusip,None)
    by_security=defaultdict(list)
    for cusip,key in identities.items():by_security[key].append(cusip)
    # Multiple mapped classes cannot be combined into a single listing.
    identities={c:k for c,k in identities.items() if len(by_security[k])==1}

    filings=defaultdict(set)
    for row in rows:
        if row.get("period")==period and row.get("manager_cik") and row.get("accession"):
            filings[row["manager_cik"]].add(row["accession"])
    buckets=defaultdict(list)
    for row in rows:
        cusip=str(row.get("cusip","")).upper()
        manager=row.get("manager_cik")
        if (row.get("period")!=period or cusip not in identities
                or not manager or len(filings[manager])!=1
                or row.get("form")!="13F-HR"
                or row.get("share_type")!="SH"
                or row.get("put_call") not in (None,"")
                or row.get("discretion")!="SOLE"
                or row.get("other_manager") not in (None,"")):
            continue
        shares=row.get("shares")
        if not isinstance(shares,int) or isinstance(shares,bool) or shares<=0:continue
        buckets[(cusip,manager)].append((shares,row["accession"]))
    result={}
    for (cusip,manager),holdings in buckets.items():
        # Ambiguous repeated rows are excluded rather than double-counted.
        if len(holdings)!=1:continue
        key=identities[cusip]
        v=result.setdefault(key,{"cusip":cusip,"period":period,"reported_shares":0,
            "reporting_managers":0,"basis":"Partial SEC 13F sole-discretion reported shares; not total institutional ownership",
            "source":"https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets"})
        v["reported_shares"]+=holdings[0][0]
        v["reporting_managers"]+=1
    return [{"exchange":k[0],"ticker":k[1],"cik":k[2],**v} for k,v in sorted(result.items())]
