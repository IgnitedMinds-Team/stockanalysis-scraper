import os, io, time, json, math, hashlib, subprocess, re
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlparse
import requests
import openpyxl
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
    import yfinance as yf
    symbol = row["ticker"].replace(".","-")
    t = yf.Ticker(symbol)
    info = t.get_info()
    ex = str(info.get("exchange","")).upper()
    accepted = {"NASDAQ":{"NMS","NGM","NCM","NASDAQ"},"NYSE":{"NYQ","NYSE"}}
    if ex not in accepted[row["exchange"]] or info.get("quoteType") != "EQUITY" or str(info.get("symbol","")).upper() != symbol.upper():
        return {"status":"identity_unverified","collected_at":datetime.now(timezone.utc).isoformat(),"observed_exchange":ex,"quote_type":info.get("quoteType")}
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

def publish(session, url, records, sleep=time.sleep):
    # Limit request size as well as record count. Retry identical payloads.
    body={"records":records}
    raw=json.dumps(body,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()
    if len(raw)>2800000:
        if len(records)==1: raise ValueError("Individual record exceeds publication limit")
        mid=len(records)//2
        publish(session,url,records[:mid],sleep)
        publish(session,url,records[mid:],sleep)
        return
    for attempt in range(4):
        try:
            response=session.post(url,data=raw,headers={"Content-Type":"application/json"},timeout=120,allow_redirects=False)
            if response.status_code in (408,409,429,500,502,503,504):
                if attempt==3: raise RuntimeError("Publication retries exhausted")
            else:
                response.raise_for_status()
                if response.status_code!=200: raise RuntimeError("Unexpected publication response")
                ack=response.json()
                if ack.get("accepted") is not True or ack.get("count")!=len(records):
                    raise RuntimeError("Invalid publication acknowledgement")
                return
        except (requests.Timeout,requests.ConnectionError):
            if attempt==3: raise
        sleep(5*2**attempt)

def batch_fingerprint(rows,mode):
    payload={"rows":[[r["exchange"],r["ticker"]] for r in rows],"mode":mode}
    return hashlib.sha256(json.dumps(payload,separators=(",",":")).encode()).hexdigest()

def load_checkpoint(path,fingerprint):
    if not path.exists(): return set(),set()
    data=json.loads(path.read_text())
    if data.get("fingerprint")!=fingerprint: raise ValueError("Checkpoint does not match collection batch")
    return set(data.get("completed",[])),set(data.get("failed",[]))

def save_checkpoint(path,fingerprint,completed,failed):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps({"fingerprint":fingerprint,"completed":sorted(completed),"failed":sorted(failed)}))
    os.replace(temp,path)

def remote_checkpoint(session,url,collection_id,fingerprint,completed=None,failed=None):
    body={"action":"checkpoint_read" if completed is None else "checkpoint_write","collection_id":collection_id,"fingerprint":fingerprint}
    if completed is not None: body.update(completed=sorted(completed),failed=sorted(failed))
    for attempt in range(4):
        try:
            response=session.post(url,json=body,timeout=60,allow_redirects=False)
            if response.status_code in (408,429,500,502,503,504):
                if attempt==3: raise RuntimeError("Checkpoint retries exhausted")
            else:
                response.raise_for_status()
                if response.status_code!=200: raise RuntimeError("Unexpected checkpoint response")
                data=response.json()["checkpoint"]
                if data["fingerprint"]!=fingerprint: raise ValueError("Checkpoint fingerprint mismatch")
                return set(data["completed"]),set(data["failed"])
        except (requests.Timeout,requests.ConnectionError):
            if attempt==3: raise
        time.sleep(5*2**attempt)

def direct_storage(body):
    bridge=Path(os.environ["US_COLLECTOR_BRIDGE"]).resolve(strict=True)
    raw=json.dumps(body,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()
    for attempt in range(4):
        try:
            result=subprocess.run(["node",str(bridge)],input=raw,capture_output=True,timeout=240,check=True)
            return json.loads(result.stdout)
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
            code="TIMEOUT" if isinstance(exc,subprocess.TimeoutExpired) else "OTHER"
            if isinstance(exc,subprocess.CalledProcessError):
                stderr=exc.stderr or b""
                if isinstance(stderr,bytes): stderr=stderr.decode("ascii",errors="ignore")
                match=re.fullmatch(r"US_STORAGE_ERROR=(SHARD_SIZE|RECORD_SIZE|HTTP_(?:401|403|404|409|422|429|500|502|503|504)|RECORD_VALIDATION|CHECKPOINT_MISMATCH|INDEX_RACE|TIMEOUT|OTHER)\s*",stderr)
                if match: code=match.group(1)
            print("US_STORAGE_ERROR="+code,flush=True)
            if code in {"SHARD_SIZE","RECORD_SIZE","RECORD_VALIDATION","CHECKPOINT_MISMATCH","HTTP_401","HTTP_404"} or attempt==3:
                raise RuntimeError("Private GitHub storage operation failed") from None
            time.sleep(5*2**attempt)

def direct_publish(records):
    body={"records":records}
    if len(json.dumps(body,ensure_ascii=True,separators=(",",":")).encode())>2800000:
        if len(records)==1: raise ValueError("Individual record exceeds publication limit")
        mid=len(records)//2
        direct_publish(records[:mid]);direct_publish(records[mid:]);return
    ack=direct_storage(body)
    if ack.get("accepted") is not True or ack.get("count")!=len(records):
        raise RuntimeError("Invalid publication acknowledgement")

def direct_checkpoint(collection_id,fingerprint,completed=None,failed=None):
    body={"action":"checkpoint_read" if completed is None else "checkpoint_write","collection_id":collection_id,"fingerprint":fingerprint}
    if completed is not None: body.update(completed=sorted(completed),failed=sorted(failed))
    data=direct_storage(body)["checkpoint"]
    if data["fingerprint"]!=fingerprint: raise ValueError("Checkpoint fingerprint mismatch")
    return set(data["completed"]),set(data["failed"])

def classify_outcome(status):
    if status=="ok": return "completed"
    if status=="identity_unverified": return "identity_review"
    if status=="incomplete": return "incomplete"
    return "failed"

def main():
    provider=os.getenv("US_DATA_PROVIDER","sec")
    if provider not in ("sec","yahoo"): raise ValueError("Unsupported data provider")
    if provider=="yahoo" and os.getenv("US_YAHOO_AUTHORIZED") != "true":
        raise RuntimeError("Enable authorized Yahoo data use before collection")
    if provider=="sec" and not os.getenv("SEC_USER_AGENT"): raise ValueError("SEC_USER_AGENT is required")
    direct=bool(os.getenv("US_COLLECTOR_BRIDGE"))
    session=requests.Session()
    if direct:
        raw=Path(os.environ["US_UNIVERSE_PATH"]).read_bytes()
    else:
        session.headers["Authorization"]="Bearer "+os.environ["US_DATA_TOKEN"]
        response=session.get(endpoint("US_UNIVERSE_URL"),timeout=60,allow_redirects=False)
        response.raise_for_status()
        raw=response.content
    print("US_STAGE=universe-parse",flush=True)
    if direct:
        from universe_reconcile import collection_rows
        rows=collection_rows(universe(raw,"All"),Path(os.environ["US_UNIVERSE_PATH"]).parent,os.getenv("EXCHANGE","All"))
    else:
        rows=universe(raw,os.getenv("EXCHANGE","All"))
    if os.getenv("US_COVERAGE_ROOT"):
        from recovery import coverage_rows
        rows=coverage_rows(rows,os.environ["US_COVERAGE_ROOT"])
    elif os.getenv("US_RECOVERY_ROOT"):
        from recovery import recovery_rows
        rows=recovery_rows(rows,os.environ["US_RECOVERY_ROOT"])
    size=int(os.getenv("BATCH_SIZE","50")); offset=int(os.getenv("OFFSET","0"))
    if not 1<=size<=200 or offset<0: raise ValueError("Invalid batch")
    batch=rows[offset:offset+size]
    if not batch: raise ValueError("No securities in requested batch")
    mode=os.getenv("MODE","validate")
    if provider=="sec" and mode=="technicals": raise ValueError("SEC does not supply historical market prices")
    fingerprint=batch_fingerprint(batch,provider+":"+mode)
    checkpoint=Path(os.getenv("US_CHECKPOINT_PATH",".us-checkpoint.json"))
    collection_id=os.environ.get('COLLECTION_ID')
    print("US_STAGE=checkpoint-read",flush=True)
    if collection_id:
        completed,failed=direct_checkpoint(collection_id,fingerprint) if direct else remote_checkpoint(session,endpoint('US_OUTPUT_URL'),collection_id,fingerprint)
    else:
        completed,failed=load_checkpoint(checkpoint,fingerprint)
    allowed={r["exchange"]+"|"+r["ticker"] for r in batch}
    if not completed<=allowed or not failed<=allowed or completed&failed: raise ValueError("Invalid checkpoint")
    pending=[]
    outcomes={}
    agent=os.getenv("SEC_USER_AGENT")
    print("US_STAGE=sec-contact-validation",flush=True)
    edgar=Edgar(agent) if agent else None
    print("US_STAGE=collection",flush=True)
    def flush():
        if not pending: return
        print("US_STAGE=publication",flush=True)
        if direct: direct_publish(pending)
        else: publish(session,endpoint("US_OUTPUT_URL"),pending)
        for item in pending:
            row=item["identity"]; k=row["exchange"]+"|"+row["ticker"]
            outcomes[k]=classify_outcome(item["result"]["status"])
            if outcomes[k]=="completed":
                completed.add(k); failed.discard(k)
            else: failed.add(k)
        print("US_STAGE=checkpoint-write",flush=True)
        if collection_id:
            if direct: direct_checkpoint(collection_id,fingerprint,completed,failed)
            else: remote_checkpoint(session,endpoint('US_OUTPUT_URL'),collection_id,fingerprint,completed,failed)
        save_checkpoint(checkpoint,fingerprint,completed,failed)
        pending.clear()
        print(f"Published {len(completed)}/{len(batch)} successful; {len(failed)} non-success",flush=True)
    for row in batch:
        k=row["exchange"]+"|"+row["ticker"]
        if k in completed: continue
        for attempt in range(3):
            try:
                if provider=="sec":
                    evidence=edgar.collect(row)
                    if mode=="full" and os.getenv("US_FULL_ENRICHMENT")=="1":
                        from full_evidence import enrich
                        evidence=enrich(edgar,row,evidence)
                    stamp=datetime.now(timezone.utc).isoformat()
                    evidence["collected_at"]=stamp
                    result={"status":"ok" if evidence.get("status")=="ok" else "identity_unverified","provider":"SEC EDGAR","collected_at":stamp,"sec_evidence":evidence}
                else:
                    result=collect(row,mode)
                break
            except Exception as exc:
                result={"status":"failed","error_type":type(exc).__name__}
                if attempt<2: time.sleep(15*2**attempt)
        result.setdefault("collected_at",datetime.now(timezone.utc).isoformat())
        if provider=="yahoo" and edgar and mode in ("full","fundamentals","research"):
            try:
                result["sec_evidence"]=edgar.collect(row)
                result["sec_evidence"]["collected_at"]=datetime.now(timezone.utc).isoformat()
            except Exception as exc:
                result["sec_evidence"]={"status":"failed","error_type":type(exc).__name__}
        pending.append(clean({"identity":row,"result":result}))
        if len(pending)>=5: flush()
        time.sleep(2)
    flush()
    review=sum(outcomes.get(k)=="identity_review" for k in failed)
    incomplete=sum(outcomes.get(k)=="incomplete" for k in failed)
    errors=len(failed)-review-incomplete
    print(f"US_RESULT completed={len(completed)} failed={len(failed)} total={len(batch)}",flush=True)
    print(f"US_OUTCOMES identity_review={review} incomplete={incomplete} errors={errors}",flush=True)
    # Review cases remain in the retryable checkpoint; never count them as completed.
    # Only the dedicated recovery job may continue past review-only batches.
    from identity_fallback import batch_requires_failure
    if batch_requires_failure(errors,len(completed),review,len(batch),os.getenv("US_IDENTITY_FALLBACK")=="1"): raise SystemExit(1)
    if not completed and review==len(batch):
        print(f"US_IDENTITY_REVIEW_ONLY total={review}",flush=True)

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        # Only class names, never exception messages, URLs, credentials or private data.
        kind=type(exc).__name__
        if kind not in {"ValueError","RuntimeError","KeyError","FileNotFoundError","PermissionError","HTTPError","JSONDecodeError","TimeoutError","TypeError","OSError"}: kind="OtherError"
        print("US_ERROR="+kind,flush=True)
        raise SystemExit(1) from None
