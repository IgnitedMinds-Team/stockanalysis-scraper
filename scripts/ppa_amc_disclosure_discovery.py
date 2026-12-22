"""Discover public exchange filings for AMC review; never create scored evidence."""
import argparse
import datetime as dt
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

SYMBOLS = ("SBIFUNDS", "HDFCAMC", "ICICIAMC", "NAM-INDIA", "UTIAMC", "ABSLAMC")
HOSTS = {"nsearchives.nseindia.com", "nsearchives.nseindia.in", "www.nseindia.com", "archives.nseindia.com"}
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

def fetch(symbol, start, end):
    params = urllib.parse.urlencode({"index": "equities", "symbol": symbol,
                                    "from_date": start.strftime("%d-%m-%Y"), "to_date": end.strftime("%d-%m-%Y")})
    url = "https://www.nseindia.com/api/corporate-announcements?" + params
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "IgnitedMinds-PPA-disclosure-monitor/1.0"})
    with urllib.request.urlopen(request, timeout=25) as response:
        final = urllib.parse.urlsplit(response.geturl())
        if final.scheme != "https" or final.hostname != "www.nseindia.com" or "json" not in response.headers.get("Content-Type", "").lower():
            raise ValueError("Unexpected exchange response origin or content type")
        raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("Exchange response exceeds size limit")
        return json.loads(raw)

def discover(today, get=fetch, pause=time.sleep):
    start = today - dt.timedelta(days=120)
    results, status = [], {}
    for i, symbol in enumerate(SYMBOLS):
        if i:
            pause(2)
        try:
            rows = candidates(get(symbol, start, today), symbol, start, today)
            results.extend(rows)
            status[symbol] = {"status": "ok", "candidates": len(rows)}
        except (OSError, ValueError, TypeError) as error:
            status[symbol] = {"status": "unavailable", "reason": type(error).__name__}
    return {"asOf": today.isoformat(), "scope": "public filing candidates only; not financial evidence",
            "issuers": status, "candidates": results}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    report = discover(today)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"issuers": report["issuers"], "total": len(report["candidates"])}))
    return int(any(x["status"] != "ok" for x in report["issuers"].values()))

if __name__ == "__main__":
    raise SystemExit(main())
