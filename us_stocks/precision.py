"""Targeted, same-filing SEC evidence. No omitted component is inferred as zero."""
from datetime import date,timedelta
import math,re

FORMS={"10-K","10-K/A","20-F","20-F/A","40-F","40-F/A"}
ALL_FORMS=FORMS|{"10-Q","10-Q/A"}
DEBT_PATTERNS=(
 ("LongTermDebtAndShortTermBorrowings",),("DebtCurrentAndNoncurrent",),
 ("DebtCurrent","LongTermDebtNoncurrent"),
 ("LongTermDebtCurrent","LongTermDebtNoncurrent","ShortTermBorrowings"),
 ("LongTermDebt","ShortTermBorrowings"),
 ("LongTermDebtAndCapitalLeaseObligations","ShortTermBorrowings"),
 ("LongTermDebtAndCapitalLeaseObligationsCurrent","LongTermDebtAndCapitalLeaseObligationsNoncurrent","ShortTermBorrowings"),
 ("CurrentBorrowings","NoncurrentBorrowings"),
 ("DebtCurrent","LongTermDebtAndFinanceLeaseObligationsNoncurrent"),
 ("DebtCurrent","LongTermDebtAndCapitalLeaseObligationsNoncurrent"),
 ("LongTermDebtAndFinanceLeaseObligations","ShortTermBorrowings"),
 ("LongTermDebtAndFinanceLeaseObligationsCurrent","LongTermDebtAndFinanceLeaseObligationsNoncurrent","ShortTermBorrowings"),
)
EQ=("StockholdersEquity","EquityAttributableToOwnersOfParent")
INCOME_EQUITY={"NetIncomeLoss":"StockholdersEquity","ProfitLossAttributableToOwnersOfParent":"EquityAttributableToOwnersOfParent"}
PRETAX=("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest","ProfitLossBeforeTax")
OPERATING=("OperatingIncomeLoss","ProfitLossFromOperatingActivities")
INTEREST=("InterestExpense","InterestAndDebtExpense","InterestExpenseNonOperating")
CL=("LiabilitiesCurrent","CurrentLiabilities")
COMMON="NetIncomeLossAvailableToCommonStockholdersBasic"

def observations(taxonomy,tag,unit,forms):
    for x in taxonomy.get(tag,{}).get("units",{}).get(unit,[]):
        try:
            end,filed=date.fromisoformat(x["end"]),date.fromisoformat(x["filed"])
            start=date.fromisoformat(x["start"]) if x.get("start") else None
            if x.get("form") not in forms or not end<=filed<=date.today() or start and start>=end: continue
            if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",x["accn"]):continue
            val=x["val"]
            if isinstance(val,bool) or not isinstance(val,(int,float)) or not math.isfinite(val):continue
        except (ValueError,TypeError,KeyError,OverflowError):continue
        yield dict(tag=tag,unit=unit,value=val,start=start.isoformat() if start else None,end=end.isoformat(),filed=filed.isoformat(),accession=x["accn"])

def grouped(taxonomy,tags,unit,forms):
    groups={}
    for tag in tags:
        for f in observations(taxonomy,tag,unit,forms):
            group=groups.setdefault((f["filed"],f["accession"]),{})
            key=(tag,f["end"],f["start"])
            if key not in group:group[key]=f
            elif group[key]!=f:group[key]=None
    return groups

def selected(group,tags,end,start=None):
    return next((group[(tag,end,start)] for tag in tags if group.get((tag,end,start))),None)

def annual_proofs(taxonomy,unit,periods):
    tags=set(EQ+PRETAX+OPERATING+INTEREST+CL+("Assets","Liabilities")+tuple(INCOME_EQUITY))|{t for p in DEBT_PATTERNS for t in p}
    groups=grouped(taxonomy,tags,unit,FORMS)
    out={}
    for period in periods:
        result={}
        for (_,acc),g in sorted(groups.items(),reverse=True):
            equity=selected(g,EQ,period)
            if "borrowings" not in result and equity and equity["value"]>0:
                for pattern in DEBT_PATTERNS:
                    facts=[selected(g,(t,),period) for t in pattern]
                    if not all(f and f["value"]>=0 for f in facts):continue
                    liabilities=selected(g,("Liabilities",),period)
                    if liabilities and sum(x["value"] for x in facts)>liabilities["value"]:continue
                    result["borrowings"]={"equity":equity,"components":facts,"liabilities":liabilities}
                    break
            if "roe" not in result:
                for tag,end,start in g:
                    if tag not in INCOME_EQUITY or end!=period or not start or not 300<=(date.fromisoformat(end)-date.fromisoformat(start)).days<=430:continue
                    net=g[(tag,end,start)]
                    prior=(date.fromisoformat(start)-timedelta(days=1)).isoformat()
                    e=selected(g,(INCOME_EQUITY[tag],),end);e0=selected(g,(INCOME_EQUITY[tag],),prior)
                    if net and e and e0 and min(e["value"],e0["value"])>0:
                        result["roe"]={"net_income":net,"equity":e,"prior_equity":e0}
                        break
            if "returns" not in result:
                for tag,end,start in g:
                    if tag not in PRETAX or end!=period or not start or not 300<=(date.fromisoformat(end)-date.fromisoformat(start)).days<=430:continue
                    pretax=g[(tag,end,start)]
                    if not pretax:continue
                    interest=selected(g,INTEREST,end,start)
                    prior=(date.fromisoformat(start)-timedelta(days=1)).isoformat()
                    assets=selected(g,("Assets",),end);cl=selected(g,CL,end)
                    a0=selected(g,("Assets",),prior);cl0=selected(g,CL,prior)
                    if all((interest,assets,cl,a0,cl0)) and interest["value"]>=0 and 0<=cl["value"]<assets["value"] and 0<=cl0["value"]<a0["value"]:
                        result["returns"]={"pretax":pretax,"interest":interest,"assets":assets,"current_liabilities":cl,"prior_assets":a0,"prior_current_liabilities":cl0}
                        break
            if "operating_returns" not in result:
                for tag,end,start in g:
                    if tag not in OPERATING or end!=period or not start or not 300<=(date.fromisoformat(end)-date.fromisoformat(start)).days<=430:continue
                    operating=g[(tag,end,start)]
                    prior=(date.fromisoformat(start)-timedelta(days=1)).isoformat()
                    assets=selected(g,("Assets",),end);cl=selected(g,CL,end)
                    a0=selected(g,("Assets",),prior);cl0=selected(g,CL,prior)
                    if all((operating,assets,cl,a0,cl0)) and 0<=cl["value"]<assets["value"] and 0<=cl0["value"]<a0["value"]:
                        result["operating_returns"]={"operating":operating,"assets":assets,"current_liabilities":cl,"prior_assets":a0,"prior_current_liabilities":cl0}
                        break
            if len(result)==4:break
        if result:out[period]=result
    return out

def common_ttm(taxonomy):
    """FY common income plus current YTD less prior comparable YTD.
    These are monetary earnings, not EPS. Prior/current YTD share one filing.
    """
    g=grouped(taxonomy,{COMMON},"USD",ALL_FORMS)
    annual=[];interim=[]
    for (_,acc),group in sorted(g.items(),reverse=True):
        facts=[f for f in group.values() if f and f["start"]]
        for fy in facts:
            duration=(date.fromisoformat(fy["end"])-date.fromisoformat(fy["start"])).days
            if 300<=duration<=430:annual.append(fy)
            if 70<=duration<=300:
                for prior in facts:
                    pd=(date.fromisoformat(prior["end"])-date.fromisoformat(prior["start"])).days
                    gap=(date.fromisoformat(fy["start"])-date.fromisoformat(prior["start"])).days
                    if 350<=gap<=380 and abs(duration-pd)<=7:interim.append((fy,prior))
    annual.sort(key=lambda f:(f["end"],f["filed"]),reverse=True)
    interim.sort(key=lambda f:(f[0]["end"],f[0]["filed"]),reverse=True)
    for curr,prev in interim:
        if not annual:break
        latest_end=annual[0]["end"]
        candidates=[f for f in annual if f["end"]==latest_end and (date.fromisoformat(curr["start"])-date.fromisoformat(f["end"])).days==1 and prev["start"]==f["start"] and prev["end"]<f["end"] and f["filed"]<=curr["filed"]]
        if candidates:return {"annual":candidates[0],"current_ytd":curr,"prior_ytd":prev}
    return None

def collect_precision(body,cik,currency,periods):
    if int(body.get("cik",-1))!=int(cik):raise ValueError("companyfacts identity mismatch")
    facts=body.get("facts",{})
    # Choose the taxonomy supplying period/currency proofs, do not mix components.
    candidates=[annual_proofs(facts.get(k,{}),currency,periods) for k in ("us-gaap","ifrs-full")]
    annual=max(candidates,key=lambda a:sum(len(v) for v in a.values()))
    return {"version":1,"cik":int(cik),"currency":currency,"annual":annual,"common_ttm":common_ttm(facts.get("us-gaap",{}))}


