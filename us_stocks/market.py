"""Public US EOD data, separate from financial collection and storage.
Source: post-no-preference/stocks, CC BY-SA 4.0. No API credentials required.
"""
import json, math, os, re, time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import requests

URL="https://www.dolthub.com/api/v1alpha1/post-no-preference/stocks/master"
SOURCE="https://www.dolthub.com/repositories/post-no-preference/stocks"
LICENSE="https://creativecommons.org/licenses/by-sa/4.0/"
SYMBOL=re.compile(r"[A-Z0-9][A-Z0-9. /$-]{0,24}")
CURSOR=re.compile(r"[A-Za-z0-9][A-Za-z0-9. /$^=+_-]{0,63}")
EXCHANGES={"NYSE","NASDAQ"}
def query(session,sql):
    for attempt in range(3):
        try:
            r=session.get(URL,params={"q":sql},timeout=60,allow_redirects=False)
            r.raise_for_status()
            if r.status_code!=200: raise ValueError("Unexpected market response")
            result=r.json()
            if result.get("query_execution_status")!="Success" or not isinstance(result.get("rows"),list):
                raise ValueError("Market query unsuccessful")
            return result["rows"]
        except (requests.RequestException,ValueError):
            if attempt==2: raise
            time.sleep(2**attempt*3)
def day(s):
    if not isinstance(s,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",s): raise ValueError("Invalid date")
    return date.fromisoformat(s)
def quote(row, session_date):
    try:
        symbol=row["act_symbol"]; ex=row["listing_exchange"]; name=row["security_name"]
        price=float(row["close"]); volume=int(row["volume"]); seen=day(row["last_seen"]); observed=day(row["date"])
        if not SYMBOL.fullmatch(symbol) or ex not in EXCHANGES or not isinstance(name,str) or not name.strip(): return None
        if str(row["is_etf"])!="0" or str(row["is_test_issue"])!="0" or not isinstance(name,str):return None
        if not (math.isfinite(price) and price>0 and volume>0 and observed==session_date and abs((session_date-seen).days)<=14): return None
        return {"ticker":symbol,"exchange":ex,"security_name":name,"as_of":observed.isoformat(),"close":price,"listing_seen":seen.isoformat()}
    except (ValueError,TypeError,KeyError,OverflowError):return None
def collect_quotes(session, today=None, page_size=200):
    today=today or datetime.now(timezone.utc).date()
    if not 1<=page_size<=500:raise ValueError("Invalid page size")
    # Use a completed provider session. Do not mix individual stale closes.
    result=query(session,"SELECT date AS latest FROM ohlcv WHERE act_symbol='AAPL' AND date < '"+today.isoformat()+"' ORDER BY date DESC LIMIT 1")
    if len(result)!=1: raise ValueError("No complete EOD session")
    session_date=day(result[0]["latest"])
    if not 1<=(today-session_date).days<=7:raise ValueError("Stale EOD session")
    quotes={}; cursor=""
    # Date+symbol primary key, keyset paging. Query all public listed rows, never transmit portfolio data.
    for _ in range(600):
        sql=("SELECT s.act_symbol,s.security_name,s.listing_exchange,s.is_etf,s.is_test_issue,s.last_seen,o.date,o.close,o.volume "
             "FROM ohlcv o JOIN symbol s ON s.act_symbol=o.act_symbol "
             "WHERE o.date='"+session_date.isoformat()+"' AND s.listing_exchange IN ('NYSE','NASDAQ') "
             "AND s.act_symbol > '"+cursor+"' ORDER BY s.act_symbol LIMIT "+str(page_size))
        try:
            rows=query(session,sql)
        except (ValueError,requests.RequestException):
            if page_size<=20: raise
            page_size=max(20,page_size//2)
            continue
        if not rows:break
        symbols=[r.get("act_symbol") for r in rows]
        if any(not isinstance(x,str) or not CURSOR.fullmatch(x) for x in symbols) or any(x<=cursor for x in symbols) or symbols!=sorted(set(symbols)):
            raise ValueError("Invalid market pagination")
        cursor=symbols[-1]
        for row in rows:
            q=quote(row,session_date)
            if q:quotes[(q["exchange"],q["ticker"])]=q
        # Continue even on short pages; server may cap response below requested limit.
        time.sleep(.25)
    else:raise ValueError("Market pagination did not complete")
    if len(quotes)<1000:raise ValueError("Market coverage unexpectedly low")
    # Explicit bounded coverage: PEG can span up to five years. A short
    # page is not proof of completion; stop only at an empty final page.
    split_start=session_date-timedelta(days=2300)
    split_checked=False; split_dates={}
    try:
        split_dates=collect_splits(session,split_start,session_date)
        split_checked=True
    except (ValueError,TypeError,KeyError,requests.RequestException):
        # Keep valid prices; do not make split-sensitive valuations.
        split_dates={}
    return {"version":2,"source":SOURCE,"license":LICENSE,"as_of":session_date.isoformat(),"collected_at":datetime.now(timezone.utc).isoformat(),"split_checked":split_checked,"split_coverage_start":split_start.isoformat() if split_checked else None,"records":[{**q,"last_split":split_dates.get(q["ticker"])} for q in sorted(quotes.values(),key=lambda x:(x["exchange"],x["ticker"]))]}

def collect_splits(session,start,end,page_size=200):
    """Primary key (act_symbol, ex_date), documented by the data publisher.
    Traverse the small complete split table, then restrict dates locally.
    """
    cursor_symbol=""; cursor_date="1900-01-01"
    splits={}; total=0
    for _ in range(600):
        sql=("SELECT act_symbol,ex_date FROM `split` WHERE (act_symbol > '"+cursor_symbol+"' "
             "OR (act_symbol = '"+cursor_symbol+"' AND ex_date > '"+cursor_date+"')) "
             "ORDER BY act_symbol,ex_date LIMIT "+str(page_size))
        try:
            rows=query(session,sql)
        except (ValueError,requests.RequestException):
            if page_size<=20: raise
            page_size=max(20,page_size//2)
            continue
        if not rows:
            count=query(session,"SELECT COUNT(*) AS n FROM `split`")
            if len(count)!=1 or total<1 or int(count[0]["n"])!=total:
                raise ValueError("Incomplete split table")
            return splits
        total+=len(rows)
        for row in rows:
            symbol=row["act_symbol"]; dt=day(row["ex_date"])
            if not isinstance(symbol,str) or not CURSOR.fullmatch(symbol):
                raise ValueError("Invalid split evidence")
            key=(symbol,dt.isoformat())
            if key<=(cursor_symbol,cursor_date):raise ValueError("Nonadvancing split pagination")
            cursor_symbol,cursor_date=key
            if start<=dt<=end and SYMBOL.fullmatch(symbol):splits[symbol]=dt.isoformat()
        time.sleep(.25)
    raise ValueError("Split pagination did not complete")
if __name__=="__main__":
    with requests.Session() as session:
        snapshot=collect_quotes(session)
    Path(os.getenv("US_MARKET_SNAPSHOT","market-snapshot.json")).write_text(json.dumps(snapshot,ensure_ascii=True,separators=(",",":"),allow_nan=False))
    print("US_MARKET_SESSION="+snapshot["as_of"]+" US_MARKET_QUOTES="+str(len(snapshot["records"]))+" US_SPLIT_CHECKED="+str(snapshot["split_checked"]))

