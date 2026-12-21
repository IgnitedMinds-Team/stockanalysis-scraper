"""Read-only universe reconciliation with reversible quarantine, not deletion."""
import csv,io,json,re,hashlib,os
from collections import Counter,defaultdict
from datetime import datetime,date,timedelta
from pathlib import Path
from identity_fallback import name_key

KEY_RE=re.compile(r"^[A-Z0-9][A-Z0-9. /-]{0,24}$")
REASONS={"verified_exchange_duplicate","verified_exchange_migration","outside_supported_exchange","no_current_listing_evidence"}
EXCHANGES={"NASDAQ","NYSE"}
def key(row):return row["exchange"],row["ticker"]
def canonical(t):return str(t or "").strip().upper().replace("-",".")

def parse_directory(raw,kind,now=None):
    now=now or date.today()
    footer=re.search(r"File Creation Time:\s*(\d{8})\d{2}:?\d{2}",raw)
    if not footer:raise ValueError("Missing directory timestamp")
    day=datetime.strptime(footer[1],"%m%d%Y").date()
    if not now-timedelta(days=7)<=day<=now+timedelta(days=1):raise ValueError("Stale directory")
    result=defaultdict(list)
    for r in csv.DictReader(io.StringIO(raw),delimiter="|"):
        if r.get("Test Issue")!="N":continue
        market="NASDAQ" if kind=="NASDAQ" else {"N":"NYSE"}.get(r.get("Exchange"),"OTHER:"+str(r.get("Exchange","")))
        if market.startswith("OTHER:") and market not in {"OTHER:A","OTHER:P","OTHER:Z","OTHER:V","OTHER:M","OTHER:T","OTHER:U"}:
            market="OTHER:unknown"
        names=[r.get("Symbol")] if kind=="NASDAQ" else [r.get("ACT Symbol"),r.get("CQS Symbol"),r.get("NASDAQ Symbol"),r.get("Nasdaq Symbol")]
        entry=(market,r.get("Security Name",""),r.get("ETF")=="Y")
        for t in {canonical(x) for x in names if x}:
            if entry not in result[t]:result[t].append(entry)
    return result,day.isoformat()

def directory_snapshot():
    import requests
    result=defaultdict(list);dates={}
    for kind,file in (("NASDAQ","nasdaqlisted.txt"),("OTHER","otherlisted.txt")):
        r=requests.get("https://www.nasdaqtrader.com/dynamic/SymDir/"+file,timeout=60,allow_redirects=False)
        r.raise_for_status()
        if r.status_code!=200:raise ValueError("Invalid directory response")
        rows,day=parse_directory(r.text,kind)
        if len(rows)<500:raise ValueError("Directory unexpectedly small")
        dates[kind]=day
        for t,entries in rows.items():
            for e in entries:
                if e not in result[t]:result[t].append(e)
    return result,dates

def validate_manifest(m):
    if not isinstance(m,dict) or m.get("version")!=1 or not re.fullmatch(r"[a-f0-9]{40}",m.get("snapshot_ref","")) or not isinstance(m.get("excluded"),list) or len(m["excluded"])>20000:raise ValueError("Invalid reconciliation manifest")
    seen=set()
    for e in m["excluded"]:
        k=key(e);reason=e.get("reason")
        if k in seen or k[0] not in EXCHANGES or not KEY_RE.fullmatch(k[1]) or reason not in REASONS:raise ValueError("Invalid reconciliation entry")
        seen.add(k)
        target=e.get("target_exchange")
        if reason in {"verified_exchange_duplicate","verified_exchange_migration"}:
            if target not in EXCHANGES or target==k[0]:raise ValueError("Invalid migration destination")
        elif target is not None:raise ValueError("Unexpected destination")
    if any((e.get("target_exchange"),e["ticker"]) in seen for e in m["excluded"]):raise ValueError("Migration target is excluded")
    return m

def collection_rows(rows,root,exchange):
    """Apply approved metadata only; retain workbook and historical records."""
    root=Path(root);p=root/"index.json"
    manifest=json.loads(p.read_text()).get("reconciliation") if p.is_file() else None
    if manifest is None:return [r for r in rows if exchange=="All" or r["exchange"]==exchange]
    validate_manifest(manifest)
    by_key={key(r):r for r in rows}
    for e in manifest["excluded"]:
        k=key(e)
        if k not in by_key:continue
        # A newly verified historical identity must never be silently hidden.
        p=root/"records"/k[0]/(k[1].encode().hex()+".json")
        if p.is_file() and json.loads(p.read_text()).get("identityVerified") is True:continue
        row=by_key.pop(k)
        if e["reason"]=="verified_exchange_migration":
            target=(e["target_exchange"],k[1])
            by_key.setdefault(target,dict(row,exchange=target[0],source=dict(row.get("source",{}),exchange=target[0]),cross_exchange_conflict=False))
    counts=Counter(r["ticker"] for r in by_key.values())
    return [dict(r,cross_exchange_conflict=counts[r["ticker"]]>1) for r in by_key.values() if exchange=="All" or r["exchange"]==exchange]

def classify(row,old,entries,sec_tickers,quote_keys):
    k=key(row);t=canonical(k[1]);matches=entries.get(t,[])
    if old.get("identityVerified") is True:return "verified_preserve",None
    markets={m[0] for m in matches}
    if len(matches)>1:return "ambiguous_directory",None
    if k[0] in markets:return ("listed_etf" if matches[0][2] else "same_exchange"),matches[0]
    if len(markets)==1:
        m=matches[0]
        if m[0] in EXCHANGES:return "other_exchange",m
        # Explicit other exchange is not "delisted"; still require no conflicting current price or SEC listing.
        if m[0]!="OTHER:unknown" and t not in sec_tickers and k not in quote_keys:return "outside_supported_exchange",m
        return "outside_exchange_conflict",m
    if t not in sec_tickers and k not in quote_keys:return "no_current_listing_evidence",None
    return "absent_but_conflicting_evidence",None

def run(root,ref,output=None):
    import base64,gzip
    from collect import universe
    from recovery import recovery_rows
    from edgar import Edgar
    root=Path(root);all_rows=universe((root/"universe.xlsx").read_bytes(),"All")
    rows=recovery_rows(all_rows,root);keys={key(r) for r in all_rows}
    directory,dates=directory_snapshot()
    agent=Edgar(os.environ["SEC_USER_AGENT"])
    agent.listing_directories={x:{} for x in EXCHANGES}
    for t,entries in directory.items():
        if len(entries)==1 and entries[0][0] in EXCHANGES:
            ex,name,etf=entries[0];agent.listing_directories[ex][t]={"name":name,"etf":etf}
    idx=agent.get("https://www.sec.gov/files/company_tickers_exchange.json")
    agent.index=[dict(zip(idx["fields"],x)) for x in idx["data"]]
    agent.alternative_index=list(agent.get("https://www.sec.gov/files/company_tickers.json").values())
    sec_tickers={canonical(x.get("ticker")) for x in agent.index+agent.alternative_index}
    q=json.loads((root/"market"/"quotes.json").read_text())
    if q.get("encoding")=="gzip-base64":q=json.loads(gzip.decompress(base64.b64decode(q["data"])))
    if q.get("version")!=2 or not date.today()-timedelta(days=7)<=date.fromisoformat(q["as_of"])<=date.today():raise ValueError("Stale market snapshot")
    quote_keys={(x["exchange"],x["ticker"]) for x in q["records"]}
    def read_record(k):
        p=root/"records"/k[0]/(k[1].encode().hex()+".json")
        return json.loads(p.read_text()) if p.is_file() else {}
    exclusions=[];classes=Counter();actions=Counter();errors=Counter();reasons=Counter()
    for r in rows:
        k=key(r);old=read_record(k);status,listing=classify(r,old,directory,sec_tickers,quote_keys);classes[status]+=1
        if status in {"outside_supported_exchange","no_current_listing_evidence"}:
            # Candidate for reversible quarantine, not a confirmed delisting.
            exclusions.append({"exchange":k[0],"ticker":k[1],"reason":status});actions[status]+=1;continue
        if status not in {"same_exchange","other_exchange"}:continue
        target=listing[0]
        if listing[2]:actions["fund_requires_review"]+=1;continue
        if name_key((r.get("source") or {}).get("company name"))!=name_key(listing[1]):
            actions["name_mismatch_requires_review"]+=1;continue
        candidate=dict(r,exchange=target,cross_exchange_conflict=False)
        try:
            evidence=agent.collect(candidate)
            if evidence.get("status")!="ok":
                reasons[evidence.get("identity_reason","unresolved")]+=1;continue
            cik=evidence.get("cik")
            prior=(old.get("secEvidence") or {}).get("cik")
            if prior and str(prior)!=str(cik):actions["issuer_change_requires_review"]+=1;continue
            has_financials=bool(evidence.get("annual") or evidence.get("quarterly") or evidence.get("native_financial_evidence"))
            if evidence.get("financial_evidence_status")=="companyfacts_identity_mismatch":actions["identity_verified_financials_quarantined"]+=1
            actions["verified_with_financials" if has_financials else "verified_identity_only"]+=1
            if target==k[0]:actions["same_exchange_recovery"]+=1;continue
            tk=(target,k[1]);existing=read_record(tk)
            if tk in keys:
                if existing.get("identityVerified") is not True or str((existing.get("secEvidence") or {}).get("cik"))!=str(cik):
                    actions["target_duplicate_requires_review"]+=1;continue
                reason="verified_exchange_duplicate"
            else:reason="verified_exchange_migration"
            exclusions.append({"exchange":k[0],"ticker":k[1],"reason":reason,"target_exchange":target});actions[reason]+=1
        except Exception as exc:
            kind=type(exc).__name__;errors[kind if kind in {"ValueError","RuntimeError","KeyError","TypeError","HTTPError","ReadTimeout","Timeout","ConnectionError","JSONDecodeError"} else "OtherError"]+=1
    manifest=validate_manifest({"version":1,"snapshot_ref":ref,"excluded":sorted(exclusions,key=key)})
    digest=hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    print("US_UNIVERSE_RECONCILIATION "+json.dumps({"targets":len(rows),"directory_dates":dates,"quote_date":q["as_of"],"classifications":classes,"proposed_actions":actions,"unresolved_reasons":reasons,"source_errors":errors,"proposed_exclusions":len(exclusions),"plan_sha256":digest,"production_changed":False},sort_keys=True),flush=True)
    if errors:raise SystemExit(1)
    if output is not None:
        p=Path(output)
        with p.open('x') as out:json.dump(manifest,out,sort_keys=True,separators=(',',':'))
        p.chmod(0o600)

if __name__=="__main__":
    import sys
    try:run(sys.argv[1],sys.argv[2],sys.argv[3] if len(sys.argv)>3 else None)
    except Exception:
        print("US_UNIVERSE_RECONCILIATION_ERROR",flush=True);sys.exit(1)
