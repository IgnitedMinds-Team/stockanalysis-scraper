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
                    # Inspect the actual alternative chart menu without logging financial values.
                    # Earlier live logs confirmed the More button alongside Price and PE Ratio.
                    # Scope lookup to the chart controls and account for hidden duplicate buttons.
                    more=page.locator("button").filter(has_text=re.compile(r"^\s*More\s*$",re.I))
                    visible_more=[more.nth(i) for i in range(await more.count()) if await more.nth(i).is_visible()]
                    print(symbol,"More chart button counts",await more.count(),len(visible_more),flush=True)
                    if len(visible_more)==1:
                        await visible_more[0].click(timeout=5000)
                        await page.wait_for_timeout(500)
                        choices=await page.evaluate(r"""()=>{
                            const allowed=/^(?:price\s*(?:to|\/|-)\s*book(?:\s*(?:value|ratio))?|p\s*\/?\s*b(?:\s+ratio)?|book value|enterprise value|ev\s*\/\s*ebitda|market cap\s*(?:to|\/|-)\s*sales|price\s*(?:to|\/|-)\s*sales|p\s*\/\s*s|sales|ev\s*(?:to|\/|-)\s*ebitda|ev\s*\/\s*ebit(?:da)?|market cap|ebitda|price to book value|price to sales ratio|market cap to sales ratio|ev\/ebitda ratio|ev\/ebit ratio|ev\/sales|price to book ratio)$/i;
                            return [...new Set(Array.from(document.querySelectorAll('button,a,label,li,option,[role=menuitem],[role=option]')).filter(e=>e.getClientRects().length).map(e=>(e.innerText||e.textContent||'').trim()).filter(t=>allowed.test(t)))].slice(0,30);
                        }""")
                        print(symbol,"alternative valuation chart controls",json.dumps(choices),flush=True)
                    else:
                        print(symbol,"alternative valuation menu unavailable or ambiguous",flush=True)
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
