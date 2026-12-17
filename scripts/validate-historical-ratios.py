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
from historical_chart import collect_historical_pe, collect_alternative_medians, ChartAccessRestricted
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
    alternative_covered = set()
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
                    for metric in ("pb","ev_ebitda","ps"):
                        try:
                            alt=await collect_alternative_medians(context,page.url,metric)
                            print(symbol,metric,"shared collector medians",json.dumps({k:{"observations":v["observations"],"first_date":v["first_date"],"last_date":v["last_date"]} for k,v in alt.items()}),flush=True)
                            if all(f"median_{metric}_{n}y" in alt for n in (3,5)):
                                alternative_covered.add((symbol,metric))
                        except ChartAccessRestricted:raise
                        except Exception:
                            print(symbol,metric,"shared collector unavailable",flush=True)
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
    print("Alternative combinations with verified three- and five-year medians:",len(alternative_covered),"of",len(SYMBOLS)*3,flush=True)
    if not all(any((symbol,metric) in alternative_covered for symbol in SYMBOLS) for metric in ("pb","ev_ebitda","ps")):
        raise SystemExit("Shared collector coverage missing for at least one alternative method")
    if minimum_covered != set(SYMBOLS):
        raise SystemExit("Minimum historical chart coverage not established")
    if covered != len(SYMBOLS)*len(FIELDS):
        print("Partial optional long-history coverage; unavailable periods remain excluded",flush=True)

if __name__ == "__main__":
    asyncio.run(main())
