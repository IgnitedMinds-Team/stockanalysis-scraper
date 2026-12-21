"""Apply only the exact independently validated reconciliation to the pinned snapshot."""
import base64,gzip,hashlib,json,sys
from collections import Counter
from pathlib import Path
from universe_reconcile import validate_manifest,key

SNAPSHOT="c9a2d2c622a30c930ef0f1214509b54d5dc2feca"
DIGEST="e4cf6caf3ab181ca8a7909cb1f1d5e8a645803ed8e54f92d66c890fbcaf7efb0"
COUNTS={"no_current_listing_evidence":354,"verified_exchange_duplicate":44}

def approved(plan):
    validate_manifest(plan)
    digest=hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if plan["snapshot_ref"]!=SNAPSHOT or digest!=DIGEST or Counter(e["reason"] for e in plan["excluded"])!=COUNTS:
        raise ValueError("Current evidence does not reproduce the approved plan")
    return plan

def read(p):return json.loads(p.read_text())

def prepare(root,plan):
    root=Path(root)
    index=read(root/"index.json")
    if index.get("version")!=2 or index.get("reconciliation") is not None:
        raise ValueError("Unexpected index state")
    records={}
    for s in index["shards"]:
        obj=read(root/"index"/(s+".json"))
        if obj.get("encoding")=="gzip-base64":obj=json.loads(gzip.decompress(base64.b64decode(obj["data"])))
        for r in obj["records"]:
            k=key(r["identity"])
            if k in records:raise ValueError("Duplicate stored identity")
            records[k]=r
    if len(records)!=5077:raise ValueError("Snapshot record count differs")
    for e in plan["excluded"]:
        k=key(e)
        raw=read(root/"records"/k[0]/(k[1].encode().hex()+".json"))
        if key(raw["identity"])!=k or raw.get("identityVerified") is True or records[k].get("identityVerified") is True:
            raise ValueError("Cannot quarantine verified records")
        if e["reason"]=="verified_exchange_duplicate":
            target=(e["target_exchange"],k[1])
            target_raw=read(root/"records"/target[0]/(target[1].encode().hex()+".json"))
            if key(target_raw["identity"])!=target or any(r.get("identityVerified") is not True or r.get("lastIdentityStatus")!="ok" for r in [target_raw,records[target]]):
                raise ValueError("Missing verified duplicate destination")
            cik=(target_raw.get("secEvidence") or {}).get("cik")
            if not cik or str(cik)!=str((records[target].get("secEvidence") or {}).get("cik")):
                raise ValueError("Duplicate destination evidence differs")
    return dict(index,reconciliation=plan)

if __name__=="__main__":
    try:
        root=Path(sys.argv[1]);plan=approved(read(Path(sys.argv[2])))
        out=prepare(root,plan)
        (root/"index.json").write_text(json.dumps(out,separators=(",",":"))+"\n")
        print("US_UNIVERSE_PUBLISH_READY excluded=398 active=4679 historical=5077")
    except Exception:
        print("US_UNIVERSE_PUBLISH_REJECTED",file=sys.stderr)
        sys.exit(1)
