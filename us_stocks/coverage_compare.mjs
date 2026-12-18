// Run only against private checkouts; report aggregate counts, never securities.
import fs from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [app,baseline,staged]=process.argv.slice(2);
if(!app||!baseline||!staged)throw Error('Three private checkout paths required');
const {decodeShard}=await import(pathToFileURL(resolve(app,'us-stocks/github-store.js')));
const {buildRows}=await import(pathToFileURL(resolve(app,'api/us-stocks.js')));
const keys=['revenue','net_profit','eps','opm','roe','roce','operating_return_on_capital','debt_to_equity','roa','net_interest_income','noninterest_income','noninterest_expense','bank_unadjusted_efficiency_ratio','credit_loss_provision','net_loans','deposits','net_loan_to_deposit_ratio','loan_loss_allowance_ratio','insurance_claims_ratio','insurance_premiums','insurance_claims','insurance_acquisition_costs','other_underwriting_expense','real_estate_assets','rental_lease_income','nim','cet1_ratio','nonperforming_loan_ratio','combined_ratio','underwriting_profit','underwriting_margin','ffo','affo','noi','market_cap','cmp','pe','industry_pe','peg','reference_price','reference_market_cap','reference_pe','reference_pb','reference_ps','reference_peg','identity','sic'];
function load(root){
 const records=[];
 for(const ex of ['NASDAQ','NYSE']){
  const dir=resolve(root,'us-data/v1/index',ex);
  for(const name of fs.readdirSync(dir).filter(x=>x.endsWith('.json'))){
   const shard=decodeShard(JSON.parse(fs.readFileSync(resolve(dir,name),'utf8')));
   if(!Array.isArray(shard.records))throw Error('Invalid shard');
   records.push(...shard.records);
  }
 }
 const map=new Map();
 for(const r of records){const id=r.identity.exchange+'|'+r.identity.ticker;if(map.has(id))throw Error('Duplicate identity');map.set(id,r);}
 const rows=buildRows(records);
 if(rows.length!==records.length||!rows.length)throw Error('Incomplete index');
 return {map,rows:new Map(rows.map(r=>[r.exchange+'|'+r.ticker,r]))};
}
function full(root,r){
 const {exchange,ticker}=r.identity;
 const file=resolve(root,'us-data/v1/records',exchange,Buffer.from(ticker,'utf8').toString('hex')+'.json');
 return fs.existsSync(file)?JSON.parse(fs.readFileSync(file,'utf8')):{};
}
function present(r,k){
 if(k==='identity')return r.identityVerified===true;
 if(k==='sic')return /^\d{4}$/.test(r.issuer_sic||'')&&r.issuer_sic!=='0000';
 return Number.isFinite((k.startsWith('reference_')||['market_cap','cmp','pe','industry_pe','peg'].includes(k))?r[k]:r.latest?.[k]);
}
const a=load(baseline),b=load(staged);
if(a.map.size!==b.map.size||[...a.map.keys()].some(k=>!b.map.has(k)))throw Error('Universe changed');
const metrics=Object.fromEntries(keys.map(k=>[k,{before:0,after:0,gained:0,lost:0}]));
const sectors={},outcomes={};let attempted=0,verifiedRefresh=0,periodChanges=0;
for(const [id,old] of a.rows){
 const next=b.rows.get(id),ar=a.map.get(id),br=b.map.get(id);
 const af=full(baseline,ar),bf=full(staged,br);
 if((bf.refreshObservedAt||0)>(af.refreshObservedAt||0)){
  attempted++;const status=['ok','incomplete','identity_unverified','failed'].includes(bf.lastRefreshStatus)?bf.lastRefreshStatus:'other';
  outcomes[status]=(outcomes[status]||0)+1;
 }
 if((br.secObservedAt||0)>(ar.secObservedAt||0)&&next.identityVerified)verifiedRefresh++;
 if(old.latest?.period!==next.latest?.period)periodChanges++;
 const sector=next.issuer_type||'unknown';sectors[sector]=(sectors[sector]||0)+1;
 for(const k of keys){const x=present(old,k),y=present(next,k),m=metrics[k];m.before+=+x;m.after+=+y;m.gained+=+(!x&&y);m.lost+=+(x&&!y);}
}
const report={total:a.map.size,attempted,verifiedRefresh,periodChanges,outcomes,sectors,metrics};
console.log(JSON.stringify(report,null,2));
if(process.env.REQUIRE_COMPLETE==='true'){
 if(attempted!==a.map.size)throw Error('Full refresh has not attempted every baseline security');
 if(metrics.debt_to_equity.after<=metrics.debt_to_equity.before||metrics.sic.after<=metrics.sic.before)throw Error('Recovery coverage did not improve');
 const core=['revenue','net_profit','eps','opm','roe','roce','operating_return_on_capital','roa','identity'];
 if(core.some(k=>metrics[k].lost>0))throw Error('Previously covered securities lost core evidence; review aggregate regression before promotion');
}
