"""Private, read-only 10-symbol Finnhub API entitlement and field-coverage audit.
Never log keys, raw responses, or market-data values; no files are published.
"""
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

TICKERS = ('MSFT','NVDA','ADBE','ADP','ABNB','AEP','ALAB','CRWD','DASH','CMCSA')
BASE = 'https://finnhub.io/api/v1'
ENDPOINTS = {
    'profile': ('/stock/profile2', {}),
    'metrics': ('/stock/metric', {'metric':'all'}),
    'quote': ('/quote', {}),
    'eps_estimates': ('/stock/eps-estimate', {'freq':'annual'}),
    'ownership_list': ('/stock/ownership', {'limit':10}),
}
# Candidate names, not an assertion of equivalence or availability on free tier.
# Report exact field name, never assume a generic PEG is forecast-based.
FIELDS = {
    'trailing_pe_candidates': ('peTTM','peBasicExclExtraTTM','peExclExtraTTM','peInclExtraTTM','trailingPE','trailingPeRatio'),
    'forward_pe_candidates': ('forwardPE','forwardPeRatio','peForward','forwardPEratio'),
    'peg_candidates': ('pegRatio','pegTTM','pegRatioTTM','pegForward','forwardPegRatio','pegRatioForward'),
    'debt_equity_candidates': ('totalDebt/totalEquityQuarterly','totalDebt/totalEquityAnnual','debtToEquity','debtEquityRatio','totalDebtToEquity'),
    'institutional_pct_candidates': ('institutionalOwnership','institutionalOwnershipPercentage','heldPercentInstitutions','institutionalHolding','institutionalOwnershipPercent'),
    'insider_pct_candidates': ('insiderOwnership','insiderOwnershipPercentage','heldPercentInsiders','insiderHolding','insiderOwnershipPercent'),
    'ttm_eps_candidates': ('epsTTM','epsBasicExclExtraItemsTTM','epsInclExtraItemsTTM','epsExclExtraItemsTTM'),
    'operating_margin_candidates': ('operatingMarginAnnual','operatingMarginTTM'),
    'roe_candidates': ('roeTTM','roeRfy','roeAnnual'),
    'roic_candidates': ('roicTTM','roicAnnual')
}
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def numeric(v):
    return type(v) in (float,int) and math.isfinite(v)

def fields_present(obj, names):
    return [k for k in names if numeric(obj.get(k))]

class Client:
    def __init__(self,key):
        if not key or not key.strip():
            raise ValueError('FINNHUB_API_KEY must be configured')
        self.key=key
        self.opener=build_opener(NoRedirect())
        self.last=0.0

    def get(self,name,symbol):
        path,params=ENDPOINTS[name]
        # At most 48 requests/minute; no credentials in URL.
        delay=1.25-(time.monotonic()-self.last)
        if delay>0: time.sleep(delay)
        self.last=time.monotonic()
        req=Request(BASE+path+'?'+urlencode({'symbol':symbol,**params}),
                    headers={'X-Finnhub-Token':self.key,'Accept':'application/json','User-Agent':'EquiSight-ReadOnly-Feasibility/1.0'})
        try:
            with self.opener.open(req,timeout=25) as r:
                body=r.read(2_000_001)
                if len(body)>2_000_000: return 'oversize',{}
                return 'ok',json.loads(body)
        except HTTPError as e:
            # Never print error body (could include credentials/vendor data).
            return ('authentication_failed' if e.code==401 else 'not_entitled' if e.code==403 else 'rate_limited' if e.code==429 else f'http_{e.code}'),{}
        except (URLError,TimeoutError,OSError,ValueError):
            return 'request_failed',{}

def object_or_empty(x):
    return x if isinstance(x,dict) else {}

def inspect(ticker,responses):
    states={k:v[0] for k,v in responses.items()}
    objects={k:object_or_empty(v[1]) if v[0]=='ok' else {} for k,v in responses.items()}
    for k,obj in objects.items():
        if states[k]=='ok' and (not obj or obj.get('error')):
            states[k]='empty_or_error'
    p=objects['profile']; m=objects['metrics']; q=objects['quote']
    # Quote is only attributed to an exactly matched USD NASDAQ profile.
    identity=p.get('ticker')==ticker and p.get('currency')=='USD' and 'NASDAQ' in str(p.get('exchange','')).upper() and states['profile']=='ok'
    metric_identity=m.get('symbol')==ticker and states['metrics']=='ok'
    metrics=object_or_empty(m.get('metric')) if metric_identity else {}
    fields={k: fields_present(metrics,names) if identity else [] for k,names in FIELDS.items()}
    fields['market_cap_candidates']=([f'profile.{k}' for k in fields_present(p,('marketCapitalization',))]+[f'metric.{k}' for k in fields_present(metrics,('marketCapitalization',))]) if identity else []
    fields['outstanding_shares_candidates']=[f'profile.{k}' for k in fields_present(p,('shareOutstanding',))] if identity else []
    fields['quote_price_candidates']=['quote.c'] if identity and states['quote']=='ok' and numeric(q.get('c')) and q['c']>0 and numeric(q.get('t')) and q['t']>0 else []
    e=objects['eps_estimates']; o=objects['ownership_list']
    eps=e.get('data')
    fields['annual_eps_estimate_records']=['epsAvg'] if identity and states['eps_estimates']=='ok' and e.get('symbol')==ticker and isinstance(eps,list) and any(isinstance(v,dict) and numeric(v.get('epsAvg')) and isinstance(v.get('period'),str) for v in eps) else []
    # Owner records are not a total institutional or insider percentage.
    ownership=o.get('ownership')
    fields['shareholder_list_records']=['ownership'] if identity and states['ownership_list']=='ok' and o.get('symbol')==ticker and isinstance(ownership,list) and len(ownership)>0 else []
    # Only allowlisted source field names and state codes leave the process.
    return {'ticker':ticker,'profile_identity_matched':identity,'metric_identity_matched':metric_identity,'endpoints':states,'field_candidates':fields}

def run(client):
    rows=[]
    for ticker in TICKERS:
        responses={}
        for name in ENDPOINTS:
            response=client.get(name,ticker)
            responses[name]=response
            if response[0]=='authentication_failed':
                raise RuntimeError('Finnhub authentication failed; check the configured secret')
            if response[0]=='rate_limited':
                raise RuntimeError('Finnhub rate limit reached; retry later without increasing frequency')
        row=inspect(ticker,responses)
        rows.append(row)
        print('FINNHUB_PILOT_ROW '+json.dumps(row,separators=(',',':')),flush=True)
    coverage={key:sum(bool(row['field_candidates'][key]) for row in rows) for key in rows[0]['field_candidates']}
    endpoint_coverage={name:{state:sum(row['endpoints'][name]==state for row in rows) for state in sorted({row['endpoints'][name] for row in rows})} for name in ENDPOINTS}
    summary={'tested':len(rows),'identity_matched':sum(row['profile_identity_matched'] for row in rows),'coverage_candidates':coverage,'endpoint_status':endpoint_coverage,'observed_at':datetime.now(timezone.utc).isoformat(),'note':'Candidate field presence only; no data values retained or published. Basis, freshness, and rights still require review.'}
    print('FINNHUB_PILOT_SUMMARY '+json.dumps(summary,separators=(',',':')),flush=True)
    if not any(row['profile_identity_matched'] for row in rows):
        raise RuntimeError('No verified NASDAQ identities returned; review API entitlements')

def main():
    key=os.environ.get('FINNHUB_API_KEY')
    if not key:
        print('Missing FINNHUB_API_KEY repository Actions secret',file=sys.stderr)
        return 2
    try:
        run(Client(key))
    except RuntimeError as e:
        print(str(e),file=sys.stderr)
        return 1
    return 0

if __name__=='__main__':
    sys.exit(main())
