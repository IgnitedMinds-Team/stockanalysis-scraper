"""Refresh and enrich precisely the approved 93 SEC identities, preserving old evidence.
No other theme, exchange or private-data branch path is modified.
"""
import base64, copy, gzip, json, os, sys
from pathlib import Path
from datetime import datetime, timezone, date, timedelta
from nasdaq100_guidance import decode, roster, latest_guidance
from nasdaq100_market import collect_target_market
from edgar import Edgar
from precision import collect_precision
from sec_research import collect as collect_research
from nasdaq100_cover_recovery import recover_cover_shares
from nasdaq100_inline_financials import recover_annual, recover_quarterly_eps

def stamp():return datetime.now(timezone.utc).isoformat()
def merge_periods(old,new,limit):
    # Preserve existing verified tags when extraction no longer returns them.
    merged=copy.deepcopy(old or {})
    for p,row in (new or {}).items():
        target=merged.setdefault(p,{})
        for k,f in row.items():
            prior=target.get(k)
            if not prior or f.get("filed","")>=prior.get("filed",""):
                target[k]=copy.deepcopy(f)
    if len(merged)>max(60,limit):raise ValueError("Unexpected period cardinality")
    return dict(sorted(merged.items()))

def enrich(record,agent,research_fn=collect_research,precision_fn=collect_precision):
    prior=record["result"]["sec_evidence"]
    identity=record["identity"]
    # Revalidate identity and use the exact same issuer CIK: no substitution.
    fresh=agent.collect({"ticker":identity["ticker"],"exchange":identity["exchange"],"cik":int(prior["cik"])})
    if fresh.get("status")!="ok" or str(fresh.get("cik"))!=str(prior["cik"]) or fresh.get("ticker")!=identity["ticker"] or fresh.get("exchange")!=identity["exchange"]:
        raise ValueError("SEC identity changed")
    old=copy.deepcopy(prior)
    merged={**old,**fresh}
    merged["annual"]=merge_periods(old.get("annual"),fresh.get("annual"),6)
    merged["quarterly"]=merge_periods(old.get("quarterly"),fresh.get("quarterly"),12)
    native=copy.deepcopy(old.get("native_financial_evidence") or {})
    for currency,periods in (fresh.get("native_financial_evidence") or {}).items():
        before=native.get(currency,{})
        native[currency]={**before,**periods,"annual":merge_periods(before.get("annual"),periods.get("annual"),6),"quarterly":merge_periods(before.get("quarterly"),periods.get("quarterly"),12)}
    merged["native_financial_evidence"]=native
    oldm=old.get("issuer_market_evidence") or {}
    newm=merged.get("issuer_market_evidence") or {}
    if oldm.get("single_listed_security") is True and newm.get("single_listed_security") is True and not oldm.get("shares_ambiguous") and not newm.get("shares_ambiguous"):
        observations={}
        for f in [*(oldm.get("share_observations") or []),*(newm.get("share_observations") or [])]:
            if isinstance(f,dict):observations[(f.get("tag"),f.get("end"),f.get("filed"),f.get("value"))]=f
        # Keep conflicts, never silently resolve differing share counts.
        newm["share_observations"]=sorted(observations.values(),key=lambda f:(f.get("end",""),f.get("filed","")),reverse=True)[:96]
    # Only recover a current undimensioned issuer-wide cover count for plain
    # single-listed equity. Class securities require a separate class proof.
    if newm.get("single_listed_security") is True and not newm.get("shares_ambiguous"):
        latest=newm.get("shares_outstanding") or {}
        if latest.get("end","")<(date.today()-timedelta(days=100)).isoformat() and getattr(agent,"last_submissions",None):
            covered=recover_cover_shares(agent,int(prior["cik"]),identity["ticker"],agent.last_submissions)
            if covered:
                newm["share_observations"]=[covered,*newm.get("share_observations",[])][:96]
                newm["shares_outstanding"]=covered
    if getattr(agent,"last_submissions",None):
        recover_annual(agent,merged,agent.last_submissions)
        recover_quarterly_eps(agent,merged,agent.last_submissions)
    currency="USD"
    periods=merged["annual"]
    if not periods and len(native)==1:
        currency=next(iter(native));periods=native[currency]["annual"]
    try:
        p=precision_fn(agent.last_facts,int(prior["cik"]),currency,list(periods))
        oldp=old.get("metric_precision") or {}
        if oldp.get("currency")==p.get("currency") and oldp.get("cik")==p.get("cik"):
            p["annual"]={d:{**oldp.get("annual",{}).get(d,{}),**p.get("annual",{}).get(d,{})} for d in set(oldp.get("annual",{}))|set(p.get("annual",{}))}
            if not p.get("common_ttm"):p["common_ttm"]=oldp.get("common_ttm")
        merged["metric_precision"]=p
        precision_ok=True
    except Exception:precision_ok=False
    try:
        evidence=research_fn(agent,int(prior["cik"]),identity["ticker"],identity["exchange"],fresh.get("issuer_market_evidence",{}).get("single_listed_security") is True,sub=agent.last_submissions,priority=True)
        if evidence.get("status") in ("ok","partial"):
            # Preserve previously collected references where a document could not be fetched.
            oldr=old.get("sec_research") or {}
            if oldr.get("cik")==evidence.get("cik") and oldr.get("ticker")==evidence.get("ticker"):
                for k in ("ownership","ownership_history","excerpts"):
                    evidence[k]={**oldr.get(k,{}),**evidence.get(k,{})}
                if not evidence.get("description"):evidence["description"]=oldr.get("description")
            merged["sec_research"]=evidence
        research_ok=evidence.get("status")=="ok"
    except Exception:research_ok=False
    merged["collected_at"]=stamp()
    return {**record,"result":{**record["result"],"collected_at":stamp(),"sec_evidence":merged}},precision_ok,research_ok

def write_shard(path,body):
    data=json.dumps(body,allow_nan=False,separators=(",",":"),ensure_ascii=True).encode()
    if len(data)>16_000_000:raise ValueError("Oversized collection shard")
    result=json.dumps({"version":2,"encoding":"gzip-base64","data":base64.b64encode(gzip.compress(data,mtime=0)).decode()},separators=(",",":")) if len(data)>200000 else data.decode()
    if len(result)>950000:raise ValueError("Oversized GitHub shard")
    path.write_text(result+"\n")

def main(root,approved_path,report_path):
    import requests
    root=Path(root); approved=json.loads(Path(approved_path).read_text()); records=roster(root,approved);m=decode(root/"manifest.json")
    oldg=decode(root/"issuer-guidance.json") if (root/"issuer-guidance.json").exists() else {"records":[]}
    existing={r["ticker"]:r for r in oldg["records"]};guided={}; updated={}; errors=prec_errors=research_errors=guide_errors=0
    agent=Edgar(os.environ["SEC_USER_AGENT"]);today=datetime.now(timezone.utc).date()
    for i,record in enumerate(records,1):
        ticker=record["identity"]["ticker"]
        try:
            new,okp,okr=enrich(record,agent)
            updated[ticker]=new; prec_errors+=not okp;research_errors+=not okr
        except Exception as exc:
            errors+=1
            updated[ticker]=record
            print(f"FINANCIAL_ERROR ticker={ticker} type={type(exc).__name__}",flush=True)
        try:
            guidance=latest_guidance(agent,updated[ticker],today)
            if guidance:guided[ticker]=guidance
        except Exception as exc:
            guide_errors+=1
            prior=existing.get(ticker)
            if prior and date.fromisoformat(prior["published"])>=today-timedelta(days=180):guided[ticker]=prior
            print(f"GUIDANCE_ERROR ticker={ticker} type={type(exc).__name__}",flush=True)
        print(f"RECOVERY_PROGRESS {i}/93 financial_updated={i-errors} precision_errors={prec_errors} research_partial={research_errors} guidance={len(guided)} guidance_errors={guide_errors}",flush=True)
    if errors>10 or guide_errors>10:raise RuntimeError("Too many collection failures; prior snapshot retained")
    # Keep only verified roster records, in original part boundaries.
    for part in m["parts"]:
        body=decode(root/part)
        body["records"]=[updated[r["identity"]["ticker"]] for r in body["records"]]
        write_shard(root/part,body)
    roster(root,approved)
    (root/"issuer-guidance.json").write_text(json.dumps({"version":1,"collected_at":stamp(),"records":[guided[t] for t in sorted(guided)]},allow_nan=False,separators=(",",":"))+"\n")
    market_ok=False
    try:
        with requests.Session() as session:market=collect_target_market(session,approved,today)
        old=decode(root/"market-verified.json") if (root/"market-verified.json").exists() else {}
        if market["as_of"]<max(old.get("as_of",""),m["market"]["as_of"]):raise ValueError("Market session older than retained prices")
        (root/"market-verified.json").write_text(json.dumps(market,allow_nan=False,separators=(",",":"))+"\n")
        market_ok=True
        print(f"TARGET_MARKET covered={len(market['records'])} split_checked=1 as_of={market['as_of']}",flush=True)
    except Exception as exc:
        print("TARGET_MARKET_ERROR "+type(exc).__name__+": "+str(exc)[:150],flush=True)
    report={"assessed":93,"financial_updated":93-errors,"precision_errors":prec_errors,"research_partial":research_errors,"guidance":len(guided),"guidance_errors":guide_errors,"market_verified":market_ok}
    Path(report_path).write_text(json.dumps(report))
    print("RECOVERY_DONE "+json.dumps(report),flush=True)

if __name__=="__main__":main(*sys.argv[1:])

