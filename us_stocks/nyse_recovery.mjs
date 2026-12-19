// Isolated private data workspace only. No production API calls or writes.
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const [operation,app,root,arg,extra]=process.argv.slice(2);
const {mergeRecord,compactRecord,validSECIdentity,shardFor,encodeShard,decodeShard}=await import(pathToFileURL(path.resolve(app,'us-stocks/github-store.js')));
const {buildRows}=await import(pathToFileURL(path.resolve(app,'api/us-stocks.js')));
const {validateMarketSnapshot}=await import(pathToFileURL(path.resolve(app,'us-stocks/market.js')));
const read=p=>JSON.parse(fs.readFileSync(p,'utf8'));
const put=(p,raw)=>{if(Buffer.byteLength(raw)>900000)throw Error('Storage size limit');fs.mkdirSync(path.dirname(p),{recursive:true});fs.writeFileSync(p,raw);};
const key=r=>r.identity.exchange+'|'+r.identity.ticker;
const ckPath=path.join(root,'checkpoints/nyse-valuation-v1.json');
const checkpoint=()=>fs.existsSync(ckPath)?read(ckPath):{version:1,records:{}};
function load(dir){
 const manifest=read(path.join(dir,'index.json')),parts=new Map(),rows=[];
 assert.equal(manifest.version,2);assert.equal(new Set(manifest.shards).size,manifest.shards.length);
 for(const part of manifest.shards){
  assert.match(part,/^(NYSE|NASDAQ)\/[0-9a-f]{2}$/);
  const shard=decodeShard(read(path.join(dir,'index',part+'.json')));assert.equal(shard.version,2);
  for(const r of shard.records)assert.equal(part,r.identity.exchange+'/'+shardFor(r.identity.exchange,r.identity.ticker));
  parts.set(part,shard);rows.push(...shard.records);
 }
 assert.equal(new Set(rows.map(key)).size,rows.length);
 assert.equal(rows.filter(r=>r.identity.exchange==='NYSE').length,1949,'Frozen NYSE universe changed');
 return {rows,parts};
}
const {rows,parts}=load(root),ny=rows.filter(r=>r.identity.exchange==='NYSE');
const ck=checkpoint();assert.equal(ck.version,1);
const recordPath=t=>path.join(root,'records/NYSE',Buffer.from(t).toString('hex')+'.json');
const nyByTicker=new Map(ny.map(r=>[r.identity.ticker,r]));
for(const t of Object.keys(ck.records))assert(nyByTicker.has(t),'Checkpoint identity absent from universe');
const validStatus=new Set(['ok','identity_unverified','error']);
if(operation==='plan'){
 const aliases=new Set(rows.filter(r=>r.identity.exchange==='NASDAQ').map(r=>r.identity.ticker.replaceAll('-','.')));
 const fresh=t=>{const c=ck.records[t];return c&&['ok','identity_unverified'].includes(c.status)&&Date.now()-Date.parse(c.collected_at)<14*86400000&&fs.existsSync(recordPath(t));};
 const pending=ny.filter(r=>!fresh(r.identity.ticker)).map(r=>({ticker:r.identity.ticker,exchange:'NYSE',cross_exchange_conflict:aliases.has(r.identity.ticker.replaceAll('-','.'))}));
 fs.writeFileSync(arg,JSON.stringify(pending));console.log('NYSE_PENDING='+pending.length);
}else if(operation==='plan-precision'){
 const m=decodeShard(read(path.join(root,'market/quotes.json')));
 const candidates=buildRows(ny,Date.now(),m).filter(r=>{
  if(!r.identityVerified||r.issuer_type==='fund'||!r.latest?.period||!/^\w{3}$/.test(r.currency||''))return false;
  const industrial=r.issuer_type==='other'&&(!Number.isFinite(r.latest.debt_to_equity)||!Number.isFinite(r.latest.roce));
  const trailing=r.currency==='USD'&&Number.isFinite(r.market_cap)&&!Number.isFinite(r.ttm_pe)&&!Number.isFinite(r.ttm_common_pe);
  return (industrial||trailing)&&ck.records[r.ticker]?.precision?.status!=='ok';
 });
 const pending=candidates.flatMap(r=>{
  const original=nyByTicker.get(r.ticker),e=original?.secEvidence;
  if(!Number.isInteger(e?.cik)||!validSECIdentity(original.identity,{...e,filings:[]}))return [];
  return [{ticker:r.ticker,cik:e.cik,currency:r.currency,periods:r.history.slice(-6).map(x=>x.period)}];
 });
 fs.writeFileSync(arg,JSON.stringify(pending));console.log('NYSE_PRECISION_PENDING='+pending.length);
}else if(operation==='apply-precision'){
 const batch=read(arg);assert(Array.isArray(batch)&&batch.length>0&&batch.length<=100);assert.equal(new Set(batch.map(x=>x.ticker)).size,batch.length);
 const dirty=new Set();
 for(const x of batch){
  const indexed=nyByTicker.get(x.ticker);assert(indexed&&ck.records[x.ticker],'Unknown NYSE ticker');
  assert(['ok','error'].includes(x.status)&&Number.isFinite(Date.parse(x.collected_at))&&Date.parse(x.collected_at)<=Date.now()+300000);
  if(x.status==='ok'){
   const file=recordPath(x.ticker),old=read(file);assert.equal(key(old),key(indexed));
   assert(old.identityVerified&&validSECIdentity(old.identity,old.secEvidence)&&x.precision?.cik===old.secEvidence.cik&&x.precision?.version===1,'Unverified precision identity');
   assert(/^[A-Z]{3}$/.test(x.precision.currency)&&x.precision.annual&&typeof x.precision.annual==='object');
   // Supplemental proofs only. Existing financials, identity, prices and
   // collected timestamps are untouched.
   old.secEvidence.metric_precision={...x.precision,collected_at:x.collected_at};
   const p='NYSE/'+shardFor('NYSE',x.ticker),shard=parts.get(p),i=shard.records.findIndex(r=>r.identity.ticker===x.ticker);
   assert(i>=0);shard.records[i]=compactRecord(old);dirty.add(p);put(file,JSON.stringify(old));
  }
  ck.records[x.ticker].precision={status:x.status,collected_at:x.collected_at,...(x.error_type?{error_type:x.error_type}:{})};
 }
 for(const p of dirty)put(path.join(root,'index',p+'.json'),encodeShard(parts.get(p)));
 put(ckPath,JSON.stringify(ck));console.log('NYSE_PRECISION_BATCH='+batch.length);
}else if(operation==='apply'){
 const batch=read(arg);assert(Array.isArray(batch)&&batch.length>0&&batch.length<=100);assert.equal(new Set(batch.map(x=>x.ticker)).size,batch.length);
 const dirty=new Set();
 for(const x of batch){
  const indexed=nyByTicker.get(x.ticker);assert(indexed,'Unknown NYSE ticker');
  assert(validStatus.has(x.evidence?.status));assert(Number.isFinite(Date.parse(x.collected_at))&&Date.parse(x.collected_at)<=Date.now()+300000);
  const file=recordPath(x.ticker),old=read(file);
  assert.equal(key(old),key(indexed));
  let e=x.evidence;
  if(e.status==='ok'){
   assert(validSECIdentity(old.identity,e),'SEC identity mismatch');
   // A successful submission with no structured facts must not erase a verified
   // same-CIK prior financial history. Its older fact dates remain visible.
   if(!Object.keys(e.annual).length&&!Object.keys(e.quarterly||{}).length&&old.secEvidence?.cik===e.cik&&Object.keys(old.secEvidence.annual||{}).length)e={...e,annual:old.secEvidence.annual,quarterly:old.secEvidence.quarterly,native_financial_evidence:old.secEvidence.native_financial_evidence};
  }
  if(e.status!=='error'){
   const next=mergeRecord(old,{identity:old.identity,result:{provider:'SEC EDGAR',status:e.status,collected_at:x.collected_at,sec_evidence:e}});
   const p='NYSE/'+shardFor('NYSE',x.ticker),shard=parts.get(p),index=shard.records.findIndex(r=>r.identity.ticker===x.ticker);
   assert(index>=0);assert.equal(next.identityVerified,e.status==='ok');
   shard.records[index]=compactRecord(next);dirty.add(p);put(file,JSON.stringify(next));
  }
  ck.records[x.ticker]={status:e.status,collected_at:x.collected_at,...(ck.records[x.ticker]?.precision?{precision:ck.records[x.ticker].precision}:{}),...(e.error_type?{error_type:e.error_type}:{})};
 }
 for(const p of dirty)put(path.join(root,'index',p+'.json'),encodeShard(parts.get(p)));
 put(ckPath,JSON.stringify(ck));console.log('NYSE_BATCH_STAGED='+batch.length);
}else if(operation==='market-ready'){
 const file=path.join(root,'market/quotes.json'),snapshot=validateMarketSnapshot(decodeShard(read(file)));
 assert(snapshot.split_checked&&snapshot.split_coverage_start&&snapshot.records.length>=1000,'Missing split/quote evidence');
 const age=(Date.now()-Date.parse(snapshot.as_of))/86400000;
 assert(age>=0&&age<4,'Stored EOD session no longer recent enough');
 console.log('NYSE_MARKET_REUSE='+snapshot.as_of+' QUOTES='+snapshot.records.length);
}else if(operation==='market'){
 const s=validateMarketSnapshot(read(arg));assert(s.records.length>=1000);
 // A failed refresh must not overwrite previously verified, usable evidence.
 if(!s.split_checked)throw Error('Market split evidence incomplete; keep recovered SEC checkpoints');
 put(path.join(root,'market/quotes.json'),encodeShard(s));
}else if(operation==='audit'){
 const baseline=load(arg).rows,marketFile=path.join(root,'market/quotes.json');
 const previousFile=path.join(arg,'market/quotes.json');
 const previous=fs.existsSync(previousFile)?decodeShard(read(previousFile)):null;
 const fresh=decodeShard(read(marketFile));validateMarketSnapshot(fresh);
 assert(fresh.split_checked&&fresh.split_coverage_start,'Split evidence incomplete');
 assert.deepEqual(rows.map(key).sort(),baseline.map(key).sort(),'Universe changed');
 assert.deepEqual(rows.filter(r=>r.identity.exchange==='NASDAQ'),baseline.filter(r=>r.identity.exchange==='NASDAQ'),'NASDAQ index mutated');
 const metrics=['revenue','net_profit','eps','opm','roe','roce','debt_to_equity','cmp','market_cap','pe','industry_pe','peg'];
 const count=(set,field)=>set.filter(r=>Number.isFinite(r.latest?.[field]??r[field])).length;
 const summarize=(records,snapshot)=>{
  const result=buildRows(records,Date.now(),snapshot).filter(r=>r.exchange==='NYSE'),decisions={},reasons={},rounds={},issues={},valuation_bases={},review_blockers={};
  assert.equal(result.length,1949);
  const inc=(obj,k)=>obj[k]=(obj[k]||0)+1;
  for(const r of result){
   inc(decisions,r.screen.overall);inc(reasons,r.market_recovery_reason||'complete');if(Number.isFinite(r.pe))inc(valuation_bases,r.pe_basis_code||'legacy');
   for(const k of ['cap_recovery_reason','pe_recovery_reason','peg_recovery_reason'])if(r[k])inc(reasons,k+':'+r[k]);
   for(const [i,v] of r.screen.rounds.entries())if(v){inc(rounds,'round_'+(i+1));for(const c of v.checks)if(c.kind==='unknown')inc(issues,c.id);}
   if(r.rank!=null)assert(r.screen.rankEligible);if(r.screen.reviewEligible)for(const round of r.screen.rounds)for(const c of round?.checks||[])if(c.kind==='unknown')inc(review_blockers,c.id);
  }
  const eligible=records.filter(r=>r.identity.exchange==='NYSE'&&r.identityVerified&&r.lastIdentityStatus==='ok'&&validSECIdentity(r.identity,{...r.secEvidence,filings:[]}));
  return {total:result.length,coverage:Object.fromEntries(metrics.map(k=>[k,count(result,k)])),identity_verified:result.filter(r=>r.identityVerified).length,sic:eligible.filter(r=>/^\d{4}$/.test(String(r.secEvidence.issuer_sic||r.secEvidence.sic||''))).length,reported_shares:eligible.filter(r=>Number.isFinite(r.secEvidence.issuer_market_evidence?.shares_outstanding?.value)).length,decisions,rounds,valuation_bases,review_blockers,ranked:result.filter(r=>r.rank!=null).length,unranked_review:result.filter(r=>r.screen.reviewEligible).length,reasons,unknown_checks:issues};
 };
 const before=summarize(baseline,previous),after=summarize(rows,fresh),statuses={},precisionStatuses={};
 for(const c of Object.values(ck.records)){statuses[c.status]=(statuses[c.status]||0)+1;if(c.precision)precisionStatuses[c.precision.status]=(precisionStatuses[c.precision.status]||0)+1;}
 console.log(JSON.stringify({checkpoint:statuses,precision_checkpoint:precisionStatuses,market_session:fresh.as_of,split_coverage_start:fresh.split_coverage_start,before,after}));
 assert.equal(Object.keys(ck.records).length,1949,'Not all NYSE records attempted');
 // Re-read each staged full record and compare the compact index, not just output counts.
 try{
  for(const r of ny)if(ck.records[r.identity.ticker]?.status!=='error')assert.deepEqual(JSON.parse(JSON.stringify(compactRecord(read(recordPath(r.identity.ticker))))),r);
 }catch{console.error('NYSE_AUDIT_GATE=record_index_readback_failed');throw Error('Staged full-record/index mismatch');}
 console.log('NYSE_AUDIT_GATE=record_index_readback_passed');
 for(const k of ['cmp','market_cap','pe','industry_pe','peg'])if(!(after.coverage[k]>0)){console.error('NYSE_AUDIT_GATE=missing_'+k);throw Error('Missing valuation coverage');}
 if(after.coverage.debt_to_equity<before.coverage.debt_to_equity||after.coverage.roce<before.coverage.roce){console.error('NYSE_AUDIT_GATE=financial_precision_regression');throw Error('Financial coverage regressed');}
 if(after.coverage.pe<=38||after.coverage.peg<13){console.error('NYSE_AUDIT_GATE=valuation_recovery_not_improved');throw Error('Valuation recovery did not improve');}
 assert(after.sic>0&&after.reported_shares>0,'Missing issuer evidence');
}else throw Error('Unknown operation');
