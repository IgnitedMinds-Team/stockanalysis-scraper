import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import crypto from 'node:crypto';
const [root,stage,app]=process.argv.slice(2);
const {mergeRecord,compactRecord,validSECIdentity,shardFor,encodeShard,decodeShard}=await import(pathToFileURL(path.resolve(app,'us-stocks/github-store.js')));
const read=p=>JSON.parse(fs.readFileSync(p,'utf8'));
const write=(p,v)=>{fs.mkdirSync(path.dirname(p),{recursive:true});fs.writeFileSync(p,JSON.stringify(v));};
const plans=read(path.join(stage,'plans.json'));
if(!Array.isArray(plans)||plans.length!==23)throw Error('Unexpected migration count');
const manifest=read(path.join(root,'index.json'));
const parts=new Map();
const seen=new Set();
const recordPath=k=>path.join(root,'records',k[0],Buffer.from(k[1]).toString('hex')+'.json');
const part=k=>k[0]+'/'+shardFor(...k);
function shard(k){const p=part(k);if(!parts.has(p)){const file=path.join(root,'index',p+'.json');if(!manifest.shards.includes(p))throw Error('Missing shard');parts.set(p,decodeShard(read(file)));}return parts.get(p);}
for(const p of plans){
 const old=p.old_key,next=p.new_key,input=p.publication;
 if(old[0]===next[0]||old[1]!==next[1]||seen.has(old.join('|'))||seen.has(next.join('|')))throw Error('Invalid migration keys');
 seen.add(old.join('|'));seen.add(next.join('|'));
 const source=read(recordPath(old));
 if(source.identityVerified||source.identity.exchange!==old[0]||source.identity.ticker!==old[1]||fs.existsSync(recordPath(next)))throw Error('Source or destination conflict');
 if(input.identity.exchange!==next[0]||input.identity.ticker!==next[1]||!validSECIdentity(input.identity,input.result.sec_evidence))throw Error('Invalid evidence');
 const a=shard(old),b=shard(next);
 const matches=(r,k)=>r.identity.exchange===k[0]&&r.identity.ticker===k[1];
 if(a.records.filter(r=>matches(r,old)).length!==1||b.records.some(r=>matches(r,next)))throw Error('Index conflict');
 const record=mergeRecord(null,input);
 if(!record.identityVerified)throw Error('Unverified record');
 const archive=path.join(root,'migration-archive',old[0],Buffer.from(old[1]).toString('hex')+'.json');
 if(fs.existsSync(archive))throw Error('Archive conflict');
 write(archive,source);write(recordPath(next),record);fs.unlinkSync(recordPath(old));
 a.records=a.records.filter(r=>!matches(r,old));b.records.push(compactRecord(record));
}
for(const [p,s] of parts){s.records.sort((a,b)=>a.identity.ticker.localeCompare(b.identity.ticker));const raw=encodeShard(s);if(Buffer.byteLength(raw)>900000)throw Error('Shard size');fs.writeFileSync(path.join(root,'index',p+'.json'),raw);}
const completed=plans.map(p=>p.new_key.join('|')).sort();
const fingerprint=crypto.createHash('sha256').update(JSON.stringify(completed)).digest('hex');
write(path.join(root,'checkpoints','exchange-migration-'+fingerprint.slice(0,16)+'.json'),{fingerprint,completed,failed:[]});
fs.copyFileSync(path.join(stage,'universe.xlsx'),path.join(root,'universe.xlsx'));
console.log('US_MIGRATION_STAGED='+plans.length);
