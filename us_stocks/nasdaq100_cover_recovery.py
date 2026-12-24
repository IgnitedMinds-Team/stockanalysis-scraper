"""Extract only unambiguous issuer-wide DEI share counts from inline XBRL
filing covers. Companyfacts omits dimensional data; never sum share classes
or interpret a class-only fact as company-wide shares."""
from html.parser import HTMLParser
from datetime import date,timedelta
from decimal import Decimal,InvalidOperation
import re
class Cover(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.contexts={};self.units={};self.facts=[];self.context=None;self.unit=None;self.active=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);local=tag.split(':')[-1]
        if tag in ('script','style'):self.skip+=1
        if self.skip:return
        if local=='context':self.context=a.get('id');self.contexts[self.context]={'dimension':False}
        if self.context and local in {'segment','scenario','explicitmember','typedmember','startdate','enddate'}:self.contexts[self.context]['dimension']=True
        if self.context and local=='identifier':self.contexts[self.context]['scheme']=a.get('scheme')
        if local=='unit':self.unit=a.get('id');self.units[self.unit]=[]
        if self.unit and local=='divide':self.units[self.unit].append('divide')
        if self.context and local in {'identifier','instant'} or self.unit and local=='measure' or tag in {'ix:nonfraction','ix:nonnumeric'}:
            self.active.append([tag,a,[],self.context,self.unit])
    def handle_data(self,data):
        if not self.skip:
            for a in self.active:a[2].append(data)
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.skip=max(0,self.skip-1);return
        if self.skip:return
        local=tag.split(':')[-1]
        if self.active and self.active[-1][0]==tag:
            _,a,t,ctx,unit=self.active.pop();v=' '.join(''.join(t).split())
            if ctx and local in {'identifier','instant'}:self.contexts[ctx][local]=v
            elif unit and local=='measure':self.units[unit].append(v.lower())
            elif tag.startswith('ix:'):self.facts.append((a,v))
        if local=='context':self.context=None
        if local=='unit':self.unit=None
def extract_cover_shares(html,cik,ticker,filing):
    p=Cover();p.feed(html);facts=p.facts
    def tagged(name):return [(a,v) for a,v in facts if a.get('name','').lower()=='dei:'+name.lower()]
    symbols={v.strip().upper() for a,v in tagged('TradingSymbol')}
    titles={v for a,v in tagged('Security12bTitle')}
    exchanges={v.upper() for a,v in tagged('SecurityExchangeName')}
    if symbols!={ticker} or len(titles)!=1 or not exchanges or any('NASDAQ' not in e for e in exchanges):return None
    title=next(iter(titles))
    if not re.search(r'\b(common stock|common shares|ordinary shares?)\b',title,re.I) or re.search(r'\b(class|adr|ads|depositary|depository|preferred|units?|trust)\b',title,re.I):return None
    filed=date.fromisoformat(filing['filed']);found=[]
    for a,v in tagged('EntityCommonStockSharesOutstanding'):
        ctx=p.contexts.get(a.get('contextref'),{})
        if ctx.get('dimension') or ctx.get('scheme')!='http://www.sec.gov/CIK' or not ctx.get('identifier','').isdigit() or int(ctx['identifier'])!=int(cik):return None
        if p.units.get(a.get('unitref'))!=['xbrli:shares'] or a.get('sign') or a.get('xsi:nil')=='true' or a.get('format','').lower().split(':')[-1] not in ('','num-dot-decimal','numdotdecimal') or not re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?',v):return None
        try:
            end=date.fromisoformat(ctx['instant']);scale=int(a.get('scale','0'));count=Decimal(v.replace(',',''))*10**scale
            if not 0<=scale<=9 or count!=count.to_integral_value() or not 0<count<10**14 or not filed-timedelta(days=180)<=end<=filed:return None
        except (ValueError,TypeError,KeyError,InvalidOperation):return None
        found.append((end,int(count)))
    if not found or len({v for end,v in found if end==max(x[0] for x in found)})!=1:return None
    end,count=max(found)
    acc=filing['source'].split('/')[-2]
    if not re.fullmatch(r'\d{18}',acc):return None
    return {'value':count,'unit':'shares','tag':'EntityCommonStockSharesOutstanding','end':end.isoformat(),'filed':filing['filed'],'accession':acc[:10]+'-'+acc[10:12]+'-'+acc[12:],'source':filing['source']}
def recover_cover_shares(agent,cik,ticker,sub):
    from sec_research import filings
    for f in [x for x in filings(sub,cik) if x['form'] in {'10-Q','10-K','10-K/A','20-F','40-F'}][:2]:
        if date.fromisoformat(f['filed'])<date.today()-timedelta(days=180):continue
        try:
            result=extract_cover_shares(agent.get_document(f['source']),cik,ticker,f)
            if result:return result
        except Exception:continue
    return None
