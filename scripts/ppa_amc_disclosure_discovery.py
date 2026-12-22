"""Discover public exchange filings for AMC review; never create scored evidence."""
import argparse
import datetime as dt
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SYMBOLS = ("SBIFUNDS", "HDFCAMC", "ICICIAMC", "NAM-INDIA", "UTIAMC", "ABSLAMC")
BSE_CODES = {"SBIFUNDS": "544829", "HDFCAMC": "541729", "ICICIAMC": "544658", "NAM-INDIA": "540767", "UTIAMC": "543238", "ABSLAMC": "543374"}
HOSTS = {"www.bseindia.com", "bseindia.com", "nsearchives.nseindia.com", "nsearchives.nseindia.in", "www.nseindia.com", "www.nseindia.in", "archives.nseindia.com"}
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

def reason(error):
    if isinstance(error, urllib.error.HTTPError):
        return "HTTP " + str(error.code)
    if isinstance(error, json.JSONDecodeError):
        return "invalid JSON response"
    if isinstance(error, ValueError):
        return str(error)[:80]
    return type(error).__name__

def discover(today, get=fetch, pause=time.sleep, fallback=None):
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
    return {"asOf": today.isoformat(), "scope": "public filing candidates only; not financial evidence",
            "issuers": status, "candidates": results}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    report = discover(today, fallback=fetch_bse)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"issuers": report["issuers"], "total": len(report["candidates"])}))
    return int(any(x["status"] != "ok" for x in report["issuers"].values()))

if __name__ == "__main__":
    raise SystemExit(main())
