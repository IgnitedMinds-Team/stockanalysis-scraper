import json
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

def coverage_rows(rows, root):
    """Select verified issuers with incomplete core annual or quarterly facts."""
    selected=[]
    for row in rows:
        p=Path(root)/"records"/row["exchange"]/(row["ticker"].encode().hex()+".json")
        if not p.is_file(): continue
        r=json.loads(p.read_text())
        if (r["identity"]["exchange"],r["identity"]["ticker"])!=(row["exchange"],row["ticker"]):
            raise ValueError("Record identity mismatch")
        if not r.get("identityVerified") or r.get("lastIdentityStatus")!="ok": continue
        sec=r.get("secEvidence") or {}
        if any(sum(isinstance(v.get(field),dict) and isinstance(v[field].get("value"),(int,float)) and not isinstance(v[field]["value"],bool) for v in (sec.get(period) or {}).values())<2 for period in ("annual","quarterly") for field in ("Total Revenue","Net Income","Basic EPS","Operating Cash Flow","Total Assets")):
            selected.append(row)
    return selected
