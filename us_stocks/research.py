"""Collect attributable research inputs, never infer investment quality from headlines."""
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse
import re

def safe_url(value):
    if not isinstance(value,str): return None
    try:
        u=urlparse(value)
        return value if u.scheme=="https" and u.hostname and not u.username and not u.password else None
    except ValueError:
        return None

def news_records(items,now=None):
    now=now or datetime.now(timezone.utc)
    out={}
    for item in items or []:
        if not isinstance(item,dict): continue
        c=item.get("content",item)
        if not isinstance(c,dict): continue
        title=c.get("title")
        if not isinstance(title,str) or not title.strip(): continue
        canonical=c.get("canonicalUrl") or {}
        click=c.get("clickThroughUrl") or {}
        link=safe_url(canonical.get("url") if isinstance(canonical,dict) else None) or safe_url(click.get("url") if isinstance(click,dict) else None) or safe_url(c.get("link"))
        try:
            raw=c.get("pubDate") or c.get("providerPublishTime")
            ts=datetime.fromtimestamp(raw,timezone.utc) if isinstance(raw,(int,float)) else datetime.fromisoformat(raw.replace("Z","+00:00"))
            if ts.tzinfo is None or ts>now or ts<now-timedelta(days=90): continue
        except (ValueError,TypeError,AttributeError,OverflowError,OSError): continue
        if not link: continue
        provider=c.get("provider") or {}
        publisher=provider.get("displayName") if isinstance(provider,dict) else None
        out.setdefault(link,{"title":title.strip()[:500],"source":link,"published":ts.isoformat(),"publisher":publisher or c.get("publisher") or "Unknown","sentiment":"Unassessed"})
    return sorted(out.values(),key=lambda x:x["published"],reverse=True)[:30]

def collect_research(ticker,info,symbol):
    now=datetime.now(timezone.utc)
    description=info.get("longBusinessSummary")
    profile={"description":description[:12000] if isinstance(description,str) else None,"source":"https://finance.yahoo.com/quote/"+symbol+"/profile/","website":safe_url(info.get("website"))}
    try:
        news=news_records(ticker.get_news(count=30),now)
        news_status="ok" if news else "no_eligible_articles"
    except Exception:
        news=[];news_status="failed"
    return {"status":"ok","collected_at":now.isoformat(),"profile":profile,"news":news,"news_status":news_status,"qualitative":{}}
