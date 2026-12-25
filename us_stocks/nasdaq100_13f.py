"""SEC bulk 13F holdings audit. Reports a defined subset, not total beneficial
institutional ownership. CUSIPs are used transiently for exact FIGI joins only.
No paid API, no website scraping behind access restrictions.
"""
import csv, io, json, os, re, sys, tempfile, time, zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urljoin,urlparse
from nasdaq100_guidance import roster

SEC_PAGE='https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets'
FIGI_API='https://api.openfigi.com/v3/mapping'
BASIS='SEC 13F sole-discretion shares, unamended unique manager reports; not total institutional beneficial ownership'
def d(s):
    try:return datetime.strptime(s.strip(),'%d-%b-%Y').date()
    except (ValueError,TypeError,AttributeError):return None
def valid_figi(x):return isinstance(x,str) and bool(re.fullmatch(r'[A-Z0-9]{12}',x)) and x!='000000000000'
def clean_name(n):
    n=re.sub(r'[^A-Z0-9 ]',' ',str(n).upper())
    return ' '.join(x for x in n.split() if x not in {'INC','INCORPORATED','CORP','CORPORATION','CO','COMPANY','LTD','LIMITED','PLC','COM','COMMON','STOCK','SHARES','THE'})
class Links(HTMLParser):
    def __init__(self):super().__init__();self.urls=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            href=dict(attrs).get('href','')
            u=urljoin(SEC_PAGE,href)
            if urlparse(u).netloc=='www.sec.gov' and urlparse(u).scheme=='https' and re.search(r'/form-13f-data-sets/[^/]+\.zip$',urlparse(u).path,re.I):self.urls.append(u)
def latest_download(session,agent,dest):
    headers={'User-Agent':agent,'Accept-Encoding':'gzip, deflate'}
    r=session.get(SEC_PAGE,headers=headers,timeout=60,allow_redirects=False);r.raise_for_status()
    p=Links();p.feed(r.text)
    if not p.urls:raise ValueError('SEC download list unavailable')
    url=p.urls[0]
    with session.get(url,headers=headers,stream=True,timeout=90,allow_redirects=False) as r:
        if r.status_code!=200:raise RuntimeError('SEC archive request failed')
        size=0
        with open(dest,'wb') as f:
            for chunk in r.iter_content(1024*1024):
                size+=len(chunk)
                if size>350*1024*1024:raise ValueError('SEC archive too large')
                f.write(chunk)
        if size<1024:raise ValueError('Invalid SEC archive')
    return url
def tsv(z,name,required):
    found=[x for x in z.infolist() if Path(x.filename).name.upper()==name+'.TSV']
    if len(found)!=1 or found[0].file_size>3_000_000_000:raise ValueError('Unexpected SEC archive member: '+name)
    with z.open(found[0]) as stream:
        r=csv.DictReader(io.TextIOWrapper(stream,encoding='utf-8-sig',newline=''),delimiter='\t')
        if not set(required)<=set(r.fieldnames or []):raise ValueError('Unexpected SEC column schema '+name)
        yield from r
def eligible_reports(z,today):
    submissions=list(tsv(z,'SUBMISSION',['ACCESSION_NUMBER','CIK','SUBMISSIONTYPE','PERIODOFREPORT','FILING_DATE']))
    period_candidates=[d(r['PERIODOFREPORT']) for r in submissions if r['SUBMISSIONTYPE']=='13F-HR' and d(r['PERIODOFREPORT']) and d(r['FILING_DATE']) and d(r['FILING_DATE'])<=today]
    periods=defaultdict(int)
    for p in period_candidates:
        if (p.month,p.day) in {(3,31),(6,30),(9,30),(12,31)} and 40<=(today-p).days<=160:periods[p]+=1
    if not periods:raise ValueError('No completed recent 13F reporting period')
    period=max(periods,key=lambda p:(periods[p],p))
    by=defaultdict(list)
    for r in submissions:
        if d(r['PERIODOFREPORT'])==period and d(r['FILING_DATE']) and d(r['FILING_DATE'])<=today and r['SUBMISSIONTYPE'] in {'13F-HR','13F-HR/A'}:
            if re.fullmatch(r'\d{1,10}',r['CIK']) and re.fullmatch(r'\d{10}-\d{2}-\d{6}',r['ACCESSION_NUMBER']):by[int(r['CIK'])].append(r)
    # Conservative subset: omit all managers with an amendment or ambiguous
    # multiple filings, rather than double counting or guessing amendment semantics.
    eligible={rs[0]['ACCESSION_NUMBER']:cik for cik,rs in by.items() if len(rs)==1 and rs[0]['SUBMISSIONTYPE']=='13F-HR'}
    if not eligible:raise ValueError('No eligible manager filings')
    return period,eligible,len(by)
def map_jobs(session,jobs):
    result=[]
    for i in range(0,len(jobs),10):
        batch=jobs[i:i+10]
        for attempt in range(4):
            r=session.post(FIGI_API,json=batch,timeout=40,allow_redirects=False)
            if r.status_code!=429:break
            wait=r.headers.get('Retry-After','60')
            time.sleep(min(90,max(3,int(wait))) if wait.isdigit() else 60)
        if r.status_code!=200:raise RuntimeError('OpenFIGI mapping failed')
        vals=r.json()
        if not isinstance(vals,list) or len(vals)!=len(batch):raise ValueError('OpenFIGI result mismatch')
        result.extend(vals);time.sleep(3)
    return result
def share_figis(results,ticker=None):
    values=set()
    for x in results.get('data',[]) if isinstance(results,dict) else []:
        if x.get('marketSector')!='Equity' or x.get('securityType') not in ('Common Stock','Depositary Receipt','Receipt') or ticker and x.get('ticker')!=ticker:continue
        if x.get('exchCode')!='US':continue
        figi=x.get('shareClassFIGI')
        if valid_figi(figi):values.add(figi)
    return values
def security_map(session,records,z,mapper=map_jobs):
    tickers=[r['identity']['ticker'] for r in records]
    results=mapper(session,[{'idType':'TICKER','idValue':t,'exchCode':'US','marketSecDes':'Equity'} for t in tickers])
    target={t:next(iter(v)) for t,r in zip(tickers,results) if len(v:=share_figis(r,t))==1}
    observed_figis={x.get(k) for t,r in zip(tickers,results) if t in target for x in r.get('data',[]) if x.get('shareClassFIGI')==target[t] for k in ('figi','compositeFIGI','shareClassFIGI') if valid_figi(x.get(k))}
    names=defaultdict(set)
    for r in records:
        t=r['identity']['ticker']; n=clean_name(r['identity'].get('source',{}).get('company name',''))
        if t in target and len(n)>=5:names[n].add(t)
    # Candidate CUSIPs come from exact FIGI or normalized issuer name. Names
    # never authorize a match; the reverse FIGI lookup below must confirm it.
    candidates=set()
    for r in tsv(z,'INFOTABLE',['CUSIP','FIGI','NAMEOFISSUER','SSHPRNAMTTYPE','PUTCALL']):
        c=r['CUSIP'];f=r['FIGI']
        if r['SSHPRNAMTTYPE']!='SH' or r['PUTCALL'].strip() or not re.fullmatch(r'[A-Z0-9*@#]{9}',c):continue
        if f in observed_figis or clean_name(r['NAMEOFISSUER']) in names:candidates.add(c)
    if len(candidates)>1500:raise ValueError('Ambiguous candidate universe')
    cusips=sorted(candidates)
    results=mapper(session,[{'idType':'ID_CUSIP','idValue':c,'exchCode':'US','marketSecDes':'Equity'} for c in cusips])
    inverse=defaultdict(list)
    for t,f in target.items():inverse[f].append(t)
    confirmed={}
    for c,r in zip(cusips,results):
        vs=share_figis(r)
        if len(vs)!=1:continue
        f=next(iter(vs));ts=inverse.get(f,[])
        if len(ts)==1:confirmed[c]=ts[0]
    # One current CUSIP per share class. Do not mix retired and replacement securities.
    by=defaultdict(list)
    for c,t in confirmed.items():by[t].append(c)
    return {cs[0]:t for t,cs in by.items() if len(cs)==1},target
def aggregate(z,period,reports,mapping):
    held={};ambiguous=set()
    for r in tsv(z,'INFOTABLE',['ACCESSION_NUMBER','CUSIP','SSHPRNAMTTYPE','SSHPRNAMT','PUTCALL','INVESTMENTDISCRETION','OTHERMANAGER']):
        ticker=mapping.get(r['CUSIP']);cik=reports.get(r['ACCESSION_NUMBER'])
        if not ticker or not cik or r['SSHPRNAMTTYPE']!='SH' or r['PUTCALL'].strip() or r['INVESTMENTDISCRETION']!='SOLE' or r['OTHERMANAGER'].strip():continue
        try:n=int(r['SSHPRNAMT'])
        except (ValueError,TypeError):continue
        if not 0<n<10**14:continue
        k=(ticker,cik)
        if k in held:ambiguous.add(k)
        else:held[k]=n
    sums=defaultdict(lambda:{'shares':0,'manager_count':0})
    for k,n in held.items():
        if k in ambiguous:continue
        a=sums[k[0]];a['shares']+=n;a['manager_count']+=1
    return dict(sums)
def quarter_denominator(r,period,security_name):
    if not re.search(r'\b(common stock|common shares|ordinary shares?)\b',security_name,re.I) or re.search(r'\b(class|adr|ads|depositary|depository|preferred|units?|trust)\b',security_name,re.I):return None
    e=r['result']['sec_evidence'].get('issuer_market_evidence',{})
    if e.get('single_listed_security') is not True or e.get('shares_ambiguous'):return None
    obs=[e.get('shares_outstanding'),e.get('balance_sheet_shares'),*e.get('share_observations',[])]
    valid=[x for x in obs if isinstance(x,dict) and x.get('unit')=='shares' and x.get('tag') in {'EntityCommonStockSharesOutstanding','CommonStockSharesOutstanding'} and x.get('end')==period.isoformat() and isinstance(x.get('value'),(int,float)) and not isinstance(x['value'],bool) and x['value']>0 and re.fullmatch(r'\d{10}-\d{2}-\d{6}',x.get('accession','')) and period.isoformat()<=x.get('filed','')<=date.today().isoformat()]
    if not valid:return None
    latest=max(x['filed'] for x in valid)
    facts=[x for x in valid if x['filed']==latest]
    if len({x['value'] for x in facts})!=1:return None
    # Reject materially contradictory same-quarter facts across tags, even if a later filing appeared.
    # A new exact restatement within one tag may replace an older observation.
    for tag in {x['tag'] for x in valid}:
        tagged=[x for x in valid if x['tag']==tag]
        recent=max(x['filed'] for x in tagged)
        if {x['value'] for x in tagged if x['filed']==recent}!={facts[0]['value']}:return None
    return facts[0]
def main(root,approved_path):
    import requests
    root=Path(root);records=roster(root,json.loads(Path(approved_path).read_text()))
    market=json.loads((root/'manifest.json').read_text())['market']
    verified_path=root/'market-verified.json'
    if verified_path.exists():
        checked=json.loads(verified_path.read_text())
        if checked.get('split_checked') is True and checked.get('as_of','')>=market.get('as_of',''):market=checked
    names={q['ticker']:q['security_name'] for q in market['records']}
    with requests.Session() as session,tempfile.TemporaryDirectory() as work:
        filepath=Path(work)/'13f.zip';url=latest_download(session,os.environ['SEC_USER_AGENT'],filepath)
        with zipfile.ZipFile(filepath) as z:
            period,reports,total=eligible_reports(z,date.today())
            mapping,figis=security_map(session,records,z)
            totals=aggregate(z,period,reports,mapping)
    out=[]
    for r in records:
        t=r['identity']['ticker'];v=totals.get(t)
        if not v:continue
        f=quarter_denominator(r,period,names.get(t,''))
        pct=100*v['shares']/f['value'] if f and v['shares']<=f['value'] else None
        out.append({'ticker':t,'exchange':'NASDAQ','cik':int(r['result']['sec_evidence']['cik']),'share_class_figi':figis[t],**v,'share_pct':pct,'denominator':f if pct is not None else None})
    if not out or len(reports)<100:raise ValueError('Insufficient verified 13F evidence; prior snapshot retained')
    snapshot={'version':1,'source':SEC_PAGE,'archive':url,'mapping_source':'https://www.openfigi.com/api/documentation','basis':BASIS,'collected_at':datetime.now(timezone.utc).isoformat(),'period':period.isoformat(),'eligible_managers':len(reports),'observed_managers':total,'records':out}
    dest=root/'ownership-13f.json'
    if dest.exists() and json.loads(dest.read_text())['period']>snapshot['period']:raise ValueError('Older ownership period')
    dest.write_text(json.dumps(snapshot,allow_nan=False,separators=(',',':'))+'\n')
    print('OWNERSHIP_13F_AUDIT '+json.dumps({'matched':len(out),'exact_denominator':sum(x['share_pct'] is not None for x in out),'eligible_managers':len(reports),'observed_managers':total,'period':snapshot['period']}))
if __name__=='__main__':main(*sys.argv[1:])
