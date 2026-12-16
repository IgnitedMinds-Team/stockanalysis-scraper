"""Refresh authenticated Premium ratios for explicit Small Cap identities only."""
import asyncio, base64, datetime, json, os, re
from pathlib import Path
from urllib.parse import urlsplit, unquote
from playwright.async_api import async_playwright
from screener_ratio_parser import parse_ratio_rows

async def main():
    if os.getenv("SCREENER_AUTOMATION_AUTHORIZED") != "true":
        raise SystemExit("Premium automation not authorized")
    try:
        state = json.loads(base64.b64decode(os.environ["SCREENER_PLAYWRIGHT_STATE_B64"], validate=True))
        assert isinstance(state["cookies"], list)
    except Exception:
        raise SystemExit("Invalid Premium session configuration")
    root = Path(os.environ.get("MARKET_CAP_ROOT", "market-cap")).resolve()
    wanted = {s.strip().upper() for s in os.getenv("CAP_SYMBOLS", "").split(",") if s.strip()}
    if not wanted or len(wanted) > 800:
        raise SystemExit("Explicit selection required")
    universe = json.loads((root / "universe.json").read_text())
    category = os.getenv("CAP_CATEGORY", "Small Cap")
    if category not in ("Large Cap", "Mid Cap", "Small Cap"):
        raise ValueError("Invalid market capitalization category")
    rows = [r for r in universe if r[-1] == category and (r[2].upper() in wanted or r[3].upper() in wanted)]
    if not wanted.issubset({r[2].upper() for r in rows} | {r[3].upper() for r in rows}):
        raise SystemExit("Unknown selected identity")
    files = {}
    locations = {}
    for path in sorted(root.glob("financials-*.json")):
        data = json.loads(path.read_text())
        files[path] = data
        for isin in data:
            if isin in locations and isin in {r[2] for r in rows}:
                raise SystemExit("Duplicate selected financial identity")
            locations[isin] = path
    ok = partial = failed = count = 0
    stopped = False
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(storage_state=state)
        async def route_request(route):
            if route.request.resource_type in ("image", "font", "media"):
                await route.abort()
            else:
                await route.continue_()
        await context.route("**/*", route_request)
        for i, row in enumerate(rows, 1):
            _, name, isin, symbol, *_ = row
            path = locations.get(isin)
            record = files[path][isin] if path else {}
            url = record.get("source", "")
            extracted = {}
            reason = "missing_verified_source"
            if stopped:
                reason = "provider_or_session_stopped"
            elif record.get("status") == "Available" and re.fullmatch(r"https://www\.screener\.in/company/(?:id/[0-9]+|[A-Za-z0-9&%-]+)/(?:consolidated/)?", url):
                page = await context.new_page()
                try:
                    response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    if not response or response.status != 200:
                        reason = "provider_http_error"
                        if response and response.status in (403,429):
                            stopped = True
                    elif unquote(urlsplit(page.url).path).rstrip("/") != unquote(urlsplit(url).path).rstrip("/") or urlsplit(page.url).hostname != "www.screener.in":
                        reason = "identity_redirect"
                    elif await page.locator('a[href*="/login/"]').count() and not await page.locator('a[href*="/logout/"]').count():
                        reason = "login_expired"
                        stopped = True
                    else:
                        await page.locator("#top-ratios li").first.wait_for(timeout=10000)
                        pairs = await page.locator("#top-ratios li").evaluate_all("""items => items.map(li => {
                          const spans = Array.from(li.querySelectorAll(':scope > span'));
                          return {label: (li.querySelector(':scope > .name') || spans[0])?.textContent?.trim() || '', value: (li.querySelector(':scope > .number') || spans[1])?.textContent?.trim() || ''};
                        })""")
                        extracted, errors = parse_ratio_rows(pairs)
                        reason = "" if all(k in extracted for k in ('peg','industry_pe','debt_equity')) else "missing_or_ambiguous_ratios"
                        record["premium_ratios"] = {"source":page.url,"checked":datetime.datetime.now(datetime.timezone.utc).isoformat(),"fields":extracted,"status":reason or "verified"}
                        tmp = path.with_suffix(".tmp")
                        tmp.write_text(json.dumps(files[path],ensure_ascii=False,separators=(",",":")))
                        tmp.replace(path)
                except Exception:
                    reason = "navigation_or_parse_failure"
                finally:
                    await page.close()
            n = sum(k in extracted for k in ('peg','industry_pe','debt_equity'))
            count += n
            status = "success" if n==3 else "partial" if n else "failed"
            ok += n==3
            partial += 0<n<3
            failed += n==0
            print("PRIVATE_PROGRESS "+json.dumps({"company":name,"status":status,"metrics":sorted(extracted),"reason":reason}),flush=True)
            print("SAFE_PROGRESS",i,len(rows),ok,partial,failed,0,count,flush=True)
            if not stopped:
                await asyncio.sleep(3)
        await browser.close()
    if not count:
        raise SystemExit("No Premium ratios verified")

if __name__ == "__main__":
    asyncio.run(main())
