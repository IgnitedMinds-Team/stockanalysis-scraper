// Aggregate read-only audit of the actual GitHub database with the candidate engine.
// Never print tickers or source records to the public workflow log.
import {pathToFileURL} from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';
const app=path.resolve(process.argv[2]);
const {readScreenRows,pageScreenRows}=await import(pathToFileURL(path.join(app,'api/us-stocks.js')));
const metrics=['cmp','market_cap','pe','industry_pe','peg'];
const fundamental=['revenue','net_profit','eps','opm','roe','roce','debt_to_equity'];
const count=(items,key)=>items.reduce((a,x)=>{const k=key(x);a[k]=(a[k]||0)+1;return a;},{});
for(const exchange of ['NYSE','NASDAQ']){
 const rows=await readScreenRows([exchange]);
 assert.ok(rows.length>1000);
 assert.equal(rows.length,new Set(rows.map(r=>r.exchange+'|'+r.ticker)).size);
 assert.ok(rows.every(r=>r.exchange===exchange&&r.screen?.rounds?.length===3));
 const pageSizes=[];let offset=0,readCount=0;
 while(offset!==null){const p=pageScreenRows(rows,offset,250);readCount+=p.rows.length;pageSizes.push(Buffer.byteLength(JSON.stringify(p)));offset=p.nextOffset;}
 assert.equal(readCount,rows.length);
 assert.ok(Math.max(...pageSizes)<4000000,'Screen page size exceeds safety budget');
 const eligible=rows.filter(r=>r.screen.rankEligible);
 assert.equal(eligible.length,rows.filter(r=>Number.isFinite(r.rank)).length);
 assert.ok(rows.filter(r=>Number.isFinite(r.rank)).every(r=>r.identityVerified&&r.screen.overall!=='Rejected'));
 const coverage=Object.fromEntries(metrics.map(k=>[k,rows.filter(r=>Number.isFinite(r[k])).length]));
 assert.ok(metrics.every(k=>coverage[k]>0),'Missing production valuation field');
 const summary={exchange,total:rows.length,verified:rows.filter(r=>r.identityVerified).length,coverage,
   fundamentals:Object.fromEntries(fundamental.map(k=>[k,rows.filter(r=>Number.isFinite(r.latest?.[k])).length])),
   rounds:[0,1,2].map(i=>rows.filter(r=>r.screen.rounds[i]).length),overall:count(rows,r=>r.screen.overall),
   ranked:eligible.length,review:rows.filter(r=>r.screen.reviewEligible).length,
   missingCap:count(rows.filter(r=>!Number.isFinite(r.market_cap)),r=>r.cap_recovery_reason||r.market_recovery_reason||'unknown'),
   rankBlockers:count(rows.filter(r=>r.screen.overall!=='Rejected').flatMap(r=>r.screen.rounds.flatMap(q=>q?.checks||[])).filter(c=>c.kind==='unknown'),c=>c.id),
   maxPageBytes:Math.max(...pageSizes)};
 console.log('US_SCREEN_AUDIT '+JSON.stringify(summary));
}

// Candidate branches with thematic screening also receive a live, read-only
// per-theme audit. Older app revisions remain supported.
const themeAudit=path.join(app,'scripts','audit-us-themes.mjs');
const {access}=await import('node:fs/promises');
const hasThemes=await access(themeAudit).then(()=>true,()=>false);
if(hasThemes){
 const {spawnSync}=await import('node:child_process');
 const result=spawnSync(process.execPath,['--max-old-space-size=4096',themeAudit],{stdio:'inherit',env:process.env});
 if(result.error||result.status!==0)throw Error('Production theme audit failed');
}
