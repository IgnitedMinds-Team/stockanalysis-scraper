"""Targeted, ISIN-keyed Small Cap news discovery; no inferred qualitative facts."""
import concurrent.futures, datetime, json, os, re, urllib.parse, urllib.request
from pathlib import Path
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET

root=Path(os.environ.get("MARKET_CAP_ROOT", "market-cap")).resolve()
wanted={x.strip().upper() for x in os.environ["CAP_SYMBOLS"].split(",") if x.strip()}
rows=[r for r in json.loads((root/"universe.json").read_text()) if r[-1]=="Small Cap" and (r[2].upper() in wanted or r[3].upper() in wanted)]
if not wanted or len(rows)>100 or not wanted.issubset({r[2].upper() for r in rows}|{r[3].upper() for r in rows}):
    raise SystemExit("Invalid targeted research selection")
listed=json.loads((root/"listed.json").read_text())["listed"]
if any(r[2] not in listed for r in rows):
    raise SystemExit("Unverified listing in selection")
target=root/"round3-research.json"
data=json.loads(target.read_text()) if target.exists() else {}
now=datetime.datetime.now(datetime.timezone.utc)
def collect(row):
    _,name,isin,symbol,*_=row
    short=re.sub(r"\s+(limited|ltd)\.?$","",name,flags=re.I).strip()
    query='"'+short+'" (India OR NSE OR BSE) when:90d'
    url="https://news.google.com/rss/search?"+urllib.parse.urlencode({"q":query,"hl":"en-IN","gl":"IN","ceid":"IN:en"})
    req=urllib.request.Request(url,headers={"User-Agent":"EquiSightResearch/1.0"})
    try:
        with urllib.request.urlopen(req,timeout=25) as response:
            xml=ET.fromstring(response.read(2_000_000))
        items=[]
        for item in xml.findall("./channel/item"):
            title=item.findtext("title","").strip()
            link=item.findtext("link","").strip()
            publisher=item.findtext("source","").strip()
            try: date=parsedate_to_datetime(item.findtext("pubDate",""))
            except (TypeError,ValueError): continue
            if date.tzinfo is None: continue
            if not title or not link.startswith("https://") or not 0<=(now-date).days<=90: continue
            items.append(dict(title=title,url=link,date=date.isoformat(),publisher=publisher))
        items=sorted(items,key=lambda x:x["date"],reverse=True)[:12]
        return isin,dict(checked=now.isoformat(),symbol=symbol,news=items,news_status="retrieved" if items else "no_matching_headlines",source=url)
    except Exception:
        return isin,None
ok=0
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    for i,(isin,result) in enumerate(pool.map(collect,rows),1):
        if result is not None:
            data[isin]={**data.get(isin,{}),**result}
            ok+=1
        print("Research progress",i,"/",len(rows),"successful",ok,flush=True)
tmp=target.with_suffix(".tmp")
tmp.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")))
tmp.replace(target)
if not ok: raise SystemExit("All research requests failed; prior records preserved")
