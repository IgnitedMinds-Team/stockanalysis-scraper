"""Discover public exchange filings for AMC review; never create scored evidence."""
import argparse
import datetime as dt
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

SYMBOLS = ("SBIFUNDS", "HDFCAMC", "ICICIAMC", "NAM-INDIA", "UTIAMC", "ABSLAMC")
BSE_CODES = {"SBIFUNDS": "544829", "HDFCAMC": "541729", "ICICIAMC": "544658", "NAM-INDIA": "540767", "UTIAMC": "543238", "ABSLAMC": "543374"}
HOSTS = {"www.bseindia.com", "bseindia.com", "nsearchives.nseindia.com", "nsearchives.nseindia.in", "www.nseindia.com", "www.nseindia.in", "archives.nseindia.com"}
ISSUER_PAGES = {
    "SBIFUNDS": ("https://www.sbimf.com/financial-report", {"www.sbimf.com", "sbimf.com"}),
    "HDFCAMC": ("https://www.hdfcfund.com/about-us/financial-information/shareholders-presentation", {"www.hdfcfund.com", "hdfcfund.com", "files.hdfcfund.com"}),
    "ICICIAMC": ("https://www.icicipruamc.com/blob/investor-relations/Investor-Presentation.html", {"www.icicipruamc.com", "icicipruamc.com"}),
    "NAM-INDIA": ("https://mf.nipponindiaim.com/investor-service/customer-service/nam-india-shareholders-investors", {"mf.nipponindiaim.com"}),
    "UTIAMC": ("https://www.utimf.com/amc-shareholders/investors-updates-presentations-conference-calls", {"www.utimf.com", "utimf.com"}),
    "ABSLAMC": ("https://mutualfund.adityabirlacapital.com/shareholders/financials", {"mutualfund.adityabirlacapital.com"}),
}
SUBJECT = re.compile(r"investor presentation|earnings presentation|financial results|press release|quarterly results|shareholder presentation", re.I)

def publication_date(value):
    if not isinstance(value, str):
        return None
    for fmt, size in (("%d-%b-%Y", 11), ("%d-%m-%Y", 10), ("%Y-%m-%d", 10)):
        try:
            return dt.datetime.strptime(value[:size], fmt).date()
        except ValueError:
            pass
    return None

def candidates(payload, symbol, start, end):
    if not isinstance(payload, list):
        raise ValueError("Unexpected exchange response format")
    out = {}
    for row in payload:
        if not isinstance(row, dict) or row.get("symbol") != symbol:
            continue
        subject = row.get("desc") or row.get("subject") or ""
        if not isinstance(subject, str) or not SUBJECT.search(subject):
            continue
        published = publication_date(row.get("an_dt") or row.get("sort_date"))
        if published is None or not start <= published <= end:
            continue
        source = row.get("attchmntFile")
        if not isinstance(source, str):
            continue
        try:
            url = urllib.parse.urlsplit(source)
            if (url.scheme != "https" or url.hostname not in HOSTS or url.username or url.password
                    or url.port not in (None, 443) or not url.path.lower().endswith(".pdf")):
                continue
        except ValueError:
            continue
        out[source] = {"symbol": symbol, "publishedDate": published.isoformat(), "source": source,
                       "subject": subject[:160], "reviewed": False, "status": "review_required"}
    return sorted(out.values(), key=lambda row: (row["publishedDate"], row["source"]), reverse=True)

def request_json(url, host):
    request = urllib.request.Request(url, headers={"Accept": "application/json, text/plain, */*", "User-Agent": "IgnitedMinds-PPA-disclosure-monitor/1.0"})
    with urllib.request.urlopen(request, timeout=15) as response:
        final = urllib.parse.urlsplit(response.geturl())
        allowed = {"www.nseindia.com", "nseindia.com", "api.nseindia.com", "www.nseindia.in", "nseindia.in"} if host == "www.nseindia.com" else {"api.bseindia.com", "www.bseindia.com", "bseindia.com"}
        if final.scheme != "https" or final.hostname not in allowed or final.username or final.password or final.port not in (None, 443):
            # Report only the origin identifier; never include response bodies,
            # query strings, credentials, or arbitrary server error messages.
            raise ValueError("unexpected response origin: " + str(final.scheme) + "://" + str(final.hostname))
        raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("oversized response")
        # Exchanges sometimes label JSON as text/plain. Validate the actual
        # JSON and schema rather than trusting a MIME type or accepting HTML.
        return json.loads(raw)

def fetch(symbol, start, end):
    params = urllib.parse.urlencode({"index": "equities", "symbol": symbol,
                                    "from_date": start.strftime("%d-%m-%Y"), "to_date": end.strftime("%d-%m-%Y")})
    return request_json("https://www.nseindia.com/api/corporate-announcements?" + params, "www.nseindia.com")

def bse_rows(payload, symbol):
    if not isinstance(payload, dict) or not isinstance(payload.get("Table"), list):
        raise ValueError("unexpected BSE schema")
    rows = []
    code = BSE_CODES[symbol]
    for row in payload["Table"]:
        if not isinstance(row, dict) or str(row.get("SCRIP_CD")) != code:
            continue
        file = row.get("ATTACHMENTNAME")
        if not isinstance(file, str) or not re.fullmatch(r"[A-Za-z0-9._-]+\.pdf", file, re.I):
            continue
        rows.append({"symbol": symbol, "desc": row.get("NEWSSUB") or row.get("HEADLINE"), "an_dt": row.get("NEWS_DT"),
                     "attchmntFile": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/" + file})
    return rows

def fetch_bse(symbol, start, end):
    out = []
    seen_pages = set()
    for page in range(1, 7):
        params = urllib.parse.urlencode({"pageno": page, "strCat": "-1", "strPrevDate": start.strftime("%Y%m%d"),
          "strScrip": BSE_CODES[symbol], "strSearch": "P", "strToDate": end.strftime("%Y%m%d"), "strType": "C", "subcategory": "-1"})
        data = request_json("https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?" + params, "api.bseindia.com")
        rows = bse_rows(data, symbol)
        out.extend(rows)
        if not data["Table"]:
            return out
        fingerprint = json.dumps(data["Table"], sort_keys=True)
        if fingerprint in seen_pages:
            raise ValueError("BSE repeated page; incomplete discovery")
        seen_pages.add(fingerprint)
        time.sleep(1)
    raise ValueError("BSE pagination limit; incomplete discovery")

class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.link = None
        self.links = []
    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.link = [dict(attrs).get("href"), ""]
    def handle_data(self, data):
        if self.link:
            self.link[1] += data
    def handle_endtag(self, tag):
        if tag == "a" and self.link:
            self.links.append(self.link)
            self.link = None

def issuer_candidates(html, symbol, today, page=None):
    configured, hosts = ISSUER_PAGES[symbol]
    page = page or configured
    parser = LinkParser()
    parser.feed(html)
    out = {}
    for href, label in parser.links:
        if not href:
            continue
        source = urllib.parse.urljoin(page, href)
        try:
            url = urllib.parse.urlsplit(source)
            if (url.scheme != "https" or url.hostname not in hosts or url.username or url.password
                    or url.port not in (None, 443) or not url.path.lower().endswith(".pdf")):
                continue
        except ValueError:
            continue
        name = urllib.parse.unquote(url.path).rsplit("/", 1)[-1]
        text = " ".join((label + " " + name).replace("_", " ").replace("-", " ").split())
        if not SUBJECT.search(text):
            continue
        out[source] = {"symbol": symbol, "publishedDate": None, "discoveredAt": today.isoformat(),
                       "source": source, "sourceIndex": configured, "subject": text[:160],
                       "reviewed": False, "status": "review_required"}
    # A page may link historical reports. Never infer a publication date from
    # a filename, and do not claim the newest fiscal period was covered.
    return list(out.values())[:40]

def fetch_issuer(symbol, today):
    page, hosts = ISSUER_PAGES[symbol]
    req = urllib.request.Request(page, headers={"Accept": "text/html", "User-Agent": "IgnitedMinds-PPA-disclosure-monitor/1.0"})
    with urllib.request.urlopen(req, timeout=15) as response:
        final = urllib.parse.urlsplit(response.geturl())
        if final.scheme != "https" or final.hostname not in hosts or final.username or final.password:
            raise ValueError("unexpected issuer response origin")
        raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("oversized issuer response")
        rows = issuer_candidates(raw.decode("utf-8", errors="replace"), symbol, today, response.geturl())
        if not rows:
            raise ValueError("no matching PDF links in public issuer page")
        return rows

def reason(error):
    if isinstance(error, urllib.error.HTTPError):
        return "HTTP " + str(error.code)
    if isinstance(error, json.JSONDecodeError):
        return "invalid JSON response"
    if isinstance(error, ValueError):
        return str(error)[:80]
    return type(error).__name__

def discover(today, get=fetch, pause=time.sleep, fallback=None, issuer=None):
    start = today - dt.timedelta(days=120)
    results, status = [], {}
    for i, symbol in enumerate(SYMBOLS):
        if i:
            pause(2)
        try:
            rows = candidates(get(symbol, start, today), symbol, start, today)
            results.extend(rows)
            status[symbol] = {"status": "ok", "source": "NSE", "candidates": len(rows)}
        except (OSError, ValueError, TypeError) as error:
            status[symbol] = {"status": "unavailable", "reason": reason(error)}
            if fallback is not None:
                pause(1)
                try:
                    rows = candidates(fallback(symbol, start, today), symbol, start, today)
                    results.extend(rows)
                    status[symbol] = {"status": "ok", "source": "BSE", "candidates": len(rows), "NSE": reason(error)}
                except (OSError, ValueError, TypeError) as secondary:
                    status[symbol]["BSE"] = reason(secondary)
            if status[symbol]["status"] == "unavailable" and issuer is not None:
                pause(1)
                try:
                    rows = issuer(symbol, today)
                    if not rows:
                        raise ValueError("no issuer filing links")
                    results.extend(rows)
                    status[symbol].update({"status": "review_required", "source": "issuer index", "candidates": len(rows)})
                except (OSError, ValueError, TypeError) as tertiary:
                    status[symbol]["issuer"] = reason(tertiary)
    return {"asOf": today.isoformat(), "scope": "public filing candidates only; not financial evidence",
            "issuers": status, "candidates": results}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    report = discover(today, fallback=fetch_bse, issuer=fetch_issuer)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"issuers": report["issuers"], "total": len(report["candidates"])}))
    return int(any(x["status"] != "ok" for x in report["issuers"].values()))

if __name__ == "__main__":
    raise SystemExit(main())
