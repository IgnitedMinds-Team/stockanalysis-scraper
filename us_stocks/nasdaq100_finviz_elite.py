"""Audit licensed Finviz Elite screener exports against the existing closing-price snapshot."""
import csv
import io
import json
import math
import os
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from nasdaq100_guidance import roster

ENDPOINT = "https://elite.finviz.com/export/screener"
GROUPS_ENDPOINT = "https://elite.finviz.com/export/groups"
COLUMNS = "1,3,6,7,8,9,16,20,24,26,28,33,38,40,65,129"
# Finviz uses NASD for Nasdaq listings in its quote and screener data.
NASDAQ_LABELS = {"NASDAQ", "NASD"}
KNOWN_EXCHANGE_LABELS = NASDAQ_LABELS | {"NYSE", "AMEX", "OTC"}
METRICS = {
    "close": ("Price", 1),
    "market_cap": ("Market Cap", 1_000_000),
    "shares_outstanding": ("Shares Outstanding", 1_000_000),
    "trailing_pe": ("P/E", 1),
    "eps_ttm": ("EPS (ttm)", 1),
    "forward_pe": ("Forward P/E", 1),
    "eps_growth_3_5y": ("EPS Growth Next 5 Years", 1),
    "peg": ("PEG", 1),
    "debt_to_equity": ("Total Debt/Equity", 1),
    "institutional_holding": ("Institutional Ownership", 1),
    "insider_holding": ("Insider Ownership", 1),
    "roe": ("Return on Equity", 1),
    "operating_margin": ("Operating Margin", 1),
}
NON_COMMON = re.compile(r"\b(adr|ads|depositary|depository|preferred|warrants?|rights?|units?|notes?|fund|etf)\b", re.I)
COMMON = re.compile(r"\b(common stock|common shares|ordinary shares?|class [a-z])\b", re.I)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class NoVerifiedRows(ValueError):
    def __init__(self, summary):
        super().__init__("No Finviz rows matched the approved closing-price snapshot")
        self.summary = summary


def fetch(tickers, token):
    return fetch_csv(ENDPOINT, {"type": "stocks", "v": "152", "c": COLUMNS,
                                "t": ",".join(sorted(tickers))}, token)


def fetch_csv(endpoint, parameters, token):
    if not token:
        raise ValueError("FINVIZ_API_TOKEN is missing")
    url = endpoint + "?" + urlencode({**parameters, "auth": token})
    opener = build_opener(NoRedirect())
    for attempt in range(3):
        try:
            with opener.open(Request(url, headers={"Accept": "text/csv"}), timeout=30) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError("Finviz response exceeded the size limit")
            return raw.decode("utf-8-sig")
        except HTTPError as exc:
            code = exc.code
            if code == 429 and attempt < 2:
                retry = exc.headers.get("Retry-After", "5")
                time.sleep(min(60, max(5, int(retry))) if retry.isdigit() else 5)
                continue
            raise ValueError(f"Finviz returned HTTP {code}") from None
        except (URLError, OSError, UnicodeError):
            raise ValueError("Finviz request failed or returned invalid text") from None


def number(value, scale):
    if value is None:
        return None
    value = value.strip().removesuffix("%")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", value):
        return None
    n = float(value) * scale
    return n if math.isfinite(n) else None


def sector_valuations(payload):
    rows = csv.DictReader(io.StringIO(payload))
    if not {"Name", "P/E"} <= set(rows.fieldnames or ()):
        raise ValueError("Finviz Groups response did not contain Name and P/E")
    values = {}
    for row in rows:
        sector = (row["Name"] or "").strip().casefold()
        if not sector or sector in values:
            raise ValueError("Finviz Groups returned a missing or duplicate sector")
        pe = number(row["P/E"], 1)
        values[sector] = pe if pe is not None and pe > 0 else None
    if not any(pe is not None for pe in values.values()):
        raise ValueError("Finviz Groups returned no positive sector P/E values")
    return values


def make_snapshot(payload, records, market, reference, now, sectors=None, history_security_types=False):
    if market.get("version") != 2 or market.get("split_checked") is not True:
        raise ValueError("Missing split-checked market snapshot")
    day = market["as_of"]
    if not 0 <= (now.date() - date.fromisoformat(day)).days <= 7:
        raise ValueError("Independent closing-price snapshot is stale or future-dated")
    roster_by_ticker = {r["identity"]["ticker"]: r for r in records}
    quotes = {r["ticker"]: r for r in market["records"] if r["exchange"] == "NASDAQ" and r["as_of"] == day}
    csv_rows = csv.DictReader(io.StringIO(payload))
    headers = set(csv_rows.fieldnames or [])
    if not {"Ticker", "Exchange", "Price", "P/E", "Forward P/E"} <= headers:
        raise ValueError("Finviz screener response did not contain the expected CSV headers")
    if sectors is not None and "Sector" not in headers:
        raise ValueError("Finviz screener response did not contain the Sector column")
    seen, verified = set(), []
    discrepancies = dict.fromkeys((
        "exchange", "identity", "missing_finviz_price", "missing_independent_close",
        "price_mismatch", "security_type",
    ), 0)
    returned_fields = dict.fromkeys(METRICS, 0)
    exchange_labels = dict.fromkeys(sorted(KNOWN_EXCHANGE_LABELS) + ["missing", "other"], 0)
    for raw in csv_rows:
        ticker = raw["Ticker"].strip().upper()
        if ticker not in roster_by_ticker or ticker in seen:
            raise ValueError("Finviz returned a duplicate or unexpected ticker")
        seen.add(ticker)
        fields = {key: number(raw.get(header), scale) for key, (header, scale) in METRICS.items()}
        for key, value in fields.items():
            returned_fields[key] += value is not None
        evidence = roster_by_ticker[ticker]["result"]["sec_evidence"]
        exchange = (raw["Exchange"] or "").strip().upper()
        label = exchange if exchange in KNOWN_EXCHANGE_LABELS else ("other" if exchange else "missing")
        exchange_labels[label] += 1
        if exchange not in NASDAQ_LABELS:
            discrepancies["exchange"] += 1
            continue
        if evidence.get("status") != "ok" or evidence.get("ticker") != ticker or evidence.get("exchange") != "NASDAQ":
            discrepancies["identity"] += 1
            continue
        quote = quotes.get(ticker, {})
        close, independent = fields["close"], quote.get("close")
        if not close or close <= 0:
            discrepancies["missing_finviz_price"] += 1
            continue
        if not independent:
            discrepancies["missing_independent_close"] += 1
            continue
        if abs(close / independent - 1) > .002:
            discrepancies["price_mismatch"] += 1
            continue
        name = quote.get("security_name", "")
        # A USD-listed depositary share has its own traded chart. Only history
        # mode accepts it; financial/valuation eligibility remains unchanged.
        depositary = history_security_types and bool(re.search(r"\b(?:ADR|ADS|American Depositary (?:Shares?|Receipts?))\b", name, re.I)) and not re.search(r"\b(?:preferred|warrants?|rights?|units?|notes?|fund|etf)\b", name, re.I)
        if not depositary and (NON_COMMON.search(name) or not COMMON.search(name)):
            discrepancies["security_type"] += 1
            continue
        cik = int(evidence["cik"])
        if cik <= 0:
            raise ValueError("Invalid SEC issuer in roster")
        record = {"ticker": ticker, "exchange": "NASDAQ", "currency": "USD", "cik": cik,
                  "as_of": day, "eps_next_year": None, **fields}
        sector = (raw.get("Sector") or "").strip()
        sector_pe = (sectors or {}).get(sector.casefold())
        if sector_pe is not None:
            record.update(finviz_sector=sector, sector_pe=sector_pe)
        verified.append(record)
    summary = {
        "roster": len(records), "returned": len(seen), "matched": len(verified),
        "unreturned": len(records) - len(seen), "excluded": discrepancies, "as_of": day,
        "roster_with_dated_quote": len(roster_by_ticker.keys() & quotes.keys()),
        "missing_metric_columns": sorted(key for key, (header, _) in METRICS.items() if header not in headers),
        "returned_fields": returned_fields,
        "exchange_labels": {label: count for label, count in exchange_labels.items() if count},
        "fields": {key: sum(row[key] is not None for row in verified) for key in METRICS},
        "sector_pe": sum("sector_pe" in row for row in verified),
    }
    if not verified:
        raise NoVerifiedRows(summary)
    return ({"version": 1, "source": "https://finviz.com/", "permission_ref": reference,
             "as_of": day, "collected_at": now.isoformat(), "records": sorted(verified, key=lambda x: x["ticker"])},
            summary)


def main(root, approved, output):
    root, approved, output = Path(root), Path(approved), Path(output)
    records = roster(root, json.loads(approved.read_text()))
    market = json.loads((root / "market-verified.json").read_text())
    reference = os.environ.get("US_FINVIZ_PERMISSION_REF", "").strip()
    if not reference:
        raise ValueError("US_FINVIZ_PERMISSION_REF is missing")
    token = os.environ.get("FINVIZ_API_TOKEN")
    payload = fetch((r["identity"]["ticker"] for r in records), token)
    sectors = sector_valuations(fetch_csv(GROUPS_ENDPOINT, {"g": "sector", "v": "152", "c": "1,3"}, token))
    try:
        snapshot, summary = make_snapshot(payload, records, market, reference, datetime.now(timezone.utc), sectors)
    except NoVerifiedRows as exc:
        print("FINVIZ_COVERAGE", json.dumps(exc.summary), flush=True)
        raise
    output.write_text(json.dumps(snapshot, separators=(",", ":"), allow_nan=False) + "\n")
    print("FINVIZ_COVERAGE", json.dumps(summary))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except ValueError as exc:
        sys.exit(str(exc))
