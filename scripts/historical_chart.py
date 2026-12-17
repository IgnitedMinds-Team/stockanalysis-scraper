"""Collect historical PE via the verified visible Screener chart controls."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit, parse_qs
from historical_pe import historical_pe_fields

class ChartAccessRestricted(Exception):
    pass

async def collect_historical_pe(page):
    source=page.url
    responses=[]
    def capture(resp):
        u=urlsplit(resp.url)
        if u.hostname=="www.screener.in" and re.fullmatch(r"/api/company/[0-9]+/chart/",u.path) and resp.request.resource_type in ("xhr","fetch"):
            responses.append(resp)
    page.on("response",capture)
    try:
        # Match the previously certified UI sequence, including the initial Price selection.
        for name in ("Price","PE Ratio","10Yr"):
            control=page.get_by_role("button",name=name,exact=True)
            visible=[control.nth(i) for i in range(await control.count()) if await control.nth(i).is_visible()]
            if not visible:
                print("Historical chart control unavailable:",name,flush=True)
                return {}
            if len(visible)!=1:
                print("Historical chart control ambiguous:",name,flush=True)
                return {}
            await visible[0].click(timeout=5000)
            await page.wait_for_timeout(2000)
            if any(r.status in (401,403,429) for r in responses):
                raise ChartAccessRestricted()
        if page.url!=source:
            return {}
        candidates=[]
        for resp in responses:
            if not resp.ok or parse_qs(urlsplit(resp.url).query).get("days")!=["3652"]:
                continue
            try:
                payload=await resp.json()
            except Exception:
                continue
            datasets=payload.get("datasets",[]) if isinstance(payload,dict) else []
            if not isinstance(datasets,list):continue
            for ds in datasets:
                if isinstance(ds,dict) and ds.get("metric")=="Price to Earning" and ds.get("label")=="PE" and isinstance(ds.get("values"),list):
                    candidates.append(ds["values"])
        print("Historical PE chart responses:",len(responses),"matching ten-year datasets:",len(candidates),flush=True)
        if not candidates or any(c!=candidates[0] for c in candidates[1:]):
            return {}
        return historical_pe_fields(candidates[0],datetime.now(ZoneInfo("Asia/Kolkata")).date())
    finally:
        page.remove_listener("response",capture)
