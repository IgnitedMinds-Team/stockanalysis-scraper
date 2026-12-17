"""Collect public Screener financial tables for the AMFI small-cap roster."""
import datetime
import csv
import io
import json
import os
import re
import requests
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit, unquote, parse_qs
from urllib.request import Request, urlopen
from lxml import html

root = Path(os.environ.get("MARKET_CAP_ROOT", str(Path(__file__).resolve().parents[1] / "market-cap"))).resolve()
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "EquiSight financial research/1.0"})

def load_exchange_map():
    """Fetch one security-master snapshot per exchange, never per company."""
    mapping = {}
    cache = root / "exchange-identity-map.json"
    if cache.exists():
        saved = json.loads(cache.read_text())
        mapping = saved.get("mapping", {})
        try:
            if (datetime.date.today()-datetime.date.fromisoformat(saved["checked"])).days < 7 and sum(bool(x.get("bse")) for x in mapping.values()) >= 500:
                return mapping
        except (KeyError, ValueError):
            pass
    sources = [
        ("nse", "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"),
        ("bse", "https://developer.paytmmoney.com/data/v1/scrips/bse_security_master.csv"),
        ("bse", "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"),
    ]
    refreshed = False
    loaded = set()
    for exchange, url in sources:
        if exchange in loaded:
            continue
        try:
            response = SESSION.get(url, timeout=(10,60))
            response.raise_for_status()
            rows = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))
            found = {}
            for raw in rows:
                row = {re.sub(r"[^a-z0-9]", "", k.lower()): str(v or "").strip() for k,v in raw.items() if k}
                if "images.dhan.co" in url and (row.get("exchid",row.get("semexmexchid","")).upper()!="BSE" or row.get("segment",row.get("semsegment","")).upper()!="E"):
                    continue
                isin = next((row[k].upper() for k in ("isin","isinnumber","isinno","isincode","pisin") if row.get(k)), "")
                keys = ("symbol","tradingsymbol") if exchange=="nse" else ("scripcode","securitycode","securityid","scripid","exchangeinstrumentid","semsmstsecurityid","psymbol","token")
                code = next((row[k] for k in keys if row.get(k) and (exchange=="nse" or re.fullmatch(r"[0-9]{6}",row[k]))), "")
                if not re.fullmatch(r"INE[A-Z0-9]{9}",isin) or not code or not re.fullmatch(r"[A-Za-z0-9&_-]+",code):
                    continue
                found.setdefault(isin,set()).add(code)
            # Refuse unexpected schemas or incomplete snapshots.
            if len(found)<500:
                raise ValueError("Security master schema or coverage invalid")
            for isin, codes in found.items():
                if len(codes)==1:
                    mapping.setdefault(isin,{})[exchange]=next(iter(codes))
            refreshed = True
            loaded.add(exchange)
            print("SAFE_MASTER "+exchange+" "+str(len(found)),flush=True)
        except (requests.RequestException,ValueError,UnicodeError,csv.Error):
            print("SAFE_MASTER_UNAVAILABLE "+exchange,flush=True)
    if refreshed:
        temp=cache.with_suffix(".tmp")
        temp.write_text(json.dumps({"checked":datetime.date.today().isoformat(),"mapping":mapping},separators=(",",":")))
        temp.replace(cache)
    if sum(bool(x.get("bse")) for x in mapping.values()) < 500:
        raise SystemExit("BSE mapping unavailable: refusing to continue blind small-cap scraping")
    return mapping

EXCHANGE_MAP = {}
HISTORICAL = {}

def normalized_name(value):
    value = re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()
    return re.sub(r"\s+(limited|ltd)$", "", value).strip()

def verified_identity(doc, row, expected=None):
    symbol = str(row[3]).strip().upper()
    links = doc.xpath("//a[@href]/@href")
    for link in links:
        parsed = urlsplit(link)
        host = (parsed.hostname or "").lower()
        if host not in ("www.nseindia.com", "nseindia.com", "www.bseindia.com", "bseindia.com"):
            continue
        parts = {p.upper() for p in unquote(parsed.path).strip("/").split("/")}
        query = {v.upper() for k, values in parse_qs(parsed.query).items() if k.lower() in ("symbol","scripcode","scrip_code") for v in values}
        if ({symbol} | ({expected.upper()} if expected else set())) & (parts | query):
            return "exchange_symbol"
    # BSE links frequently contain a numeric security code, not the roster symbol.
    # Require exact normalized company name AND explicitly displayed matching ISIN.
    headings = doc.xpath("//h1")
    names = {normalized_name(h.text_content()) for h in headings}
    isin = str(row[2]).upper()
    text = " ".join(doc.xpath("//body//text()"))
    if normalized_name(row[1]) in names and re.search(r"\b" + re.escape(isin) + r"\b", text, re.I):
        return "name_and_isin"
    return None

def fetch_page(url):
    response = SESSION.get(url, timeout=(8,18), allow_redirects=True)
    if response.status_code >= 400:
        raise HTTPError(url,response.status_code,"Provider HTTP error",response.headers,None)
    if urlsplit(response.url).hostname != "www.screener.in" or not urlsplit(response.url).path.startswith("/company/"):
        raise ValueError("Unexpected provider destination")
    return html.fromstring(response.content), response.url
def label(node):
    return " ".join(node.text_content().split())

def company_about(doc):
    # Screener's visible company-profile About section, not external links or hidden wiki text.
    for node in doc.xpath("//*[contains(concat(' ',normalize-space(@class),' '),' company-profile ')]//*[contains(concat(' ',normalize-space(@class),' '),' about ')]"):
        paragraphs = node.xpath(".//p")
        values = [label(p) for p in paragraphs if label(p)]
        if values:
            return re.sub(r"https?://[^\s]+", "", " ".join(values)).strip()
    return ""

def historical_proof(doc, row, candidate):
    code = candidate["bse"]
    symbol = str(candidate.get("current_symbol") or row[3]).strip().upper()
    current = candidate.get("current_isin")
    if current and current[:7] != row[2][:7]:
        return None
    def key(name):
        name = normalized_name(name).replace(" and ", " ")
        return re.sub(r"\bco\b", "company", name).replace(" ", "")
    expected = key(candidate.get("issuer_name") or row[1])
    if not expected:
        return None
    headings = {key(h.text_content()) for h in doc.xpath("//h1")}
    if candidate.get("screener_id"):
        if (doc.xpath("//*[@data-company-id]/@data-company-id") != [candidate["screener_id"]]
                or expected not in headings):
            return None
        for href in doc.xpath("//a/@href"):
            link = urlsplit(href)
            if (link.hostname == "www.bseindia.com"
                    and link.path.startswith("/bseplus/AnnualReport/")
                    and code in link.path and link.path == candidate.get("report_path")):
                return "screener_id_name_bse_report"
            domain = candidate.get("issuer_domain")
            if domain and link.hostname in (domain, "www." + domain):
                return "screener_id_name_issuer_domain"
        return None
    for link in doc.xpath("//a[@href]/@href"):
        url = urlsplit(link)
        if url.hostname not in ("bseindia.com", "www.bseindia.com"):
            continue
        parts = unquote(url.path).strip("/").split("/")
        if not parts or parts[-1] != code:
            continue
        if expected in headings:
            return "historical_bse_and_name"
        if (len(parts) == 4 and parts[0] == "stock-share-price" and symbol
                and parts[-2].upper() == symbol and key(parts[1]) == expected):
            return "historical_bse_symbol_and_issuer"
    return None

def collect(row):
    symbol = str(row[3])
    if not symbol:
        return {"status": "No exchange symbol"}
    mapped = EXCHANGE_MAP.get(str(row[2]).upper(), {})
    historical = HISTORICAL.get(row[2], {}) if not mapped else {}
    if historical:
        mapped = {"bse": historical["bse"]}
    candidates = list(dict.fromkeys(v for v in (mapped.get("nse"), mapped.get("bse"), symbol) if v))
    if historical:
        candidates = [mapped["bse"]]
    from financial_source_policy import financial_source_quality
    reason = "page_missing"
    best = None
    for identifier, suffix in ((identifier,suffix) for identifier in candidates for suffix in ("", "consolidated/")):
        route = quote(identifier, safe="")
        if historical and historical.get("screener_id"):
            sid = historical["screener_id"]
            if not re.fullmatch(r"[0-9]+", sid):
                raise ValueError("Invalid archive ID")
            route = "id/" + sid
            if historical.get("heading_source") == "https://www.screener.in/company/" + quote(symbol, safe="") + "/":
                route = quote(symbol, safe="")
        url = "https://www.screener.in/company/" + route + "/" + suffix
        try:
            doc, source = fetch_page(url)
        except HTTPError as exc:
            if exc.code == 404:
                continue
            raise
        proof = verified_identity(doc, row, identifier if identifier in mapped.values() else None)
        if historical:
            proof = historical_proof(doc, row, historical)
            if not proof:
                reason = "historical_identity_unconfirmed"
                continue
        if not proof:
            if reason == "page_missing":
                reason = "identity_not_verified"
            # A returned page for a different identity is not evidence of a match.
            # Avoid a redundant standalone request when the provider resolved it to the same company.
            continue
        reason = "verified_page_without_financials"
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
        market_cap = re.sub(r"[^0-9]", "", ratios.get("Market Cap", ""))
        normalized = [{"id": name, "headers": grids[0][0], "rows": grids[0][1:]} for name, grids in tables.items() if grids and grids[0]]
        quality = financial_source_quality(normalized)
        standalone = "/consolidated/" not in urlsplit(source).path
        if tables or ratios:
            result = dict(status="Available", identity_proof=proof, source=source, basis="Consolidated" if "/consolidated/" in urlsplit(source).path else "Standalone", ratios=ratios, tables=tables)
            about = company_about(doc)
            if about:
                result["company_about"] = about
            if historical and historical.get("screener_id"):
                result["issuer_name"] = historical["issuer_name"]
                result["historical_only"] = "(merged)" in historical["issuer_name"].lower()
            result["financial_source_current"] = bool(quality[1])
            score = (*quality[:3], int(bool(market_cap)), int(standalone), quality[3], len(ratios)+len(tables))
            if best is None or score > best[0]:
                best = (score, result)
            if standalone and quality[0] and market_cap:
                return result
    if best is not None:
        return best[1]
    return {"status":"No verified Screener match", "reason":reason}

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
            print(f"SAFE_BACKOFF {int(delay + 0.999)}", flush=True)
            time.sleep(delay)

def main():
    global EXCHANGE_MAP, HISTORICAL
    HISTORICAL = {}
    EXCHANGE_MAP = load_exchange_map()
    universe = json.loads((root / "universe.json").read_text())
    limit = int(os.getenv("CAP_LIMIT", "100"))
    start = int(os.getenv("CAP_OFFSET", "0"))
    mode = os.getenv("CAP_MODE", "missing")
    if start < 0 or not 1 <= limit <= 800 or mode not in ("missing", "retry", "mapped_retry", "range", "selected"):
        raise ValueError("Invalid batch configuration")
    category = os.getenv("CAP_CATEGORY", "Small Cap")
    if category not in ("Large Cap", "Mid Cap", "Small Cap"):
        raise ValueError("Invalid market capitalization category")
    rows = [r for r in universe if r[-1] == category]
    existing = {}
    locations = {}
    for path in sorted(root.glob("financials-*.json")):
        shard = json.loads(path.read_text())
        for isin in shard:
            if isin in locations:
                raise ValueError("Duplicate financial identity across shards")
            locations[isin] = path
        existing.update(shard)
    if mode == "missing":
        rows = [r for r in rows if r[2] not in existing]
    elif mode in ("retry", "mapped_retry"):
        rows = [r for r in rows if r[2] in existing and existing[r[2]].get("status") != "Available"]
        if mode == "mapped_retry":
            archive = root / "historical-bse-candidates.json"
            if archive.exists():
                HISTORICAL = json.loads(archive.read_text())
            rows = [r for r in rows if EXCHANGE_MAP.get(r[2].upper()) or r[2] in HISTORICAL]
            # Keep explicit 404s available at the end of the retry queue.
            rows.sort(key=lambda r: existing[r[2]].get("reason") == "page_missing")
    if mode == "selected":
        symbols = {v.strip().upper() for v in os.getenv("CAP_SYMBOLS", "").split(",") if v.strip()}
        if not symbols or len(symbols) > 800:
            raise ValueError("Selected mode requires 1–800 explicit symbols or ISINs")
        rows = [r for r in rows if str(r[3]).upper() in symbols or str(r[2]).upper() in symbols]
        matched = {str(r[3]).upper() for r in rows} | {str(r[2]).upper() for r in rows}
        if not symbols.issubset(matched):
            raise ValueError("Unknown selected symbols or ISINs")
        if start or len(rows) > limit:
            raise ValueError("Selected mode requires offset zero and count covering selection")
    rows = rows[start:start + limit]
    today = datetime.date.today()
    ok = failed = cached = 0
    print("SAFE_PROGRESS", 0, len(rows), 0, 0, 0, 0, 0, flush=True)
    for position, row in enumerate(rows, 1):
        path = locations.get(row[2]) or root / ("financials-%03d.json" % (row[0] // 50))
        data = json.loads(path.read_text()) if path.exists() else {}
        prev = existing.get(row[2], {})
        if prev.get("status") == "Available" and mode != "selected":
            cached += 1
            status = "cached"
        else:
            try:
                result = collect_with_backoff(row)
            except HTTPError as exc:
                if exc.code in (403, 429):
                    raise SystemExit("Screener paused access: HTTP %s" % exc.code)
                result = {"status": "Source HTTP %s" % exc.code}
            except requests.exceptions.Timeout:
                print("SAFE_TIMEOUT", flush=True)
                result = {"status": "Source unavailable", "reason": "request_timeout"}
            except (OSError, ValueError, requests.exceptions.RequestException):
                result = {"status": "Source unavailable", "reason": "network_or_parse_error"}
            if result["status"] == "Available" or prev.get("status") != "Available":
                data[row[2]] = dict(result, checked=today.isoformat())
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
            temp.replace(path)
            status = result["status"]
            if status == "Available":
                ok += 1
            else:
                failed += 1
        print("PRIVATE_PROGRESS " + json.dumps({"company": row[1], "status": status, "reason": result.get("reason", "") if status != "cached" else ""}, ensure_ascii=False), flush=True)
        print("SAFE_PROGRESS", position, len(rows), ok, 0, failed, cached, 0, flush=True)
        if status != "cached":
            time.sleep(6)
if __name__ == "__main__":
    main()
