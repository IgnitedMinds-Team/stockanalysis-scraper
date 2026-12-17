import os, io, time, json, math
from datetime import datetime, timezone
from urllib.parse import urlparse
import requests
import openpyxl
import yfinance as yf
from edgar import Edgar
from research import collect_research

def universe(raw, exchange):
    book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    records = {}
    try:
        for sheet in book:
            if sheet.title.upper() not in ("NASDAQ", "NYSE"):
                continue
            header = None
            sector = None
            for row in sheet.values:
                cells = [str(x or "").strip().lower() for x in row]
                if not any(cells):
                    continue
                first = str(row[0] or "").strip()
                if "—" in first and not any(cells[1:]):
                    sector = first.split("—", 1)[0].strip()
                    header = None
                    continue
                if any(x in cells for x in ("symbol","ticker","stock symbol")) and "exchange" in cells:
                    header = cells
                    continue
                if not header:
                    continue
                data = dict(zip(header,row))
                ticker = str(data.get("symbol") or data.get("ticker") or data.get("stock symbol") or "").strip().upper()
                ex = str(data.get("exchange") or "").strip().upper().replace("NYSEFLOOR","NYSE")
                if not ticker or not data.get("company name") or ex not in ("NASDAQ","NYSE"):
                    continue
                records.setdefault((ex,ticker), {"ticker":ticker,"exchange":ex,"sector":sector,"source":data})
    finally:
        book.close()
    counts = {}
    for ex,ticker in records:
        counts[ticker] = counts.get(ticker,0)+1
    rows = [dict(row, cross_exchange_conflict=counts[row["ticker"]]>1)
            for row in records.values() if exchange=="All" or row["exchange"]==exchange]
    if not rows:
        raise ValueError("No matching universe records; check workbook headers")
    return rows

def clean(v):
    if isinstance(v, dict): return {str(k):clean(x) for k,x in v.items()}
    if isinstance(v, (list,tuple)): return [clean(x) for x in v]
    if v is None or isinstance(v,(str,bool,int)): return v
    if isinstance(v,float): return v if math.isfinite(v) else None
    if hasattr(v,"isoformat"): return v.isoformat()
    if hasattr(v,"item"): return clean(v.item())
    return str(v)

def collect(row, mode):
    symbol = row["ticker"].replace(".","-")
    t = yf.Ticker(symbol)
    info = t.get_info()
    ex = str(info.get("exchange","")).upper()
    accepted = {"NASDAQ":{"NMS","NGM","NCM","NASDAQ"},"NYSE":{"NYQ","NYSE"}}
    if ex not in accepted[row["exchange"]] or info.get("quoteType") != "EQUITY" or str(info.get("symbol","")).upper() != symbol.upper():
        return {"status":"identity_unverified","observed_exchange":ex,"quote_type":info.get("quoteType")}
    result = {"status":"ok","provider":"Yahoo Finance","provider_symbol":symbol,"collected_at":datetime.now(timezone.utc).isoformat(),"profile":{k:info.get(k) for k in ("symbol","longName","exchange","quoteType","currency","financialCurrency","sector","industry","marketCap","currentPrice")}}
    if mode in ("full","fundamentals","research"):
        for name in ("income_stmt","quarterly_income_stmt","balance_sheet","quarterly_balance_sheet","cashflow","quarterly_cashflow"):
            result[name] = getattr(t,name).to_dict()
        result["ratios"] = {k:info.get(k) for k in ("trailingPE","forwardPE","priceToBook","enterpriseToEbitda","returnOnEquity","debtToEquity","operatingMargins","trailingPegRatio","heldPercentInsiders","heldPercentInstitutions","targetMeanPrice","numberOfAnalystOpinions")}
        if not result["income_stmt"] or not result["balance_sheet"]:
            result["status"]="incomplete"
    if mode in ("full","research"):
        result["research_evidence"]=collect_research(t,info,symbol)
    if mode in ("full","technicals"):
        h=t.history(period="10y",auto_adjust=False)
        if h.empty:
            result["status"]="incomplete"
        result["prices"]=h.reset_index().to_dict("records")
    return clean(result)

def endpoint(key):
    url=os.environ[key]
    if urlparse(url).scheme != "https":
        raise ValueError("Private endpoint must use HTTPS")
    return url

def main():
    if os.getenv("US_YAHOO_AUTHORIZED") != "true":
        raise RuntimeError("Enable authorized Yahoo data use before collection")
    session=requests.Session()
    session.headers["Authorization"]="Bearer "+os.environ["US_DATA_TOKEN"]
    response=session.get(endpoint("US_UNIVERSE_URL"),timeout=60)
    response.raise_for_status()
    rows=universe(response.content,os.getenv("EXCHANGE","All"))
    size=int(os.getenv("BATCH_SIZE","50")); offset=int(os.getenv("OFFSET","0"))
    if not 1<=size<=200 or offset<0: raise ValueError("Invalid batch")
    batch=rows[offset:offset+size]
    failures=0
    agent=os.getenv('SEC_USER_AGENT')
    edgar=Edgar(agent) if agent else None
    for i,row in enumerate(batch):
        for attempt in range(3):
            try:
                result=collect(row,os.getenv("MODE","validate"))
                break
            except Exception as exc:
                result={"status":"failed","error_type":type(exc).__name__}
                if attempt<2: time.sleep(15*2**attempt)
        if edgar and os.getenv("MODE") in ("full","fundamentals","research"):
            try:
                result["sec_evidence"]=edgar.collect(row)
            except Exception as exc:
                result["sec_evidence"]={"status":"failed","error_type":type(exc).__name__}
        # Receiver must upsert successful fields, preserve older data on failures.
        response=session.post(endpoint("US_OUTPUT_URL"),json=clean({"identity":row,"result":result}),timeout=60)
        response.raise_for_status()
        failures+=result["status"]!="ok"
        print(f"Processed {i+1}/{len(batch)}; non-success {failures}",flush=True)
        time.sleep(2)
    if failures: raise SystemExit(1)

if __name__=="__main__": main()
