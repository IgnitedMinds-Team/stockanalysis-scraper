import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import {spawnSync} from 'node:child_process';
import {pathToFileURL,fileURLToPath} from 'node:url';
const app=path.resolve(process.env.US_TEST_APP||'../stockanalysis');
const {compactRecord,shardFor,encodeShard,decodeShard}=await import(pathToFileURL(path.join(app,'us-stocks/github-store.js')));
const script=fileURLToPath(new URL('./nyse_recovery.mjs',import.meta.url));
test('private NYSE batch staging is resumable and checks exact identity',()=>{
 const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'nyse-recovery-test-')),root=path.join(tmp,'us-data/v1');
 const write=(f,v)=>{fs.mkdirSync(path.dirname(f),{recursive:true});fs.writeFileSync(f,JSON.stringify(v));};
 const rec=t=>path.join(root,'records/NYSE',Buffer.from(t).toString('hex')+'.json');
 const parts=new Map(),initial=[];
 try{
  for(let i=0;i<1949;i++){
   const ticker='X'+String(i).padStart(4,'0'),identity={exchange:'NYSE',ticker};
   const row={identity,snapshots:{},observed:{},identityVerified:false},part='NYSE/'+shardFor('NYSE',ticker);
   if(!parts.has(part))parts.set(part,[]);
   parts.get(part).push(compactRecord(row));write(rec(ticker),row);initial.push(ticker);
  }
  for(const [p,records] of parts)write(path.join(root,'index',p+'.json'),JSON.parse(encodeShard({version:2,records})));
  write(path.join(root,'index.json'),{version:2,shards:[...parts.keys()]});
  const run=(op,file)=>spawnSync(process.execPath,[script,op,app,root,file],{encoding:'utf8'});
  const plan=path.join(tmp,'plan.json'),batch=path.join(tmp,'batch.json');
  assert.equal(run('plan',plan).status,0);assert.equal(JSON.parse(fs.readFileSync(plan)).length,1949);
  const ticker=initial[0],e={status:'ok',ticker,exchange:'NYSE',cik:1,source:'https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json',submissions_source:'https://data.sec.gov/submissions/CIK0000000001.json',annual:{},quarterly:{},issuer_sic:'1234',filings:[]};
  const collected_at=new Date().toISOString();
  write(batch,[{ticker,collected_at,evidence:e},{ticker:initial[1],collected_at,evidence:{status:'error'}}]);
  const result=run('apply',batch);assert.equal(result.status,0,result.stderr);
  assert.equal(JSON.parse(fs.readFileSync(rec(ticker))).identityVerified,true);
  const index=decodeShard(JSON.parse(fs.readFileSync(path.join(root,'index/NYSE',shardFor('NYSE',ticker)+'.json'))));
  assert.equal(index.records.find(r=>r.identity.ticker===ticker).secEvidence.issuer_sic,'1234');
  assert.equal(run('plan',plan).status,0);
  const pending=JSON.parse(fs.readFileSync(plan));assert.equal(pending.length,1948);assert(pending.some(r=>r.ticker===initial[1]));
  const before=JSON.parse(fs.readFileSync(rec(ticker)));
  write(batch,[{ticker,status:'ok',collected_at,precision:{version:1,cik:1,currency:'USD',annual:{},common_ttm:null}}]);
  assert.equal(run('apply-precision',batch).status,0);
  const after=JSON.parse(fs.readFileSync(rec(ticker)));
  assert.equal(after.secEvidence.metric_precision.cik,1);
  delete after.secEvidence.metric_precision;
  assert.deepEqual(after,before);
  const updated=decodeShard(JSON.parse(fs.readFileSync(path.join(root,'index/NYSE',shardFor('NYSE',ticker)+'.json'))));
  assert.equal(updated.records.find(r=>r.identity.ticker===ticker).secEvidence.metric_precision.version,1);
  write(batch,[{ticker,status:'ok',collected_at,precision:{version:1,cik:999,currency:'USD',annual:{}}}]);assert.notEqual(run('apply-precision',batch).status,0);
  write(batch,[{ticker:initial[2],collected_at,evidence:e}]);assert.notEqual(run('apply',batch).status,0);
  const research={version:1,cik:1,ticker,exchange:'NYSE',status:'ok',collected_at,ownership:{},excerpts:{},filings:[]};
  write(batch,[{ticker,collected_at,status:'ok',research}]);assert.equal(run('apply-final',batch).status,0);
  const completed=JSON.parse(fs.readFileSync(rec(ticker)));
  assert.deepEqual(completed.secEvidence.sec_research,research);
  assert.equal(completed.secEvidence.metric_precision.cik,1);
  write(batch,[{ticker,collected_at,status:'ok',research:{...research,cik:999}}]);assert.notEqual(run('apply-final',batch).status,0);
  write(batch,[{ticker,collected_at,status:'error',error_type:'ValueError',error_stage:'identity_validation'}]);assert.equal(run('apply-final',batch).status,0);
  assert.deepEqual(JSON.parse(fs.readFileSync(rec(ticker))),completed);
  const checkpoint=JSON.parse(fs.readFileSync(path.join(root,'checkpoints/nyse-valuation-v1.json')));
  assert.equal(checkpoint.records[ticker].final.error_stage,'identity_validation');

 }finally{fs.rmSync(tmp,{recursive:true,force:true});}
});

