"""Approved-roster Finnhub collector. No live call without reviewed usage rights.
Only normalized, dated data is staged; logs contain aggregate counts, no values.
"""
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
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
    if (i.get("exchange") != "NASDAQ" or e.get("status") != "ok"
        or e.get("ticker") != i["ticker"] or e.get("exchange") != "NASDAQ"
        or not cik.isdigit() or int(cik)<1):
        return None
    return int(cik)

def normalize(record,responses,now):
    t=record["identity"]["ticker"]
    cik=identity(record)
    p,m,q=(object_or_empty(responses[k][1]) if responses[k][0]=="ok" else {} for k in CORE)
    if not cik or p.get("ticker")!=t or p.get("currency")!="USD" or "NASDAQ" not in str(p.get("exchange","")).upper() or p.get("error"):
        return None,"identity_unverified"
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
    return {"ticker":t,"exchange":"NASDAQ","cik":cik,"currency":"USD",
            "quote_at":stamp.isoformat(),"close":close,"market_cap":cap,"shares_outstanding":shares,
            "trailing_pe":pe,"eps_ttm":eps,"forward_pe":value(metrics,"forwardPE",positive),
            "peg_ttm":value(metrics,"pegTTM",positive),
            "debt_to_equity":value(metrics,"totalDebt/totalEquityAnnual",lambda x:numeric(x) and x>=0),
            "opm_annual":value(metrics,"operatingMarginAnnual"),"roe_ttm":value(metrics,"roeTTM")},"ok"

def collect(client,records,permission,now,stage=None):
    if not permission or not permission.strip():
        raise ValueError("Reviewed Finnhub usage permission required before collection")
    if len(records)!=93 or len({r["identity"]["ticker"] for r in records})!=93:
        raise ValueError("Exact 93-stock roster required")
    rows=[];states={};coverage={k:0 for k in FIELDS}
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
        states[state]=states.get(state,0)+1
        if row:
            rows.append(row)
            for k in FIELDS:coverage[k]+=row[k] is not None
    summary={"tested":len(records),"verified":len(rows),"states":states,"validated_fields":coverage}
    print("FINNHUB_93_COVERAGE",json.dumps(summary),flush=True)
    if not rows:raise RuntimeError("No validated Finnhub rows")
    if stage is not None:
        now=now() if callable(now) else now
        snapshot={"version":1,"source":SOURCE,"permission_ref":permission,
                  "collected_at":now.isoformat(),"roster_size":93,"records":rows}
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

def main(root,approved_path,mode="audit"):
    permission=os.environ.get("US_FINNHUB_PERMISSION_REF","").strip()
    if not permission:raise SystemExit("Reviewed Finnhub usage permission required; no API called")
    if mode not in ("audit","stage"):raise SystemExit("Invalid mode")
    records=roster(Path(root),json.loads(Path(approved_path).read_text()))
    # Capture start, then permit quotes obtained during the run, without using future dates.
    # Current UTC is sampled per request at normalization time via the supplied clock.
    return collect(Client(os.environ.get("FINNHUB_API_KEY")),records,permission,lambda:datetime.now(timezone.utc),root if mode=="stage" else None)

if __name__=="__main__":
    main(*sys.argv[1:])
