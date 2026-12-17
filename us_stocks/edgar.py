"""SEC public filings supplement. Never infer sentiment from filing metadata."""
import os, time, re
from datetime import date
import requests

class Edgar:
    def __init__(self, agent):
        if not agent or '@' not in agent:
            raise ValueError("SEC_USER_AGENT must identify organization and contact")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent":agent,"Accept":"application/json"})
        self.index = None

    def get(self,url):
        for attempt in range(3):
            time.sleep(0.25)
            response=self.session.get(url,timeout=30)
            if response.status_code in (429,500,502,503,504):
                time.sleep(2**attempt*5)
                continue
            response.raise_for_status()
            return response.json()
        raise RuntimeError("SEC temporarily unavailable")

    def cik(self,row):
        if self.index is None:
            data=self.get("https://www.sec.gov/files/company_tickers_exchange.json")
            self.index=[dict(zip(data["fields"],x)) for x in data["data"]]
        matches={int(x["cik"]) for x in self.index if str(x.get("ticker","")).upper().replace("-",".")==row["ticker"].upper().replace("-",".") and str(x.get("exchange","")).upper()==row["exchange"]}
        return next(iter(matches)) if len(matches)==1 else None

    def collect(self,row):
        cik=self.cik(row)
        if cik is None:
            return {"status":"identity_unverified"}
        root="https://data.sec.gov"
        facts_url=f"{root}/api/xbrl/companyfacts/CIK{cik:010d}.json"
        sub_url=f"{root}/submissions/CIK{cik:010d}.json"
        facts=self.get(facts_url)
        sub=self.get(sub_url)
        if int(facts.get("cik",-1))!=cik or int(sub.get("cik",-1))!=cik:
            raise ValueError("SEC identity mismatch")
        if row["ticker"].upper().replace("-",".") not in {str(t).upper().replace("-",".") for t in sub.get("tickers",[])}:
            raise ValueError("SEC ticker mismatch")
        return {"status":"ok","cik":cik,"ticker":row["ticker"],"exchange":row["exchange"],"source":facts_url,"submissions_source":sub_url,
                "annual":annual_facts(facts),"filings":recent_filings(sub,cik)}

TAGS={
 "Total Revenue":("USD",("RevenueFromContractWithCustomerExcludingAssessedTax","Revenues","SalesRevenueNet")),
 "Net Income":("USD",("NetIncomeLoss",)),
 "Diluted EPS":("USD/shares",("EarningsPerShareDiluted",)),
 "Operating Income":("USD",("OperatingIncomeLoss",)),
 "Total Assets":("USD",("Assets",)),
 "Current Liabilities":("USD",("LiabilitiesCurrent",)),
 "Stockholders Equity":("USD",("StockholdersEquity",))
}
def annual_facts(body):
    taxonomy=body.get("facts",{}).get("us-gaap",{})
    out={}
    for label,(unit,tags) in TAGS.items():
        by_end={}
        for tag in tags:
            for x in taxonomy.get(tag,{}).get("units",{}).get(unit,[]):
                if x.get("form") not in ("10-K","10-K/A","20-F","20-F/A") or x.get("fp")!="FY":
                    continue
                try:
                    end=date.fromisoformat(x["end"]); filed=date.fromisoformat(x["filed"])
                    if filed<end or filed>date.today(): continue
                    if label in ("Total Assets","Current Liabilities","Stockholders Equity"):
                        if x.get("start"): continue
                    elif not 300<=(end-date.fromisoformat(x["start"])).days<=430: continue
                    if not isinstance(x["val"],(int,float)) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",x["accn"]): continue
                except (KeyError,ValueError,TypeError):
                    continue
                key=end.isoformat()
                old=by_end.get(key)
                if old is None or (old["tag"]==tag and x["filed"]>old["filed"]):
                    by_end[key]={"value":x["val"],"tag":tag,"unit":unit,"filed":x["filed"],"accession":x["accn"]}
        for end,x in sorted(by_end.items())[-6:]:
            out.setdefault(end,{})[label]=x
    return out

def recent_filings(sub,cik):
    recent=sub.get("filings",{}).get("recent",{})
    out=[]
    for form,day,acc,doc in zip(*(recent.get(k,[]) for k in ("form","filingDate","accessionNumber","primaryDocument"))):
        if form not in ("10-K","10-Q","8-K","20-F","6-K") or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc) or not re.fullmatch(r"[A-Za-z0-9_.-]+",doc): continue
        out.append({"form":form,"filed":day,"source":f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-','')}/{doc}"})
    return sorted(out,key=lambda x:x["filed"],reverse=True)[:20]
