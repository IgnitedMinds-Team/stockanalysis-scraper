import json, re, sys, os, uuid, subprocess, pathlib, urllib.parse
root=pathlib.Path(sys.argv[1]).resolve()
html=(root/'index.html').read_text()
ids=set(json.loads(re.search(r'const midcapSupplement=new Set\((\[[^\]]+\])\)',html)[1]))
ids.update(['INE526E01018','INE900L01010'])
extra=json.loads(re.search(r'const supplementalListings=(\[[^\n]+\]);',html)[1])
universe=json.loads((root/'market-cap/universe.json').read_text())
companies={}
for rank,name,isin,symbol,cap,category in universe:
    if category=='Mid Cap' or isin in ids:
        if isin=='INE545A01024': symbol='HEGAM'
        if isin=='INE726G01019': symbol='ICICILIFE'
        companies[isin]={'ticker':symbol,'isin':isin,'url':'https://www.screener.in/company/'+urllib.parse.quote(symbol,safe='')+'/'}
for name,isin,symbol in extra:
    companies.setdefault(isin,{'ticker':symbol,'isin':isin,'url':'https://www.screener.in/company/'+urllib.parse.quote(symbol,safe='')+'/'})
assert len(companies)==273, 'Unexpected universe count'
assert all(re.fullmatch(r'[A-Z]{2}[A-Z0-9]{9}[0-9]',k) for k in companies), 'Invalid ISIN format'
out=root/'midcap-results'
out.mkdir(exist_ok=True)
requests=root/'data/portfolio-requests'
requests.mkdir(parents=True,exist_ok=True)
script=pathlib.Path(__file__).with_name('refresh-portfolio-financials.py')
all_records=[]
items=list(companies.values())
for i in range(0,len(items),100):
    batch=items[i:i+100]
    request_id=str(uuid.uuid4())
    (requests/(request_id+'.json')).write_text(json.dumps({'companies':batch}))
    env=dict(os.environ,REQUEST_ID=request_id)
    env.pop('PRIVATE_REPO_TOKEN',None)
    subprocess.run([sys.executable,str(script),str(root)],env=env,check=True)
    result=json.loads((root/'data/portfolio-results'/(request_id+'.json')).read_text())
    all_records.extend(result['records'])
    (out/'financials.json').write_text(json.dumps(all_records,ensure_ascii=False))
    print(f'Midcap progress {len(all_records)}/{len(items)}',flush=True)
    if any('rate limit' in str(r.get('error','')).lower() or 'expired session' in str(r.get('error','')).lower() for r in result['records']):
        raise SystemExit('Provider rate limit or expired session; stop before next batch')
if len(all_records)!=len(items) or any(r.get('status')!='Available' for r in all_records):
    raise SystemExit('Financial coverage incomplete; inspect results')
