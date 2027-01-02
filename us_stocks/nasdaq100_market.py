"""Roster-scoped EOD and corporate action collection, with checked completeness."""
from datetime import datetime, timedelta, timezone
from market import query, quote, day, SOURCE, LICENSE, SYMBOL
import re

def groups(values,size=12):
    for i in range(0,len(values),size):yield values[i:i+size]

def symbols_sql(values):
    if not values or len(set(values))!=len(values) or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,15}",v) for v in values):
        raise ValueError("Invalid roster symbols")
    return ",".join("'"+v+"'" for v in values)

def collect_target_market(session,approved,today=None,query_fn=query,require_complete=True):
    today=today or datetime.now(timezone.utc).date()
    if len(approved)!=93:raise ValueError("Invalid roster size")
    symbols_sql(approved)
    r=query_fn(session,"SELECT date AS latest FROM ohlcv WHERE act_symbol='AAPL' AND date < '"+today.isoformat()+"' ORDER BY date DESC LIMIT 1")
    if len(r)!=1:raise ValueError("Missing complete market session")
    d=day(r[0]["latest"])
    if not 1<=(today-d).days<=7:raise ValueError("Stale market session")
    start=d-timedelta(days=2300)
    records={}; splits={}
    for batch in groups(sorted(approved)):
        term=symbols_sql(batch)
        rows=query_fn(session,"SELECT s.act_symbol,s.security_name,s.listing_exchange,s.is_etf,s.is_test_issue,s.last_seen,o.date,o.close,o.volume FROM ohlcv o JOIN symbol s ON s.act_symbol=o.act_symbol WHERE o.date='"+d.isoformat()+"' AND s.listing_exchange='NASDAQ' AND s.act_symbol IN ("+term+") ORDER BY s.act_symbol")
        for raw in rows:
            q=quote(raw,d)
            if not q or q["ticker"] not in batch or q["ticker"] in records or q["exchange"]!="NASDAQ":
                raise ValueError("Invalid targeted quote")
            records[q["ticker"]]=q
        where=" WHERE act_symbol IN ("+term+") AND ex_date >= '"+start.isoformat()+"' AND ex_date <= '"+d.isoformat()+"'"
        summary=query_fn(session,"SELECT COUNT(*) AS n FROM `split`"+where)
        counts=query_fn(session,"SELECT act_symbol,COUNT(*) AS n,MAX(ex_date) AS last_split FROM `split`"+where+" GROUP BY act_symbol ORDER BY act_symbol")
        if len(summary)!=1 or int(summary[0]["n"])<0:raise ValueError("Invalid split count")
        total=0;seen=set()
        for row in counts:
            t=row["act_symbol"];n=int(row["n"]);last=day(row["last_split"])
            if t not in batch or t in seen or n<=0 or not start<=last<=d:raise ValueError("Invalid targeted split evidence")
            seen.add(t);total+=n;splits[t]=last.isoformat()
        if total!=int(summary[0]["n"]):raise ValueError("Incomplete targeted split evidence")
    if not records or require_complete and set(records)!=set(approved):raise ValueError("Incomplete 93-stock quote session")
    return {"version":2,"source":SOURCE,"license":LICENSE,"as_of":d.isoformat(),"collected_at":datetime.now(timezone.utc).isoformat(),"split_checked":True,"split_coverage_start":start.isoformat(),"records":[{**records[t],"last_split":splits.get(t)} for t in sorted(records)]}
