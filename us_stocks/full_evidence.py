"""Reuse verified SEC precision and filing parsers during dedicated full collection."""
from precision import collect_precision
from sec_research import collect as collect_research
from cover_shares import recover_cover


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
            recovered=recover_cover(edgar,evidence,edgar.last_submissions)
            if recovered:
                evidence["issuer_market_evidence"]["shares_outstanding"]=recovered
        except Exception:
            print("US_ENRICHMENT=cover_shares_unavailable",flush=True)
    return evidence
