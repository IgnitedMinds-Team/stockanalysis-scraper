"""Reuse verified SEC precision and filing parsers during dedicated full collection."""
from precision import collect_precision
from sec_research import collect as collect_research
from cover_shares import recover_cover
from datetime import date
import os
from functools import lru_cache
from recovery import quote_index

@lru_cache(maxsize=2)
def pinned_quotes(root, day):
    return quote_index(root, day)


def enrich(edgar, row, evidence):
    if evidence.get('status') != 'ok' or evidence.get('ticker') != row['ticker'] or evidence.get('exchange') != row['exchange']:
        return evidence
    if evidence.get('issuer_is_fund'):
        return evidence
    cik=evidence['cik']
    choices={'USD':evidence.get('annual',{})}
    for currency,data in evidence.get('native_financial_evidence',{}).items():
        choices[currency]=data.get('annual',{})
    currency,annual=max(choices.items(),key=lambda x:(max((p for p,v in x[1].items() if 'Total Revenue' in v and 'Net Income' in v),default=''),x[0]=='USD'))
    if annual:
        try:
            evidence['metric_precision']=collect_precision(edgar.last_facts,cik,currency,sorted(annual)[-6:])
        except Exception:
            print('US_ENRICHMENT=precision_unavailable',flush=True)
    try:
        evidence['sec_research']=collect_research(edgar,cik,row['ticker'],row['exchange'],evidence.get('issuer_market_evidence',{}).get('single_listed_security',False),sub=edgar.last_submissions)
    except Exception:
        print('US_ENRICHMENT=research_unavailable',flush=True)
    if evidence.get("issuer_market_evidence",{}).get("single_listed_security"):
        try:
            quote_date=date.fromisoformat(os.environ['US_COVERAGE_AS_OF']) if os.getenv('US_COVERAGE_SCOPE')=='shares' else None
            quotes=pinned_quotes(os.environ['US_COVERAGE_ROOT'],quote_date) if quote_date and os.getenv('US_COVERAGE_ROOT') else None
            quote=quotes.get((row['exchange'],row['ticker'])) if quotes is not None else None
            recovered=recover_cover(edgar,evidence,edgar.last_submissions,quote_date,quote)
            if recovered:
                market=evidence["issuer_market_evidence"]
                market.setdefault("share_observations",[]).append(recovered)
                prior=market.get("shares_outstanding")
                if not prior or (recovered["end"],recovered["filed"])>(prior.get("end",""),prior.get("filed","")):
                    market["shares_outstanding"]=recovered
        except Exception:
            print("US_ENRICHMENT=cover_shares_unavailable",flush=True)
    return evidence
