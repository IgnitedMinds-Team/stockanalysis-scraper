"""Read-only authenticated validation using three public listed issuers.

Never log cookies, page contents, or private portfolio data.
"""
import asyncio
import base64
import json
import os
import re
from urllib.parse import urlsplit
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
                    # Inspect the chart endpoint using the page's actual company ID, not the peer warehouse ID.
                    ids = await page.locator("[data-company-id]").evaluate_all("els=>[...new Set(els.map(e=>e.getAttribute('data-company-id')))]")
                    ids = [x for x in ids if x and re.fullmatch(r"[0-9]+",x)]
                    if len(ids) == 1:
                        endpoint = f"https://www.screener.in/api/company/{ids[0]}/chart/"
                        chart = await context.request.get(endpoint, params={"q":"PE-EPS","days":"3652"}, headers={"Referer":page.url,"X-Requested-With":"XMLHttpRequest"}, timeout=20000)
                        if chart.status in (401,403,429):
                            raise SystemExit("Chart provider access restricted; validation stopped")
                        if chart.ok and urlsplit(chart.url).hostname == "www.screener.in":
                            payload = await chart.json()
                            datasets = payload.get("datasets", []) if isinstance(payload,dict) else []
                            # Output only schema and observation counts, never financial values.
                            for ds in datasets:
                                metric = str(ds.get("metric",""))
                                label = str(ds.get("label",""))
                                if re.fullmatch(r"[A-Za-z0-9 /_-]{1,60}",metric) and re.fullmatch(r"[A-Za-z0-9 /_.:-]{1,80}",label):
                                    print(symbol,"chart dataset",metric,label,"observations",len(ds.get("values",[])),flush=True)
                        else:
                            print(symbol,"chart response unavailable",chart.status,flush=True)
                    else:
                        print(symbol,"unambiguous chart company ID unavailable",flush=True)
                    found = [k for k in FIELDS if k in fields]
                    covered += len(found)
                    # Public logs report coverage only, not authenticated financial values.
                    print(symbol, "historical field coverage", ",".join(found) or "none", flush=True)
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
    if covered != len(SYMBOLS)*len(FIELDS):
        raise SystemExit("Full historical field coverage not established")

if __name__ == "__main__":
    asyncio.run(main())
