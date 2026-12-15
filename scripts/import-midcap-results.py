import json, pathlib, sys, re, urllib.parse, collections
source=pathlib.Path(sys.argv[1])
root=pathlib.Path(sys.argv[2])
rows=json.loads(source.read_text())
assert len(rows)==273 and len({r['isin'] for r in rows})==273
html=(root/'index.html').read_text()
supp=set(json.loads(re.search(r'const midcapSupplement=new Set\((\[[^\]]+\])\)',html)[1]))
supp.update(['INE526E01018','INE900L01010'])
extra=json.loads(re.search(r'const supplementalListings=(\[[^\n]+\]);',html)[1])
universe=json.loads((root/'market-cap/universe.json').read_text())
expected={r[2] for r in universe if r[-1]=='Mid Cap' or r[2] in supp}|{r[1] for r in extra}
assert {r['isin'] for r in rows}==expected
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
folder=root/'market-cap'
files=[]
items=list(out.items())
for i in range(0,len(items),25):
    name=f'midcap-refresh-{i//25:03d}.json'
    (folder/name).write_text(json.dumps(dict(items[i:i+25]),ensure_ascii=False,separators=(',',':')))
    files.append(name)
(folder/'midcap-refresh-index.json').write_text(json.dumps({'total':len(out),'files':files,'source_run':49524270362,'premium_coverage':dict(counts)},indent=2))
print('Validated and converted',len(out),'records;',dict(counts))
