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
