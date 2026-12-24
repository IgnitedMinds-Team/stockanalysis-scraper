"""Read only the public Dolt earnings database, preserving observation and fiscal periods.
No vendor API key; no web scraping. Do not publish until source rights are reviewed.
"""
import json, math, re, sys, time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from nasdaq100_guidance import roster
def day(s):
    if not isinstance(s,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",s): raise ValueError("Invalid date")
    return date.fromisoformat(s)
def groups(values,size=12):
    for i in range(0,len(values),size):yield values[i:i+size]
def symbols_sql(values):
    if not values or len(set(values))!=len(values) or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,15}",v) for v in values):raise ValueError("Invalid roster symbols")
    return ",".join("'"+v+"'" for v in values)

URL = 'https://www.dolthub.com/api/v1alpha1/post-no-preference/earnings/master'
SOURCE = 'https://www.dolthub.com/repositories/post-no-preference/earnings'
LICENSE = 'https://creativecommons.org/licenses/by-sa/4.0/'

def query(session, sql):
    r = session.get(URL, params={'q': sql}, timeout=60, allow_redirects=False)
    if r.status_code != 200: raise RuntimeError('Consensus query HTTP failure')
    result = r.json()
    if result.get('query_execution_status') != 'Success' or not isinstance(result.get('rows'), list):
        raise ValueError('Consensus query failed')
    return result['rows']

def number(v):
    if v is None or v == 'NULL': return None
    if isinstance(v, bool): raise ValueError('Invalid numeric field')
    n = float(v)
    if not math.isfinite(n): raise ValueError('Invalid numeric field')
    return n

def collect(session, records, today, query_fn=query):
    approved = {r['identity']['ticker']: r for r in records}
    if len(approved) != 93: raise ValueError('Roster mismatch')
    symbols_sql(list(approved))
    # Weekly data. Select the newest observed AAPL record on or before today,
    # then query that exact date (indexed) rather than scanning table history.
    candidates = query_fn(session, "SELECT MAX(`date`) AS latest FROM eps_estimate WHERE `date` >= '" + (today-timedelta(days=21)).isoformat() + "' AND `date` <= '"+today.isoformat()+"' AND act_symbol='AAPL' AND period='Next Year'")
    if len(candidates) != 1: raise ValueError('No unambiguous consensus observation')
    observed = day(candidates[0]['latest'])
    if not 0 <= (today-observed).days <= 14: raise ValueError('Stale consensus observation')
    by = {}
    for batch in groups(sorted(approved), 12):
        sql = "SELECT `date`,act_symbol,period,period_end_date,consensus,`count`,high,low FROM eps_estimate WHERE `date`='"+observed.isoformat()+"' AND act_symbol IN ("+symbols_sql(batch)+") AND period IN ('Current Year','Next Year') ORDER BY act_symbol,period"
        rows = query_fn(session, sql)
        seen = set()
        for raw in rows:
            t,p = raw['act_symbol'],raw['period']
            if t not in batch or p not in ('Current Year','Next Year') or (t,p) in seen or day(raw['date']) != observed: raise ValueError('Invalid consensus row')
            seen.add((t,p))
            end = day(raw['period_end_date']); n = number(raw['consensus']); count = number(raw['count']); lo = number(raw['low']); hi = number(raw['high'])
            if count is not None and (count < 0 or count != int(count) or count > 1000): raise ValueError('Invalid analyst count')
            if end < observed-timedelta(days=120) or end > observed+timedelta(days=800): continue
            if n is not None and lo is not None and hi is not None and not lo <= n <= hi: continue
            r=approved[t]; e=r['result']['sec_evidence']; i=r['identity']
            if e.get('status')!='ok' or e.get('ticker')!=t or e.get('exchange')!=i['exchange'] or i['exchange']!='NASDAQ': continue
            dest=by.setdefault(t,{'ticker':t,'exchange':i['exchange'],'cik':int(e['cik']),'observed_at':observed.isoformat(),'periods':{}})
            dest['periods'][p]={'period_end':end.isoformat(),'eps':n,'analysts':count,'low':lo,'high':hi}
        time.sleep(.15)
    # Coverage failures must not erase a better existing snapshot.
    if sum('Next Year' in r['periods'] for r in by.values()) < 85: raise ValueError('Unexpectedly low next-year coverage')
    return {'version':1,'source':SOURCE,'license':LICENSE,'collected_at':datetime.now(timezone.utc).isoformat(),'observed_at':observed.isoformat(),'records':[by[t] for t in sorted(by)]}

def main(root, approved_path):
    import requests
    root=Path(root); records=roster(root,json.loads(Path(approved_path).read_text()))
    with requests.Session() as s: data=collect(s,records,datetime.now(timezone.utc).date())
    path=root/'analyst-consensus.json'
    if path.exists():
        old=json.loads(path.read_text())
        if data['observed_at']<old['observed_at']: raise ValueError('Older consensus snapshot')
    path.write_text(json.dumps(data,allow_nan=False,separators=(',',':'))+'\n')
    print('CONSENSUS_COVERAGE '+json.dumps({'matched':len(data['records']),'next_year':sum('Next Year' in x['periods'] for x in data['records']),'positive_next_year':sum((x['periods'].get('Next Year',{}).get('eps') or 0)>0 for x in data['records']),'observed_at':data['observed_at']}))

if __name__=='__main__': main(*sys.argv[1:])
