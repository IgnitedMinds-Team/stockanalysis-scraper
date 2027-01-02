"""Collect licensed daily candles using the existing protected market-data credential."""
import csv
import io
import json
import math
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from nasdaq100_finviz_elite import fetch_csv, make_snapshot, fetch
from nasdaq100_guidance import roster
from nasdaq100_market import collect_target_market
import requests

ENDPOINT = "https://elite.finviz.com/export/stock"
FIELDS = ("Open", "High", "Low", "Close", "Volume")


def candle_history(payload, verified, reference, now):
    reader = csv.DictReader(io.StringIO(payload))
    if not {"Date", *FIELDS} <= set(reader.fieldnames or ()):
        raise ValueError("Invalid daily OHLCV headers")
    bars = {}
    cutoff = verified["as_of"]
    for row in reader:
        raw = row["Date"].strip()
        try:
            day = date.fromisoformat(raw).isoformat()
        except ValueError:
            day = datetime.strptime(raw, "%m/%d/%Y").date().isoformat()
        if day > cutoff:
            continue
        if day in bars:
            raise ValueError("Duplicate daily candle")
        values = {k: float(row[k]) for k in FIELDS}
        if (not all(math.isfinite(v) for v in values.values())
                or min(values[k] for k in FIELDS[:-1]) <= 0 or values["Volume"] < 0
                or values["Low"] > min(values["Open"], values["Close"])
                or values["High"] < max(values["Open"], values["Close"])):
            raise ValueError("Invalid daily candle")
        bars[day] = {"Date": day, **values}
    prices = [bars[d] for d in sorted(bars)[-1300:]]
    if len(prices) < 3 or prices[-1]["Date"] != cutoff:
        raise ValueError("Missing verified closing session")
    independent = verified["independent_close"]
    if not math.isfinite(independent) or independent <= 0 or abs(prices[-1]["Close"] / independent - 1) > .002:
        raise ValueError("History close does not match independent quote")
    return {"version": 1, "source": "https://finviz.com/", "permission_ref": reference,
            "exchange": "NASDAQ", "ticker": verified["ticker"], "currency": "USD",
            "cik": verified["cik"], "as_of": cutoff, "collected_at": now.isoformat(),
            "verified_close": independent, "prices": prices}


def main(root, approved, output, expected_session):
    root, approved, output = map(Path, (root, approved, output))
    approved_tickers = json.loads(approved.read_text())
    records = roster(root, approved_tickers)
    reference = os.environ.get("US_FINVIZ_PERMISSION_REF", "").strip()
    token = os.environ.get("FINVIZ_API_TOKEN")
    if not reference or not token:
        raise ValueError("Market-data authorization is missing")
    expected = date.fromisoformat(expected_session)
    # Independently retrieve the current completed close just for this chart run.
    # Never depend on, overwrite, or republish the financial market snapshot.
    with requests.Session() as session:
        market = collect_target_market(session, approved_tickers, today=expected + timedelta(days=1), require_complete=False)
    if market["as_of"] != expected_session:
        raise ValueError("Independent closing report has not reached the expected completed session")
    now = datetime.now(timezone.utc)
    # Verify the exact listed security and close using the existing screener validation.
    snapshot, _ = make_snapshot(fetch((r["identity"]["ticker"] for r in records), token),
                                records, market, reference, now, history_security_types=True)
    closes = {r["ticker"]: r["close"] for r in market["records"]
              if r["exchange"] == "NASDAQ" and r["as_of"] == snapshot["as_of"]}
    output.mkdir(parents=True, exist_ok=True)
    successes, failed = [], []
    for item in snapshot["records"]:
        ticker = item["ticker"]
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,24}", ticker):
            continue
        time.sleep(1)
        try:
            payload = fetch_csv(ENDPOINT, {"t": ticker, "ty": "c", "p": "d", "r": "max"}, token)
            data = candle_history(payload, {**item, "independent_close": closes[ticker]}, reference, now)
            (output / (ticker + ".json")).write_text(json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n")
            successes.append(ticker)
        except (ValueError, KeyError, TypeError):
            failed.append(ticker)
    print(json.dumps({"history_verified": len(successes), "history_failed": failed, "not_verified": sorted(set(approved_tickers) - set(successes)),
                      "roster": len(records), "eligible": len(snapshot["records"]), "as_of": snapshot["as_of"]}))
    if not successes:
        raise ValueError("No verified daily history collected")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except ValueError as exc:
        sys.exit(str(exc))
