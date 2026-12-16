#!/usr/bin/env python3
"""Read private portfolio request, collect authenticated Screener financials."""
import asyncio, base64, datetime, json, os, re, sys, urllib.request, urllib.error
from pathlib import Path
from playwright.async_api import async_playwright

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
def publish_progress(processed, available, failed):
    token=os.environ.get("PRIVATE_REPO_TOKEN")
    if not token:return
    url="https://api.github.com/repos/IgnitedMinds-Team/stockanalysis/contents/data/portfolio-progress/"+request_id+".json"
    headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","User-Agent":"EquiSightPortfolioProgress","Content-Type":"application/json"}
    try:
        try:
            with urllib.request.urlopen(urllib.request.Request(url+"?ref=portfolio-runtime-data",headers=headers),timeout=15) as response: sha=json.load(response)["sha"]
        except urllib.error.HTTPError as e:
            if e.code!=404:raise
            sha=None
        payload={"request_id":request_id,"processed":processed,"total":len(companies),"available":available,"failed":failed,"updated_at":stamp()}
        body={"message":"Portfolio refresh progress","branch":"portfolio-runtime-data","content":base64.b64encode(json.dumps(payload).encode()).decode()}
        if sha:body["sha"]=sha
        with urllib.request.urlopen(urllib.request.Request(url,data=json.dumps(body).encode(),headers=headers,method="PUT"),timeout=15):pass
    except Exception:print("Private progress update unavailable",flush=True)
async def main():
    # Retry only unsuccessful retrievals, not legitimately undisclosed ratios.
    # Stay within the workflow lifetime and respect provider access restrictions.
    loop=asyncio.get_running_loop()
    deadline=loop.time()+155*60
    results=[None]*len(companies)
    pending=list(range(len(companies)))
    attempt=0
    stopped=False
    await asyncio.to_thread(publish_progress,0,0,0)
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True)
        context=await browser.new_context(storage_state=state)
        while pending and not stopped and loop.time()<deadline:
            retry=[]
            for idx in pending:
                if loop.time()>=deadline:
                    retry.append(idx)
                    continue
                c=companies[idx]
                record={"ticker":c["ticker"],"isin":c.get("isin",""),"checked":stamp(),"status":"Unavailable"}
                base=re.sub(r"consolidated/$","",c["url"])
                best=None
                permanent_missing=0
                for url in dict.fromkeys([base+"consolidated/",base]):
                    page=await context.new_page()
                    try:
                        response=await page.goto(url,wait_until="domcontentloaded",timeout=30000)
                        if response and response.status==429:
                            wait=response.headers.get("retry-after","")
                            delay=max(60,min(900,int(wait))) if wait.isdigit() else 120
                            await asyncio.sleep(min(delay,max(0,deadline-loop.time())))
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
                        tables=await page.evaluate("""()=>['quarters','profit-loss','balance-sheet','cash-flow','ratios','shareholding','peers'].flatMap(id=>{const t=document.querySelector('#'+id+' table');if(!t)return [];const rows=Array.from(t.rows,r=>Array.from(r.cells,c=>c.innerText.trim()));return rows.length>1?[{id,headers:rows[0],rows:rows.slice(1)}]:[]})""")
                        about=await page.locator(".company-profile .about p").all_text_contents()
                        # Expand the company profile only; never click unrelated page controls.
                        key_points=await page.locator(".company-profile .key-points").all_inner_texts()
                        try:
                            more=page.locator(".company-profile").get_by_text(re.compile(r"^\\s*read more\\s*$",re.I)).first
                            if await more.count() and await more.is_visible():
                                await more.click(timeout=3000)
                                expanded=page.locator(".modal.show .key-points, [role='dialog'] .key-points, #company-info .key-points, .company-profile .key-points")
                                try:
                                    await expanded.first.wait_for(state="visible",timeout=5000)
                                except Exception:
                                    pass
                                extra=await expanded.all_inner_texts()
                                key_points=list(dict.fromkeys([*key_points,*extra]))
                        except Exception:
                            pass
                        candidate={"ratios":ratios,"tables":tables,"source":page.url,"keyPoints":"\n".join(key_points)[:50000]}
                        if about:candidate["company_about"]=re.sub(r"https?://[^\s]+","", " ".join(" ".join(about).split())).strip()
                        has_annual=any(t["id"]=="profit-loss" and any(re.match(r"^Net Profit",r[0],re.I) for r in t["rows"] if r) for t in tables)
                        score=(100 if has_annual else 0)+len(ratios)+len(tables)
                        if best is None or score>best[0]:best=(score,candidate,has_annual)
                        if has_annual and ratios:break
                    except Exception:
                        pass
                    finally:
                        await page.close()
                if best:
                    record.update(best[1])
                    record["status"]="Available" if best[2] else "Partial"
                else:
                    record["error"]="Financial source unavailable" if permanent_missing==2 else "Screener retrieval failed"
                previous=results[idx]
                if previous is None or record["status"]=="Available" or (record["status"]=="Partial" and previous["status"]=="Unavailable"):
                    results[idx]=record
                if stopped:break
                if record["status"]=="Unavailable" and permanent_missing<2:retry.append(idx)
                available=sum(bool(r) and r["status"] in ("Available","Partial") for r in results)
                finalized=sum(r is not None and (r["status"]!="Unavailable" or r.get("error")=="Financial source unavailable") for r in results)
                await asyncio.to_thread(publish_progress,finalized,available,finalized-available)
                await asyncio.sleep(2.5)
            pending=retry
            attempt+=1
            if pending and not stopped:
                await asyncio.sleep(min(120,5*2**min(attempt,5),max(0,deadline-loop.time())))
        await browser.close()
    for idx,c in enumerate(companies):
        if results[idx] is None:results[idx]={"ticker":c["ticker"],"isin":c.get("isin",""),"checked":stamp(),"status":"Unavailable","error":"Provider access unavailable or retry window exhausted"}
    available=sum(r["status"] in ("Available","Partial") for r in results)
    await asyncio.to_thread(publish_progress,len(companies),available,len(companies)-available)
    out=root/"data/portfolio-results"/(request_id+".json")
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"request_id":request_id,"completed_at":stamp(),"total":len(companies),"records":results},ensure_ascii=False))
asyncio.run(main())
