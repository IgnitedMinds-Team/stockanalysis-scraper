// Read-only historical audit. Only aggregate counts leave the private runner.
import {readFileSync,existsSync} from 'node:fs';
import {resolve,join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {isDeepStrictEqual} from 'node:util';
const [baselinePath,candidatePath,beforePath,afterPath]=process.argv.slice(2);
if(!afterPath)throw Error('Usage: baseline-app candidate-app before-data-root after-data-root');
const app=async p=>({api:await import(pathToFileURL(resolve(p,'api/us-stocks.js'))),store:await import(pathToFileURL(resolve(p,'us-stocks/github-store.js')))});
const baseline=await app(baselinePath),candidate=await app(candidatePath);
const json=p=>JSON.parse(readFileSync(p,'utf8'));
const key=r=>r.exchange+'|'+r.ticker;
const evidence=r=>r?.secEvidence?.issuer_market_evidence??null;
function load(root){
 const manifest=json(join(root,'index.json')),records=new Map(),raw=new Map();
 if(manifest.version!==2||!Array.isArray(manifest.shards))throw Error('Invalid manifest');
 for(const shard of manifest.shards){
  if(!/^(NASDAQ|NYSE)\/[a-f0-9]{2}$/.test(shard))throw Error('Invalid shard');
  for(const record of candidate.store.decodeShard(json(join(root,'index',shard+'.json'))).records){
   const id=record.identity,k=key(id);
   if(records.has(k)||id.exchange+'/'+candidate.store.shardFor(id.exchange,id.ticker)!==shard)throw Error('Index mismatch');
   records.set(k,record);
   const p=join(root,'records',id.exchange,Buffer.from(id.ticker).toString('hex')+'.json');
   if(existsSync(p)){const item=json(p);if(key(item.identity)!==k)throw Error('Raw identity mismatch');raw.set(k,item);}
  }
 }
 const quotes=candidate.store.decodeShard(json(join(root,'market','quotes.json')));
 return {records,raw,quotes};
}
const before=load(beforePath),after=load(afterPath);
if(before.quotes.as_of!==after.quotes.as_of)throw Error('Quote dates differ: compare like-for-like snapshots');
const now=Math.max(Date.parse(before.quotes.collected_at),Date.parse(after.quotes.collected_at));
const metrics=['cmp','market_cap','pe','industry_pe','peg','rank'];
const positive=v=>Number.isFinite(v)&&v>0;
const increment=(a,k)=>a[k]=(a[k]||0)+1;
function evaluate(data,engine){
 return new Map(engine.api.buildRows([...data.records.values()],now,data.quotes).map(r=>[key(r),r]));
}
function coverage(rows,exchange){
 const result={total:0,missingCap:{},shareReasons:{},securityReasons:{}};
 for(const r of rows.values()){
  if(exchange!=='All'&&r.exchange!==exchange)continue;
  result.total++;
  for(const m of metrics)if(positive(r[m]))increment(result,m);
  if(!positive(r.market_cap)){
   increment(result.missingCap,r.cap_recovery_reason||r.market_recovery_reason||'unknown');
   if(r.share_evidence_recovery_reason)increment(result.shareReasons,r.share_evidence_recovery_reason);
   if(r.security_recovery_reason)increment(result.securityReasons,r.security_recovery_reason);
  }
 }
 return result;
}
function transitions(a,b,exchange){
 const result={};
 for(const m of metrics)result[m]={gained:0,lost:0,changed:0};
 for(const [k,r] of a){
  if(exchange!=='All'&&r.exchange!==exchange)continue;
  const n=b.get(k);
  if(!n)throw Error('Existing index identity missing');
  for(const m of metrics){
   if(!positive(r[m])&&positive(n[m]))result[m].gained++;
   else if(positive(r[m])&&!positive(n[m]))result[m].lost++;
   else if(positive(r[m])&&positive(n[m])&&r[m]!==n[m])result[m].changed++;
  }
 }
 return result;
}
const oldBefore=evaluate(before,baseline),oldAfter=evaluate(after,baseline),newAfter=evaluate(after,candidate);
for(const exchange of ['NYSE','NASDAQ','All']){
 const storage={rawMissing:0,rawIndexMismatch:0,rawShareEvidenceChanged:0,indexShareEvidenceChanged:0,rawShareEvidenceUnchanged:0};
 for(const [k,r] of after.records){
  if(exchange!=='All'&&r.identity.exchange!==exchange)continue;
  const raw=after.raw.get(k);
  if(!raw)storage.rawMissing++;
  else if(!isDeepStrictEqual(evidence(raw),evidence(r)))storage.rawIndexMismatch++;
  if(!isDeepStrictEqual(evidence(before.records.get(k)),evidence(r)))storage.indexShareEvidenceChanged++;
  if(raw&&before.raw.has(k)){
   if(!isDeepStrictEqual(evidence(before.raw.get(k)),evidence(raw)))storage.rawShareEvidenceChanged++;
   else storage.rawShareEvidenceUnchanged++;
  }
 }
 console.log(JSON.stringify({exchange,quoteDate:after.quotes.as_of,storage,before:coverage(oldBefore,exchange),after:coverage(oldAfter,exchange),candidate:coverage(newAfter,exchange),refreshDelta:transitions(oldBefore,oldAfter,exchange),correctionDelta:transitions(oldAfter,newAfter,exchange)}));
}
