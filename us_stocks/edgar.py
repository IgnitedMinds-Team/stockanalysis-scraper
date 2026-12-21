"""SEC public filings supplement. Never infer sentiment from filing metadata."""
import os, time, re, math
from datetime import date, timedelta
import requests

class Edgar:
    def __init__(self, agent):
        if not agent or '@' not in agent:
            raise ValueError("SEC_USER_AGENT must identify organization and contact")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent":agent,"Accept":"application/json"})
        self.index = None
        self.alternative_index = None
        self.fallback_identity = None

    def get(self,url):
        for attempt in range(3):
            time.sleep(0.25)
            try:
                response=self.session.get(url,timeout=30)
            except (requests.Timeout,requests.ConnectionError):
                if attempt==2:raise
                time.sleep(2**attempt*5)
                continue
            if response.status_code in (429,500,502,503,504):
                time.sleep(2**attempt*5)
                continue
            response.raise_for_status()
            return response.json()
        raise RuntimeError("SEC temporarily unavailable")

    def get_document(self,url):
        if not re.fullmatch(r"https://www\.sec\.gov/Archives/edgar/data/\d+/\d{18}/[A-Za-z0-9_.-]+",url):
            raise ValueError("invalid_filing_url")
        for attempt in range(3):
            time.sleep(0.3)
            try:
                with self.session.get(url,timeout=45,stream=True,headers={"Accept":"text/html, application/xhtml+xml"},allow_redirects=False) as response:
                    if response.status_code in (429,500,502,503,504):
                        time.sleep(5*2**attempt);continue
                    response.raise_for_status()
                    if response.status_code!=200:raise ValueError("unexpected_filing_status")
                    chunks=[];size=0
                    for chunk in response.iter_content(65536):
                        size+=len(chunk)
                        if size>12_000_000:raise ValueError("filing_size_limit")
                        chunks.append(chunk)
                    return b"".join(chunks).decode("utf-8",errors="replace")
            except (requests.Timeout,requests.ConnectionError):
                if attempt==2:raise
                time.sleep(5*2**attempt)
        raise RuntimeError("SEC filing temporarily unavailable")

    def get_master_index(self,year,quarter):
        url=f"https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{quarter}/master.idx"
        for attempt in range(3):
            time.sleep(0.3)
            try:
                with self.session.get(url,timeout=60,stream=True,headers={"Accept":"text/plain"},allow_redirects=False) as response:
                    if response.status_code in (429,500,502,503,504):
                        time.sleep(5*2**attempt);continue
                    response.raise_for_status()
                    if response.status_code!=200:raise ValueError("Invalid SEC index response")
                    chunks=[];size=0
                    for chunk in response.iter_content(65536):
                        size+=len(chunk)
                        if size>80_000_000:raise ValueError("SEC index size limit")
                        chunks.append(chunk)
                    raw=b"".join(chunks).decode("latin-1")
                    if "CIK|Company Name|Form Type|Date Filed|Filename" not in raw:raise ValueError("Invalid SEC master index")
                    return raw
            except (requests.Timeout,requests.ConnectionError):
                if attempt==2:raise
                time.sleep(5*2**attempt)
        raise RuntimeError("SEC master index unavailable")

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
        self.fallback_identity=None
        if self.index is None:
            data=self.get("https://www.sec.gov/files/company_tickers_exchange.json")
            self.index=[dict(zip(data["fields"],x)) for x in data["data"]]
        ticker=self.ticker_key(row["ticker"])
        exchange=self.exchange_key(row["exchange"])
        matches={int(x["cik"]) for x in self.index if self.ticker_key(x.get("ticker"))==ticker and self.exchange_key(x.get("exchange"))==exchange}
        if ticker=="SYY" and exchange=="NYSE" and date.today()>=date(2026,12,16):
            # 96021 / 0001104659-26-137621: the NYSE listing transferred
            # to Sysco Holdings. A stale primary index cannot revive 96021.
            matches.discard(96021)
            if not matches:
                if self.alternative_index is None:
                    self.alternative_index=list(self.get("https://www.sec.gov/files/company_tickers.json").values())
                matches={int(x["cik_str"]) for x in self.alternative_index
                         if self.ticker_key(x.get("ticker"))==ticker and int(x["cik_str"])!=96021}
                if not matches:
                    self.identity_reason="successor_listing_pending"
                    return None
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
            if not candidates and os.getenv("US_IDENTITY_FALLBACK")=="1":
                from identity_fallback import resolve
                self.fallback_identity=resolve(self,row)
                if self.fallback_identity:return self.fallback_identity[0]
            return None
        cik=next(iter(candidates))
        sub=self.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        if int(sub.get("cik",-1))!=cik:
            self.identity_reason="submissions_cik_mismatch"
            return None
        if not any(self.ticker_key(t)==ticker and self.exchange_key(e)==exchange
                   for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[]))):
            self.identity_reason="submissions_ticker_exchange_mismatch"
            if os.getenv("US_IDENTITY_FALLBACK")=="1":
                from identity_fallback import resolve
                self.fallback_identity=resolve(self,row,cik)
                if self.fallback_identity:return cik
            return None
        return cik

    def collect(self,row):
        self.stage="identity_index"
        cik=self.cik(row)
        if cik is None:
            return {"status":"identity_unverified","identity_reason":self.identity_reason}
        root="https://data.sec.gov"
        facts_url=f"{root}/api/xbrl/companyfacts/CIK{cik:010d}.json"
        sub_url=f"{root}/submissions/CIK{cik:010d}.json"
        self.stage="submissions"
        sub=self.fallback_identity[1] if self.fallback_identity else self.get(sub_url)
        self.stage="companyfacts"
        try:
            facts=self.get(facts_url)
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code!=404:
                raise
            # A listed issuer may have submissions but no structured companyfacts.
            # Retain verified identity and filings; do not fabricate financial facts.
            facts={"cik":cik,"facts":{}}
        self.stage="identity_validation"
        if str(sub.get("cik","")).lstrip("0")!=str(cik):
            return {"status":"identity_unverified","identity_reason":"submissions_cik_mismatch"}
        if row.get("cik") and int(row["cik"])!=cik:
            if not (row["ticker"]=="SYY" and row["exchange"]=="NYSE" and row["cik"]==96021 and
                    re.fullmatch(r"sysco holdings corp(?:oration)?[.]?",str(sub.get("name","")).strip(),re.I)):
                return {"status":"identity_unverified","identity_reason":"issuer_change_requires_review"}
        facts_mismatch=str(facts.get("cik","")).lstrip("0")!=str(cik)
        if facts_mismatch and os.getenv("US_IDENTITY_ONLY_PREVIEW")!="1":
            return {"status":"identity_unverified","identity_reason":"companyfacts_identity_mismatch"}
        if not self.fallback_identity and not any(self.ticker_key(t)==self.ticker_key(row["ticker"]) and self.exchange_key(e)==self.exchange_key(row["exchange"]) for t,e in zip(sub.get("tickers",[]),sub.get("exchanges",[]))):
            if os.getenv("US_IDENTITY_FALLBACK")=="1":
                from identity_fallback import resolve
                self.fallback_identity=resolve(self,row,cik)
            if not self.fallback_identity:
                return {"status":"identity_unverified","identity_reason":"submissions_ticker_exchange_mismatch"}
            sub=self.fallback_identity[1]
        # Preview can establish identity separately; conflicting facts are never accepted.
        if facts_mismatch:facts={"cik":cik,"facts":{}}
        self.stage="financial_extraction"
        self.last_facts=facts
        self.last_submissions=sub
        annual,quarterly=financial_periods(facts)
        return {"status":"ok","cik":cik,"ticker":row["ticker"],"exchange":row["exchange"],"source":facts_url,"submissions_source":sub_url,**({"financial_evidence_status":"companyfacts_identity_mismatch"} if facts_mismatch else {}),**({"identity_evidence":self.fallback_identity[2]} if self.fallback_identity else {}),
                "annual":annual,"quarterly":quarterly,"native_financial_evidence":native_financial_evidence(facts),"issuer_market_evidence":{**issuer_market_evidence(facts),"single_listed_security":not (self.fallback_identity and self.fallback_identity[2]["method"]=="directory_and_sec_cover") and len(set(sub.get("tickers",[])))==1 and len(sub.get("tickers",[]))==1},"issuer_is_fund":any(form in ("N-CSR","N-CSRS","N-CEN","N-2","N-2/A") for form in sub.get("filings",{}).get("recent",{}).get("form",[])),"issuer_sic":str(sub.get("sic") or "").zfill(4) if str(sub.get("sic") or "").isdigit() and 0<int(sub["sic"])<=9999 else None,"issuer_sic_description":sub.get("sicDescription"),"filings":recent_filings(sub,cik)}

# Only consolidated, standard US-GAAP facts in matching units.
TAGS={
 "Total Revenue":("USD",("Revenues","SalesRevenueNet","RevenueFromContractWithCustomerExcludingAssessedTax","RevenueFromContractWithCustomerIncludingAssessedTax")),
 "Net Income":("USD",("NetIncomeLoss",)),
 "Diluted EPS":("USD/shares",("EarningsPerShareDiluted",)),
 "Basic EPS":("USD/shares",("EarningsPerShareBasic",)),
 "Operating Income":("USD",("OperatingIncomeLoss",)),
 "Gross Profit":("USD",("GrossProfit",)),
 "Income Before Tax":("USD",("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",)),
 "Interest Expense":("USD",("InterestExpense","InterestAndDebtExpense","InterestExpenseNonOperating")),
 "Income Tax Expense":("USD",("IncomeTaxExpenseBenefit",)),
 "Net Interest Income":("USD",("InterestIncomeExpenseNet",)),
 "Noninterest Income":("USD",("NoninterestIncome",)),
 "Provision For Credit Losses":("USD",("ProvisionForLoanLeaseAndOtherLosses",)),
 "Insurance Premiums Earned":("USD",("PremiumsEarnedNet",)),
 "Insurance Claims Expense":("USD",("PolicyholderBenefitsAndClaimsIncurredNet",)),
 "Total Assets":("USD",("Assets",)),
 "Current Assets":("USD",("AssetsCurrent",)),
 "Total Liabilities":("USD",("Liabilities",)),
 "Current Liabilities":("USD",("LiabilitiesCurrent",)),
 "Stockholders Equity":("USD",("StockholdersEquity",)),
 "Cash And Cash Equivalents":("USD",("CashAndCashEquivalentsAtCarryingValue",)),
 "Total Debt":("USD",("LongTermDebtAndShortTermBorrowings","DebtCurrentAndNoncurrent")),
 "Current Debt":("USD",("DebtCurrent",)),
 "Long Term Debt Current":("USD",("LongTermDebtCurrent",)),
 "Long Term Debt Noncurrent":("USD",("LongTermDebtNoncurrent",)),
 "Long Term Debt And Finance Leases":("USD",("LongTermDebtAndFinanceLeaseObligations","LongTermDebtAndCapitalLeaseObligations")),
 "Long Term Debt And Finance Leases Current":("USD",("LongTermDebtAndFinanceLeaseObligationsCurrent","LongTermDebtAndCapitalLeaseObligationsCurrent")),
 "Long Term Debt And Finance Leases Noncurrent":("USD",("LongTermDebtAndFinanceLeaseObligationsNoncurrent","LongTermDebtAndCapitalLeaseObligationsNoncurrent")),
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
INSTANT={"Long Term Debt And Finance Leases","Long Term Debt And Finance Leases Current","Long Term Debt And Finance Leases Noncurrent","Current Debt","Net Loans","Gross Loans","Loan Loss Allowance","Deposits","Insurance Acquisition Costs","Real Estate Assets","Total Debt","Total Assets","Current Assets","Total Liabilities","Current Liabilities","Stockholders Equity","Cash And Cash Equivalents","Long Term Debt Current","Long Term Debt Noncurrent","Short Term Borrowings"}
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
        if not any(lo<=duration<=hi for lo,hi in ((140,220),(210,330),(300,430))): continue
        priors=[p for p in valid if p[0]==start and 70<=(end-p[1]).days-1<=110 and p[2]<=filed and 70<=(p[1]-start).days<=330]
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

def period_facts(body,quarterly=False,currency="USD",taxonomy_name=None):
    all_facts=body.get("facts",{})
    taxonomy=all_facts.get("us-gaap",{})
    tag_map=TAGS
    if taxonomy_name=="ifrs-full" or (taxonomy_name is None and not taxonomy):
        taxonomy=all_facts.get("ifrs-full",{})
        tag_map={label:(TAGS[label][0],tags) for label,tags in IFRS_TAGS.items()}
    # Retain native-currency evidence separately from the existing USD contract.
    out={}
    observations={}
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
                f={"value":x["val"],"tag":tag,"unit":unit,"filed":x["filed"],"accession":x["accn"],"form":x["form"],"start":x.get("start"),"end":key}
                observations.setdefault((label,key),[]).append(f)
                if old is None or (old["tag"]==tag and x["filed"]>old["filed"]):
                    by_end[key]=f
        if quarterly and label not in INSTANT and unit==currency:
            # SEC reports many cash flows only cumulatively. EPS, weighted-average shares,
            # balance sheet facts and ratios are not additive.
            for tag in tags:
                for end,derived in reconstruct_quarters(taxonomy.get(tag,{}).get("units",{}).get(unit,[]),tag,unit,forms).items():
                    by_end.setdefault(end,derived)
        for end,x in sorted(by_end.items())[-(12 if quarterly else 6):]:
            out.setdefault(end,{})[label]=x
    # When a later comparative filing repeats a value, retain a coherent
    # same-filing observation rather than rejecting a valid ratio. Never reconcile
    # differing values, durations, currencies, or tags.
    for end,row in out.items():
        for label,f in list(row.items()):
            if f.get("derivation"):continue
            same=[x for x in observations.get((label,end),[]) if x["tag"]==f["tag"] and x["filed"]==f["filed"] and x["start"]==f["start"]]
            if len({x["value"] for x in same})>1:del row[label]
        for anchor,labels in (
            ("Total Revenue",("Operating Income","Gross Profit")),
            ("Net Interest Income",("Noninterest Income",)),
            ("Income Before Tax",("Interest Expense",)),
            ("Stockholders Equity",("Net Income","Total Debt","Current Debt","Long Term Debt Current","Long Term Debt Noncurrent","Short Term Borrowings","Long Term Debt And Finance Leases","Long Term Debt And Finance Leases Current","Long Term Debt And Finance Leases Noncurrent")),
            ("Total Assets",("Current Liabilities",)),
        ):
            a=row.get(anchor)
            if not a:continue
            for label in labels:
                f=row.get(label)
                if not f or f.get("derivation") or f["accession"]==a["accession"]:continue
                choices=[x for x in observations.get((label,end),[]) if x["accession"]==a["accession"] and x["tag"]==f["tag"] and x["start"]==f["start"]]
                if choices and all(x["value"]==f["value"] for x in choices):
                    row[label]=max(choices,key=lambda x:x["filed"])
    # Anchor annual balance-sheet observations to reported full-year income periods.
    if not quarterly:
        dates={end for end,row in out.items() if any(k not in INSTANT for k in row)}
        out={end:row for end,row in out.items() if end in dates}
    return dict(sorted(out.items()))

def issuer_market_evidence(body):
    """Reported observations, never a current quote or market capitalization."""
    out={}
    dei=body.get("facts",{}).get("dei",{})
    for label,tax,tag,unit in (
        ("shares_outstanding",dei,"EntityCommonStockSharesOutstanding","shares"),
        ("public_float",dei,"EntityPublicFloat","USD"),
        ("balance_sheet_shares",body.get("facts",{}).get("us-gaap",{}),"CommonStockSharesOutstanding","shares"),
    ):
        candidates=[]
        for x in tax.get(tag,{}).get("units",{}).get(unit,[]):
            try:
                end=date.fromisoformat(x["end"]); filed=date.fromisoformat(x["filed"])
                if x.get("start") or not end<=filed<=date.today(): continue
                if x.get("form") not in ("10-K","10-K/A","10-Q","10-Q/A","20-F","20-F/A","40-F","40-F/A"): continue
                v=x["val"]
                if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0: continue
                if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",x["accn"]): continue
                candidates.append({"value":v,"unit":unit,"tag":tag,"end":x["end"],"filed":x["filed"],"accession":x["accn"]})
            except (KeyError,ValueError,TypeError,OverflowError):
                continue
        if candidates:
            # Keep a bounded, point-in-time history instead of discarding the
            # usable pre-quote observation when a later filing arrives.
            grouped={}
            for fact in candidates:
                grouped.setdefault((fact["end"],fact["filed"]),[]).append(fact)
            groups=sorted(grouped.items(),reverse=True)
            selected=groups[0][1]
            if len({x["value"] for x in selected})==1:
                out[label]=selected[0]
            elif label=="shares_outstanding":
                out["shares_ambiguous"]=True
            if unit=="shares":
                history=out.setdefault("share_observations",[])
                for _,facts in groups[:24]:
                    if len({x["value"] for x in facts})==1:
                        history.append(facts[0])
                    else:
                        # Keep conflicting observations so quote-date validation
                        # cannot silently fall back through a known conflict.
                        history.extend(list({x["value"]:x for x in facts}.values())[:2])
    # Cover-page share count is preferred; only use an actual outstanding-share
    # balance when the cover-page observation is absent (not conflicting).
    if "shares_outstanding" not in out and not out.get("shares_ambiguous") and "balance_sheet_shares" in out:
        out["shares_outstanding"]=out["balance_sheet_shares"]
    return out

def financial_periods(body):
    """Select one coherent taxonomy by most recent complete annual core; no mixing."""
    tax=body.get("facts",{})
    candidates=[]
    for name in ("us-gaap","ifrs-full"):
        if not tax.get(name):continue
        a=period_facts(body,taxonomy_name=name)
        core=[p for p,r in a.items() if "Total Revenue" in r and "Net Income" in r]
        candidates.append((max(core,default=""),len(core),len(a),name,a))
    if not candidates:return {},{}
    _,_,_,name,a=max(candidates,key=lambda x:x[:3])
    return a,period_facts(body,quarterly=True,taxonomy_name=name)
def annual_facts(body):
    return financial_periods(body)[0]
def quarterly_facts(body):
    return financial_periods(body)[1]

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
    for tag in ("Revenues","SalesRevenueNet","RevenueFromContractWithCustomerExcludingAssessedTax","RevenueFromContractWithCustomerIncludingAssessedTax","Revenue"):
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


