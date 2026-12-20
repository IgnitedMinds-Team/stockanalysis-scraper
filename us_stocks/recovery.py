import json
import os
import base64
import gzip
import math
import re
from datetime import date,timedelta
from pathlib import Path

def recovery_rows(rows, root):
    root=Path(root)
    selected=[]
    for row in rows:
        exchange,ticker=row["exchange"],row["ticker"]
        path=root/"records"/exchange/(ticker.encode().hex()+".json")
        if not path.is_file():
            selected.append(row)
            continue
        r=json.loads(path.read_text())
        if (r["identity"]["exchange"],r["identity"]["ticker"])!=(exchange,ticker):
            raise ValueError("Record identity mismatch")
        if not r.get("identityVerified") or r.get("lastIdentityStatus")!="ok" or r.get("lastRefreshStatus")=="failed":
            selected.append(row)
    return selected

def _fact_count(periods, aliases):
    """Count distinct reported periods, accepting verified basic OR diluted EPS."""
    import math
    return sum(any(isinstance(row.get(k),dict) and isinstance(row[k].get("value"),(int,float))
                   and not isinstance(row[k]["value"],bool) and math.isfinite(row[k]["value"])
                   for k in aliases) for row in (periods or {}).values())

def valid_share(f, as_of, quote=None):
    """Match the application valuation gate, including filed date and split coverage."""
    try:
        end=date.fromisoformat(f["end"]); filed=date.fromisoformat(f["filed"])
        value=f["value"]
        if not (as_of-timedelta(days=120)<=end<=filed<=as_of and isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>0
                and f.get("unit")=="shares" and f.get("tag") in ("EntityCommonStockSharesOutstanding","CommonStockSharesOutstanding")
                and re.fullmatch(r"\d{10}-\d{2}-\d{6}",f.get("accession",""))): return False
        if quote is not None:
            start=date.fromisoformat(quote["split_coverage_start"])
            split=quote.get("last_split")
            if not quote.get("split_checked") or start>end or (split and date.fromisoformat(split)>=end):return False
        return True
    except (KeyError,ValueError,TypeError,OverflowError):return False

def share_facts(e):
    return [f for f in [e.get("shares_outstanding"),e.get("balance_sheet_shares"),*(e.get("share_observations") or [])] if isinstance(f,dict)]

def select_share(e, as_of, quote=None):
    if e.get("shares_ambiguous"):return None
    facts=sorted((f for f in share_facts(e) if valid_share(f,as_of,quote)),key=lambda f:(f["end"],f["filed"]),reverse=True)
    if not facts:return None
    latest=facts[0]
    if any(f["end"]==latest["end"] and f["filed"]==latest["filed"] and f["tag"]==latest["tag"] and f["value"]!=latest["value"] for f in facts):return None
    return latest

def quote_index(root,as_of):
    """Load the pinned licensed snapshot, if present, with exact date and identity."""
    path=Path(root)/"market"/"quotes.json"
    if not path.is_file():return None
    data=json.loads(path.read_text())
    if data.get("encoding")=="gzip-base64":data=json.loads(gzip.decompress(base64.b64decode(data["data"])))
    if data.get("version")!=2 or data.get("as_of")!=as_of.isoformat():raise ValueError("Share recovery quote date does not match pinned market snapshot")
    return {(r["exchange"],r["ticker"]):{**r,"split_checked":data.get("split_checked"),"split_coverage_start":data.get("split_coverage_start")} for r in data["records"]}

def supported_quote(q,sec):
    name=q.get("security_name","")
    sic=str(sec.get("issuer_sic") or sec.get("sic") or "")
    if sic in ("6721","6722","6726"):return False
    if re.search(r"\btrust\b",name,re.I) and sic!="6798":return False
    return bool(re.search(r"\b(common stock|common shares|ordinary shares?)\b",name,re.I) and not re.search(r"\b(class|depositary|depository|adr|ads|preferred|warrants?|rights?|units?|notes?|fund|etf)\b",name,re.I))

def coverage_rows(rows, root):
    """Select only verified issuers with missing recoverable financial evidence.

    Prefer coherent reporting-currency histories; do not mark a valid diluted
    EPS series as missing merely because basic EPS was not reported. Funds
    require a different model and are left for sector-specific review.
    """
    selected=[]
    scope=os.getenv("US_COVERAGE_SCOPE","financial")
    as_of=date.fromisoformat(os.environ["US_COVERAGE_AS_OF"]) if scope=="shares" else None
    quotes=quote_index(root,as_of) if as_of else None
    for row in rows:
        p=Path(root)/"records"/row["exchange"]/(row["ticker"].encode().hex()+".json")
        if not p.is_file(): continue
        r=json.loads(p.read_text())
        if (r["identity"]["exchange"],r["identity"]["ticker"])!=(row["exchange"],row["ticker"]):
            raise ValueError("Record identity mismatch")
        if not r.get("identityVerified") or r.get("lastIdentityStatus")!="ok": continue
        sec=r.get("secEvidence") or {}
        if sec.get("issuer_is_fund"): continue
        if scope=="shares":
            evidence=sec.get("issuer_market_evidence") or {}
            if not evidence.get("single_listed_security") or evidence.get("shares_ambiguous"): continue
            quote=quotes.get((row["exchange"],row["ticker"])) if quotes is not None else None
            if quotes is not None and (not quote or not supported_quote(quote,sec) or not quote.get("split_checked")):continue
            if not select_share(evidence,as_of,quote):
                selected.append(row)
            continue
        currencies=[sec,*list((sec.get("native_financial_evidence") or {}).values())]
        fields=(("Total Revenue",),("Net Income",),("Diluted EPS","Basic EPS"),("Operating Cash Flow",),("Total Assets",))
        complete=any(all(_fact_count(c.get(period),aliases)>=2 for period in ("annual","quarterly") for aliases in fields) for c in currencies)
        if not complete:
            selected.append(row)
    return selected
