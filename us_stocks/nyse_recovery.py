"""Resumable SEC staging into the private NYSE candidate branch only."""
import json, os, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
from edgar import Edgar
from precision import collect_precision
from sec_research import collect as collect_research

BRANCH="us-stock-data-nyse-final-recovery-20261219"
REMOTE="https://github.com/IgnitedMinds-Team/stockanalysis"
CHECKPOINT="us-data/v1/checkpoints/nyse-valuation-v1.json"
STAGE_PATHS=["us-data/v1/records/NYSE","us-data/v1/index/NYSE",CHECKPOINT]
def git(repo,*args,capture=False):
    return subprocess.run(["git","-C",str(repo),*args],check=True,text=True,stdout=subprocess.PIPE if capture else subprocess.DEVNULL).stdout
def verify_repo(repo):
    if git(repo,"symbolic-ref","--short","HEAD",capture=True).strip()!=BRANCH:
        raise ValueError("Unexpected data branch")
    if git(repo,"remote","get-url","origin",capture=True).strip().removesuffix(".git")!=REMOTE:
        raise ValueError("Unexpected data repository")
    if git(repo,"status","--porcelain",capture=True).strip():
        raise ValueError("Staging workspace is not clean")
def publish(repo,paths,message):
    git(repo,"add","--",*paths)
    names=git(repo,"diff","--cached","--name-only",capture=True).splitlines()
    if not names:return
    if any(not any(n==p or n.startswith(p+"/") for p in paths) for n in names):
        raise ValueError("Unexpected staged data path")
    git(repo,"-c","user.name=EquiSight NYSE recovery","-c","user.email=41898282+github-actions[bot]@users.noreply.github.com","commit","-m",message)
    git(repo,"push","origin","HEAD:refs/heads/"+BRANCH)
def main():
    app,repo,temp,mode=sys.argv[1:]
    repo=Path(repo).resolve();temp=Path(temp).resolve();temp.mkdir(parents=True,exist_ok=True)
    verify_repo(repo)
    script=Path(__file__).with_suffix(".mjs")
    root=repo/"us-data/v1"
    def node(op,arg):subprocess.run(["node",str(script),op,app,str(root),str(arg)],check=True)
    if mode=="market":
        node("market",temp/"market-snapshot.json")
        publish(repo,["us-data/v1/market/quotes.json"],"Stage verified licensed EOD and split evidence")
        return
    if mode=="precision":
        pending=temp/"precision-pending.json";batch=temp/"precision-batch.json"
        node("plan-precision",pending)
        rows=json.loads(pending.read_text())
        if not rows:return
        edgar=Edgar(os.environ["SEC_USER_AGENT"])
        for offset in range(0,len(rows),100):
            results=[];counts={}
            for row in rows[offset:offset+100]:
                result={"ticker":row["ticker"],"collected_at":datetime.now(timezone.utc).isoformat()}
                try:
                    facts=edgar.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{row['cik']:010d}.json")
                    result.update(status="ok",precision=collect_precision(facts,row["cik"],row["currency"],row["periods"]))
                except Exception as exc:
                    result.update(status="error",error_type=type(exc).__name__)
                counts[result["status"]]=counts.get(result["status"],0)+1
                results.append(result)
            batch.write_text(json.dumps(results,allow_nan=False))
            node("apply-precision",batch)
            publish(repo,STAGE_PATHS,"Stage NYSE targeted metric precision")
            print("NYSE_PRECISION_CHECKPOINT "+str(min(offset+100,len(rows)))+"/"+str(len(rows))+" "+json.dumps(counts),flush=True)
        return
    if mode=="final":
        pending=temp/"final-pending.json";batch=temp/"final-batch.json"
        node("plan-final",pending)
        rows=json.loads(pending.read_text())
        if not rows:return
        edgar=Edgar(os.environ["SEC_USER_AGENT"])
        for offset in range(0,len(rows),50):
            results=[];counts={}
            for row in rows[offset:offset+50]:
                result={"ticker":row["ticker"],"collected_at":datetime.now(timezone.utc).isoformat(),"status":"ok"}
                cik=row.get("cik")
                single=row.get("single_security",False)
                if row["financial"]:
                    try:
                        e=edgar.collect(row)
                        result["evidence"]=e
                        if e["status"]=="ok":
                            if row["ticker"]=="SYY" and cik==96021 and e["cik"]!=96021:
                                e["successor_of"]=96021
                            cik=e["cik"]
                            single=e["issuer_market_evidence"]["single_listed_security"]
                            currency=row.get("currency") or "USD"
                            periods=set(row.get("periods") or [])|set(e["annual"] if currency=="USD" else e.get("native_financial_evidence",{}).get(currency,{}).get("annual",{}))
                            if periods:
                                result["precision"]=collect_precision(edgar.last_facts,cik,currency,sorted(periods)[-6:])
                        else:result["status"]=e["status"]
                    except Exception as exc:
                        result.update(status="error",error_type=type(exc).__name__,error_stage=getattr(edgar,"stage","unknown"))
                        if row["ticker"]=="SYY":
                            print("NYSE_FINAL_SYY_ERROR="+result["error_stage"]+":"+result["error_type"],flush=True)
                if row["research"] and cik and result["status"]=="ok":
                    try:
                        result["research"]=collect_research(edgar,cik,row["ticker"],"NYSE",single,sub=edgar.last_submissions if row["financial"] else None,priority=row["priority"])
                        if result["research"]["status"]=="partial" and result["status"]=="ok":result["status"]="partial"
                    except Exception as exc:
                        result["research_error"]=type(exc).__name__
                        if result["status"]=="ok":result["status"]="partial"
                counts[result["status"]]=counts.get(result["status"],0)+1
                results.append(result)
            batch.write_text(json.dumps(results,allow_nan=False))
            node("apply-final",batch)
            publish(repo,STAGE_PATHS,"Stage NYSE final targeted financial and SEC research evidence")
            print("NYSE_FINAL_CHECKPOINT "+str(min(offset+50,len(rows)))+"/"+str(len(rows))+" "+json.dumps(counts),flush=True)
        return
    if mode!="sec":raise ValueError("Unknown staging mode")
    pending=temp/"pending.json";batch=temp/"batch.json"
    node("plan",pending)
    rows=json.loads(pending.read_text())
    if not rows:return
    edgar=Edgar(os.environ["SEC_USER_AGENT"])
    for offset in range(0,len(rows),100):
        results=[];counts={}
        for row in rows[offset:offset+100]:
            try:
                e=edgar.collect(row)
            except Exception as exc:
                e={"status":"error","error_type":type(exc).__name__}
            if e.get("status") not in ("ok","identity_unverified"):e={"status":"error","error_type":e.get("error_type","UnknownError")}
            counts[e["status"]]=counts.get(e["status"],0)+1
            results.append({"ticker":row["ticker"],"collected_at":datetime.now(timezone.utc).isoformat(),"evidence":e})
        batch.write_text(json.dumps(results,allow_nan=False))
        node("apply",batch)
        publish(repo,STAGE_PATHS,"Stage NYSE recovery checkpoint")
        print("NYSE_CHECKPOINT "+str(min(offset+100,len(rows)))+"/"+str(len(rows))+" "+json.dumps(counts),flush=True)
if __name__=="__main__":main()

