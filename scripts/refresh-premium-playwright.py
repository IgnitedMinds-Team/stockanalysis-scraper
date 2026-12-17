#!/usr/bin/env python3
"""Bounded concurrent authorized Premium extraction; preserve unverifiable values."""
import asyncio,base64,datetime,json,os,re,urllib.request
from pathlib import Path
from playwright.async_api import async_playwright
from screener_ratio_parser import parse_ratio_rows

if os.getenv('SCREENER_AUTOMATION_AUTHORIZED')!='true':
    raise SystemExit('Automated data retrieval is not authorized/configured')
state_b64=os.getenv('SCREENER_PLAYWRIGHT_STATE_B64','')
if not state_b64:raise SystemExit('Missing authenticated browser state')
try:
    state=json.loads(base64.b64decode(state_b64,validate=True))
    assert isinstance(state.get('cookies'),list)
except Exception:raise SystemExit('Invalid browser storage state')
FILES=[Path('data/investments-2026-10-16.json'),Path('original-screener-stocks.json')]
REPORT=Path('data/premium-ratio-refresh-status.json')
datasets=[json.loads(path.read_text()) for path in FILES]
# The investment dataset defines the refresh scope. The Screener snapshot can
# contain fewer companies and receives updates only for matching company/theme keys.
themes={v.strip() for v in os.getenv('REFRESH_THEMES','').split(',') if v.strip()}
retry_companies=set(json.loads(os.getenv('REFRESH_COMPANIES','[]') or '[]'))
rows=[r for r in datasets[0] if (not themes or r.get('theme') in themes) and (not retry_companies or r.get('company') in retry_companies) and str(r.get('screener_url') or '').startswith('https://www.screener.in/company/')]
if retry_companies and not retry_companies.issubset({row['company'] for row in rows}):raise SystemExit('Unknown or out-of-theme Premium retry companies')
nightly=os.getenv('INCREMENTAL_REFRESH')=='true'
ttl_hours=float(os.getenv('PREMIUM_TTL_HOURS','24'))
now=datetime.datetime.now(datetime.timezone.utc)
URL=re.compile(r'https://www\.screener\.in/company/(?:id/[0-9]+|(?:[A-Za-z0-9-]|&|%26)+)/(?:consolidated/)?')
def selected_source(row):
    url=row.get('financial_source_url') or ''
    original=row.get('screener_url') or ''
    if row.get('financial_basis') not in ('standalone','consolidated') or row.get('financial_source_current') is not True:
        return None
    if not URL.fullmatch(url) or not URL.fullmatch(original):return None
    if re.sub(r'consolidated/$','',url)!=re.sub(r'consolidated/$','',original):return None
    if (row['financial_basis']=='consolidated') != url.endswith('/consolidated/'):return None
    return url
def fresh(row):
    if not selected_source(row) or row.get('premium_financial_source_url')!=selected_source(row):return False
    if not nightly or not all(row.get(f) is not None for f in ('industry_pe','debt_equity','peg')) or row.get('peg_screener_label') not in ('PEG Ratio','PEG') or not row.get('peg_verified_url'):return False
    try:return (now-datetime.datetime.fromisoformat(row['premium_ratios_imported_at'])).total_seconds()<ttl_hours*3600
    except (KeyError,ValueError,TypeError):return False
pending=[r for r in rows if not fresh(r)]
print('Premium scope',len(rows),'scheduled',len(pending),'cached',len(rows)-len(pending),flush=True)
KEYS=('industry_pe','debt_equity','peg')
URL=re.compile(r'https://www\.screener\.in/company/(?:id/[0-9]+|(?:[A-Za-z0-9-]|&|%26)+)/(?:consolidated/)?')
TOKEN=os.getenv('GITHUB_TOKEN','')
REQUEST_ID=os.getenv('REQUEST_ID','')
updates={};errors=[];done=0
success_count=partial_count=failed_count=ratio_count=0
def progress(issue,processed,company):
    if not issue or not TOKEN:return
    headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/vnd.github+json','User-Agent':'EquiSightProgress'}
    uri='https://api.github.com/repos/IgnitedMinds-Team/stockanalysis/issues/'+str(issue)
    try:
        with urllib.request.urlopen(urllib.request.Request(uri,headers=headers),timeout=12) as response:original=json.load(response)
        body=json.loads(original.get('body') or '{}')
        body.update({'premium_processed':processed,'premium_total':len(rows),'premium_company':company,'premium_phase':'running' if processed<len(rows) else 'completed'})
        data=json.dumps({'body':json.dumps(body)}).encode()
        req=urllib.request.Request(uri,data=data,headers={**headers,'Content-Type':'application/json'},method='PATCH')
        with urllib.request.urlopen(req,timeout=12):pass
    except Exception as exc:print('Premium tracking unavailable:',str(exc)[:100],flush=True)
def find_issue():
    if not TOKEN or not REQUEST_ID:return None
    headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/vnd.github+json','User-Agent':'EquiSightProgress'}
    try:
        req=urllib.request.Request('https://api.github.com/repos/IgnitedMinds-Team/stockanalysis/issues?state=open&per_page=100',headers=headers)
        with urllib.request.urlopen(req,timeout=12) as resp:issues=json.load(resp)
        issue=next((i for i in issues if i.get('title')=='Financial refresh '+REQUEST_ID),None)
        return issue['number'] if issue else None
    except Exception:return None
async def main():
    global done
    issue=find_issue()
    print('SAFE_PROGRESS',len(rows)-len(pending),len(rows),0,0,0,len(rows)-len(pending),0,flush=True)
    sem=asyncio.Semaphore(max(1,min(2,int(os.getenv('PREMIUM_WORKERS','1')))))
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True)
        context=await browser.new_context(storage_state=state)
        rate_limited=asyncio.Event()
        async def skip_nonessential(route):
            if route.request.resource_type in ('image','font','media'):
                await route.abort()
            else:
                await route.continue_()
        await context.route('**/*',skip_nonessential)
        async def extract(record):
            global done,success_count,partial_count,failed_count,ratio_count
            nonlocal issue
            name=record.get('company','')
            async with sem:
                fields={};error='';extracted={}
                if rate_limited.is_set():error='Skipped after provider rate limit (HTTP 429)'
                elif not selected_source(record):error='Refresh financial history before importing same-basis premium ratios'
                else:
                    page=await context.new_page()
                    try:
                        source=selected_source(record)
                        response=await page.goto(source,wait_until='domcontentloaded',timeout=30000)
                        if response is not None and response.status==429:
                            rate_limited.set()
                            raise RuntimeError('HTTP 429: provider rate limit; stopping further browser requests')
                        if response is None or response.status!=200:raise RuntimeError('HTTP '+str(response.status if response else 'no response'))
                        if page.url!=source:raise RuntimeError('Financial source identity or reporting basis changed')
                        await page.locator('#top-ratios li').first.wait_for(timeout=10000)
                        if await page.locator('a[href*="/login/"]').count() and not await page.locator('a[href*="/logout/"]').count():
                            raise RuntimeError('Premium login expired')
                        # Capture each label from the *same* ratio row as its displayed value.
                        # Reject malformed and ambiguous pairs instead of searching random numbers.
                        ratio_rows=await page.locator('#top-ratios li').evaluate_all("""items => items.map(li => {
                          const direct = Array.from(li.querySelectorAll(':scope > span'));
                          const name = li.querySelector(':scope > span.name') || li.querySelector(':scope > .name') || direct[0];
                          const value = li.querySelector(':scope > span.number') || li.querySelector(':scope > .number') || direct[1];
                          return {label: name?.textContent?.trim() || '', value: value?.textContent?.trim() || ''};
                        })""")
                        extracted,parse_errors=parse_ratio_rows(ratio_rows)
                        for problem in parse_errors:
                            errors.append({'company':name, 'reason':str(problem)[:180]})
                        stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
                        for key,proof in extracted.items():
                            value=proof['value']
                            if key=='peg':
                                # Keep the actual Screener-reported value for auditing.
                                # A negative PEG is unscorable, never an automatic rejection.
                                fields['peg_reported_by_screener']=value
                                fields['peg']=value if value>=0 else None
                                fields['peg_screener_label']=proof['label']
                                fields['peg_screener_raw']=proof['raw']
                                fields['peg_verified_url']=page.url
                                fields['peg_verified_at']=stamp
                                fields['peg_verification_status']='Verified Screener.in displayed PEG' if value>=0 else 'Negative PEG explicitly displayed; excluded from valuation scoring'
                            else:
                                fields[key]=value
                                if key not in KEYS:
                                    fields[key+'_proof']={**proof,'source':page.url,'checked':stamp}
                        if 'peg' not in extracted:
                            # A successful authenticated page without PEG invalidates an old
                            # unverified PEG. Never retain a previously mistaken value.
                            fields['peg']=None
                            fields['peg_verification_status']='Screener.in PEG label/value not verified'
                            fields['peg_screener_label']=None
                            fields['peg_verified_url']=None
                            fields['peg_verified_at']=None
                        for key in KEYS:
                            if key not in extracted:fields[key]=None
                        fields['premium_financial_source_url']=source
                        if not extracted:error='No validated custom ratio fields'
                    except Exception as exc:error=str(exc)[:160]
                    finally:await page.close()
                if fields:updates[(name,record.get('theme'))]=fields
                if error:errors.append({'company':name,'reason':error})
                done+=1
                completed=len(rows)-len(pending)+done
                if completed==len(rows) or done%5==0:
                    if issue is None:issue=await asyncio.to_thread(find_issue)
                    await asyncio.to_thread(progress,issue,completed,name)
                verified=sum(k in extracted for k in KEYS)
                if verified==3:success_count+=1
                elif verified:partial_count+=1
                else:failed_count+=1
                ratio_count+=verified
                status='success' if verified==3 else ('partial' if verified else 'failed')
                reason=('rate_limited' if '429' in error else 'access_denied' if '403' in error else 'login_expired' if 'login expired' in error else 'timeout' if 'timeout' in error.lower() else 'extraction_failed' if error else 'missing_ratios' if verified<3 else '')
                print('PRIVATE_PROGRESS '+json.dumps({'company':name,'status':status,'metrics':sorted(extracted),'reason':reason},ensure_ascii=False),flush=True)
                print('SAFE_PROGRESS',completed,len(rows),success_count,partial_count,failed_count,len(rows)-len(pending),ratio_count,flush=True)
                print('Premium',completed,'/',len(rows),name,sorted(fields),error,flush=True)
                await asyncio.sleep(2.5)
        await asyncio.to_thread(progress,issue,len(rows)-len(pending),'Premium refresh started')
        await asyncio.gather(*(extract(r) for r in pending))
        await browser.close()
    stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
    for dataset in datasets:
        for record in dataset:
            key=(record.get('company'),record.get('theme'))
            if key in updates:
                record.update(updates[key])
                record['premium_ratios_source']='Authorized Screener.in Premium Playwright session'
                record['premium_ratios_imported_at']=stamp
    if updates:
        for path,dataset in zip(FILES,datasets):path.write_text(json.dumps(dataset,ensure_ascii=False,separators=(',',':')))
    REPORT.write_text(json.dumps({'timestamp':stamp,'checked':len(rows),'requested':len(pending),'cached':len(rows)-len(pending),
      'updated':len(updates),'metric_counts':{k:sum(values.get(k) is not None for values in updates.values()) for k in KEYS},
      'errors':errors,'engine':'playwright','rate_limited':any('429' in e['reason'] for e in errors),
      'status':'degraded' if pending and not updates and len(errors)==len(pending) else ('partial' if errors else 'completed')},indent=2)+'\n')
    print('Premium complete',len(updates),'updated; errors',len(errors),flush=True)
    if pending and not updates and len(errors)==len(pending):
        print('::warning::All Premium requests failed; preserving existing ratios and reporting degraded refresh status',flush=True)
asyncio.run(main())
,'',url)!=re.sub(r'consolidated/
    if not nightly or not all(row.get(f) is not None for f in ('industry_pe','debt_equity','peg')) or row.get('peg_screener_label') not in ('PEG Ratio','PEG') or not row.get('peg_verified_url'):return False
    try:return (now-datetime.datetime.fromisoformat(row['premium_ratios_imported_at'])).total_seconds()<ttl_hours*3600
    except (KeyError,ValueError,TypeError):return False
pending=[r for r in rows if not fresh(r)]
print('Premium scope',len(rows),'scheduled',len(pending),'cached',len(rows)-len(pending),flush=True)
KEYS=('industry_pe','debt_equity','peg')
URL=re.compile(r'https://www\.screener\.in/company/(?:id/[0-9]+|(?:[A-Za-z0-9-]|&|%26)+)/(?:consolidated/)?')
TOKEN=os.getenv('GITHUB_TOKEN','')
REQUEST_ID=os.getenv('REQUEST_ID','')
updates={};errors=[];done=0
success_count=partial_count=failed_count=ratio_count=0
def progress(issue,processed,company):
    if not issue or not TOKEN:return
    headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/vnd.github+json','User-Agent':'EquiSightProgress'}
    uri='https://api.github.com/repos/IgnitedMinds-Team/stockanalysis/issues/'+str(issue)
    try:
        with urllib.request.urlopen(urllib.request.Request(uri,headers=headers),timeout=12) as response:original=json.load(response)
        body=json.loads(original.get('body') or '{}')
        body.update({'premium_processed':processed,'premium_total':len(rows),'premium_company':company,'premium_phase':'running' if processed<len(rows) else 'completed'})
        data=json.dumps({'body':json.dumps(body)}).encode()
        req=urllib.request.Request(uri,data=data,headers={**headers,'Content-Type':'application/json'},method='PATCH')
        with urllib.request.urlopen(req,timeout=12):pass
    except Exception as exc:print('Premium tracking unavailable:',str(exc)[:100],flush=True)
def find_issue():
    if not TOKEN or not REQUEST_ID:return None
    headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/vnd.github+json','User-Agent':'EquiSightProgress'}
    try:
        req=urllib.request.Request('https://api.github.com/repos/IgnitedMinds-Team/stockanalysis/issues?state=open&per_page=100',headers=headers)
        with urllib.request.urlopen(req,timeout=12) as resp:issues=json.load(resp)
        issue=next((i for i in issues if i.get('title')=='Financial refresh '+REQUEST_ID),None)
        return issue['number'] if issue else None
    except Exception:return None
async def main():
    global done
    issue=find_issue()
    print('SAFE_PROGRESS',len(rows)-len(pending),len(rows),0,0,0,len(rows)-len(pending),0,flush=True)
    sem=asyncio.Semaphore(max(1,min(2,int(os.getenv('PREMIUM_WORKERS','1')))))
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True)
        context=await browser.new_context(storage_state=state)
        rate_limited=asyncio.Event()
        async def skip_nonessential(route):
            if route.request.resource_type in ('image','font','media'):
                await route.abort()
            else:
                await route.continue_()
        await context.route('**/*',skip_nonessential)
        async def extract(record):
            global done,success_count,partial_count,failed_count,ratio_count
            nonlocal issue
            name=record.get('company','')
            async with sem:
                fields={};error='';extracted={}
                if rate_limited.is_set():error='Skipped after provider rate limit (HTTP 429)'
                elif not URL.fullmatch(record.get('screener_url','')):error='Invalid company URL'
                else:
                    page=await context.new_page()
                    try:
                        response=await page.goto(record['screener_url'],wait_until='domcontentloaded',timeout=30000)
                        if response is not None and response.status==429:
                            rate_limited.set()
                            raise RuntimeError('HTTP 429: provider rate limit; stopping further browser requests')
                        if response is None or response.status!=200:raise RuntimeError('HTTP '+str(response.status if response else 'no response'))
                        await page.locator('#top-ratios li').first.wait_for(timeout=10000)
                        if await page.locator('a[href*="/login/"]').count() and not await page.locator('a[href*="/logout/"]').count():
                            raise RuntimeError('Premium login expired')
                        # Capture each label from the *same* ratio row as its displayed value.
                        # Reject malformed and ambiguous pairs instead of searching random numbers.
                        ratio_rows=await page.locator('#top-ratios li').evaluate_all("""items => items.map(li => {
                          const direct = Array.from(li.querySelectorAll(':scope > span'));
                          const name = li.querySelector(':scope > span.name') || li.querySelector(':scope > .name') || direct[0];
                          const value = li.querySelector(':scope > span.number') || li.querySelector(':scope > .number') || direct[1];
                          return {label: name?.textContent?.trim() || '', value: value?.textContent?.trim() || ''};
                        })""")
                        extracted,parse_errors=parse_ratio_rows(ratio_rows)
                        for problem in parse_errors:
                            errors.append({'company':name, 'reason':str(problem)[:180]})
                        stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
                        for key,proof in extracted.items():
                            value=proof['value']
                            if key=='peg':
                                # Keep the actual Screener-reported value for auditing.
                                # A negative PEG is unscorable, never an automatic rejection.
                                fields['peg_reported_by_screener']=value
                                fields['peg']=value if value>=0 else None
                                fields['peg_screener_label']=proof['label']
                                fields['peg_screener_raw']=proof['raw']
                                fields['peg_verified_url']=page.url
                                fields['peg_verified_at']=stamp
                                fields['peg_verification_status']='Verified Screener.in displayed PEG' if value>=0 else 'Negative PEG explicitly displayed; excluded from valuation scoring'
                            else:
                                fields[key]=value
                                if key not in KEYS:
                                    fields[key+'_proof']={**proof,'source':page.url,'checked':stamp}
                        if 'peg' not in extracted:
                            # A successful authenticated page without PEG invalidates an old
                            # unverified PEG. Never retain a previously mistaken value.
                            fields['peg']=None
                            fields['peg_verification_status']='Screener.in PEG label/value not verified'
                            fields['peg_screener_label']=None
                            fields['peg_verified_url']=None
                            fields['peg_verified_at']=None
                        if not extracted:error='No validated custom ratio fields'
                    except Exception as exc:error=str(exc)[:160]
                    finally:await page.close()
                if fields:updates[(name,record.get('theme'))]=fields
                if error:errors.append({'company':name,'reason':error})
                done+=1
                completed=len(rows)-len(pending)+done
                if completed==len(rows) or done%5==0:
                    if issue is None:issue=await asyncio.to_thread(find_issue)
                    await asyncio.to_thread(progress,issue,completed,name)
                verified=sum(k in extracted for k in KEYS)
                if verified==3:success_count+=1
                elif verified:partial_count+=1
                else:failed_count+=1
                ratio_count+=verified
                status='success' if verified==3 else ('partial' if verified else 'failed')
                reason=('rate_limited' if '429' in error else 'access_denied' if '403' in error else 'login_expired' if 'login expired' in error else 'timeout' if 'timeout' in error.lower() else 'extraction_failed' if error else 'missing_ratios' if verified<3 else '')
                print('PRIVATE_PROGRESS '+json.dumps({'company':name,'status':status,'metrics':sorted(extracted),'reason':reason},ensure_ascii=False),flush=True)
                print('SAFE_PROGRESS',completed,len(rows),success_count,partial_count,failed_count,len(rows)-len(pending),ratio_count,flush=True)
                print('Premium',completed,'/',len(rows),name,sorted(fields),error,flush=True)
                await asyncio.sleep(2.5)
        await asyncio.to_thread(progress,issue,len(rows)-len(pending),'Premium refresh started')
        await asyncio.gather(*(extract(r) for r in pending))
        await browser.close()
    stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
    for dataset in datasets:
        for record in dataset:
            key=(record.get('company'),record.get('theme'))
            if key in updates:
                record.update(updates[key])
                record['premium_ratios_source']='Authorized Screener.in Premium Playwright session'
                record['premium_ratios_imported_at']=stamp
    if updates:
        for path,dataset in zip(FILES,datasets):path.write_text(json.dumps(dataset,ensure_ascii=False,separators=(',',':')))
    REPORT.write_text(json.dumps({'timestamp':stamp,'checked':len(rows),'requested':len(pending),'cached':len(rows)-len(pending),
      'updated':len(updates),'metric_counts':{k:sum(values.get(k) is not None for values in updates.values()) for k in KEYS},
      'errors':errors,'engine':'playwright','rate_limited':any('429' in e['reason'] for e in errors),
      'status':'degraded' if pending and not updates and len(errors)==len(pending) else ('partial' if errors else 'completed')},indent=2)+'\n')
    print('Premium complete',len(updates),'updated; errors',len(errors),flush=True)
    if pending and not updates and len(errors)==len(pending):
        print('::warning::All Premium requests failed; preserving existing ratios and reporting degraded refresh status',flush=True)
asyncio.run(main())
,'',original):return None
    if (row['financial_basis']=='consolidated') != url.endswith('/consolidated/'):return None
    return url
def fresh(row):
    if not selected_source(row) or row.get('premium_financial_source_url')!=selected_source(row):return False
    if not nightly or not all(row.get(f) is not None for f in ('industry_pe','debt_equity','peg')) or row.get('peg_screener_label') not in ('PEG Ratio','PEG') or not row.get('peg_verified_url'):return False
    try:return (now-datetime.datetime.fromisoformat(row['premium_ratios_imported_at'])).total_seconds()<ttl_hours*3600
    except (KeyError,ValueError,TypeError):return False
pending=[r for r in rows if not fresh(r)]
print('Premium scope',len(rows),'scheduled',len(pending),'cached',len(rows)-len(pending),flush=True)
KEYS=('industry_pe','debt_equity','peg')
URL=re.compile(r'https://www\.screener\.in/company/(?:id/[0-9]+|(?:[A-Za-z0-9-]|&|%26)+)/(?:consolidated/)?')
TOKEN=os.getenv('GITHUB_TOKEN','')
REQUEST_ID=os.getenv('REQUEST_ID','')
updates={};errors=[];done=0
success_count=partial_count=failed_count=ratio_count=0
def progress(issue,processed,company):
    if not issue or not TOKEN:return
    headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/vnd.github+json','User-Agent':'EquiSightProgress'}
    uri='https://api.github.com/repos/IgnitedMinds-Team/stockanalysis/issues/'+str(issue)
    try:
        with urllib.request.urlopen(urllib.request.Request(uri,headers=headers),timeout=12) as response:original=json.load(response)
        body=json.loads(original.get('body') or '{}')
        body.update({'premium_processed':processed,'premium_total':len(rows),'premium_company':company,'premium_phase':'running' if processed<len(rows) else 'completed'})
        data=json.dumps({'body':json.dumps(body)}).encode()
        req=urllib.request.Request(uri,data=data,headers={**headers,'Content-Type':'application/json'},method='PATCH')
        with urllib.request.urlopen(req,timeout=12):pass
    except Exception as exc:print('Premium tracking unavailable:',str(exc)[:100],flush=True)
def find_issue():
    if not TOKEN or not REQUEST_ID:return None
    headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/vnd.github+json','User-Agent':'EquiSightProgress'}
    try:
        req=urllib.request.Request('https://api.github.com/repos/IgnitedMinds-Team/stockanalysis/issues?state=open&per_page=100',headers=headers)
        with urllib.request.urlopen(req,timeout=12) as resp:issues=json.load(resp)
        issue=next((i for i in issues if i.get('title')=='Financial refresh '+REQUEST_ID),None)
        return issue['number'] if issue else None
    except Exception:return None
async def main():
    global done
    issue=find_issue()
    print('SAFE_PROGRESS',len(rows)-len(pending),len(rows),0,0,0,len(rows)-len(pending),0,flush=True)
    sem=asyncio.Semaphore(max(1,min(2,int(os.getenv('PREMIUM_WORKERS','1')))))
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True)
        context=await browser.new_context(storage_state=state)
        rate_limited=asyncio.Event()
        async def skip_nonessential(route):
            if route.request.resource_type in ('image','font','media'):
                await route.abort()
            else:
                await route.continue_()
        await context.route('**/*',skip_nonessential)
        async def extract(record):
            global done,success_count,partial_count,failed_count,ratio_count
            nonlocal issue
            name=record.get('company','')
            async with sem:
                fields={};error='';extracted={}
                if rate_limited.is_set():error='Skipped after provider rate limit (HTTP 429)'
                elif not URL.fullmatch(record.get('screener_url','')):error='Invalid company URL'
                else:
                    page=await context.new_page()
                    try:
                        response=await page.goto(record['screener_url'],wait_until='domcontentloaded',timeout=30000)
                        if response is not None and response.status==429:
                            rate_limited.set()
                            raise RuntimeError('HTTP 429: provider rate limit; stopping further browser requests')
                        if response is None or response.status!=200:raise RuntimeError('HTTP '+str(response.status if response else 'no response'))
                        await page.locator('#top-ratios li').first.wait_for(timeout=10000)
                        if await page.locator('a[href*="/login/"]').count() and not await page.locator('a[href*="/logout/"]').count():
                            raise RuntimeError('Premium login expired')
                        # Capture each label from the *same* ratio row as its displayed value.
                        # Reject malformed and ambiguous pairs instead of searching random numbers.
                        ratio_rows=await page.locator('#top-ratios li').evaluate_all("""items => items.map(li => {
                          const direct = Array.from(li.querySelectorAll(':scope > span'));
                          const name = li.querySelector(':scope > span.name') || li.querySelector(':scope > .name') || direct[0];
                          const value = li.querySelector(':scope > span.number') || li.querySelector(':scope > .number') || direct[1];
                          return {label: name?.textContent?.trim() || '', value: value?.textContent?.trim() || ''};
                        })""")
                        extracted,parse_errors=parse_ratio_rows(ratio_rows)
                        for problem in parse_errors:
                            errors.append({'company':name, 'reason':str(problem)[:180]})
                        stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
                        for key,proof in extracted.items():
                            value=proof['value']
                            if key=='peg':
                                # Keep the actual Screener-reported value for auditing.
                                # A negative PEG is unscorable, never an automatic rejection.
                                fields['peg_reported_by_screener']=value
                                fields['peg']=value if value>=0 else None
                                fields['peg_screener_label']=proof['label']
                                fields['peg_screener_raw']=proof['raw']
                                fields['peg_verified_url']=page.url
                                fields['peg_verified_at']=stamp
                                fields['peg_verification_status']='Verified Screener.in displayed PEG' if value>=0 else 'Negative PEG explicitly displayed; excluded from valuation scoring'
                            else:
                                fields[key]=value
                                if key not in KEYS:
                                    fields[key+'_proof']={**proof,'source':page.url,'checked':stamp}
                        if 'peg' not in extracted:
                            # A successful authenticated page without PEG invalidates an old
                            # unverified PEG. Never retain a previously mistaken value.
                            fields['peg']=None
                            fields['peg_verification_status']='Screener.in PEG label/value not verified'
                            fields['peg_screener_label']=None
                            fields['peg_verified_url']=None
                            fields['peg_verified_at']=None
                        if not extracted:error='No validated custom ratio fields'
                    except Exception as exc:error=str(exc)[:160]
                    finally:await page.close()
                if fields:updates[(name,record.get('theme'))]=fields
                if error:errors.append({'company':name,'reason':error})
                done+=1
                completed=len(rows)-len(pending)+done
                if completed==len(rows) or done%5==0:
                    if issue is None:issue=await asyncio.to_thread(find_issue)
                    await asyncio.to_thread(progress,issue,completed,name)
                verified=sum(k in extracted for k in KEYS)
                if verified==3:success_count+=1
                elif verified:partial_count+=1
                else:failed_count+=1
                ratio_count+=verified
                status='success' if verified==3 else ('partial' if verified else 'failed')
                reason=('rate_limited' if '429' in error else 'access_denied' if '403' in error else 'login_expired' if 'login expired' in error else 'timeout' if 'timeout' in error.lower() else 'extraction_failed' if error else 'missing_ratios' if verified<3 else '')
                print('PRIVATE_PROGRESS '+json.dumps({'company':name,'status':status,'metrics':sorted(extracted),'reason':reason},ensure_ascii=False),flush=True)
                print('SAFE_PROGRESS',completed,len(rows),success_count,partial_count,failed_count,len(rows)-len(pending),ratio_count,flush=True)
                print('Premium',completed,'/',len(rows),name,sorted(fields),error,flush=True)
                await asyncio.sleep(2.5)
        await asyncio.to_thread(progress,issue,len(rows)-len(pending),'Premium refresh started')
        await asyncio.gather(*(extract(r) for r in pending))
        await browser.close()
    stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
    for dataset in datasets:
        for record in dataset:
            key=(record.get('company'),record.get('theme'))
            if key in updates:
                record.update(updates[key])
                record['premium_ratios_source']='Authorized Screener.in Premium Playwright session'
                record['premium_ratios_imported_at']=stamp
    if updates:
        for path,dataset in zip(FILES,datasets):path.write_text(json.dumps(dataset,ensure_ascii=False,separators=(',',':')))
    REPORT.write_text(json.dumps({'timestamp':stamp,'checked':len(rows),'requested':len(pending),'cached':len(rows)-len(pending),
      'updated':len(updates),'metric_counts':{k:sum(values.get(k) is not None for values in updates.values()) for k in KEYS},
      'errors':errors,'engine':'playwright','rate_limited':any('429' in e['reason'] for e in errors),
      'status':'degraded' if pending and not updates and len(errors)==len(pending) else ('partial' if errors else 'completed')},indent=2)+'\n')
    print('Premium complete',len(updates),'updated; errors',len(errors),flush=True)
    if pending and not updates and len(errors)==len(pending):
        print('::warning::All Premium requests failed; preserving existing ratios and reporting degraded refresh status',flush=True)
asyncio.run(main())
