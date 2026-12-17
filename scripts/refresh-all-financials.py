#!/usr/bin/env python3
"""Refresh the expanded EquiSight universe using the website history API."""
# Trigger authenticated Premium PEG retry workflow for the 2026-11-03 update.
import json, os, time, datetime, urllib.request, urllib.error, re, html
from pathlib import Path

DATA = Path("data/investments-2026-10-16.json")
FALLBACK = Path("original-screener-stocks.json")
REPORT = Path("data/financial-refresh-status.json")
API = os.getenv("HISTORY_API", "https://ignited-minds.de/stockanalysis/api/history")
records = json.loads(DATA.read_text(encoding="utf-8"))
fallback = json.loads(FALLBACK.read_text(encoding="utf-8"))
record_keys = {(r["company"], r["theme"]) for r in records}
fallback_by_key = {(r["company"], r["theme"]): r for r in fallback}
# The website fallback is a curated subset of the expanded universe.
if len(record_keys) != len(records) or len(fallback_by_key) != len(fallback):
    raise SystemExit("Duplicate company/theme records: refusing overwrite")
if len(fallback) < 112 or not fallback_by_key.keys() <= record_keys:
    raise SystemExit("Fallback universe is incomplete or contains unknown company/theme records: refusing overwrite")
updated, errors = [], []
cached=[]
NIGHTLY=os.getenv('INCREMENTAL_REFRESH')=='true'
HISTORY_TTL_HOURS=float(os.getenv('HISTORY_TTL_HOURS','18'))
THEMES={t.strip() for t in os.getenv('REFRESH_THEMES','').split(',') if t.strip()}
RETRY_COMPANIES=set(json.loads(os.getenv('REFRESH_COMPANIES','[]') or '[]'))
selected=[company for company in records if (not THEMES or company.get('theme') in THEMES) and (not RETRY_COMPANIES or company.get('company') in RETRY_COMPANIES) and str(company.get('screener_url') or '').startswith('https://www.screener.in/company/')] # Exclude candidates with unverified source identity
if RETRY_COMPANIES and not RETRY_COMPANIES.issubset({company['company'] for company in selected}):raise SystemExit('Retry list contains unknown or out-of-theme companies')
print('Financial refresh scope:', ', '.join(sorted(THEMES)) if THEMES else 'all themes', '·',len(selected),'companies',flush=True)
TOKEN=os.getenv("GITHUB_TOKEN","")
REQUEST_ID=os.getenv("REQUEST_ID","")
ISSUE_NUMBER=None
EVENTS=[]
def github(method,path,data):
    raw=json.dumps(data).encode("utf-8")
    req=urllib.request.Request("https://api.github.com/repos/IgnitedMinds-Team/stockanalysis/"+path,data=raw,headers={"Authorization":"Bearer "+TOKEN,"Accept":"application/vnd.github+json","Content-Type":"application/json","User-Agent":"StockAnalysisRefresh"},method=method)
    with urllib.request.urlopen(req,timeout=15) as res:
        return json.load(res)
def progress(processed,name,phase='updated'):
    EVENTS.append({'company':name,'phase':phase})
    if ISSUE_NUMBER is None or (processed<len(selected) and processed%5!=0):return
    try:
        github("PATCH",f"issues/{ISSUE_NUMBER}",{"body":json.dumps({"request_id":REQUEST_ID,"processed":processed,"total":len(selected),"company":name,"updated":len(updated),"cached":len(cached),"failed":len(errors),"phase":phase,"events":EVENTS[-240:]})})
    except Exception as e:print("Progress issue update failed:",str(e)[:120],flush=True)
if TOKEN and REQUEST_ID:
    try:
        ISSUE_NUMBER=github("POST","issues",{"title":"Financial refresh "+REQUEST_ID,"body":json.dumps({"request_id":REQUEST_ID,"processed":0,"total":len(selected),"company":"","updated":0,"failed":0})})["number"]
    except Exception as e:print("Progress setup failed:",str(e)[:120],flush=True)

# These three values must come from Screener.in's displayed ratio table,
# not from arithmetic or the historical-data API. Custom ratios may require
# an authenticated Screener session to be present in the server-rendered HTML.
RATIO_LABELS = {
    "industry_pe": re.compile(r"^industry\\s*p\\s*/?\\s*e$", re.I),
    "debt_equity": re.compile(r"^debt\\s*(?:to|/)\\s*equity$", re.I),
    "peg": re.compile(r"^peg(?:\\s*ratio)?$", re.I),
}
RATIO_KEYS = tuple(RATIO_LABELS)
direct_counts = {key: 0 for key in RATIO_KEYS}
unavailable_ratios = []
def extract_screener_ratios(url):
    headers={"User-Agent":"Mozilla/5.0 (compatible; EquiSightResearch/1.0)", "Accept":"text/html"}
    cookie=os.getenv("SCREENER_SESSION_COOKIE","").strip()
    if cookie: headers["Cookie"]=cookie
    req=urllib.request.Request(url,headers=headers)
    with urllib.request.urlopen(req,timeout=25) as response:
        page=response.read().decode("utf-8","replace")
    # Screener renders company ratios as list items with a name and a number.
    # Do not infer these metrics from unrelated balance-sheet or peer figures.
    results={}
    for fragment in re.findall(r"<li\b[^>]*>(.*?)</li>",page,re.I|re.S):
        spans=[html.unescape(" ".join(re.sub(r"<[^>]*>"," ",x).split())) for x in re.findall(r"<span\b[^>]*>(.*?)</span>",fragment,re.I|re.S)]
        for key,label in RATIO_LABELS.items():
            for pos,text in enumerate(spans):
                if not label.fullmatch(text): continue
                for candidate in spans[pos+1:]:
                    candidate=candidate.replace("₹","").replace("%","").strip()
                    if re.fullmatch(r"[-+]?[\d,]+(?:\.\d+)?",candidate):
                        results[key]=float(candidate.replace(",",""))
                        break
                break
    return results

from concurrent.futures import ThreadPoolExecutor, as_completed

def fetch_company(company):
    if NIGHTLY and company.get('history_refreshed_at') and company.get('financial_source_current') is True and company.get('financial_basis')=='standalone':
        try:
            age=datetime.datetime.now(datetime.timezone.utc)-datetime.datetime.fromisoformat(company['history_refreshed_at'])
            if age.total_seconds()<HISTORY_TTL_HOURS*3600:return company,{},'cached'
        except (ValueError,TypeError):pass
    url=company.get('screener_url')
    if not url or not url.startswith('https://www.screener.in/company/'):
        return company,{},'No verified source URL'
    try:
        payload=json.dumps({'url':url}).encode('utf-8')
        req=urllib.request.Request(API,data=payload,headers={'Content-Type':'application/json','Accept':'application/json','User-Agent':'StockAnalysisResearchBot/1.0'},method='POST')
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=35) as response:
                    result = json.load(response)
                break
            except urllib.error.HTTPError as error:
                if error.code != 429 or attempt == 2:
                    raise
                retry_after = error.headers.get('Retry-After', '')
                delay = int(retry_after) if retry_after.isdigit() else 30 * (2 ** attempt)
                if delay > 180:
                    raise
                error.close()
                time.sleep(max(1, delay))
        fields=result.get('fields')
        if not isinstance(fields,dict):fields={}
        HISTORY_FIELDS={'company_about','sales','net_profit','eps','market_cap','pe','roe','roce','quarterly_sales','quarterly_net_profit','quarterly_opm','financing_margin','financing_margin_history','quarterly_financing_margin','margin_basis','opm','sales_history','profit_history','opm_history','eps_history','roce_history','roe_history','roe_history_basis','quarterly_sales_history','quarterly_profit_history','promoter_holding_history','fii_holding_history','dii_holding_history','public_holding_history','history_refreshed_at'}
        allowed={k:v for k,v in fields.items() if (k in company or k in HISTORY_FIELDS) and v is not None and k not in ('company','theme','ticker','source','as_of','screener_url',*RATIO_KEYS)}
        if not allowed:raise ValueError('No recognized nonempty metrics')
        if company.get('theme') in ('Electronics','Manufacturing PLI') and not all(isinstance(allowed.get(k),list) and len(allowed[k])>=1 for k in ('sales_history','profit_history','opm_history','eps_history')):
            raise ValueError('Financial source returned ratios but no usable annual history; not counted as a successful history refresh')
        source_url=result.get('source_url')
        basis=result.get('financial_basis')
        if basis not in ('standalone','consolidated') or not isinstance(source_url,str) or not re.fullmatch(r'https://www\.screener\.in/company/(?:id/[0-9]+|[A-Za-z0-9&%-]+)/(?:consolidated/)?',source_url):
            raise ValueError('Financial history response lacks verified reporting basis; deploy compatible history API first')
        if result.get('financial_source_current') is not True:
            raise ValueError('No current financial statement source')
        if re.sub(r'consolidated/$','',source_url)!=re.sub(r'consolidated/$','',url):
            raise ValueError('Financial history source identity changed')
        if (basis=='consolidated') != source_url.endswith('/consolidated/'):
            raise ValueError('Financial history source basis mismatch')
        allowed.update(financial_basis=basis,financial_source_url=source_url,financial_source_current=True)
        return company,allowed,''
    except urllib.error.HTTPError as exc:
        try:
            failure=json.loads(exc.read().decode('utf-8','replace'))
            detail=failure.get('detail') or failure.get('upstream_status') or failure.get('message') or ''
        except Exception:
            detail=''
        return company,{},('HTTP '+str(exc.code)+' '+str(detail))[:180]
    except Exception as exc:
        return company,{},str(exc)[:180]

print('SAFE_PROGRESS',0,len(selected),0,0,0,0,0,flush=True)
with ThreadPoolExecutor(max_workers=max(1,min(4,int(os.getenv('HISTORY_WORKERS','3'))))) as pool:
    futures={pool.submit(fetch_company,c):c for c in selected}
    for index,future in enumerate(as_completed(futures),1):
        company,allowed,error=future.result()
        if error=='cached':cached.append(company['company'])
        elif error:errors.append({'company':company['company'],'reason':error})
        else:
            allowed['history_refreshed_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
            other=fallback_by_key.get((company['company'],company['theme']))
            for target in (company,other):
                if target is None:continue
                if target.get('financial_basis')!=allowed['financial_basis'] or target.get('financial_source_url')!=allowed['financial_source_url']:
                    # Clear legacy financial fields on a basis change rather than mix old and new statements.
                    for key in list(target):
                        if key in {'sales','net_profit','eps','pe','roe','roce','opm','financing_margin','margin_basis','quarterly_sales','quarterly_net_profit','quarterly_opm','quarterly_financing_margin','sales_history','profit_history','eps_history','opm_history','financing_margin_history','roce_history','roe_history','roe_history_basis','quarterly_sales_history','quarterly_profit_history','industry_pe','debt_equity','peg','peg_reported_by_screener','premium_ratios_imported_at','premium_ratios_source','premium_financial_source_url'} or key.startswith('peg_') or key.endswith('_proof'):
                            target.pop(key,None)
                target.update(allowed)
            updated.append(company['company'])
        progress(index,company['company'],'failed' if error and error!='cached' else 'updated')
        reason=('rate_limited' if '429' in error else 'access_denied' if '403' in error else 'timeout' if 'timeout' in error.lower() else 'extraction_failed' if error and error!='cached' else '')
        print('PRIVATE_PROGRESS '+json.dumps({'company':company['company'],'status':'cached' if error=='cached' else 'failed' if error else 'success','metrics':sorted(allowed),'reason':reason},ensure_ascii=False),flush=True)
        print('SAFE_PROGRESS',index,len(selected),len(updated),0,len(errors),len(cached),0,flush=True)
        print('History',index,'/',len(selected),company['company'],flush=True)
if errors:
    from collections import Counter
    kinds=Counter(item['reason'] for item in errors)
    print('Financial history error summary:',json.dumps(kinds.most_common(8),ensure_ascii=False),flush=True)
if not updated and not cached and not RETRY_COMPANIES:
    raise SystemExit("No valid company refreshes; previous published data kept unchanged. See error summary above.")
if RETRY_COMPANIES and not updated and not cached:
    print('All retried history requests failed; saving error report so Premium extraction can still succeed.',flush=True)
# Write only after at least one valid update; failed entries preserve the previous financials.
DATA.write_text(json.dumps(records,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
FALLBACK.write_text(json.dumps(fallback,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
REPORT.parent.mkdir(exist_ok=True)
REPORT.write_text(json.dumps({"last_attempt_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"total":len(selected),"updated":len(updated),"cached":len(cached),"failed":len(errors),"failures":errors,"direct_screener_ratios_imported":direct_counts,"direct_screener_ratios_unavailable":unavailable_ratios},indent=2)+"\n",encoding="utf-8")
print(f"Refreshed {len(updated)}/{len(records)} companies; {len(errors)} unsuccessful.")
,'',source_url)!=re.sub(r'consolidated/
    except urllib.error.HTTPError as exc:
        try:
            failure=json.loads(exc.read().decode('utf-8','replace'))
            detail=failure.get('detail') or failure.get('upstream_status') or failure.get('message') or ''
        except Exception:
            detail=''
        return company,{},('HTTP '+str(exc.code)+' '+str(detail))[:180]
    except Exception as exc:
        return company,{},str(exc)[:180]

print('SAFE_PROGRESS',0,len(selected),0,0,0,0,0,flush=True)
with ThreadPoolExecutor(max_workers=max(1,min(4,int(os.getenv('HISTORY_WORKERS','3'))))) as pool:
    futures={pool.submit(fetch_company,c):c for c in selected}
    for index,future in enumerate(as_completed(futures),1):
        company,allowed,error=future.result()
        if error=='cached':cached.append(company['company'])
        elif error:errors.append({'company':company['company'],'reason':error})
        else:
            allowed['history_refreshed_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
            company.update(allowed)
            other=fallback_by_key.get((company['company'],company['theme']))
            if other is not None:other.update(allowed)
            updated.append(company['company'])
        progress(index,company['company'],'failed' if error and error!='cached' else 'updated')
        reason=('rate_limited' if '429' in error else 'access_denied' if '403' in error else 'timeout' if 'timeout' in error.lower() else 'extraction_failed' if error and error!='cached' else '')
        print('PRIVATE_PROGRESS '+json.dumps({'company':company['company'],'status':'cached' if error=='cached' else 'failed' if error else 'success','metrics':sorted(allowed),'reason':reason},ensure_ascii=False),flush=True)
        print('SAFE_PROGRESS',index,len(selected),len(updated),0,len(errors),len(cached),0,flush=True)
        print('History',index,'/',len(selected),company['company'],flush=True)
if errors:
    from collections import Counter
    kinds=Counter(item['reason'] for item in errors)
    print('Financial history error summary:',json.dumps(kinds.most_common(8),ensure_ascii=False),flush=True)
if not updated and not cached and not RETRY_COMPANIES:
    raise SystemExit("No valid company refreshes; previous published data kept unchanged. See error summary above.")
if RETRY_COMPANIES and not updated and not cached:
    print('All retried history requests failed; saving error report so Premium extraction can still succeed.',flush=True)
# Write only after at least one valid update; failed entries preserve the previous financials.
DATA.write_text(json.dumps(records,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
FALLBACK.write_text(json.dumps(fallback,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
REPORT.parent.mkdir(exist_ok=True)
REPORT.write_text(json.dumps({"last_attempt_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"total":len(selected),"updated":len(updated),"cached":len(cached),"failed":len(errors),"failures":errors,"direct_screener_ratios_imported":direct_counts,"direct_screener_ratios_unavailable":unavailable_ratios},indent=2)+"\n",encoding="utf-8")
print(f"Refreshed {len(updated)}/{len(records)} companies; {len(errors)} unsuccessful.")
,'',url):
            raise ValueError('Financial history source identity changed')
        if (basis=='consolidated') != source_url.endswith('/consolidated/'):
            raise ValueError('Financial history source basis mismatch')
        allowed.update(financial_basis=basis,financial_source_url=source_url,financial_source_current=True)
        return company,allowed,''
    except urllib.error.HTTPError as exc:
        try:
            failure=json.loads(exc.read().decode('utf-8','replace'))
            detail=failure.get('detail') or failure.get('upstream_status') or failure.get('message') or ''
        except Exception:
            detail=''
        return company,{},('HTTP '+str(exc.code)+' '+str(detail))[:180]
    except Exception as exc:
        return company,{},str(exc)[:180]

print('SAFE_PROGRESS',0,len(selected),0,0,0,0,0,flush=True)
with ThreadPoolExecutor(max_workers=max(1,min(4,int(os.getenv('HISTORY_WORKERS','3'))))) as pool:
    futures={pool.submit(fetch_company,c):c for c in selected}
    for index,future in enumerate(as_completed(futures),1):
        company,allowed,error=future.result()
        if error=='cached':cached.append(company['company'])
        elif error:errors.append({'company':company['company'],'reason':error})
        else:
            allowed['history_refreshed_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
            company.update(allowed)
            other=fallback_by_key.get((company['company'],company['theme']))
            if other is not None:other.update(allowed)
            updated.append(company['company'])
        progress(index,company['company'],'failed' if error and error!='cached' else 'updated')
        reason=('rate_limited' if '429' in error else 'access_denied' if '403' in error else 'timeout' if 'timeout' in error.lower() else 'extraction_failed' if error and error!='cached' else '')
        print('PRIVATE_PROGRESS '+json.dumps({'company':company['company'],'status':'cached' if error=='cached' else 'failed' if error else 'success','metrics':sorted(allowed),'reason':reason},ensure_ascii=False),flush=True)
        print('SAFE_PROGRESS',index,len(selected),len(updated),0,len(errors),len(cached),0,flush=True)
        print('History',index,'/',len(selected),company['company'],flush=True)
if errors:
    from collections import Counter
    kinds=Counter(item['reason'] for item in errors)
    print('Financial history error summary:',json.dumps(kinds.most_common(8),ensure_ascii=False),flush=True)
if not updated and not cached and not RETRY_COMPANIES:
    raise SystemExit("No valid company refreshes; previous published data kept unchanged. See error summary above.")
if RETRY_COMPANIES and not updated and not cached:
    print('All retried history requests failed; saving error report so Premium extraction can still succeed.',flush=True)
# Write only after at least one valid update; failed entries preserve the previous financials.
DATA.write_text(json.dumps(records,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
FALLBACK.write_text(json.dumps(fallback,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
REPORT.parent.mkdir(exist_ok=True)
REPORT.write_text(json.dumps({"last_attempt_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"total":len(selected),"updated":len(updated),"cached":len(cached),"failed":len(errors),"failures":errors,"direct_screener_ratios_imported":direct_counts,"direct_screener_ratios_unavailable":unavailable_ratios},indent=2)+"\n",encoding="utf-8")
print(f"Refreshed {len(updated)}/{len(records)} companies; {len(errors)} unsuccessful.")
