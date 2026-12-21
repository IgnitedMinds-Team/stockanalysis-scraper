"""Sequential SEC collection with bounded batches and stable checkpoint IDs."""
import os
import re
from pathlib import Path
from collect import universe, main

def integer_input(value):
    # GitHub Actions sometimes serializes integer numeric inputs as 200.0.
    # Accept only whole non-negative decimal values, never truncate fractions.
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]+(?:\.0+)?",value):
        raise ValueError("Invalid whole-number collection input")
    return int(value.split(".",1)[0])

def plan(total, offset, size, count, collection_id):
    if not 1<=size<=200 or not 1<=count<=5 or not 0<=offset<total:
        raise ValueError("Invalid collection sequence")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}",collection_id):
        raise ValueError("Invalid collection ID")
    items=[]
    for i in range(count):
        start=offset+i*size
        if start>=total: break
        cid=collection_id if i==0 else f"{collection_id}-o{start}"
        if len(cid)>64: raise ValueError("Sequence collection ID too long")
        items.append((start,cid))
    return items

def run():
    # The workbook remains private and is fixed for the duration of this job.
    from universe_reconcile import collection_rows
    workbook=Path(os.environ["US_UNIVERSE_PATH"])
    rows=collection_rows(universe(workbook.read_bytes(),"All"),workbook.parent,os.getenv("EXCHANGE","All"))
    if os.getenv("US_COVERAGE_ROOT"):
        from recovery import coverage_rows
        rows=coverage_rows(rows,os.environ["US_COVERAGE_ROOT"])
    elif os.getenv("US_RECOVERY_ROOT"):
        from recovery import recovery_rows
        rows=recovery_rows(rows,os.environ["US_RECOVERY_ROOT"])
    size=integer_input(os.environ["BATCH_SIZE"])
    offset=integer_input(os.environ["OFFSET"])
    count=integer_input(os.getenv("BATCH_COUNT","1"))
    items=plan(len(rows),offset,size,count,os.environ["COLLECTION_ID"])
    # The single-batch collector expects canonical integer strings.
    os.environ["BATCH_SIZE"]=str(size)
    os.environ["BATCH_COUNT"]=str(count)
    print(f"US_SEQUENCE total={len(rows)} batches={len(items)}",flush=True)
    failed_batches=[]
    for start,cid in items:
        os.environ["OFFSET"]=str(start)
        os.environ["COLLECTION_ID"]=cid
        print(f"US_BATCH offset={start} size={min(size,len(rows)-start)}",flush=True)
        try:
            main()
        except SystemExit as exc:
            if exc.code != 1: raise
            failed_batches.append(start)
            print(f"US_RESULT_BATCH_RETRY offset={start}",flush=True)
    if failed_batches:
        print(f"US_ERROR=RuntimeError",flush=True)
        raise SystemExit(1)
    print(f"US_SEQUENCE_DONE batches={len(items)} next_offset={min(len(rows),items[-1][0]+size)}",flush=True)

if __name__=="__main__":
    try:
        run()
    except Exception as exc:
        # Never publish exception messages or private source data.
        kind=type(exc).__name__
        if kind not in {"ValueError","RuntimeError","KeyError","FileNotFoundError","PermissionError","HTTPError","JSONDecodeError","TimeoutError","TypeError","OSError"}: kind="OtherError"
        print("US_ERROR="+kind,flush=True)
        raise SystemExit(1) from None
