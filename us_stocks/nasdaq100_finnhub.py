"""Approved-roster Finnhub collector. No live call without reviewed usage rights.
Only normalized, dated data is staged; logs contain aggregate counts, no values.
"""
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter
from finnhub_pilot import Client, numeric, object_or_empty
from nasdaq100_guidance import roster

SOURCE = "https://finnhub.io/"
CORE = ("profile", "metrics", "quote")
FIELDS = ("close", "market_cap", "shares_outstanding", "trailing_pe", "eps_ttm",
          "forward_pe", "peg_ttm", "debt_to_equity", "opm_annual", "roe_ttm")

def positive(v):
    return numeric(v) and v > 0

def value(obj,k,check=numeric):
    v=obj.get(k)
    return v if check(v) else None

def identity(record):
    i=record["identity"]
    e=record.get("result",{}).get("sec_evidence") or {}
    cik=str(e.get("cik",""))
    if (i.get("exchange") not in {"NASDAQ","NYSE"} or e.get("status") != "ok"
        or e.get("ticker") != i["ticker"] or e.get("exchange") != i["exchange"]
        or not cik.isdigit() or int(cik)<1):
        return None
    return int(cik)

def normalize(record,responses,now):
    t=record["identity"]["ticker"]
    cik=identity(record)
    p,m,q=(object_or_empty(responses[k][1]) if responses[k][0]=="ok" else {} for k in CORE)
    if not cik:return None,"sec_identity_unverified"
    if not p or p.get("error"):return None,"profile_missing"
    if p.get("ticker")!=t:return None,"profile_ticker_mismatch"
    if p.get("currency")!="USD":return None,"profile_currency_mismatch"
    ex=record["identity"]["exchange"]
    label=str(p.get("exchange","")).strip().upper()
    if not (re.fullmatch(r"NASDAQ(?:[ -].*)?",label) if ex=="NASDAQ" else label in {"NYSE","NEW YORK STOCK EXCHANGE","NYSE - NEW YORK STOCK EXCHANGE","NEW YORK STOCK EXCHANGE, INC."}):
        return None,"profile_exchange_mismatch"
    if m.get("symbol")!=t or m.get("error") or q.get("error"):
        return None,"metrics_or_quote_unverified"
    metrics=object_or_empty(m.get("metric"))
    if not positive(q.get("c")) or not positive(q.get("t")):
        return None,"quote_unavailable"
    try: stamp=datetime.fromtimestamp(q["t"],timezone.utc)
    except (ValueError,OverflowError,OSError):return None,"quote_invalid"
    if not 0 <= (now-stamp).total_seconds() <= 7*86400:
        return None,"quote_stale_or_future"
    close=q["c"]
    cap=value(p,"marketCapitalization",positive)
    shares=value(p,"shareOutstanding",positive)
    cap=cap*1e6 if cap is not None else None
    shares=shares*1e6 if shares is not None else None
    if not positive(cap) or not positive(shares) or abs(cap/(shares*close)-1)>.05:
        cap=None
    pe=value(metrics,"peTTM",positive)
    eps=value(metrics,"epsTTM")
    if not positive(eps) or not positive(pe) or abs(pe/(close/eps)-1)>.05:pe=None
    return {"ticker":t,"exchange":ex,"cik":cik,"currency":"USD",
            "quote_at":stamp.isoformat(),"close":close,"market_cap":cap,"shares_outstanding":shares,
            "trailing_pe":pe,"eps_ttm":eps,"forward_pe":value(metrics,"forwardPE",positive),
            "peg_ttm":value(metrics,"pegTTM",positive),
            "debt_to_equity":value(metrics,"totalDebt/totalEquityAnnual",lambda x:numeric(x) and x>=0),
            "opm_annual":value(metrics,"operatingMarginAnnual"),"roe_ttm":value(metrics,"roeTTM")},"ok"

def collect(client,records,permission,now,stage=None,peer_candidates=(),identity_probe=None,peer_quotes=None):
    if not permission or not permission.strip():
        raise ValueError("Reviewed Finnhub usage permission required before collection")
    if len(records)!=93 or len({r["identity"]["ticker"] for r in records})!=93 or any(r["identity"]["exchange"]!="NASDAQ" for r in records):
        raise ValueError("Exact 93-stock roster required")
    rows=[];states={};identity_diagnostics={};coverage={k:0 for k in FIELDS}
    for r in records:
        if not identity(r):
            state="sec_identity_unverified"; row=None
        else:
            responses={}
            for endpoint in CORE:
                response=client.get(endpoint,r["identity"]["ticker"])
                if response[0] in ("authentication_failed","rate_limited","not_entitled"):
                    raise RuntimeError("Finnhub core request denied or rate limited; no snapshot staged")
                responses[endpoint]=response
            row,state=normalize(r,responses,now() if callable(now) else now)
        if not row and identity_probe:
            try:identity_diagnostics[r["identity"]["ticker"]]={"provider":state,"sec":identity_probe(r)}
            except Exception:identity_diagnostics[r["identity"]["ticker"]]={"provider":state,"sec":"verification_error"}
        states[state]=states.get(state,0)+1
        if row:
            rows.append(row)
            for k in FIELDS:coverage[k]+=row[k] is not None
    summary={"tested":len(records),"verified":len(rows),"states":states,"validated_fields":coverage}
    print("FINNHUB_93_COVERAGE",json.dumps(summary),flush=True)
    if not rows:raise RuntimeError("No validated Finnhub rows")
    if identity_diagnostics:print("FINNHUB_IDENTITY_DIAGNOSTICS",json.dumps(identity_diagnostics),flush=True)
    peer_states={}
    # Refresh the independent peer closes to the dominant observed Finnhub
    # roster session. The candidate builder's older prices are selection only.
    if peer_quotes and peer_candidates:
        dates=Counter(r["quote_at"][:10] for r in rows)
        session_date=max(dates,key=lambda d:(dates[d],d))
        peer_candidates=peer_quotes(peer_candidates,session_date)
        print("FINNHUB_PEER_SESSION",json.dumps({"as_of":session_date,"roster_quotes":dates[session_date]}),flush=True)
    peers=collect_peers(client,peer_candidates,now,{r["identity"]["ticker"] for r in records},peer_states)
    print("FINNHUB_PEER_COVERAGE",json.dumps({"tested":len(peer_candidates),"verified":len(peers),"states":peer_states}),flush=True)
    if stage is not None:
        now=now() if callable(now) else now
        snapshot={"version":1,"source":SOURCE,"permission_ref":permission,
                  "collected_at":now.isoformat(),"roster_size":93,"records":rows,"peer_records":peers}
        path=Path(stage)/"finnhub-market.json"
        if path.exists():
            old=json.loads(path.read_text())
            if old.get("collected_at","")>snapshot["collected_at"]:
                raise ValueError("Refusing to overwrite newer snapshot")
            if old.get("permission_ref")==permission and not {r["ticker"] for r in old.get("records",[])} <= {r["ticker"] for r in rows}:
                raise ValueError("Refusing partial replacement of previously verified identities")
        with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as f:
            tmp=Path(f.name)
            try:
                json.dump(snapshot,f,allow_nan=False,separators=(",",":"));f.write("\n");f.flush()
                os.replace(tmp,path)
            finally:tmp.unlink(missing_ok=True)
    return summary

def refresh_peer_quotes(session,candidates,session_date,query_fn=None):
    from nasdaq100_market import groups,symbols_sql
    from market import query,quote,day,SOURCE,LICENSE
    query_fn=query_fn or query
    d=day(session_date)
    if len(candidates)>240:raise ValueError("Too many peer candidates")
    by={(p["exchange"],p["ticker"]):p for p in candidates}
    if len(by)!=len(candidates) or any(ex not in {"NASDAQ","NYSE"} for ex,t in by):raise ValueError("Invalid peer identities")
    found={}
    for ex in ("NASDAQ","NYSE"):
        for batch in groups(sorted(t for e,t in by if e==ex)):
            sql=("SELECT s.act_symbol,s.security_name,s.listing_exchange,s.is_etf,s.is_test_issue,s.last_seen,o.date,o.close,o.volume FROM ohlcv o JOIN symbol s ON s.act_symbol=o.act_symbol WHERE o.date='"+session_date+"' AND s.listing_exchange='"+ex+"' AND s.act_symbol IN ("+symbols_sql(batch)+") ORDER BY s.act_symbol")
            for raw in query_fn(session,sql):
                q=quote(raw,d)
                if not q:continue
                key=(q["exchange"],q["ticker"])
                if q["exchange"]!=ex or q["ticker"] not in batch or key in found:raise ValueError("Invalid independent peer quote")
                if re.search(r"\b(class|adr|ads|depositary|depository|preferred|warrants?|rights?|units?|notes?|fund|etf)\b",q["security_name"],re.I):continue
                found[key]={"independent_close":q["close"],"independent_as_of":session_date,"independent_source":SOURCE,"independent_license":LICENSE}
    return [{**p,**found.get(k,{"independent_close":None,"independent_as_of":None})} for k,p in by.items()]

def collect_peers(client,candidates,now,roster_tickers,states=None):
    if len(candidates)>240:raise ValueError("Too many peer candidates")
    seen=set();rows=[]
    states=states if states is not None else {}
    def count(k):states[k]=states.get(k,0)+1
    for p in candidates:
        t,ex,cik, sic=p["ticker"],p["exchange"],p["cik"],p["sic"]
        if t in roster_tickers or (ex,t) in seen or ex not in {"NASDAQ","NYSE"} or not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,15}",t) or type(cik) is not int or cik<=0 or not re.fullmatch(r"\d{4}",sic) :raise ValueError("Invalid peer candidate")
        seen.add((ex,t))
        if not positive(p.get("independent_close")):
            count("independent_close_unavailable");continue
        record={"identity":{"ticker":t,"exchange":ex},"result":{"sec_evidence":{"status":"ok","ticker":t,"exchange":ex,"cik":cik}}}
        responses={}
        for endpoint in CORE:
            response=client.get(endpoint,t)
            if response[0] in ("authentication_failed","rate_limited","not_entitled"):raise RuntimeError("Finnhub peer request denied; no snapshot staged")
            responses[endpoint]=response
        r,state=normalize(record,responses,now() if callable(now) else now)
        if not r:count(state);continue
        if not r["trailing_pe"]:count("trailing_pe_unverified");continue
        if r["quote_at"][:10]!=p["independent_as_of"]:count("session_mismatch");continue
        if abs(r["close"]/p["independent_close"]-1)>.005:count("close_mismatch");continue
        count("ok")
        rows.append({**p,"quote_at":r["quote_at"],"close":r["close"],"eps_ttm":r["eps_ttm"],"trailing_pe":r["trailing_pe"]})
    return rows

def sec_probe(agent,record):
    cik=identity(record);t=record["identity"]["ticker"]
    if not cik:return "stored_identity_unverified"
    sub=agent.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    if int(sub.get("cik",-1))!=cik:return "cik_conflict"
    exchanges={agent.exchange_key(e) for s,e in zip(sub.get("tickers",[]),sub.get("exchanges",[])) if agent.ticker_key(s)==t}
    return "nasdaq_confirmed" if exchanges=={"NASDAQ"} else "listing_exchange_conflict" if exchanges else "ticker_not_confirmed"

def main(root,approved_path,mode="audit",peer_path=None):
    permission=os.environ.get("US_FINNHUB_PERMISSION_REF","").strip()
    if not permission:raise SystemExit("Reviewed Finnhub usage permission required; no API called")
    if mode not in ("audit","stage"):raise SystemExit("Invalid mode")
    records=roster(Path(root),json.loads(Path(approved_path).read_text()))
    # Capture start, then permit quotes obtained during the run, without using future dates.
    # Current UTC is sampled per request at normalization time via the supplied clock.
    peers=json.loads(Path(peer_path).read_text()) if peer_path else []
    probe=None
    if os.environ.get("SEC_USER_AGENT"):
        from edgar import Edgar
        agent=Edgar(os.environ["SEC_USER_AGENT"])
        probe=lambda r:sec_probe(agent,r)
    import requests
    with requests.Session() as session:
        return collect(Client(os.environ.get("FINNHUB_API_KEY")),records,permission,lambda:datetime.now(timezone.utc),root if mode=="stage" else None,peers,probe,lambda candidates,as_of:refresh_peer_quotes(session,candidates,as_of))

if __name__=="__main__":
    main(*sys.argv[1:])
