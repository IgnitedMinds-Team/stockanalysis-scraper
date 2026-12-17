import datetime, re

def financial_periods(table, today):
    """Use dated statement columns, never the scrape time or an undated TTM label."""
    periods=[]
    for header in table.get("headers",[]):
        try:
            date=datetime.datetime.strptime(str(header).strip(),"%b %Y").date()
            # Month end, including leap years.
            following=date.replace(day=28)+datetime.timedelta(days=4)
            end=following.replace(day=1)-datetime.timedelta(days=1)
            if end<=today:periods.append(end)
        except (ValueError,TypeError):
            continue
    return periods

def financial_source_quality(tables, today=None):
    today=today or datetime.datetime.now(datetime.timezone.utc).date()
    annual=next((t for t in tables if t.get("id")=="profit-loss"),{})
    quarterly=next((t for t in tables if t.get("id")=="quarters"),{})
    annual_periods=financial_periods(annual,today)
    quarterly_periods=financial_periods(quarterly,today)
    latest=max(annual_periods+quarterly_periods,default=datetime.date.min)
    # This is source selection, not relaxation of downstream financial validation.
    annual_current=bool(annual_periods and (today-max(annual_periods)).days<=550)
    current=(today-latest).days<=210 and annual_current
    labels=[str(row[0]).strip() for row in annual.get("rows",[]) if row]
    core=all(any(re.match(pattern,label,re.I) for label in labels) for pattern in (r"^Sales|^Revenue",r"^Net Profit",r"^EPS"))
    complete=core and bool(annual_periods)
    return (int(current and complete),int(current),int(complete),latest.toordinal())

