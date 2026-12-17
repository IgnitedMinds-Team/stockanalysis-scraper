"""Read-only live regression; no private portfolio or persistent data writes."""
import datetime, json, os, pathlib, subprocess, sys, tempfile, uuid
from financial_source_policy import financial_source_quality, financial_periods

def main():
    request_id=str(uuid.uuid4())
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        requests=root/"data/portfolio-requests"
        requests.mkdir(parents=True)
        # BSE identifier uses the same validated request shape as PPA.
        company={"ticker":"TELOGICA","isin":"INE778A01021","bse_code":"532975","url":"https://www.screener.in/company/532975/"}
        (requests/(request_id+".json")).write_text(json.dumps({"companies":[company]}))
        env=dict(os.environ,REQUEST_ID=request_id)
        env.pop("PRIVATE_REPO_TOKEN",None)
        script=pathlib.Path(__file__).with_name("refresh-portfolio-financials.py")
        subprocess.run([sys.executable,str(script),str(root)],env=env,check=True,timeout=240)
        result=json.loads((root/"data/portfolio-results"/(request_id+".json")).read_text())
        record=result["records"][0]
        if record.get("status")!="Available":raise SystemExit("Telogica financial data unavailable")
        if record.get("financial_basis")!="standalone" or record.get("source")!=company["url"]:raise SystemExit("Wrong financial reporting basis")
        tables=record["tables"]
        today=datetime.datetime.now(datetime.timezone.utc).date()
        if not financial_source_quality(tables,today)[0]:raise SystemExit("Financial statements incomplete or stale")
        for section in ("profit-loss","quarters"):
            periods=financial_periods(next(t for t in tables if t["id"]==section),today)
            print("Telogica",section,"latest reporting period",max(periods).isoformat(),flush=True)
        if record.get("premium_ratios",{}).get("source")!=record["source"]:raise SystemExit("Premium ratio basis mismatch")
        print("PASS Telogica standalone financials and same-basis ratios",flush=True)
if __name__=="__main__":
    main()
