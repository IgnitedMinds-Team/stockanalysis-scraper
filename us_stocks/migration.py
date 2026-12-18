"""Build a guarded migration payload without mutating the source universe."""
from datetime import datetime, timezone

def migration_payload(source, target, evidence, keys):
    old=(source["exchange"],source["ticker"])
    new=(target["exchange"],target["ticker"])
    if old not in keys or new in keys or old[0]==new[0] or old[1]!=new[1]:
        raise ValueError("Invalid migration keys")
    if evidence.get("status")!="ok" or (evidence.get("exchange"),evidence.get("ticker"))!=new:
        raise ValueError("Invalid migration evidence")
    cik=evidence.get("cik")
    if type(cik) is not int or cik<=0:
        raise ValueError("Invalid migration CIK")
    if not isinstance(evidence.get("annual"),dict) or not isinstance(evidence.get("quarterly"),dict) or not isinstance(evidence.get("filings"),list):
        raise ValueError("Invalid financial evidence")
    stamp=datetime.now(timezone.utc).isoformat()
    identity=dict(target,source=dict(target.get("source",{}),exchange=new[0]))
    return {"old_key":list(old),"new_key":list(new),"publication":{"identity":identity,"result":{"status":"ok","provider":"SEC EDGAR","collected_at":stamp,"sec_evidence":dict(evidence,collected_at=stamp)}}}


def reconcile_universe(raw, plans):
    """Prepare a replacement workbook in memory; never overwrite the input."""
    import io
    import openpyxl
    from collect import universe
    before={(r["exchange"],r["ticker"]) for r in universe(raw,"All")}
    mapping={tuple(p["old_key"]):tuple(p["new_key"]) for p in plans}
    if len(mapping)!=len(plans) or len(set(mapping.values()))!=len(plans):
        raise ValueError("Duplicate migration keys")
    if not set(mapping)<=before or set(mapping.values())&before:
        raise ValueError("Migration universe conflict")
    book=openpyxl.load_workbook(io.BytesIO(raw))
    changed=set()
    try:
        for sheet in book:
            if sheet.title.upper() not in ("NASDAQ","NYSE"): continue
            header=None
            for row in sheet.iter_rows():
                cells=[str(c.value or "").strip().lower() for c in row]
                if any(x in cells for x in ("symbol","ticker","stock symbol")) and "exchange" in cells:
                    header=cells
                    continue
                if not header: continue
                ti=next(i for i,x in enumerate(header) if x in ("symbol","ticker","stock symbol"))
                ei=header.index("exchange")
                if max(ti,ei)>=len(row): continue
                key=(str(row[ei].value or "").strip().upper().replace("NYSEFLOOR","NYSE"),str(row[ti].value or "").strip().upper())
                if key in mapping:
                    row[ei].value=mapping[key][0]
                    changed.add(key)
        if changed!=set(mapping): raise ValueError("Missing migration source")
        output=io.BytesIO()
        book.save(output)
    finally:
        book.close()
    result=output.getvalue()
    after={(r["exchange"],r["ticker"]) for r in universe(result,"All")}
    if after!=(before-set(mapping))|set(mapping.values()):
        raise ValueError("Reconciled universe mismatch")
    return result
