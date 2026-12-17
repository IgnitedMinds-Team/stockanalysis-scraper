"""Calculate sample medians of observed historical PE; never extrapolate."""
from datetime import date, timedelta
from statistics import median
import math

def historical_multiple_fields(values, as_of, metric='pe'):
    labels={'pe':'PE','pb':'P/B','ev_ebitda':'EV/EBITDA','ps':'P/S'}
    if metric not in labels:
        return {}
    points = {}
    for row in values:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            return {}
        try:
            d = date.fromisoformat(row[0])
        except (ValueError, TypeError):
            return {}
        if d > as_of or d in points:
            return {}
        v = row[1]
        points[d] = float(v) if type(v) in (float, int) and math.isfinite(v) and v > 0 else None
    if not points:
        return {}
    result = {}
    for years in (3, 5, 7, 10):
        try:
            start = as_of.replace(year=as_of.year-years)
        except ValueError:
            start = as_of.replace(year=as_of.year-years, day=28)
        window = sorted((d,v) for d,v in points.items() if start <= d <= as_of)
        if not window or window[0][0] > start+timedelta(days=14) or window[-1][0] < as_of-timedelta(days=14):
            continue
        if any((b[0]-a[0]).days > 21 for a,b in zip(window,window[1:])):
            continue
        valid = [v for _,v in window if v is not None]
        expected = (as_of-start).days/7
        if len(valid) < expected*0.8 or len(valid) < len(window)*0.8:
            continue
        result[f"median_{metric}_{years}y"] = {"label":f"Median {labels[metric]} {years} years","value":median(valid),"method":"observed weekly chart sample median","metric":metric,"observations":len(valid),"total_observations":len(window),"first_date":window[0][0].isoformat(),"last_date":window[-1][0].isoformat()}
    return result


def historical_pe_fields(values, as_of):
    return historical_multiple_fields(values, as_of, 'pe')
