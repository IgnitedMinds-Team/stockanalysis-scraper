"""Read-only authenticated validation using three public listed issuers.

Never log cookies, page contents, or private portfolio data.
"""
import asyncio
import base64
import json
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from historical_chart import collect_historical_pe, ChartAccessRestricted
from urllib.parse import urlsplit, parse_qs
from playwright.async_api import async_playwright
from screener_ratio_parser import parse_ratio_rows

SYMBOLS = ("HINDCOPPER", "DIXON", "HDFCBANK")
FIELDS = ("median_pe_3y", "median_pe_5y", "median_pe_7y", "median_pe_10y")

async def main():
    if os.getenv("SCREENER_AUTOMATION_AUTHORIZED") != "true":
        raise SystemExit("Authenticated automation not authorized")
    try:
        state = json.loads(base64.b64decode(os.environ["SCREENER_PLAYWRIGHT_STATE_B64"], validate=True))
        assert isinstance(state["cookies"], list)
    except Exception:
        raise SystemExit("Authenticated state unavailable") from None
    covered = 0
    minimum_covered = set()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(storage_state=state)
        try:
            for symbol in SYMBOLS:
                page = await context.new_page()
                try:
                    url = f"https://www.screener.in/company/{symbol}/consolidated/"
                    response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    if response and response.status in (401, 403, 429):
                        raise SystemExit("Provider access restricted; validation stopped")
                    if not response or response.status != 200:
                        print(symbol, "source unavailable", flush=True)
                        continue
                    if urlsplit(page.url).hostname != "www.screener.in" or urlsplit(page.url).path.rstrip("/") != urlsplit(url).path.rstrip("/"):
                        print(symbol, "unexpected identity or reporting basis", flush=True)
                        continue
                    if await page.locator('a[href*="/login/"]').count() and not await page.locator('a[href*="/logout/"]').count():
                        raise SystemExit("Authentication unavailable")
                    await page.locator("#top-ratios li").first.wait_for(timeout=10000)
                    rows = await page.locator("#top-ratios li").evaluate_all("""items=>items.map(li=>({label:li.querySelector('.name')?.textContent?.trim()||'',value:li.querySelector('.number')?.textContent?.trim()||''}))""")
                    fields, _ = parse_ratio_rows(rows)
                    chart_fields=await collect_historical_pe(page)
                    print(symbol,"calculated historical periods",json.dumps({k:{"observations":v["observations"],"first_date":v["first_date"],"last_date":v["last_date"]} for k,v in chart_fields.items()}),flush=True)
                    # Inspect real alternative chart datasets, not just menu labels.
                    for name in ("Price to Book","EV / EBITDA","Market Cap / Sales"):
                        alternative=await context.new_page()
                        captured=[]
                        def capture(resp):
                            u=urlsplit(resp.url)
                            if u.hostname=="www.screener.in" and re.fullmatch(r"/api/company/[0-9]+/chart/",u.path) and resp.request.resource_type in ("xhr","fetch"):
                                captured.append(resp)
                        alternative.on("response",capture)
                        try:
                            ar=await alternative.goto(url,wait_until="domcontentloaded",timeout=30000)
                            if ar and ar.status in (401,403,429):raise ChartAccessRestricted()
                            if not ar or ar.status!=200 or alternative.url!=page.url:continue
                            if await alternative.locator('a[href*="/login/"]').count() and not await alternative.locator('a[href*="/logout/"]').count():raise ChartAccessRestricted()
                            await alternative.locator("#top-ratios li").first.wait_for(timeout=10000)
                            more=alternative.locator("button").filter(has_text=re.compile(r"^\s*More\s*$",re.I))
                            visible=[more.nth(i) for i in range(await more.count()) if await more.nth(i).is_visible()]
                            if len(visible)!=1:continue
                            await visible[0].click(timeout=5000)
                            choices=alternative.get_by_text(name,exact=True)
                            visible=[choices.nth(i) for i in range(await choices.count()) if await choices.nth(i).is_visible() and await choices.nth(i).evaluate("e=>!!e.closest('button,a,label,[role=button],[role=menuitem]')")]
                            print(symbol,name,"visible selectable controls",len(visible),flush=True)
                            if len(visible)!=1:continue
                            await visible[0].click(timeout=5000)
                            await alternative.wait_for_timeout(2000)
                            if any(x.status in (401,403,429) for x in captured):raise ChartAccessRestricted()
                            period=alternative.get_by_role("button",name="10Yr",exact=True)
                            if await period.count()!=1 or not await period.first.is_visible():continue
                            await period.first.click(timeout=5000)
                            await alternative.wait_for_timeout(2000)
                            if any(x.status in (401,403,429) for x in captured):raise ChartAccessRestricted()
                            for resp in captured:
                                if not resp.ok or parse_qs(urlsplit(resp.url).query).get("days")!=["3652"]:continue
                                try:payload=await resp.json()
                                except Exception:continue
                                datasets=payload.get("datasets",[]) if isinstance(payload,dict) else []
                                if not isinstance(datasets,list):continue
                                for ds in datasets:
                                    if not isinstance(ds,dict):continue
                                    metric,label=ds.get("metric",""),ds.get("label","")
                                    values=ds.get("values",[])
                                    if not isinstance(metric,str) or not isinstance(label,str) or not re.fullmatch(r"[A-Za-z0-9 /_.:-]{1,80}",metric) or not re.fullmatch(r"[A-Za-z0-9 /_.:-]{1,80}",label) or not isinstance(values,list):continue
                                    dated=sum(isinstance(v,list) and len(v)==2 and isinstance(v[0],str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}",v[0])) for v in values)
                                    positive=sum(isinstance(v,list) and len(v)==2 and type(v[1]) in (int,float) and v[1]>0 for v in values)
                                    print(symbol,name,"alternative dataset",json.dumps({"metric":metric,"label":label,"observations":len(values),"dated":dated,"positive":positive}),flush=True)
                        except ChartAccessRestricted:raise
                        except Exception:
                            print(symbol,name,"alternative retrieval unavailable",flush=True)
                        finally:
                            await alternative.close()
                        await asyncio.sleep(2.5)
                    fields.update(chart_fields)
                    found = [k for k in FIELDS if k in fields]
                    covered += len(found)
                    if all(k in chart_fields for k in ("median_pe_3y","median_pe_5y")):
                        minimum_covered.add(symbol)
                    # Public logs report coverage only, not authenticated financial values.
                    print(symbol, "historical field coverage", ",".join(found) or "none", flush=True)
                except ChartAccessRestricted:
                    raise SystemExit('Chart provider access restricted; validation stopped') from None
                except SystemExit:
                    raise
                except Exception:
                    print(symbol, "validation unavailable", flush=True)
                finally:
                    await page.close()
                await asyncio.sleep(3)
        finally:
            await browser.close()
    print("Historical fields verified:", covered, "of", len(SYMBOLS)*len(FIELDS), flush=True)
    print("Companies with verified 3-year and 5-year chart medians:",len(minimum_covered),"of",len(SYMBOLS),flush=True)
    if minimum_covered != set(SYMBOLS):
        raise SystemExit("Minimum historical chart coverage not established")
    if covered != len(SYMBOLS)*len(FIELDS):
        print("Partial optional long-history coverage; unavailable periods remain excluded",flush=True)

if __name__ == "__main__":
    asyncio.run(main())
