"""Collect public Screener financial tables for the AMFI small-cap roster."""
import datetime
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit, unquote
from urllib.request import Request, urlopen
from lxml import html

root = Path(__file__).resolve().parents[1] / "market-cap"
def label(node):
    return " ".join(node.text_content().split())

def collect(row):
    symbol = str(row[3])
    if not symbol:
        return {"status": "No exchange symbol"}
    for suffix in ("consolidated/", ""):
        url = "https://www.screener.in/company/" + quote(symbol, safe="") + "/" + suffix
        try:
            with urlopen(Request(url, headers={"User-Agent": "EquiSight financial research/1.0"}), timeout=18) as response:
                doc = html.fromstring(response.read())
                source = response.geturl()
        except HTTPError as exc:
            if exc.code == 404:
                continue
            raise
        links = doc.xpath("//a[contains(@href,'bseindia.com/stock-share-price/') or contains(@href,'nseindia.com/get-quotes/') or contains(@href,'nseindia.com/get-quotes')]/@href")
        codes = {part.upper() for link in links for part in unquote(link).replace("?symbol=", "/").strip("/").split("/")}
        if symbol.upper() not in codes:
            continue
        ratios = {}
        for li in doc.xpath("//*[@id='top-ratios']/li"):
            name = li.xpath("./span[1]")
            value = li.xpath("./span[2]")
            if name and value:
                ratios[label(name[0])] = label(value[0])
        tables = {}
        for section in doc.xpath("//section[@id][.//table]"):
            grids = []
            for table in section.xpath(".//table"):
                rows = [[label(cell) for cell in tr.xpath("./th|./td")] for tr in table.xpath(".//tr")]
                if any(len(r)>1 for r in rows):
                    grids.append(rows)
            if grids:
                tables[section.get("id")] = grids
        if tables or ratios:
            return dict(status="Available", source=source, basis="Consolidated" if "/consolidated/" in urlsplit(source).path else "Standalone", ratios=ratios, tables=tables)
    return {"status":"No verified Screener match"}

def collect_with_backoff(row):
    from email.utils import parsedate_to_datetime
    for attempt in range(4):
        try:
            return collect(row)
        except HTTPError as exc:
            if exc.code != 429 or attempt == 3:
                raise
            delay = 120 * 2 ** attempt
            header = exc.headers.get("Retry-After", "")
            if header.isdigit():
                delay = max(delay, int(header))
            elif header:
                try:
                    delay = max(delay, parsedate_to_datetime(header).timestamp() - time.time())
                except (TypeError, ValueError, OverflowError):
                    pass
            if delay > 1200:
                raise
            print(f"Rate limited; pausing for {delay:.0f} seconds.", flush=True)
            time.sleep(delay)

def main():
    rows = json.loads((root / "universe.json").read_text())
    remaining = int(os.getenv("CAP_LIMIT", "100"))
    start = int(os.getenv("CAP_OFFSET", "100"))
    batch_size = int(os.getenv("CAP_FIRST", "100"))
    if start < 0 or batch_size <= 0:
        raise ValueError("Invalid batch range")
    rows = [row for row in rows if row[-1] == "Small Cap"][start:start + batch_size]
    today = datetime.date.today()
    print(f"Target batch: {len(rows)} small-cap companies", flush=True)
    for position, row in enumerate(rows, 1):
        path = root / ("financials-%03d.json" % (row[0] // 50))
        data = json.loads(path.read_text()) if path.exists() else {}
        prev = data.get(row[2], {})
        if prev and (today - datetime.date.fromisoformat(prev["checked"])).days < (90 if prev.get("status")=="Available" else 14):
            print(f"{position}/{len(rows)} {row[1]}: already checked ({prev.get('status')})", flush=True)
            continue
        try:
            result = collect_with_backoff(row)
        except HTTPError as exc:
            if exc.code in (403, 429):
                raise SystemExit("Screener paused access: HTTP %s" % exc.code)
            result = {"status":"Source HTTP %s" % exc.code}
        except (OSError,ValueError) as exc:
            result = {"status":"Source unavailable"}
        data[row[2]] = dict(result, checked=today.isoformat())
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")))
        temp.replace(path)
        print(f"{position}/{len(rows)} {row[1]}: {result['status']}", flush=True)
        remaining -= 1
        if remaining <= 0:
            return
        time.sleep(6)
if __name__ == "__main__":
    main()
