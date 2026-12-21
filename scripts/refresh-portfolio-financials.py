#!/usr/bin/env python3
"""Read private portfolio request, collect authenticated Screener financials."""
import asyncio, base64, copy, datetime, json, os, re, sys, urllib.request, urllib.error
from pathlib import Path
from playwright.async_api import async_playwright
from screener_ratio_parser import parse_ratio_rows
from historical_chart import collect_historical_pe, collect_alternative_medians, ChartAccessRestricted

request_id=os.environ["REQUEST_ID"]
if not re.fullmatch(r"[a-f0-9-]{36}",request_id): raise SystemExit("Invalid request ID")
if os.getenv("SCREENER_AUTOMATION_AUTHORIZED")!="true": raise SystemExit("Scraping not authorized")
try:
    state=json.loads(base64.b64decode(os.environ["SCREENER_PLAYWRIGHT_STATE_B64"],validate=True))
    assert isinstance(state["cookies"],list)
except Exception: raise SystemExit("Invalid authenticated browser state")
root=Path(sys.argv[1])
request=json.loads((root/"data/portfolio-requests"/(request_id+".json")).read_text())
companies=request["companies"]
if not isinstance(companies,list) or not 1<=len(companies)<=100: raise SystemExit("Invalid company scope")
pattern=re.compile(r"https://www\.screener\.in/company/(?:[A-Za-z0-9&%-]+|id/[0-9]+)/(?:consolidated/)?")
for c in companies:
    if not isinstance(c,dict) or not re.fullmatch(r"[A-Z0-9&-]{1,24}",c.get("ticker","")) or not pattern.fullmatch(c.get("url","")): raise SystemExit("Invalid company identity")
    if c.get("isin") and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]",c["isin"]): raise SystemExit("Invalid ISIN")
    slug=c["url"].split("/")[4]
    bse_code=c.get("bse_code")
    if bse_code is not None and (not isinstance(bse_code,str) or not re.fullmatch(r"[0-9]{6}",bse_code) or not c.get("isin") or slug!=bse_code): raise SystemExit("Invalid BSE company identity")
    if slug!="id" and slug.upper()!=c["ticker"].upper().replace("&","%26") and slug.upper()!=c["ticker"].upper() and slug!=bse_code: raise SystemExit("Company URL mismatch")
def stamp(): return datetime.datetime.now(datetime.timezone.utc).isoformat()

def recover_checkpoint():
    """Only reuse current, identity-matched evidence for the same private request."""
    path=root/"data/portfolio-partials"/(request_id+".json")
    try:
        snapshot=json.loads(path.read_text())
        if snapshot.get("request_id")!=request_id: return [None]*len(companies)
        by_identity={}
        for record in snapshot["records"]:
            if record.get("status") not in ("Available","Partial"): continue
            checked=datetime.datetime.fromisoformat(record["checked"])
            age=(datetime.datetime.now(datetime.timezone.utc)-checked).total_seconds()
            if not 0<=age<=86400:continue
            key=(record["ticker"],record.get("isin",""))
            if key in by_identity:continue
            by_identity[key]=record
        recovered=[]
        for c in companies:
            record=by_identity.get((c["ticker"],c.get("isin","")))
            base=re.sub(r"consolidated/$","",c["url"])
            if record and record.get("source") in (base,base+"consolidated/") and record.get("tables"):
                recovered.append(record)
            else:recovered.append(None)
        return recovered
    except (OSError,ValueError,TypeError,KeyError,AttributeError):return [None]*len(companies)

async def close_page(page):
    if page is not None:
        try:await asyncio.wait_for(page.close(),timeout=5)
        except Exception:pass

class ProgressQueue:
    """Coalesce snapshots so slow GitHub writes cannot block the core sweep."""
    def __init__(self):
        self.task=None
        self.last=0
        self.phase=None
    async def send(self,processed,available,failed,records=None,phase="core",research_processed=0,force=False):
        now=asyncio.get_running_loop().time()
        if self.task and not self.task.done():
            if not force:return
            await self.task
        if not force and self.phase==phase and now-self.last<30:return
        self.last=now
        self.phase=phase
        self.task=asyncio.create_task(asyncio.to_thread(publish_progress,processed,available,failed,copy.deepcopy(records),phase,research_processed))
        if force:await self.task

from portfolio_progress_transport import publish_portfolio_progress
def publish_progress(processed, available, failed, records=None, phase='core', research_processed=0):
    token=os.environ.get("PRIVATE_REPO_TOKEN")
    if not token:return
    publish_portfolio_progress(token,request_id,len(companies),processed,available,failed,records,phase,research_processed)
from financial_source_policy import financial_source_quality

async def main():
    # Retry only unsuccessful retrievals, not legitimately undisclosed ratios.
    # Stay within the workflow lifetime and respect provider access restrictions.
    loop=asyncio.get_running_loop()
    deadline=loop.time()+min(38*60,max(24*60,len(companies)*24))
    # Reserve optional research for after the complete core/retry sweep.
    max_attempts=3
    results=recover_checkpoint()
    pending=[i for i,r in enumerate(results) if not r or r["status"]!="Available" or r.get("financial_source_current") is not True]
    attempt=0
    stopped=False
    progress=ProgressQueue()
    recovered=sum(r is not None for r in results)
    await progress.send(recovered,recovered,0,results,phase="core",force=True)
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True,timeout=30000)
        context=await asyncio.wait_for(browser.new_context(storage_state=state),timeout=30)
        while pending and not stopped and loop.time()<deadline and attempt<max_attempts:
            retry=[]
            for idx in pending:
                if loop.time()>=deadline:
                    retry.append(idx)
                    continue
                c=companies[idx]
                # Coalesce private checkpoints; the core sweep does not wait on each write.
                record={"ticker":c["ticker"],"isin":c.get("isin",""),"checked":stamp(),"status":"Unavailable"}
                base=re.sub(r"consolidated/$","",c["url"])
                best=None
                permanent_missing=0
                for url in dict.fromkeys([base,base+"consolidated/"]):
                    if loop.time()>=deadline:break
                    page=None
                    rate_delay=0
                    try:
                        async with asyncio.timeout(max(0.1,min(55,deadline-loop.time()))):
                            page=await context.new_page()
                            response=await page.goto(url,wait_until="domcontentloaded",timeout=30000)
                            if response and response.status==429:
                                wait=response.headers.get("retry-after","")
                                delay=max(60,min(900,int(wait))) if wait.isdigit() else 120
                                rate_delay=delay
                                break
                            if response and response.status in (401,403):
                                stopped=True
                                break
                            if response and response.status in (404,410):
                                permanent_missing+=1
                                continue
                            if not response or response.status!=200:continue
                            if await page.locator('a[href*="/login/"]').count() and not await page.locator('a[href*="/logout/"]').count():
                                stopped=True
                                break
                            if not pattern.fullmatch(page.url):continue
                            expected=c["ticker"].upper().replace("&","%26")
                            actual=page.url.split("/")[4].upper()
                            if actual not in (expected,c["ticker"].upper()) and page.url.split("/")[4]!=c["url"].split("/")[4]:continue
                            await page.locator("#top-ratios li").first.wait_for(timeout=10000)
                            ratios=await page.locator("#top-ratios li").evaluate_all("""items=>items.map(li=>[li.querySelector('.name')?.textContent?.trim()||'',li.querySelector('.number')?.textContent?.trim()||'']).filter(x=>x[0]&&x[1])""")
                            tables=await page.evaluate("""()=>['quarters','profit-loss','balance-sheet','cash-flow','ratios','shareholding','peers'].flatMap(id=>{const t=document.querySelector('#'+id+' table');if(!t)return [];const rows=Array.from(t.rows,r=>Array.from(r.cells,c=>c.innerText.trim()));const prefix=(document.querySelector('#'+id)?.innerText||'').split(rows[0]?.join('\\t')||'\\u0000')[0];const scope=prefix.match(/\\b(Consolidated|Standalone)\\s+Figures\\b/i);const basis=scope?scope[1].toLowerCase():'unspecified';return rows.length>1?[{id,basis,headers:rows[0],rows:rows.slice(1)}]:[]})""")
                            about=await page.locator(".company-profile .about p").all_text_contents()
                            # Keep preview and expanded wiki text separate until the expanded content is loaded.
                            async def read_key_points():
                                return await page.evaluate(r"""()=>{
                                  const clean=s=>s.replace(/\[[0-9]+\]/g,'').trim();
                                  const heads=Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6,strong,b,p,div,span')).filter(e=>e.children.length===0&&/^key points$/i.test(e.textContent.trim()));
                                  const result=[];
                                  for(const h of heads){
                                    let node=h;
                                    for(let depth=0;node&&depth<6;depth++,node=node.parentElement){
                                      const raw=node.innerText||node.textContent||'';
                                      const match=raw.match(/(?:^|\n)\s*Key Points\s*\n([\s\S]+)/i);
                                      if(!match)continue;
                                      const value=clean(match[1].split(/\n\s*(?:Read More|Read Less|Market Cap|Current Price|Peer comparison|Website|About)\s*(?:\n|$)/i)[0]);
                                      if(value&&value.length<50000)result.push(value);
                                      if(node.querySelector('table,#top-ratios')||raw.length>50000)break;
                                    }
                                  }
                                  return [...new Set(result)].sort((a,b)=>b.length-a.length).slice(0,1);
                                }""")
                            key_points=await read_key_points()
                            preview_length=sum(map(len,key_points))
                            expansion={"previewChars":preview_length,"controlFound":False,"clicked":False,"expandedChars":0,"expandedDialog":False}
                            try:
                                # Choose the Read More control nearest the Key Points heading.
                                control=await page.evaluate(r"""()=>{
                                  const headings=Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6,strong,b,p,div,span')).filter(e=>!e.children.length&&/^key points$/i.test(e.textContent.trim()));
                                  for(const h of headings){
                                    let n=h.parentElement;
                                    for(let d=0;n&&d<7;d++,n=n.parentElement){
                                      const btn=Array.from(n.querySelectorAll('button,a,[role=button]')).find(e=>/^read more\s*$/i.test(e.textContent.trim())&&e.getClientRects().length);
                                      if(btn){btn.setAttribute('data-ppa-keypoints-expand','true');return true;}
                                    }
                                  }
                                  return false;
                                }""")
                                expansion["controlFound"]=bool(control)
                                if control and not stopped and loop.time()<deadline:
                                    await page.locator("[data-ppa-keypoints-expand=true]").click(timeout=5000)
                                    expansion["clicked"]=True
                                    # The expanded wiki can be a dialog with no repeated Key Points heading.
                                    # Only collect visible dialog bodies or a genuinely enlarged Key Points block.
                                    for _ in range(12):
                                        await page.wait_for_timeout(500)
                                        dialogs=await page.evaluate(r"""()=>{
                                          const nodes=Array.from(document.querySelectorAll('dialog,[role=dialog],.modal,.modal-content,.modal-body'));
                                          return [...new Set(nodes.filter(e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden').map(e=>(e.innerText||'').trim()).filter(t=>t.length>80&&t.length<50000))].sort((a,b)=>b.length-a.length).slice(0,1);
                                        }""")
                                        extra=await read_key_points()
                                        if dialogs and len(dialogs[0])>preview_length:
                                            key_points=dialogs
                                            expansion["expandedDialog"]=True
                                            break
                                        if extra and len(extra[0])>preview_length+40:
                                            key_points=extra
                                            break
                                    expansion["expandedChars"]=sum(map(len,key_points))
                            except Exception:
                                pass
                            fields, ratio_errors = parse_ratio_rows([{"label":k,"value":v} for k,v in ratios])
                            premium_ratios={"source":page.url,"checked":stamp(),"fields":fields,"status":"verified" if all(k in fields for k in ("peg","industry_pe","debt_equity")) else "missing_or_ambiguous_ratios"}
                            industry=await page.locator("#peers a[href^='/market/']").all_text_contents()
                            industry=[v.strip() for v in industry if 3<=len(v.strip())<=100]
                            candidate={"industry":industry[-1] if industry else None,"premium_ratios":premium_ratios,"ratios":ratios,"tables":tables,"source":page.url,"keyPoints":"\n".join(key_points)[:50000],"keyPointsDiagnostics":expansion}
                            if about:candidate["company_about"]=re.sub(r"https?://[^\s]+","", " ".join(" ".join(about).split())).strip()
                            has_annual=any(t["id"]=="profit-loss" and any(re.match(r"^Net Profit",r[0],re.I) for r in t["rows"] if r) for t in tables)
                            quality=financial_source_quality(tables)
                            standalone=not page.url.rstrip("/").endswith("/consolidated")
                            candidate["financial_basis"]="standalone" if standalone else "consolidated"
                            candidate["financial_source_current"]=bool(quality[1])
                            score=(*quality[:3],int(standalone),quality[3],int(has_annual),len(ratios)+len(tables))
                            if best is None or score>best[0]:best=(score,candidate,has_annual)
                            if stopped or (standalone and quality[0] and ratios):break
                    except Exception:
                        pass
                    finally:
                        await close_page(page)
                        if rate_delay>180:
                            stopped=True  # Provider-requested backoff exceeds this run; do not make further requests.
                        elif rate_delay:
                            await asyncio.sleep(min(rate_delay,max(0,deadline-loop.time())))
                if best:
                    record.update(best[1])
                    record["status"]="Available" if best[2] else "Partial"
                    record["company_page_status"]="available"
                else:
                    record["error"]="Financial source unavailable" if permanent_missing==2 else "Screener retrieval failed"
                    record["company_page_status"]="missing" if permanent_missing==2 else "unverified"
                previous=results[idx]
                def rank(r):
                    if not r:return (-1,-1,-1)
                    return (int(r.get("financial_source_current") is True),{"Unavailable":0,"Partial":1,"Available":2}.get(r["status"],0),int(r.get("financial_basis")=="standalone"))
                if previous is None or rank(record)>=rank(previous):
                    results[idx]=record
                if stopped:break
                if (record["status"]=="Unavailable" and permanent_missing<2) or record["status"]=="Partial" or record.get("financial_source_current") is False:retry.append(idx)
                available=sum(bool(r) and r["status"] in ("Available","Partial") for r in results)
                finalized=sum(r is not None for r in results)
                await progress.send(finalized,available,finalized-available,results,phase="core" if attempt==0 else "retry")
                await asyncio.sleep(2.5)
            pending=retry
            attempt+=1
            if pending and not stopped:
                await asyncio.sleep(min(120,5*2**min(attempt,5),max(0,deadline-loop.time())))
        finalized=sum(r is not None for r in results)
        available=sum(bool(r) and r["status"] in ("Available","Partial") for r in results)
        await progress.send(finalized,available,finalized-available,results,phase="core",force=True)
        # Phase 3: chart research is optional, uses only the chosen reporting basis,
        # and cannot overwrite core statements. No optional requests if core scope is incomplete.
        research_processed=0
        essential_complete=all(r and r["status"]=="Available" and r.get("financial_source_current") is True for r in results)
        if essential_complete and not stopped:
            research_deadline=loop.time()+min(8*60,max(0,deadline-loop.time()))
            for record in results:
                if loop.time()>=research_deadline:break
                page=None
                try:
                    async with asyncio.timeout(max(0.1,min(40,research_deadline-loop.time()))):
                        page=await context.new_page()
                        response=await page.goto(record["source"],wait_until="domcontentloaded",timeout=min(15000,max(1,int((research_deadline-loop.time())*1000))))
                        if response and response.status in (401,403,429):break
                        if not response or response.status!=200 or page.url!=record["source"]:continue
                        if await page.locator('a[href*="/login/"]').count() and not await page.locator('a[href*="/logout/"]').count():break
                        chart_deadline=min(research_deadline,loop.time()+20)
                        fields=await asyncio.wait_for(collect_historical_pe(page),timeout=max(0.1,chart_deadline-loop.time()))
                        record["premium_ratios"]["fields"].update(fields)
                        for metric in ("pb","ev_ebitda","ps"):
                            if loop.time()+3>=chart_deadline:break
                            try:
                                fields=await asyncio.wait_for(collect_alternative_medians(context,page.url,metric),timeout=max(0.1,chart_deadline-loop.time()))
                                record["premium_ratios"]["fields"].update(fields)
                            except ChartAccessRestricted:raise
                            except Exception:pass
                            await asyncio.sleep(2.5)
                except ChartAccessRestricted:
                    break
                except Exception:
                    pass
                finally:
                    await close_page(page)
                    research_processed+=1
                    await progress.send(len(companies),len(companies),0,results,phase="research",research_processed=research_processed)
        try:await asyncio.wait_for(browser.close(),timeout=10)
        except Exception:pass
    for idx,c in enumerate(companies):
        if results[idx] is None:results[idx]={"ticker":c["ticker"],"isin":c.get("isin",""),"checked":stamp(),"status":"Unavailable","error":"Provider access unavailable or retry window exhausted"}
    available=sum(r["status"] in ("Available","Partial") for r in results)
    out=root/"data/portfolio-results"/(request_id+".json")
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"request_id":request_id,"completed_at":stamp(),"total":len(companies),"records":results,"coverage":{"available":available,"unavailable":len(companies)-available,"current":sum(r.get("financial_source_current") is True for r in results),"research_processed":research_processed}},ensure_ascii=False))
    await progress.send(len(companies),available,len(companies)-available,results,phase="publishing",research_processed=research_processed,force=True)
if __name__ == '__main__':
    asyncio.run(main())
