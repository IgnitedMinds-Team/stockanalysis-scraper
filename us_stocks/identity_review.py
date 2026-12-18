import csv,io
from collections import Counter

def directory(raw, exchange):
    rows={}
    for row in csv.DictReader(io.StringIO(raw),delimiter="|"):
        ticker=(row.get("Symbol") if exchange=="NASDAQ" else row.get("ACT Symbol")) or ""
        if not ticker or ticker.startswith("File Creation Time") or row.get("Test Issue")=="Y": continue
        if exchange=="NYSE" and row.get("Exchange")!="N": continue
        rows[ticker.strip().upper()]={"etf":row.get("ETF")=="Y","name":row.get("Security Name","")}
    return rows

def classify(ticker,exchange,directories):
    other="NYSE" if exchange=="NASDAQ" else "NASDAQ"
    current=directories[exchange].get(ticker)
    if current:
        return "listed_etf" if current["etf"] else "listed_non_etf"
    if ticker in directories[other]: return "other_exchange_directory"
    return "absent_from_directory"

def summarize(rows,directories):
    return dict(Counter(classify(r["ticker"],r["exchange"],directories) for r in rows))
