import base64, gzip, json, sys
from pathlib import Path
from collections import Counter
from collect import universe

def audit(root):
    expected={(r["exchange"],r["ticker"]) for r in universe((root/"universe.xlsx").read_bytes(),"All")}
    manifest=json.loads((root/"index.json").read_text())
    shards=manifest["shards"]
    if manifest["version"]!=2 or len(set(shards))!=len(shards): raise ValueError("Invalid manifest")
    indexed={}
    for part in shards:
        if not __import__("re").fullmatch(r"(NASDAQ|NYSE)/[0-9a-f]{2}",part): raise ValueError("Invalid shard")
        d=json.loads((root/"index"/(part+".json")).read_text())
        if d.get("encoding")=="gzip-base64": d=json.loads(gzip.decompress(base64.b64decode(d["data"])))
        if d["version"]!=2: raise ValueError("Invalid shard version")
        for r in d["records"]:
            k=(r["identity"]["exchange"],r["identity"]["ticker"])
            if k in indexed: raise ValueError("Duplicate index identity")
            indexed[k]=r
    counts=Counter()
    counts["cross_exchange_tickers"]=sum(n>1 for n in Counter(k[1] for k in expected).values())
    completed,failed=set(),set()
    for p in (root/"checkpoints").glob("*.json"):
        checkpoint=json.loads(p.read_text())
        completed.update(checkpoint["completed"])
        failed.update(checkpoint["failed"])
    keys={"|".join(k) for k in expected}
    counts["checkpoint_completed"]=len(completed & keys)
    counts["checkpoint_unresolved"]=len((failed-completed) & keys)
    counts["checkpoint_unattempted"]=len(keys-completed-failed)
    for k in expected:
        counts["universe"]+=1
        counts[k[0]+"_universe"]+=1
        p=root/"records"/k[0]/(k[1].encode().hex()+".json")
        if not p.is_file():
            counts["missing_record"]+=1
            continue
        r=json.loads(p.read_text())
        if (r["identity"]["exchange"],r["identity"]["ticker"])!=k: raise ValueError("Record identity mismatch")
        counts["stored"]+=1
        counts[k[0]+"_stored"]+=1
        if k not in indexed: counts["missing_index"]+=1
        if r.get("lastRefreshStatus")=="failed": counts["refresh_failed"]+=1
        if not r.get("identityVerified") or r.get("lastIdentityStatus")!="ok":
            counts["identity_unverified"]+=1
            reason=r.get("lastIdentityFailureReason")
            allowed={"ambiguous_primary_cik","universe_exchange_conflict","primary_exchange_mismatch","ticker_not_in_sec_indexes","ambiguous_alternative_cik","submissions_cik_mismatch","submissions_ticker_exchange_mismatch","unresolved"}
            counts["identity_reason_"+(reason if isinstance(reason,str) and reason in allowed else "not_retained")]+=1
            continue
        counts["identity_verified"]+=1
        sec=r.get("secEvidence") or {}
        if sec.get("status")!="ok": continue
        counts["sec_evidence"]+=1
        for period in ("annual","quarterly"):
            rows=sec.get(period) or {}
            if rows: counts[period+"_available"]+=1
            for field in ("Total Revenue","Net Income","Basic EPS","Operating Cash Flow","Total Assets"):
                if sum(isinstance(v.get(field),dict) and isinstance(v[field].get("value"),(int,float)) and not isinstance(v[field]["value"],bool) for v in rows.values())>=2: counts[period+"_"+field.replace(" ","_")+"_two_periods"]+=1
    counts["index_outside_universe"]=len(set(indexed)-expected)
    counts["indexed"]=len(indexed)
    return dict(sorted(counts.items()))

if __name__=="__main__":
    try:
        print(json.dumps(audit(Path(sys.argv[1])),sort_keys=True))
    except Exception:
        print("US_AUDIT_ERROR")
        sys.exit(1)
