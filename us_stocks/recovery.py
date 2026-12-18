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
