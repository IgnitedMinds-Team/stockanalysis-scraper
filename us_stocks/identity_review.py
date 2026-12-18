import csv,io
from collections import Counter

def directory(raw, exchange):
    rows={}
    for row in csv.DictReader(io.StringIO(raw),delimiter="|"):
        ticker=(row.get("Symbol") if exchange=="NASDAQ" else row.get("ACT Symbol")) or ""
        if not ticker or ticker.startswith("File Creation Time") or row.get("Test Issue")=="Y": continue
        if exchange=="NYSE" and row.get("Exchange")!="N": continue
        rows[ticker.strip().upper()]={"etf":row.get("ETF")=="Y","name":row.get("Security Name","")}
    return rows

def classify(ticker,exchange,directories):
    other="NYSE" if exchange=="NASDAQ" else "NASDAQ"
    current=directories[exchange].get(ticker)
    if current:
        return "listed_etf" if current["etf"] else "listed_non_etf"
    if ticker in directories[other]: return "other_exchange_directory"
    return "absent_from_directory"

def summarize(rows,directories):
    return dict(Counter(classify(r["ticker"],r["exchange"],directories) for r in rows))

def live_directories():
    import requests
    base="https://www.nasdaqtrader.com/dynamic/SymDir/"
    result={}
    for exchange,name in (("NASDAQ","nasdaqlisted.txt"),("NYSE","otherlisted.txt")):
        response=requests.get(base+name,timeout=60,allow_redirects=False)
        response.raise_for_status()
        if response.status_code!=200: raise ValueError("Directory response invalid")
        raw=response.text
        if "File Creation Time:" not in raw: raise ValueError("Directory footer missing")
        result[exchange]=directory(raw,exchange)
        if len(result[exchange])<500: raise ValueError("Directory unexpectedly small")
    return result

def review(root, output=None):
    import json
    from pathlib import Path
    from collect import universe
    from recovery import recovery_rows
    root=Path(root)
    rows=recovery_rows(universe((root/"universe.xlsx").read_bytes(),"All"),root)
    directories=live_directories()
    keys={(r["exchange"],r["ticker"]) for r in universe((root/"universe.xlsx").read_bytes(),"All")}
    reconciliation=Counter()
    import os
    from edgar import Edgar
    agent=Edgar(os.environ["SEC_USER_AGENT"])
    verification=Counter()
    recovery_plan=Counter()
    financial_preview=Counter()
    evidence_groups=Counter()
    error_types=Counter()
    migration_payloads=[]
    from migration import migration_payload, reconcile_universe
    for r in rows:
        exchange,ticker=r["exchange"],r["ticker"]
        status=classify(ticker,exchange,directories)
        if status=="other_exchange_directory":
            other="NYSE" if exchange=="NASDAQ" else "NASDAQ"
            target=root/"records"/other/(ticker.encode().hex()+".json")
            if (other,ticker) in keys:
                existing=json.loads(target.read_text()) if target.is_file() else {}
                status="other_exchange_verified_duplicate_candidate" if existing.get("identityVerified") and existing.get("lastIdentityStatus")=="ok" else "other_exchange_unverified_duplicate_candidate"
            else:
                status="other_exchange_new_identity_candidate"
        reconciliation[status]+=1
        if status in ("listed_non_etf","other_exchange_new_identity_candidate"):
            candidate=dict(r,exchange=other if status=="other_exchange_new_identity_candidate" else exchange,cross_exchange_conflict=False)
            try:
                cik=agent.cik(candidate)
                if cik is None:
                    verification["sec_unresolved"]+=1
                else:
                    sub=agent.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
                    valid=int(sub.get("cik",-1))==cik and any(agent.ticker_key(t)==agent.ticker_key(ticker) and agent.exchange_key(e)==candidate["exchange"] for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[])))
                    verification["sec_pair_verified" if valid else "sec_pair_mismatch"]+=1
                    if valid:
                        recovery_plan["same_exchange_refresh" if candidate["exchange"]==exchange else "new_exchange_record_requires_migration"]+=1
                        group="same_exchange" if candidate["exchange"]==exchange else "migration"
                        try:
                            evidence=agent.collect(candidate)
                            if evidence.get("identity_reason")=="companyfacts_identity_mismatch":
                                financial_preview["financial_quarantined"]+=1
                                evidence_groups[group+"_financial_quarantined"]+=1
                            elif evidence.get("status")!="ok" or evidence.get("cik")!=cik:
                                financial_preview["identity_changed"]+=1
                                evidence_groups[group+"_identity_changed"]+=1
                            else:
                                if group=="migration":
                                    migration_payloads.append(migration_payload(r,candidate,evidence,keys))
                                financial_preview["evidence_ready"]+=1
                                evidence_groups[group+"_ready"]+=1
                                evidence_groups[group+"_annual"]+=bool(evidence.get("annual"))
                                evidence_groups[group+"_quarterly"]+=bool(evidence.get("quarterly"))
                                financial_preview["annual_available"]+=bool(evidence.get("annual"))
                                financial_preview["quarterly_available"]+=bool(evidence.get("quarterly"))
                        except Exception as exc:
                            financial_preview["collection_error"]+=1
                            evidence_groups[group+"_error"]+=1
                            kind=type(exc).__name__
                            if isinstance(exc,ValueError):
                                known={"SEC submissions identity mismatch":"submissions_identity_mismatch","SEC companyfacts identity mismatch":"companyfacts_identity_mismatch","SEC ticker mismatch":"ticker_exchange_mismatch"}
                                kind=known.get(str(exc),kind)
                            allowed={"submissions_identity_mismatch","companyfacts_identity_mismatch","ticker_exchange_mismatch","HTTPError","ValueError","RuntimeError","KeyError","TypeError","Timeout","ReadTimeout","ConnectionError","JSONDecodeError","OverflowError"}
                            error_types[kind if kind in allowed else "OtherError"]+=1
            except Exception:
                verification["sec_request_error"]+=1
    reconciled=reconcile_universe((root/"universe.xlsx").read_bytes(),migration_payloads)
    if output is not None:
        output=Path(output)
        output.mkdir(mode=0o700,parents=True,exist_ok=True)
        (output/"plans.json").write_text(json.dumps(migration_payloads,default=str,allow_nan=False))
        (output/"universe.xlsx").write_bytes(reconciled)
    return {"universe_reconciliation_validated":bool(reconciled),"reviewed":len(rows),"directory_counts":summarize(rows,directories),"reconciliation_counts":dict(reconciliation),"verification_counts":dict(verification),"recovery_plan_counts":dict(recovery_plan),"financial_preview_counts":dict(financial_preview),"evidence_groups":dict(evidence_groups),"collection_error_types":dict(error_types),"migration_payloads_validated":len(migration_payloads)}

if __name__=="__main__":
    import json,sys
    try:
        print(json.dumps(review(sys.argv[1]),sort_keys=True))
    except Exception:
        print("US_IDENTITY_REVIEW_ERROR")
        sys.exit(1)
