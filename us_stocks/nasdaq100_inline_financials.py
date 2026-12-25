"""Exact annual filing facts for gaps in SEC's companyfacts aggregation.
No restatement guesses, inferred EPS, or mixing dimensions and currencies."""
from html.parser import HTMLParser
from datetime import date,timedelta
from decimal import Decimal,InvalidOperation
from collections import defaultdict
import re
FIELDS={
 'Total Revenue':('Revenues','SalesRevenueNet','RevenueFromContractWithCustomerExcludingAssessedTax','RevenueFromContractWithCustomerIncludingAssessedTax'),
 'Net Income':('NetIncomeLoss',),
 'Diluted EPS':('EarningsPerShareDiluted',),
 'Basic EPS':('EarningsPerShareBasic',),
 'Operating Income':('OperatingIncomeLoss',),
 'Income Before Tax':('IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest',),
 'Interest Expense':('InterestExpense','InterestAndDebtExpense','InterestExpenseNonOperating'),
 'Total Assets':('Assets',),
 'Current Liabilities':('LiabilitiesCurrent',),
 'Stockholders Equity':('StockholdersEquity',),
}
INSTANT={'Total Assets','Current Liabilities','Stockholders Equity'}
TAG_TO_LABEL={tag.lower():(label,tag) for label,tags in FIELDS.items() for tag in tags}
class Facts(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True);self.contexts={};self.units={};self.facts=[];self.context=None;self.unit=None;self.stack=[];self.skip=0;self.denominator=False
 def handle_starttag(self,tag,attrs):
  a=dict(attrs);local=tag.split(':')[-1]
  if tag in ('script','style'):self.skip+=1
  if self.skip:return
  if tag=='xbrli:context':
   self.context=a.get('id');self.contexts[self.context]={'dimension':False}
  if self.context and local in {'segment','scenario','explicitmember','typedmember'}:self.contexts[self.context]['dimension']=True
  if self.context and tag=='xbrli:identifier':self.contexts[self.context]['scheme']=a.get('scheme')
  if tag=='xbrli:unit':self.unit=a.get('id');self.units[self.unit]={'numerator':[],'denominator':[]};self.denominator=False
  if self.unit and tag=='xbrli:unitdenominator':self.denominator=True
  if self.context and tag in {'xbrli:identifier','xbrli:instant','xbrli:startdate','xbrli:enddate'} or self.unit and tag=='xbrli:measure' or tag=='ix:nonfraction':
   self.stack.append([tag,a,[],self.context,self.unit,self.denominator])
 def handle_data(self,data):
  if not self.skip:
   for item in self.stack:item[2].append(data)
 def handle_endtag(self,tag):
  if tag in ('script','style'):self.skip=max(0,self.skip-1);return
  if self.skip:return
  if self.stack and self.stack[-1][0]==tag:
   _,a,t,ctx,unit,den=self.stack.pop();v=''.join(t).strip()
   if ctx and tag.startswith('xbrli:'):self.contexts[ctx][tag.split(':')[-1]]=v
   elif unit and tag=='xbrli:measure':self.units[unit]['denominator' if den else 'numerator'].append(v.lower())
   elif tag=='ix:nonfraction':self.facts.append((a,v))
  if tag=='xbrli:context':self.context=None
  if tag=='xbrli:unitdenominator':self.denominator=False
  if tag=='xbrli:unit':self.unit=None
def _extract_periods(html,cik,filing,quarterly=False):
 source=filing.get('source','');m=re.fullmatch(r'https://www\.sec\.gov/Archives/edgar/data/'+str(cik)+r'/(\d{18})/[A-Za-z0-9_.-]+',source)
 forms={'10-K','10-K/A','10-Q','10-Q/A'} if quarterly else {'10-K','10-K/A'}
 if filing.get('form') not in forms or not m:return {}
 filed=date.fromisoformat(filing['filed']);acc=m[1];accession=acc[:10]+'-'+acc[10:12]+'-'+acc[12:]
 parser=Facts();parser.feed(html);candidates=defaultdict(list)
 for attrs,raw in parser.facts:
  name=attrs.get('name','').lower()
  if not name.startswith('us-gaap:') or name.split(':')[-1] not in TAG_TO_LABEL:continue
  label,tag=TAG_TO_LABEL[name.split(':')[-1]];ctx=parser.contexts.get(attrs.get('contextref'),{});unit=parser.units.get(attrs.get('unitref'),{})
  if ctx.get('dimension') or ctx.get('scheme')!='http://www.sec.gov/CIK' or not ctx.get('identifier','').isdigit() or int(ctx['identifier'])!=int(cik):continue
  eps=label in {'Diluted EPS','Basic EPS'}
  if quarterly and not eps:continue
  if unit!={'numerator':['iso4217:usd'],'denominator':['xbrli:shares'] if eps else []}:continue
  if attrs.get('xsi:nil')=='true' or attrs.get('format','').lower().split(':')[-1] not in ('','num-dot-decimal','numdotdecimal') or attrs.get('sign','') not in ('','-'):continue
  try:
   if label in INSTANT:
    if 'startdate' in ctx or 'enddate' in ctx:continue
    end=date.fromisoformat(ctx['instant']);start=None
   else:
    if 'instant' in ctx:continue
    start=date.fromisoformat(ctx['startdate']);end=date.fromisoformat(ctx['enddate'])
    if not ((70<=(end-start).days<=110) if quarterly else (300<=(end-start).days<=430)):continue
   if not filed-timedelta(days=1400)<=end<=filed:continue
   if not re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?',raw):continue
   scale=int(attrs.get('scale','0'))
   if not -6<=scale<=9:continue
   v=Decimal(raw.replace(',',''))*Decimal(10)**scale
   if attrs.get('sign')=='-':v=-v
   if abs(v)>10**16 or not v.is_finite():continue
   if not eps and v!=v.to_integral_value():continue
   val=float(v) if eps else int(v)
  except (KeyError,ValueError,TypeError,InvalidOperation):continue
  fact={'value':val,'unit':'USD/shares' if eps else 'USD','tag':tag,'end':end.isoformat(),'filed':filed.isoformat(),'accession':accession,'source':source}
  if start:fact['start']=start.isoformat()
  candidates[(end.isoformat(),label)].append(fact)
 result={}
 for (period,label),fs in candidates.items():
  if len({(f['value'],f.get('start')) for f in fs})!=1:continue
  fact=sorted(fs,key=lambda f:FIELDS[label].index(f['tag']))[0]
  result.setdefault(period,{})[label]=fact
 # A balance-only context must not create a new supposedly completed fiscal year.
 return {p:r for p,r in result.items() if any(k not in INSTANT for k in r)}
def extract_annual(html,cik,filing):
 return _extract_periods(html,cik,filing)
def extract_quarterly_eps(html,cik,filing):
 """Direct, undimensioned quarterly diluted/basic EPS only, never FY minus YTD."""
 return _extract_periods(html,cik,filing,quarterly=True)
def merge_missing_annual(annual,recovered):
 count=0
 for period,fields in recovered.items():
  row=annual.setdefault(period,{})
  for label,f in fields.items():
   old=row.get(label)
   # Align sources when the same fact is explicitly repeated in a newer
   # filing; never overwrite a conflicting amount or a newer filed figure.
   if not old or old.get('value')==f['value'] and old.get('unit')==f['unit'] and old.get('tag')==f['tag'] and old.get('start')==f.get('start') and old.get('filed','')<=f['filed'] and old.get('accession')!=f['accession']:
    if not old:count+=1
    row[label]=f
 return count
def recover_annual(agent,evidence,sub):
 from sec_research import filings
 annual=evidence.setdefault('annual',{})
 core={'Total Revenue','Net Income','Diluted EPS','Operating Income'}
 latest=sorted(annual)[-3:]
 # Recheck missing annual fields, and where the revenue/operating facts
 # are from different filings (a common source of unavailable OPM).
 if latest and all(core<=set(annual[p]) and annual[p]['Total Revenue'].get('accession')==annual[p]['Operating Income'].get('accession') for p in latest):return 0
 count=0
 docs=[f for f in filings(sub,evidence['cik']) if f['form'] in {'10-K','10-K/A'}][:2]
 for f in docs:
  try:count+=merge_missing_annual(annual,extract_annual(agent.get_document(f['source']),evidence['cik'],f))
  except Exception:continue
 return count


def has_contiguous_quarterly_eps(quarterly):
 """The four latest dated directly reported diluted EPS quarters must be contiguous."""
 periods=sorted(quarterly)[-4:]
 if len(periods)!=4:return False
 facts=[quarterly[p].get('Diluted EPS') or {} for p in periods]
 try:
  for period,f in zip(periods,facts):
   if f.get('tag')!='EarningsPerShareDiluted' or f.get('unit')!='USD/shares' or f.get('derivation') or f.get('end')!=period or not 70<=(date.fromisoformat(f['end'])-date.fromisoformat(f['start'])).days<=110:return False
  return all((date.fromisoformat(b['start'])-date.fromisoformat(a['end'])).days==1 for a,b in zip(facts,facts[1:]))
 except (ValueError,TypeError,KeyError):return False
def recover_quarterly_eps(agent,evidence,sub):
 from sec_research import filings
 quarterly=evidence.setdefault('quarterly',{})
 if has_contiguous_quarterly_eps(quarterly):return 0
 docs=filings(sub,evidence['cik'])
 # A directly reported Q4 fact usually lives in the annual filing. Recheck
 # at most two annual filings, followed by up to four quarterly filings.
 docs=[f for f in docs if f['form'] in {'10-K','10-K/A'}][:2]+[f for f in docs if f['form'] in {'10-Q','10-Q/A'}][:4]
 count=0
 for f in docs:
  try:
   count+=merge_missing_annual(quarterly,extract_quarterly_eps(agent.get_document(f['source']),evidence['cik'],f))
   if has_contiguous_quarterly_eps(quarterly):break
  except Exception:continue
 return count
