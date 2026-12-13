"""Enrich missing NSE admission dates from the official equity master; never infer incorporation."""
import csv, io, json, re, sys, urllib.request
from datetime import datetime, date
from pathlib import Path

URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
def key(name):
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\b(limited|ltd|india)\b", "", str(name or "").lower())).strip()
def enrich(root, text):
    path = root / "data/company-milestones.json"
    payload = json.loads(path.read_text())
    rows = json.loads((root / "original-screener-stocks.json").read_text())
    companies = payload["companies"]
    master = {}
    for raw in csv.DictReader(io.StringIO(text)):
        r = {k.strip(): (v or "").strip() for k,v in raw.items() if k}
        try:
            listing = datetime.strptime(r["DATE OF LISTING"], "%d-%b-%Y").date()
            symbol, isin = r["SYMBOL"], r["ISIN NUMBER"]
            if not symbol or not re.fullmatch(r"INE[A-Z0-9]{9}", isin) or not date(1994,1,1) <= listing <= date.today():
                continue
            master[symbol] = (isin, listing.isoformat(), r["NAME OF COMPANY"])
        except (KeyError, ValueError):
            continue
    if len(master) < 500:
        raise ValueError("Unexpected or incomplete NSE equity master")
    by_symbol = {v["ticker"]:v for v in companies.values() if v.get("ticker")}
    by_isin = {v["isin"]:v for v in companies.values() if v.get("isin")}
    by_name = {}
    for n,v in companies.items():
        k = key(n)
        by_name[k] = v if k not in by_name else None
    changed = 0
    for row in rows:
        symbol = str(row.get("ticker") or "").upper()
        if symbol not in master: continue
        isin, listing, name = master[symbol]
        if row.get("isin") and row["isin"] != isin: continue
        v = by_isin.get(isin) or by_symbol.get(symbol) or by_name.get(key(row["company"]))
        if v is not None and (v.get("isin",isin) != isin or v.get("ticker",symbol) != symbol): continue
        if v is None:
            if key(row["company"]) != key(name): continue
            if row["company"] in companies: continue
            v = companies[row["company"]] = {}
        before = dict(v)
        v.setdefault("ticker",symbol)
        v.setdefault("isin",isin)
        if not v.get("trading_since") or (v.get("trading_exchange") == "NSE" and "pavan130/NSELIST" in v.get("trading_source","")):
            v.update(trading_since=listing,trading_exchange="NSE",trading_source=URL,trading_source_note="Official NSE equity master: NSE admission date, not necessarily earliest historical exchange listing.")
        by_symbol[symbol]=v
        by_isin[isin]=v
        changed += before != v
    if changed:
        payload["as_of"] = date.today().isoformat()
        path.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n")
    print("Milestone records updated:",changed)
if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv)>1 else ".")
    req = urllib.request.Request(URL,headers={"User-Agent":"Mozilla/5.0","Accept":"text/csv,*/*"})
    with urllib.request.urlopen(req,timeout=60) as response:
        text = response.read().decode("utf-8-sig")
    enrich(root,text)
