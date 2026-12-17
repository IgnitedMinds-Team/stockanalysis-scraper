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
from historical_pe import historical_pe_fields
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
                    # Use the normal visible chart controls; do not guess an endpoint.
                    responses = []
                    def capture(resp):
                        if urlsplit(resp.url).hostname == "www.screener.in" and resp.request.resource_type in ("xhr", "fetch"):
                            responses.append(resp)
                    page.on("response", capture)
                    # Inspect public chart UI metadata, including select options and accessible controls.
                    # Never print arbitrary page text, attributes, URLs or account information.
                    chart_ui = await page.evaluate(r"""()=>{
                        const match=/^(?:p\s*\/?\s*e|price\s*(?:to|\/|-)\s*earnings|pe\s*[-/]\s*eps|price\s*\/?\s*book|median\s*p\/?e|price|10\s*(?:y|yr|years?)|max)$/i;
                        const out=[];
                        for(const e of document.querySelectorAll('button,a,label,option,[role=button],[role=tab],input,select')){
                            const candidates=[e.innerText,e.textContent,e.getAttribute('aria-label'),e.getAttribute('title'),e.getAttribute('value')];
                            for(const raw of candidates){
                                const s=(raw||'').trim();
                                if(match.test(s))out.push({tag:e.tagName.toLowerCase(),label:s,visible:!!e.getClientRects().length});
                            }
                        }
                        return out.slice(0,40);
                    }""")
                    print(symbol,"recognized chart UI",json.dumps(chart_ui),flush=True)
                    # The live diagnostic identified a visible Price button. Inspect the menu it opens.
                    price_buttons = page.get_by_role("button", name="Price", exact=True)
                    if await price_buttons.count()==1 and await price_buttons.first.is_visible():
                        await price_buttons.first.click(timeout=5000)
                        await page.wait_for_timeout(600)
                        menu = await page.evaluate(r"""()=>{
                            const allowed=/^(?:price|p\s*\/?\s*e|pe\s*[-/]\s*eps|price\s*(?:to|\/|-)\s*earnings(?:\s+ratio)?|price\s*\/?\s*book|median\s*p\/?e|market\s*cap|sales|eps|10\s*(?:y|yr|years?)|max)$/i;
                            return [...new Set(Array.from(document.querySelectorAll('button,a,label,option,[role=menuitem],[role=option],[role=tab],li')).filter(e=>e.getClientRects().length).map(e=>(e.innerText||e.textContent||'').trim()).filter(t=>allowed.test(t)))].slice(0,40);
                        }""")
                        print(symbol,"visible chart menu labels",json.dumps(menu),flush=True)
                    # Dropdown-based chart selectors do not match button-only discovery.
                    selected = False
                    selects = page.locator("select")
                    for i in range(await selects.count()):
                        item=selects.nth(i)
                        if not await item.is_visible():continue
                        options=await item.locator("option").evaluate_all("els=>els.map(e=>({label:e.textContent.trim(),value:e.value}))")
                        matches=[o for o in options if re.fullmatch(r"(?:P/E|PE|Price to Earnings|PE-EPS|PE / EPS)",o["label"],re.I)]
                        if len(matches)==1:
                            await item.select_option(value=matches[0]["value"],timeout=5000)
                            selected=True
                            await page.wait_for_timeout(2000)
                            break
                    controls = page.get_by_text(re.compile(r"^(?:P\s*/?\s*E(?:\s+Ratio)?|Price\s*(?:to|/|-)\s*Earnings(?:\s+Ratio)?|PE\s*[-/]\s*EPS)$", re.I), exact=True)
                    clicked = selected
                    for i in range(0 if selected else await controls.count()):
                        item = controls.nth(i)
                        if await item.is_visible():
                            tag = await item.evaluate("e=>!!e.closest('button,a,[role=button],[role=menuitem],[role=option],[role=tab],label')")
                            if tag:
                                await item.click(timeout=5000)
                                clicked = True
                                break
                    if clicked:
                        await page.wait_for_timeout(2000)
                        period = page.get_by_text(re.compile(r"^10\s*(?:Y|Yr|Years?)$",re.I),exact=True)
                        for i in range(await period.count()):
                            item=period.nth(i)
                            if await item.is_visible() and await item.evaluate("e=>!!e.closest('button,a,[role=button],label')"):
                                await item.click(timeout=5000)
                                await page.wait_for_timeout(2000)
                                break
                    else:
                        print(symbol,"visible PE chart control unavailable",flush=True)
                    # Inspect the actual chart request parameters and the neighboring chart buttons.
                    # Only publish allowlisted chart parameter names/values, not arbitrary query strings.
                    chart_buttons = await page.evaluate(r"""()=>{
                        const p=Array.from(document.querySelectorAll('button')).find(e=>e.innerText.trim()==='Price'&&e.getClientRects().length);
                        if(!p)return [];
                        const allowed=/^(?:[A-Za-z0-9 /&().-]{1,45})$/;
                        let node=p.parentElement;
                        for(let i=0;node&&i<3;i++,node=node.parentElement){
                            const buttons=Array.from(node.querySelectorAll('button')).map(e=>({label:e.innerText.trim(),title:e.getAttribute('title')||'',visible:!!e.getClientRects().length}));
                            if(buttons.length>=3&&buttons.length<=20)return buttons.filter(x=>allowed.test(x.label)&&/price|earn|ratio|pe|eps|sales|book|value|profit|return|chart|^\d|^max$|^more$/i.test(x.label)).map(x=>({label:x.label,visible:x.visible}));
                        }
                        return [];
                    }""")
                    print(symbol,"neighboring chart controls",json.dumps(chart_buttons),flush=True)
                    chart_fields = {}
                    for resp in responses:
                        path = urlsplit(resp.url).path
                        if "chart" not in path.lower(): continue
                        if resp.status in (401,403,429):
                            raise SystemExit("Chart provider access restricted; validation stopped")
                        # Report only fixed path shapes and recognized schema keys.
                        safe_path = re.sub(r"\d+",":id",path)
                        if not re.fullmatch(r"/[A-Za-z0-9_/:.-]{1,120}",safe_path): continue
                        print(symbol,"observed chart path",safe_path,"status",resp.status,flush=True)
                        params=parse_qs(urlsplit(resp.url).query)
                        safe_params={}
                        for key,vals in params.items():
                            if key in ("q","days","duration","period","metric","type","range") and len(vals)==1 and re.fullmatch(r"(?:[0-9]{1,5}|price|pe|eps|pe-eps|p/e|pb|p/b|ev/ebitda|sales|volume|max|10yr|1yr)",vals[0],re.I):
                                safe_params[key]=vals[0]
                        print(symbol,"chart request parameter names",[k for k in params if k in ("q","days","duration","period","metric","type","range")],"recognized parameters",json.dumps(safe_params),flush=True)
                        if not resp.ok: continue
                        try:
                            payload = await resp.json()
                        except Exception:
                            continue
                        if isinstance(payload,dict):
                            print(symbol,"chart payload known keys",[k for k in ("labels","dates","datasets") if k in payload],flush=True)
                            datasets=payload.get("datasets",[])
                            print(symbol,"chart dataset count",len(datasets) if isinstance(datasets,list) else 0,flush=True)
                            if isinstance(datasets,list):
                                for ds in datasets:
                                    if not isinstance(ds,dict):continue
                                    print(symbol,"dataset known keys",[k for k in ("metric","label","values","dates","data") if k in ds],flush=True)
                                    if ds.get("metric")=="Price to Earning" and ds.get("label")=="PE":
                                        values=ds.get("values",[])
                                        if params.get("days")==["3652"] and isinstance(values,list):
                                            chart_fields=historical_pe_fields(values,datetime.now(ZoneInfo("Asia/Kolkata")).date())
                                            print(symbol,"calculated historical periods",json.dumps({k:{"observations":v["observations"],"first_date":v["first_date"],"last_date":v["last_date"]} for k,v in chart_fields.items()}),flush=True)
                                        # Inspect types and date representation without exposing financial values.
                                        if isinstance(values,list) and values:
                                            sample=values[0]
                                            shape={"type":type(sample).__name__}
                                            if isinstance(sample,(list,tuple)):
                                                shape["length"]=len(sample)
                                                shape["types"]=[type(v).__name__ for v in sample]
                                                shape["iso_date_positions"]=[i for i,v in enumerate(sample) if isinstance(v,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}",v)]
                                            elif isinstance(sample,dict):
                                                shape["known_keys"]=[k for k in ("date","value","x","y","timestamp") if k in sample]
                                                shape["types"]={k:type(sample[k]).__name__ for k in shape["known_keys"]}
                                            print(symbol,"PE observation schema",json.dumps(shape),flush=True)
                                    metric=str(ds.get("metric",""))
                                    label=str(ds.get("label",""))
                                    if re.fullmatch(r"[A-Za-z0-9 /_-]{0,60}",metric) and re.fullmatch(r"[A-Za-z0-9 /_.:-]{0,80}",label):
                                        print(symbol,"chart dataset",metric,label,"observations",len(ds.get("values",[])),flush=True)
                    page.remove_listener("response",capture)
                    fields.update(chart_fields)
                    found = [k for k in FIELDS if k in fields]
                    covered += len(found)
                    if all(k in chart_fields for k in ("median_pe_3y","median_pe_5y")):
                        minimum_covered.add(symbol)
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
    print("Companies with verified 3-year and 5-year chart medians:",len(minimum_covered),"of",len(SYMBOLS),flush=True)
    if minimum_covered != set(SYMBOLS):
        raise SystemExit("Minimum historical chart coverage not established")
    if covered != len(SYMBOLS)*len(FIELDS):
        print("Partial optional long-history coverage; unavailable periods remain excluded",flush=True)

if __name__ == "__main__":
    asyncio.run(main())
