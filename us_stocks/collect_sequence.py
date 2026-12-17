"""Sequential SEC collection with bounded batches and stable checkpoint IDs."""
import os
import re
from pathlib import Path
from collect import universe, main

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
    rows=universe(Path(os.environ["US_UNIVERSE_PATH"]).read_bytes(),os.getenv("EXCHANGE","All"))
    size=int(os.environ["BATCH_SIZE"])
    items=plan(len(rows),int(os.environ["OFFSET"]),size,int(os.getenv("BATCH_COUNT","1")),os.environ["COLLECTION_ID"])
    print(f"US_SEQUENCE total={len(rows)} batches={len(items)}",flush=True)
    for start,cid in items:
        os.environ["OFFSET"]=str(start)
        os.environ["COLLECTION_ID"]=cid
        print(f"US_BATCH offset={start} size={min(size,len(rows)-start)}",flush=True)
        main()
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
