"""SEC public filings supplement. Never infer sentiment from filing metadata."""
import os, time, re, math, json
from datetime import date, timedelta
import requests
from sector_metrics import sector, selected_filings, extract, reviewed

class Edgar:
    def __init__(self, agent):
        if not agent or '@' not in agent:
            raise ValueError("SEC_USER_AGENT must identify organization and contact")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent":agent,"Accept":"application/json"})
        self.index = None
        self.alternative_index = None
        self.reference_index = {}
        if os.getenv("US_REFERENCE_INDEX_PATH"):
            with open(os.environ["US_REFERENCE_INDEX_PATH"]) as f:self.reference_index=json.load(f)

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

    def filing_html(self,url):
        # SEC Fair Access: same identified session, bounded requests and payload.
        for attempt in range(2):
            time.sleep(0.25)
            with self.session.get(url,timeout=40,stream=True,headers={"Accept":"text/html"}) as response:
                if response.status_code in (429,500,502,503,504):
                    time.sleep(5*(attempt+1));continue
                response.raise_for_status()
                chunks=[];size=0
                for chunk in response.iter_content(chunk_size=65536):
                    size+=len(chunk)
                    if size>30_000_000:raise ValueError("SEC filing too large")
                    chunks.append(chunk)
                return b"".join(chunks).decode("utf-8",errors="replace")
        raise RuntimeError("SEC filing temporarily unavailable")

    @staticmethod
    def ticker_key(value):
        return str(value or "").strip().upper().replace("-",".")

    @staticmethod
    def exchange_key(value):
        key=str(value or "").strip().upper()
        return {"NYSEFLOOR":"NYSE","NEW YORK STOCK EXCHANGE":"NYSE",
                "NASDAQ GLOBAL SELECT MARKET":"NASDAQ","NASDAQ GLOBAL MARKET":"NASDAQ",
                "NASDAQ CAPITAL MARKET":"NASDAQ","NASDAQ STOCK MARKET":"NASDAQ"}.get(key,key)

    def cik(self,row):
        self.identity_reason="unresolved"
        if self.index is None:
            data=self.get("https://www.sec.gov/files/company_tickers_exchange.json")
            self.index=[dict(zip(data["fields"],x)) for x in data["data"]]
        ticker=self.ticker_key(row["ticker"])
        exchange=self.exchange_key(row["exchange"])
        matches={int(x["cik"]) for x in self.index if self.ticker_key(x.get("ticker"))==ticker and self.exchange_key(x.get("exchange"))==exchange}
        if len(matches)==1:
            return next(iter(matches))
        if matches:
            self.identity_reason="ambiguous_primary_cik"
            return None
        if row.get("cross_exchange_conflict"):
            self.identity_reason="universe_exchange_conflict"
            return None
        if any(self.ticker_key(x.get("ticker"))==ticker for x in self.index):
            self.identity_reason="primary_exchange_mismatch"
            return None
        if self.alternative_index is None:
            data=self.get("https://www.sec.gov/files/company_tickers.json")
            self.alternative_index=list(data.values())
        candidates={int(x["cik_str"]) for x in self.alternative_index if self.ticker_key(x.get("ticker"))==ticker}
        if len(candidates)!=1:
            self.identity_reason="ticker_not_in_sec_indexes" if not candidates else "ambiguous_alternative_cik"
            return None
        cik=next(iter(candidates))
        sub=self.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        if int(sub.get("cik",-1))!=cik:
            self.identity_reason="submissions_cik_mismatch"
            return None
        if not any(self.ticker_key(t)==ticker and self.exchange_key(e)==exchange
                   for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[]))):
            self.identity_reason="submissions_ticker_exchange_mismatch"
            return None
        return cik

    def collect(self,row):
        cik=self.cik(row)
        if cik is None:
            return {"status":"identity_unverified","identity_reason":self.identity_reason}
        root="https://data.sec.gov"
        facts_url=f"{root}/api/xbrl/companyfacts/CIK{cik:010d}.json"
        sub_url=f"{root}/submissions/CIK{cik:010d}.json"
        sub=self.get(sub_url)
        try:
            facts=self.get(facts_url)
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code!=404:
                raise
            # A listed issuer may have submissions but no structured companyfacts.
            # Retain verified identity and filings; do not fabricate financial facts.
            facts={"cik":cik,"facts":{}}
        if int(sub.get("cik",-1))!=cik:
            raise ValueError("SEC submissions identity mismatch")
        if int(facts.get("cik",-1))!=cik:
            # Never use financial facts belonging to another issuer.
            return {"status":"identity_unverified","identity_reason":"companyfacts_identity_mismatch"}
        if not any(self.ticker_key(t)==self.ticker_key(row["ticker"]) and self.exchange_key(e)==self.exchange_key(row["exchange"]) for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[]))):
            raise ValueError("SEC ticker mismatch")
        annual,quarterly=annual_facts(facts),quarterly_facts(facts)
        sic=normalize_sic(sub.get("sic"))
        if sector(sic):
            for filing in selected_filings(sub,cik):
                target=annual if filing["annual"] else quarterly
                if filing["end"] not in target:continue
                metrics={}
                try:
                    metrics=extract(self.filing_html(filing["source"]),cik,sic,filing)
                except (requests.RequestException,ValueError,RuntimeError,UnicodeError):
                    # A blocked or untagged filing must not discard validated core financials.
                    pass
                # Reviewed exact-filing disclosures have explicit definitions and scope.
                metrics.update(reviewed(cik,filing))
                if metrics:target[filing["end"]]["Reported Sector Metrics"]=metrics
        return {"status":"ok","cik":cik,"ticker":row["ticker"],"exchange":row["exchange"],"source":facts_url,"submissions_source":sub_url,
                "annual":annual,"quarterly":quarterly,"native_financial_evidence":native_financial_evidence(facts),"issuer_market_evidence":{**issuer_market_evidence(facts),**reference_market_evidence(facts,sub,row,self.reference_index)},"issuer_is_fund":any(form in ("N-CSR","N-CSRS","N-CEN","N-2","N-2/A") for form in sub.get("filings",{}).get("recent",{}).get("form",[])),"issuer_sic":normalize_sic(sub.get("sic")),"issuer_sic_description":sub.get("sicDescription"),"filings":recent_filings(sub,cik)}

def normalize_sic(value):
    raw=str(value or "").strip()
    return raw.zfill(4) if re.fullmatch(r"[0-9]{1,4}",raw) and int(raw)>0 else None

# Only consolidated, standard US-GAAP facts in matching units.
TAGS={
 "Total Revenue":("USD",("Revenues","SalesRevenueNet","RevenueFromContractWithCustomerExcludingAssessedTax")),
 "Net Income":("USD",("NetIncomeLoss",)),
 "Diluted EPS":("USD/shares",("EarningsPerShareDiluted",)),
 "Basic EPS":("USD/shares",("EarningsPerShareBasic",)),
 "Operating Income":("USD",("OperatingIncomeLoss",)),
 "Gross Profit":("USD",("GrossProfit",)),
 "Income Before Tax":("USD",("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",)),
 "Interest Expense":("USD",("InterestExpense","InterestAndDebtExpense")),
 "Income Tax Expense":("USD",("IncomeTaxExpenseBenefit",)),
 "Noninterest Income":("USD",("NoninterestIncome",)),
 "Noninterest Expense":("USD",("NoninterestExpense",)),
 "Net Interest Income":("USD",("InterestIncomeExpenseNet",)),
 "Provision For Credit Losses":("USD",("ProvisionForLoanLeaseAndOtherLosses",)),
 "Rental Lease Income":("USD",("OperatingLeaseLeaseIncome",)),
 "Other Underwriting Expense":("USD",("OtherUnderwritingExpense",)),
 "Insurance Premiums Earned":("USD",("PremiumsEarnedNet",)),
 "Insurance Claims Expense":("USD",("PolicyholderBenefitsAndClaimsIncurredNet",)),
 "Total Assets":("USD",("Assets",)),
 "Current Assets":("USD",("AssetsCurrent",)),
 "Total Liabilities":("USD",("Liabilities",)),
 "Current Liabilities":("USD",("LiabilitiesCurrent",)),
 "Stockholders Equity":("USD",("StockholdersEquity",)),
 "Cash And Cash Equivalents":("USD",("CashAndCashEquivalentsAtCarryingValue",)),
 "Total Debt":("USD",("LongTermDebtAndShortTermBorrowings",)),
 "Current Debt":("USD",("DebtCurrent",)),
 "Long Term Debt Current":("USD",("LongTermDebtCurrent",)),
 "Long Term Debt Noncurrent":("USD",("LongTermDebtNoncurrent",)),
 "Short Term Borrowings":("USD",("ShortTermBorrowings",)),
 "Net Loans":("USD",("LoansAndLeasesReceivableNetReportedAmount",)),
 "Gross Loans":("USD",("LoansAndLeasesReceivableBeforeFeesGross",)),
 "Loan Loss Allowance":("USD",("LoansAndLeasesReceivableAllowance",)),
 "Deposits":("USD",("Deposits",)),
 "Insurance Acquisition Costs":("USD",("DeferredPolicyAcquisitionCosts",)),
 "Real Estate Assets":("USD",("RealEstateInvestmentPropertyNet",)),
 "Operating Cash Flow":("USD",("NetCashProvidedByUsedInOperatingActivities",)),
 "Investing Cash Flow":("USD",("NetCashProvidedByUsedInInvestingActivities",)),
 "Financing Cash Flow":("USD",("NetCashProvidedByUsedInFinancingActivities",)),
 "Capital Expenditure":("USD",("PaymentsToAcquirePropertyPlantAndEquipment",)),
 "Diluted Weighted Average Shares":("shares",("WeightedAverageNumberOfDilutedSharesOutstanding",))
}
INSTANT={"Current Debt","Net Loans","Gross Loans","Loan Loss Allowance","Deposits","Insurance Acquisition Costs","Real Estate Assets","Total Debt","Total Assets","Current Assets","Total Liabilities","Current Liabilities","Stockholders Equity","Cash And Cash Equivalents","Long Term Debt Current","Long Term Debt Noncurrent","Short Term Borrowings"}
IFRS_TAGS={
 "Total Revenue":("Revenue",), "Net Income":("ProfitLossAttributableToOwnersOfParent",),
 "Income Before Tax":("ProfitLossBeforeTax",), "Interest Expense":("InterestExpense",),
 "Basic EPS":("BasicEarningsLossPerShare",), "Diluted EPS":("DilutedEarningsLossPerShare",),
 "Operating Income":("ProfitLossFromOperatingActivities",), "Gross Profit":("GrossProfit",),
 "Total Assets":("Assets",), "Current Assets":("CurrentAssets",),
 "Total Liabilities":("Liabilities",), "Current Liabilities":("CurrentLiabilities",),
 "Stockholders Equity":("EquityAttributableToOwnersOfParent",),
 "Current Debt":("CurrentBorrowings",), "Long Term Debt Noncurrent":("NoncurrentBorrowings",),
 "Cash And Cash Equivalents":("CashAndCashEquivalents",),
 "Operating Cash Flow":("CashFlowsFromUsedInOperatingActivities",),
 "Investing Cash Flow":("CashFlowsFromUsedInInvestingActivities",),
 "Financing Cash Flow":("CashFlowsFromUsedInFinancingActivities",),
 "Capital Expenditure":("PurchaseOfPropertyPlantAndEquipment",)
}
def reconstruct_quarters(entries, tag, unit, forms):
    """Same-tag/unit fiscal YTD differences; retain both original filing observations."""
    valid=[]
    for x in entries:
        try:
            start,end,filed=(date.fromisoformat(x[k]) for k in ("start","end","filed"))
            if x.get("form") not in forms or not start<end<=filed<=date.today(): continue
            if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",x["accn"]): continue
            if isinstance(x["val"],bool) or not isinstance(x["val"],(int,float)) or not math.isfinite(x["val"]): continue
        except (KeyError,ValueError,TypeError,OverflowError):
            continue
        valid.append((start,end,filed,x))
    def record(v):
        a,b,f,x=v
        return dict(value=x["val"],tag=tag,unit=unit,start=a.isoformat(),end=b.isoformat(),filed=f.isoformat(),accession=x["accn"],form=x["form"])
    out={}
    for current in valid:
        start,end,filed,x=current
        duration=(end-start).days
        # Do not subtract from a standalone quarter; cumulative Q2/Q3/FY only.
        if not 140<=duration<=430: continue
        priors=[p for p in valid if p[0]==start and 70<=(end-p[1]).days-1<=110 and p[2]<=filed]
        if not priors: continue
        latest=max(p[2] for p in priors)
        priors=[p for p in priors if p[2]==latest]
        if len({(p[1],p[3]["val"],p[3]["accn"]) for p in priors})!=1: continue
        prior=priors[0]
        if len({v[3]["val"] for v in valid if v[:3]==current[:3]})!=1: continue
        a,b=record(current),record(prior)
        q={**a,"start":(prior[1]+timedelta(days=1)).isoformat(),"value":a["value"]-b["value"],"derivation":"ytd_difference","inputs":[a,b]}
        if not math.isfinite(q["value"]): continue
        key=q["end"]
        if key not in out or q["filed"]>out[key]["filed"]: out[key]=q
    return out

# Every combination is non-overlapping; do not infer missing components as zero.
DEBT_PATTERNS=(
    ("LongTermDebtAndShortTermBorrowings",),
    ("DebtCurrent","LongTermDebtNoncurrent"),
    ("LongTermDebtCurrent","LongTermDebtNoncurrent","ShortTermBorrowings"),
    ("LongTermDebt","ShortTermBorrowings"),
    ("CurrentBorrowings","NoncurrentBorrowings"),
)
APPLE_COMMERCIAL_PAPER=("LongTermDebtCurrent","LongTermDebtNoncurrent","CommercialPaper")

def aligned_borrowings(taxonomy, unit, forms, quarterly, cik):
    """Choose a complete common filing, rather than independently newest facts."""
    equities=("StockholdersEquity","EquityAttributableToOwnersOfParent")
    tags=set(equities)|{t for p in DEBT_PATTERNS for t in p}|set(APPLE_COMMERCIAL_PAPER)
    groups={}
    for tag in tags:
        for x in taxonomy.get(tag,{}).get("units",{}).get(unit,[]):
            try:
                end,filed=date.fromisoformat(x["end"]),date.fromisoformat(x["filed"])
                if x.get("start") or x.get("form") not in forms or not end<=filed<=date.today(): continue
                if x.get("fp") not in (("Q1","Q2","Q3","FY") if quarterly else ("FY",)): continue
                if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",x["accn"]): continue
                v=x["val"]
                if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v): continue
            except (TypeError,KeyError,ValueError,OverflowError): continue
            group=groups.setdefault((x["end"],x["filed"],x["accn"]),{})
            fact=dict(value=v,tag=tag,unit=unit,end=x["end"],filed=x["filed"],accession=x["accn"],form=x["form"])
            if tag not in group: group[tag]=fact
            elif group[tag]!=fact: group[tag]=None
    out={}
    for (end,filed,acc),group in sorted(groups.items(),reverse=True):
        if end in out: continue
        equity=next((group[t] for t in equities if group.get(t) and group[t]["value"]>0),None)
        if not equity: continue
        patterns=DEBT_PATTERNS
        # The Apple 2026 10-K explicitly reconciles commercial paper and term debt.
        if cik==320193 and acc=="0000320193-26-000026" and end in ("2026-09-26","2025-09-27"):
            patterns+= (APPLE_COMMERCIAL_PAPER,)
        for pattern in patterns:
            if all(group.get(t) and group[t]["value"]>=0 for t in pattern):
                out[end]={"components":[group[t] for t in pattern],"equity":equity}
                break
    return out

def period_facts(body,quarterly=False,currency="USD",taxonomy_name=None):
    all_facts=body.get("facts",{})
    taxonomy=all_facts.get("us-gaap",{})
    tag_map=TAGS
    if taxonomy_name=="ifrs-full" or (taxonomy_name is None and not taxonomy):
        taxonomy=all_facts.get("ifrs-full",{})
        tag_map={label:(TAGS[label][0],tags) for label,tags in IFRS_TAGS.items()}
    # Retain native-currency evidence separately from the existing USD contract.
    out={}
    forms=("10-Q","10-Q/A","10-K","10-K/A","20-F","20-F/A","40-F","40-F/A","6-K") if quarterly else ("10-K","10-K/A","20-F","20-F/A","40-F","40-F/A")
    for label,(unit,tags) in tag_map.items():
        unit=unit.replace("USD",currency)
        by_end={}
        for tag in tags:
            for x in taxonomy.get(tag,{}).get("units",{}).get(unit,[]):
                if x.get("form") not in forms:
                    continue
                try:
                    end=date.fromisoformat(x["end"]); filed=date.fromisoformat(x["filed"])
                    if filed<end or filed>date.today(): continue
                    if label in INSTANT:
                        if x.get("start"): continue
                        if quarterly and x.get("fp") not in ("Q1","Q2","Q3","FY"): continue
                        if not quarterly and x.get("fp")!="FY": continue
                        # Annual filings may contain comparative quarter-end balances.
                        # Require a full-year fiscal-period marker for annual observations.
                        if not quarterly and x.get("frame") and not re.fullmatch(r"CY\d{4}Q4I|CY\d{4}Q[123]I|CY\d{4}I",x["frame"]): continue
                    else:
                        start=date.fromisoformat(x["start"])
                        days=(end-start).days
                        if quarterly and not 70<=days<=110: continue
                        if not quarterly and (x.get("fp")!="FY" or not 300<=days<=430): continue
                    if isinstance(x["val"],bool) or not isinstance(x["val"],(int,float)) or not math.isfinite(x["val"]) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",x["accn"]): continue
                except (KeyError,ValueError,TypeError,OverflowError):
                    continue
                key=end.isoformat()
                old=by_end.get(key)
                if old is None or (old["tag"]==tag and x["filed"]>old["filed"]):
                    by_end[key]={"value":x["val"],"tag":tag,"unit":unit,"filed":x["filed"],"accession":x["accn"],"form":x["form"],"start":x.get("start"),"end":key}
        if quarterly and label not in INSTANT and unit==currency:
            # SEC reports many cash flows only cumulatively. EPS, weighted-average shares,
            # balance sheet facts and ratios are not additive.
            for tag in tags:
                for end,derived in reconstruct_quarters(taxonomy.get(tag,{}).get("units",{}).get(unit,[]),tag,unit,forms).items():
                    by_end.setdefault(end,derived)
        for end,x in sorted(by_end.items())[-(12 if quarterly else 6):]:
            out.setdefault(end,{})[label]=x
    # Anchor annual balance-sheet observations to reported full-year income periods.
    if not quarterly:
        dates={end for end,row in out.items() if any(k not in INSTANT for k in row)}
        out={end:row for end,row in out.items() if end in dates}
    for end,proof in aligned_borrowings(taxonomy,currency,forms,quarterly,body.get("cik")).items():
        if end not in out: continue
        row=out[end]
        equity=row.get("Stockholders Equity",{})
        legacy=(("Total Debt",),("Current Debt","Long Term Debt Noncurrent"),("Long Term Debt Current","Long Term Debt Noncurrent","Short Term Borrowings"))
        if equity.get("value",0)>0 and any(all(row.get(k,{}).get("accession")==equity.get("accession") and row.get(k,{}).get("value",-1)>=0 for k in pattern) for pattern in legacy):
            continue
        row["Aligned Borrowings"]=proof
    return dict(sorted(out.items()))

def issuer_market_evidence(body):
    """Reported observations, never a current quote or market capitalization."""
    out={}
    dei=body.get("facts",{}).get("dei",{})
    for label,tag,unit in (("shares_outstanding","EntityCommonStockSharesOutstanding","shares"),("public_float","EntityPublicFloat","USD")):
        candidates=[]
        for x in dei.get(tag,{}).get("units",{}).get(unit,[]):
            try:
                end=date.fromisoformat(x["end"]); filed=date.fromisoformat(x["filed"])
                if x.get("start") or not end<=filed<=date.today(): continue
                if x.get("form") not in ("10-K","10-K/A","10-Q","10-Q/A","20-F","40-F"): continue
                v=x["val"]
                if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0: continue
                if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",x["accn"]): continue
                candidates.append({"value":v,"unit":unit,"tag":tag,"end":x["end"],"filed":x["filed"],"accession":x["accn"]})
            except (KeyError,ValueError,TypeError,OverflowError):
                continue
        if candidates:
            latest=max((x["end"],x["filed"]) for x in candidates)
            selected=[x for x in candidates if (x["end"],x["filed"])==latest]
            if len({x["value"] for x in selected})==1:
                out[label]=selected[0]
    return out

def reference_market_evidence(body,sub,row,index):
    """Retrospective estimate only; no current market quote is manufactured."""
    ticker=Edgar.ticker_key(row.get("ticker"));exchange=Edgar.exchange_key(row.get("exchange"))
    ref=index.get(f"{exchange}|{ticker}")
    if not isinstance(ref,dict) or ref.get("cik")!=int(sub.get("cik",-1)) or ref.get("ticker")!=ticker or ref.get("exchange")!=exchange:return {}
    if len(sub.get("tickers",[]))!=1 or Edgar.ticker_key(sub["tickers"][0])!=ticker:return {}
    if any(f in ("N-CSR","N-CSRS","N-CEN","N-2","N-2/A","20-F","40-F") for f in sub.get("filings",{}).get("recent",{}).get("form",[])):return {}
    try:day=date.fromisoformat(ref["as_of"])
    except (ValueError,TypeError,KeyError):return {}
    if day>date.today():return {}
    result={"reference":ref}
    candidates=[]
    for taxonomy,tag in (("dei","EntityCommonStockSharesOutstanding"),("us-gaap","CommonStockSharesOutstanding")):
        for x in body.get("facts",{}).get(taxonomy,{}).get(tag,{}).get("units",{}).get("shares",[]):
            try:
                end=date.fromisoformat(x["end"]);filed=date.fromisoformat(x["filed"]);value=x["val"]
                if not 0<=(day-end).days<=45 or not end<=filed<=date.today() or x.get("start") or x.get("form") not in ("10-K","10-Q","10-K/A","10-Q/A"):continue
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<=0 or int(value)!=value or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",x["accn"]):continue
                candidates.append(dict(value=value,unit="shares",tag=tag,end=x["end"],filed=x["filed"],accession=x["accn"],scope="single_listed_common_equity_estimate"))
            except (KeyError,ValueError,TypeError,OverflowError):continue
    if candidates:
        selected=[x for x in candidates if x["end"]==max(y["end"] for y in candidates)]
        if len({x["value"] for x in selected})==1:result["reference_shares"]=min(selected,key=lambda x:x["filed"])
    return result

def annual_facts(body):
    return period_facts(body)

def quarterly_facts(body):
    return period_facts(body,quarterly=True)

def recent_filings(sub,cik):
    recent=sub.get("filings",{}).get("recent",{})
    out=[]
    for form,day,acc,doc in zip(*(recent.get(k,[]) for k in ("form","filingDate","accessionNumber","primaryDocument"))):
        if form not in ("10-K","10-Q","8-K","20-F","40-F","40-F/A","6-K") or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc) or not re.fullmatch(r"[A-Za-z0-9_.-]+",doc): continue
        out.append({"form":form,"filed":day,"source":f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-','')}/{doc}"})
    return sorted(out,key=lambda x:x["filed"],reverse=True)[:20]


def native_financial_evidence(body):
    """Separate native-currency facts; never relabel them USD or infer FX."""
    tax=body.get("facts",{})
    currencies=set()
    taxonomies=[tax.get(k,{}) for k in ("us-gaap","ifrs-full")]
    for tag in ("Revenues","SalesRevenueNet","RevenueFromContractWithCustomerExcludingAssessedTax","Revenue"):
        for taxonomy in taxonomies:
            currencies.update(u for u in taxonomy.get(tag,{}).get("units",{}) if re.fullmatch(r"[A-Z]{3}",u) and u!="USD")
    out={}
    for c in sorted(currencies):
        candidates=[]
        for name in ("us-gaap","ifrs-full"):
            if not tax.get(name): continue
            a=period_facts(body,currency=c,taxonomy_name=name)
            q=period_facts(body,quarterly=True,currency=c,taxonomy_name=name)
            core=[p for p,row in a.items() if "Total Revenue" in row and "Net Income" in row]
            candidates.append((max(core,default=""),name,a,q))
        if candidates:
            _,name,a,q=max(candidates,key=lambda x:x[0])
            out[c]={"annual":a,"quarterly":q,"taxonomy":name}
    return out
