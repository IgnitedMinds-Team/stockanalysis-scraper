"""Collect an authorized Finviz snapshot for one exact selected US theme."""
import csv
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from nasdaq100_finviz_elite import METRICS, fetch, fetch_csv, GROUPS_ENDPOINT, sector_valuations, number

THEMES = {"nasdaq100", "quantum-computing", "semiconductors", "longevity"}
BATCH = 25

def collect(roster, token, permission, theme, request_id, progress, load=fetch, groups=None, prior=None, retry_from=""):
    if theme not in THEMES or not re.fullmatch(r"[a-f0-9-]{36}", request_id) or not permission:
        raise ValueError("Invalid collection authorization or request")
    tickers = {r["ticker"]: r["identity"] for r in roster}
    if not tickers or len(tickers) != len(roster) or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,24}", t) for t in tickers):
        raise ValueError("Invalid selected roster")
    if groups is None:
        groups = sector_valuations(fetch_csv(GROUPS_ENDPOINT, {"g": "sector", "v": "152", "c": "1,3"}, token))
    records, failed = [], []
    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    names = list(tickers)
    if retry_from:
        if not prior or prior.get("request_id") != retry_from or prior.get("theme") != theme or prior.get("version") != 1 or prior.get("source") != "https://finviz.com/" or prior.get("permission_ref") != permission or prior.get("total") != len(tickers):
            raise ValueError("Previous refresh no longer matches; run a full refresh")
        old_records, old_failed = prior.get("records", []), prior.get("failed_tickers", [])
        coverage = [r["ticker"] for r in old_records] + old_failed
        if not old_failed or len(coverage) != len(tickers) or set(coverage) != set(tickers):
            raise ValueError("Invalid previous failed-company roster; run a full refresh")
        for r in old_records:
            identity = tickers.get(r["ticker"])
            observed = r.get("collected_at", prior["collected_at"])
            timestamp = datetime.fromisoformat(observed)
            if not identity or identity["cik"] != r["cik"] or identity["exchange"] != r["exchange"] or timestamp > now or (now-timestamp).total_seconds() > 7*86400 or timestamp.date().isoformat() != r["as_of"]:
                raise ValueError("Previous successful records expired or identity changed; run a full refresh")
            records.append({**r,"collected_at":observed})
        names = old_failed
    def report():
        progress(dict(theme=theme,request_id=request_id,total=len(tickers),processed=len(records)+len(failed),updated=len(records),failed=len(failed)))
    report()
    for offset in range(0,len(names),BATCH):
        batch = names[offset:offset+BATCH]
        rows = csv.DictReader(io.StringIO(load(batch, token)))
        if not {"Ticker","Exchange","Price","P/E","Forward P/E","Market Cap"} <= set(rows.fieldnames or []):
            raise ValueError("Market provider returned invalid CSV headers")
        seen = set()
        for raw in rows:
            ticker = raw["Ticker"].strip().upper()
            if ticker not in batch or ticker in seen:
                raise ValueError("Market provider returned duplicate or unexpected ticker")
            seen.add(ticker)
            identity = tickers[ticker]
            label = (raw["Exchange"] or "").strip().upper()
            exchange = {"NASD":"NASDAQ","AMEX":"NYSE AMERICAN","NYSE MKT":"NYSE AMERICAN","NYSEAMERICAN":"NYSE AMERICAN","NYSE AMERICAN LLC":"NYSE AMERICAN"}.get(label,label)
            fields = {k:number(raw.get(header),scale) for k,(header,scale) in METRICS.items()}
            if not identity or exchange != identity["exchange"] or not fields["close"] or fields["close"] <= 0:
                failed.append(ticker)
                continue
            row = dict(ticker=ticker,exchange=exchange,cik=int(identity["cik"]),currency="USD",as_of=day,eps_next_year=None,**fields)
            sector = (raw.get("Sector") or "").strip()
            sector_pe = groups.get(sector.casefold())
            if sector_pe is not None:
                row.update(finviz_sector=sector,sector_pe=sector_pe)
            records.append(row)
        failed.extend(t for t in batch if t not in seen)
        report()
    if not records:
        raise ValueError("No verified selected companies returned usable data; existing snapshot retained")
    return dict(version=1,theme=theme,request_id=request_id,source="https://finviz.com/",permission_ref=permission,as_of=day,collected_at=now.isoformat(),total=len(tickers),records=records,failed_tickers=failed,**({"retry_from":retry_from} if retry_from else {}))

def main(root, roster_path, output, theme, request_id, retry_from=""):
    root, output = Path(root), Path(output)
    if theme not in THEMES: raise ValueError("Unknown theme")
    token, permission = os.environ.get("FINVIZ_API_TOKEN"), os.environ.get("US_FINVIZ_PERMISSION_REF")
    if not token or not permission: raise ValueError("Market collection credentials or permission unavailable")
    rel = Path("us-data/v1/themes") / theme / "finviz-progress.json"
    dest = root / rel
    def progress(p):
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text(json.dumps(p,separators=(",",":"))+"\n")
        # Only aggregate counts are committed to the protected data branch.
        subprocess.run(["git","-C",str(root),"add","--",str(rel)],check=True,capture_output=True)
        if subprocess.run(["git","-C",str(root),"diff","--cached","--quiet"],capture_output=True).returncode == 1:
            subprocess.run(["git","-C",str(root),"-c","user.name=EquiSight collector","-c","user.email=actions@users.noreply.github.com","commit","-m","US theme collection progress"],check=True,capture_output=True)
            subprocess.run(["git","-C",str(root),"push","origin","HEAD:refs/heads/us-stock-data"],check=True,capture_output=True)
        print("US_THEME_PROGRESS",p["processed"],p["total"],p["updated"],p["failed"],flush=True)
    previous=root / "us-data/v1/themes" / theme / "finviz-refresh.json"
    prior=json.loads(previous.read_text()) if retry_from and previous.is_file() else None
    snapshot=collect(json.loads(Path(roster_path).read_text()),token,permission,theme,request_id,progress,prior=prior,retry_from=retry_from)
    output.write_text(json.dumps(snapshot,separators=(",",":"),allow_nan=False)+"\n")

if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ValueError,subprocess.CalledProcessError) as exc:
        sys.exit(str(exc) if isinstance(exc,ValueError) else "Private progress publication failed")

