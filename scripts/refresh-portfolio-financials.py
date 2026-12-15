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
    if slug!="id" and slug.upper()!=c["ticker"].upper().replace("&","%26") and slug.upper()!=c["ticker"].upper(): raise SystemExit("Company URL mismatch")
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
    results=[]; stopped=False
    await asyncio.to_thread(publish_progress,0,0,0)
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True)
        context=await browser.new_context(storage_state=state)
        for i,c in enumerate(companies,1):
            record={"ticker":c["ticker"],"isin":c.get("isin",""),"checked":stamp(),"status":"Unavailable"}
            if stopped: record["error"]="Provider rate limit or expired session"
            else:
                page=await context.new_page()
                try:
                    base=re.sub(r"consolidated/$","",c["url"])
                    best=None
                    for url in dict.fromkeys([base+"consolidated/",base]):
                        response=await page.goto(url,wait_until="domcontentloaded",timeout=30000)
                        if response and response.status==429: stopped=True; raise RuntimeError("Rate limited")
                        if not response or response.status!=200: continue
                        if await page.locator('a[href*="/login/"]').count() and not await page.locator('a[href*="/logout/"]').count(): stopped=True; raise RuntimeError("Login expired")
                        if not pattern.fullmatch(page.url): continue
                        await page.locator("#top-ratios li").first.wait_for(timeout=10000)
                        ratios=await page.locator("#top-ratios li").evaluate_all("""items=>items.map(li=>[li.querySelector('.name')?.textContent?.trim()||'',li.querySelector('.number')?.textContent?.trim()||'']).filter(x=>x[0]&&x[1])""")
                        tables=await page.evaluate("""()=>['quarters','profit-loss','balance-sheet','cash-flow','ratios','shareholding','peers'].flatMap(id=>{const t=document.querySelector('#'+id+' table');if(!t)return [];const rows=Array.from(t.rows,r=>Array.from(r.cells,c=>c.innerText.trim()));return rows.length>1?[{id,headers:rows[0],rows:rows.slice(1)}]:[]})""")
                        about=await page.locator(".company-profile .about p").all_text_contents()
                        candidate={"ratios":ratios,"tables":tables,"source":page.url}
                        if about:
                            candidate["company_about"]=re.sub(r"https?://[^\s]+","", " ".join(" ".join(about).split())).strip()
                        has_annual=any(t["id"]=="profit-loss" and any(re.match(r"^Net Profit",r[0],re.I) for r in t["rows"] if r) for t in tables)
                        score=(100 if has_annual else 0)+len(ratios)+len(tables)
                        if best is None or score>best[0]: best=(score,candidate,has_annual)
                        if has_annual and ratios: break
                    if best:
                        record.update(best[1]);record["status"]="Available" if best[2] else "Partial"
                    else: record["error"]="No recognized financial data"
                except Exception:
                    record["error"]="Screener retrieval failed"
                finally: await page.close()
            results.append(record)
            print(f"Portfolio financial progress {i}/{len(companies)}: {record['status']}",flush=True)
            available=sum(r["status"] in ("Available","Partial") for r in results)
            await asyncio.to_thread(publish_progress,i,available,i-available)
            if not stopped: await asyncio.sleep(2.5)
        await browser.close()
    out=root/"data/portfolio-results"/(request_id+".json")
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"request_id":request_id,"completed_at":stamp(),"total":len(companies),"records":results},ensure_ascii=False))
asyncio.run(main())
