import json
import os
from datetime import date,timedelta
from pathlib import Path

def recovery_rows(rows, root):
    root=Path(root)
    selected=[]
    for row in rows:
        exchange,ticker=row["exchange"],row["ticker"]
        path=root/"records"/exchange/(ticker.encode().hex()+".json")
        if not path.is_file():
            selected.append(row)
            continue
        r=json.loads(path.read_text())
        if (r["identity"]["exchange"],r["identity"]["ticker"])!=(exchange,ticker):
            raise ValueError("Record identity mismatch")
        if not r.get("identityVerified") or r.get("lastIdentityStatus")!="ok" or r.get("lastRefreshStatus")=="failed":
            selected.append(row)
    return selected

def _fact_count(periods, aliases):
    """Count distinct reported periods, accepting verified basic OR diluted EPS."""
    import math
    return sum(any(isinstance(row.get(k),dict) and isinstance(row[k].get("value"),(int,float))
                   and not isinstance(row[k]["value"],bool) and math.isfinite(row[k]["value"])
                   for k in aliases) for row in (periods or {}).values())

def coverage_rows(rows, root):
    """Select only verified issuers with missing recoverable financial evidence.

    Prefer coherent reporting-currency histories; do not mark a valid diluted
    EPS series as missing merely because basic EPS was not reported. Funds
    require a different model and are left for sector-specific review.
    """
    selected=[]
    for row in rows:
        p=Path(root)/"records"/row["exchange"]/(row["ticker"].encode().hex()+".json")
        if not p.is_file(): continue
        r=json.loads(p.read_text())
        if (r["identity"]["exchange"],r["identity"]["ticker"])!=(row["exchange"],row["ticker"]):
            raise ValueError("Record identity mismatch")
        if not r.get("identityVerified") or r.get("lastIdentityStatus")!="ok": continue
        sec=r.get("secEvidence") or {}
        if sec.get("issuer_is_fund"): continue
        if os.getenv("US_COVERAGE_SCOPE","financial")=="shares":
            evidence=sec.get("issuer_market_evidence") or {}
            if not evidence.get("single_listed_security") or evidence.get("shares_ambiguous"): continue
            as_of=date.fromisoformat(os.environ["US_COVERAGE_AS_OF"])
            def fresh(key):
                try:
                    v=evidence[key]
                    end=date.fromisoformat(v["end"]);filed=date.fromisoformat(v["filed"])
                    return as_of-timedelta(days=120)<=end<=filed<=as_of and v["value"]>0
                except (KeyError,ValueError,TypeError):return False
            if not any(fresh(k) for k in ("shares_outstanding","balance_sheet_shares")):
                selected.append(row)
            continue
        currencies=[sec,*list((sec.get("native_financial_evidence") or {}).values())]
        fields=(("Total Revenue",),("Net Income",),("Diluted EPS","Basic EPS"),("Operating Cash Flow",),("Total Assets",))
        complete=any(all(_fact_count(c.get(period),aliases)>=2 for period in ("annual","quarterly") for aliases in fields) for c in currencies)
        if not complete:
            selected.append(row)
    return selected
