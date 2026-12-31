"""Collect exact SEC evidence for reviewed listings missing the broad index.
Never invent financial data or treat a pre-combination shell as the new issuer.
"""
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from edgar import Edgar, financial_periods, native_financial_evidence, issuer_market_evidence, recent_filings

def venue(value):
    key=Edgar.exchange_key(value)
    return {"AMEX":"NYSE AMERICAN","NYSE MKT":"NYSE AMERICAN","NYSE AMERICAN LLC":"NYSE AMERICAN",
            "THE NASDAQ STOCK MARKET LLC":"NASDAQ","NASDAQ STOCK MARKET LLC":"NASDAQ"}.get(key,key)

def collect(registry, theme, agent, now=None):
    now=now or datetime.now(timezone.utc)
    records=[]
    for ticker, v in registry.items():
        cik,exchange=v["cik"],v["exchange"]
        base=dict(ticker=ticker,cik=cik,exchange=exchange,status="reviewed",verified_at=now.isoformat())
        if agent is None:
            records.append(base);continue
        sub_url=f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
        facts_url=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
        try:
            sub=agent.get(sub_url)
            if str(sub.get("cik","")).lstrip("0")!=str(cik):
                records.append({**base,"status":"conflict"});continue
            pairs=[(Edgar.ticker_key(t),venue(e)) for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[]))]
            if any(t==ticker and e in ("NYSE","NASDAQ","NYSE AMERICAN") and e!=exchange for t,e in pairs):
                records.append({**base,"status":"conflict"});continue
            if (ticker,exchange) not in pairs:
                # The reviewed SEC filing plus the live exact symbol/market quote
                # covers newly listed companies while the SEC ticker feed catches up.
                records.append(base);continue
            facts=agent.get(facts_url)
            if str(facts.get("cik","")).lstrip("0")!=str(cik):
                records.append(base);continue
            annual,quarterly=financial_periods(facts)
            native=native_financial_evidence(facts)
            market=issuer_market_evidence(facts)
            floor=v.get("financial_period_floor")
            if floor:
                # A shell's past balance sheet is not the successor's history.
                annual={k:x for k,x in annual.items() if k>=floor}
                quarterly={k:x for k,x in quarterly.items() if k>=floor}
                native={};market={}
            evidence=dict(status="ok",ticker=ticker,exchange=exchange,cik=cik,source=facts_url,
                          submissions_source=sub_url,annual=annual,quarterly=quarterly,
                          native_financial_evidence=native,issuer_market_evidence={**market,"single_listed_security":False},
                          issuer_is_fund=any(f in ("N-CSR","N-CSRS","N-CEN","N-2","N-2/A") for f in sub.get("filings",{}).get("recent",{}).get("form",[])),
                          issuer_sic=str(sub.get("sic") or ""),issuer_sic_description=sub.get("sicDescription"),
                          filings=recent_filings(sub,cik))
            records.append({**base,"status":"verified","evidence":evidence} if not evidence["issuer_is_fund"] else {**base,"status":"conflict"})
        except Exception as exc:
            # SEC can be temporarily unavailable. The explicitly reviewed filing
            # remains usable for price only; no fabricated financial observations.
            print("SEC listing collection",ticker,type(exc).__name__,flush=True)
            records.append(base)
    return dict(version=1,theme=theme,checked_at=now.isoformat(),records=records)

def main(registry_path,root,theme):
    if theme not in ("quantum-computing","semiconductors","longevity"):return
    registry=json.loads(Path(registry_path).read_text())
    if not registry:return
    agent=Edgar(os.environ["SEC_USER_AGENT"]) if os.getenv("SEC_USER_AGENT") else None
    target=Path(root)/"us-data/v1/themes"/theme/"listing-recovery.json"
    old=json.loads(target.read_text()) if target.exists() else None
    fresh=collect(registry,theme,agent)
    if old and old.get("theme")==theme:
        prior={r["ticker"]:r for r in old.get("records",[])}
        # Keep the last actually collected facts (and conflicts) on a transient
        # transport failure. Source filing dates remain unchanged.
        for i,r in enumerate(fresh["records"]):
            p=prior.get(r["ticker"])
            if r["status"]=="reviewed" and p and p.get("status") in ("verified","conflict") and (p["cik"],p["exchange"])==(r["cik"],r["exchange"]):
                fresh["records"][i]=p
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(fresh,separators=(",",":"),allow_nan=False)+"\n")
    print("Selected listing index:",len(fresh["records"]),"SEC financial evidence:",sum(r["status"]=="verified" for r in fresh["records"]),flush=True)

if __name__=="__main__":
    main(*sys.argv[1:])
