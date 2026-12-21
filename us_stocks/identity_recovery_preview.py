"""Read-only aggregate preview; no source rows or credentials enter logs."""
import os,json,sys
from pathlib import Path
from collections import Counter
from collect import universe
from recovery import recovery_rows
from edgar import Edgar
from identity_review import live_directories,classify

def run(root):
    root=Path(root)
    rows=recovery_rows(universe((root/"universe.xlsx").read_bytes(),"All"),root)
    agent=Edgar(os.environ["SEC_USER_AGENT"])
    agent.listing_directories=live_directories()
    old_reasons=Counter();directory=Counter();outcomes=Counter();methods=Counter();new_reasons=Counter();errors=Counter()
    for r in rows:
        path=root/"records"/r["exchange"]/(r["ticker"].encode().hex()+".json")
        old=json.loads(path.read_text()) if path.is_file() else {}
        reason=old.get("lastIdentityFailureReason")
        old_reasons[reason if reason in {"ambiguous_primary_cik","universe_exchange_conflict","primary_exchange_mismatch","ticker_not_in_sec_indexes","ambiguous_alternative_cik","submissions_cik_mismatch","submissions_ticker_exchange_mismatch","unresolved"} else "other_or_missing"]+=1
        status=classify(r["ticker"],r["exchange"],agent.listing_directories)
        directory[status]+=1
        if status!="listed_non_etf":
            outcomes["not_current_company_on_expected_exchange"]+=1
            continue
        try:
            evidence=agent.collect(r)
            if evidence.get("status")=="ok":
                outcomes["verified"]+=1
                methods[(evidence.get("identity_evidence") or {}).get("method","existing_sec_index")]+=1
                outcomes["verified_with_annual"]+=bool(evidence.get("annual") or any(x.get("annual") for x in evidence.get("native_financial_evidence",{}).values()))
                outcomes["verified_with_quarterly"]+=bool(evidence.get("quarterly") or any(x.get("quarterly") for x in evidence.get("native_financial_evidence",{}).values()))
            else:
                outcomes["unresolved"]+=1
                reason=evidence.get("identity_reason")
                new_reasons[reason if reason in {"ambiguous_primary_cik","universe_exchange_conflict","primary_exchange_mismatch","ticker_not_in_sec_indexes","ambiguous_alternative_cik","submissions_cik_mismatch","submissions_ticker_exchange_mismatch","unresolved","companyfacts_identity_mismatch","issuer_change_requires_review","successor_listing_pending"} else "other"]+=1
        except Exception as exc:
            outcomes["source_error"]+=1
            k=type(exc).__name__;errors[k if k in {"ValueError","RuntimeError","KeyError","TypeError","HTTPError","ReadTimeout","Timeout","ConnectionError","JSONDecodeError"} else "OtherError"]+=1
    print("US_IDENTITY_PREVIEW "+json.dumps({"targets":len(rows),"prior_reasons":old_reasons,"directory":directory,"outcomes":outcomes,"proof_methods":methods,"unresolved_reasons":new_reasons,"source_errors":errors},sort_keys=True),flush=True)
    if errors:raise SystemExit(1)

if __name__=="__main__":
    try: run(sys.argv[1])
    except Exception:
        print("US_IDENTITY_PREVIEW_ERROR",flush=True)
        sys.exit(1)
