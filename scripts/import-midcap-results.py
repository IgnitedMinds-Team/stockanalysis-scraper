import json, pathlib, sys, re, urllib.parse, collections
source=pathlib.Path(sys.argv[1])
root=pathlib.Path(sys.argv[2])
rows=json.loads(source.read_text())
assert len(rows)==273 and len({r['isin'] for r in rows})==273
folder=root/'datasets/mid-cap'
index=json.loads((folder/'index.json').read_text())
expected=set()
for name in index['files']:
    assert re.fullmatch(r'financials-\d+\.json',name)
    keys=set(json.loads((folder/name).read_text()))
    assert not expected.intersection(keys)
    expected.update(keys)
assert len(expected)==273 and {r['isin'] for r in rows}==expected
aliases={'INE867C01010':'526433','INE738D01029':'512065'}
labels={'Industry PE':'industry_pe','Debt to equity':'debt_equity','PEG Ratio':'peg'}
def value(s):
    v=str(s).replace(',','').strip()
    return float(v) if re.fullmatch(r'-?\d+(?:\.\d+)?',v) else None
out={}
counts=collections.Counter()
for r in rows:
    assert r['status']=='Available'
    u=urllib.parse.urlsplit(r['source'])
    assert u.scheme=='https' and u.hostname=='www.screener.in'
    slug=urllib.parse.unquote(u.path).split('/')[2].upper()
    assert slug in {r['ticker'].upper(),aliases.get(r['isin'],'')}
    ratios=dict(r['ratios'])
    premium={}
    for label,key in labels.items():
        raw=ratios.get(label)
        v=value(raw)
        if v is not None:
            premium[key]={'value':v,'label':label,'raw':raw}
            counts[key]+=1
    tables={}
    for t in r['tables']:
        tables.setdefault(t['id'],[]).append([t['headers'],*t['rows']])
    assert 'profit-loss' in tables
    out[r['isin']]={'status':'Available','source':r['source'],'checked':r['checked'],'ratios':ratios,'tables':tables,'midcap_refresh':True,'premium_ratios':{'source':r['source'],'checked':r['checked'],'fields':premium}}
    if r.get('company_about'):
        out[r['isin']]['company_about']=r['company_about']
files=[]
items=sorted(out.items())
for i in range(0,len(items),50):
    name=f'financials-{i//50:03d}.json'
    target=folder/name
    temp=target.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(items[i:i+50]),ensure_ascii=False,separators=(',',':')))
    temp.replace(target)
    files.append(name)
assert set(index['files'])==set(files), 'Unexpected shard layout'
(folder/'index.json').write_text(json.dumps({'category':'Mid Cap','total':len(out),'files':files,'premium_coverage':dict(counts)},indent=2)+'\n')
print('Validated Mid Cap records:',len(out))
