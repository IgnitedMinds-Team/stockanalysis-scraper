import json, os, pathlib, subprocess, sys, uuid, collections
root=pathlib.Path(sys.argv[1]).resolve()
source=pathlib.Path(sys.argv[2])
records=json.loads(source.read_text())
assert len(records)==273 and len({r['isin'] for r in records})==273
aliases={'INE726G01019':'ICICIPRULI','INE867C01010':'526433','INE738D01029':'512065'}
pending=[r for r in records if r['status']!='Available']
assert {r['isin'] for r in pending}==set(aliases), 'Unexpected retry scope'
companies=[{'ticker':aliases[r['isin']],'isin':r['isin'],'url':'https://www.screener.in/company/'+aliases[r['isin']]+'/'} for r in pending]
rid=str(uuid.uuid4())
requests=root/'data/portfolio-requests'
requests.mkdir(parents=True,exist_ok=True)
(requests/(rid+'.json')).write_text(json.dumps({'companies':companies}))
env=dict(os.environ,REQUEST_ID=rid)
env.pop('PRIVATE_REPO_TOKEN',None)
subprocess.run([sys.executable,str(pathlib.Path(__file__).with_name('refresh-portfolio-financials.py')),str(root)],env=env,check=True)
retry=json.loads((root/'data/portfolio-results'/(rid+'.json')).read_text())['records']
assert len(retry)==3 and {r['isin'] for r in retry}==set(aliases)
by_isin={r['isin']:r for r in retry}
from urllib.parse import urlsplit,unquote
for old in pending:
    new=by_isin[old['isin']]
    if new['status']=='Available':
        if unquote(urlsplit(new.get('source','')).path).split('/')[2].upper()!=aliases[old['isin']]:
            new['status']='Unavailable'
            new['error']='Unverified identity redirect'
        else:
            new['ticker']=old['ticker']
            records[records.index(old)]=new
out=root/'midcap-results'
out.mkdir(exist_ok=True)
(out/'financials.json').write_text(json.dumps(records,ensure_ascii=False))
(out/'retry-report.json').write_text(json.dumps(retry,ensure_ascii=False))
counts=collections.Counter(r['status'] for r in records)
print('Combined coverage:',dict(counts))
if counts['Available']!=273:
    raise SystemExit('Some companies remain unavailable; successful records preserved')
