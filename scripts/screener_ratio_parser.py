"""Strict parser for explicitly labeled Screener.in Premium top-ratio fields.

Never infer PEG from P/E, earnings growth, numerical neighbours, or other sources.
The caller supplies text from the label/value DOM nodes of the same top-ratio row.
"""
import math
import re

LABELS = {
    "peg": re.compile(r"^peg(?:\s+ratio)?$", re.I),
    "debt_equity": re.compile(r"^debt\s*(?:to|/)\s*equity$", re.I),
    "industry_pe": re.compile(r"^industry\s*p\s*/?\s*e$", re.I),
}
OPTIONAL_LABELS = {
    "enterprise_value": re.compile(r"^enterprise\s+value$", re.I),
    "ev_ebitda": re.compile(r"^(?:ev|enterprise\s+value)\s*/\s*ebitda$", re.I),
    "cash_equivalents": re.compile(r"^cash\s+(?:and|&)\s+cash\s+equivalents$", re.I),
}
for years in (3, 5, 7, 10):
    OPTIONAL_LABELS[f"median_pe_{years}y"] = re.compile(
        rf"^(?:median\s+p\s*/?\s*e\s+{years}\s*(?:years?|yrs?)|{years}\s*(?:years?|yrs?)\s+median\s+p\s*/?\s*e|historical\s+p\s*/?\s*e\s+{years}\s*(?:years?|yrs?))$", re.I
    )
AMOUNT = re.compile(r"^\s*(?:₹|INR|Rs\.?)?\s*([-+]?(?:\d+(?:,\d+)*(?:\.\d+)?|\d*\.\d+))\s*(?:Cr\.?|crore)\s*$", re.I)
NUMBER = re.compile(r"^[-+]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\d*\.\d+)\s*(?:%|x)?$", re.I)


def parse_ratio_rows(rows):
    """Return (verified fields, failures). Reject missing or ambiguous ratios.

    rows = [{"label": "PEG Ratio", "value": "0.94"}, ...] captured
    from two separate, paired DOM nodes under #top-ratios li.
    """
    patterns = {**LABELS, **OPTIONAL_LABELS}
    matches = {key: [] for key in patterns}
    failures = []
    for row in rows:
        label = " ".join(str(row.get("label") or "").split())
        raw = str(row.get("value") or "").strip().replace("\u2212", "-")
        for key, pattern in patterns.items():
            if not pattern.fullmatch(label):
                continue
            amount = AMOUNT.fullmatch(raw) if key in ("enterprise_value", "cash_equivalents") else None
            if (key in ("enterprise_value", "cash_equivalents") and not amount) or (key not in ("enterprise_value", "cash_equivalents") and not NUMBER.fullmatch(raw)):
                failures.append({"metric": key, "reason": "Non-numeric or mixed value for exact label"})
                continue
            value = float((amount.group(1) if amount else raw.rstrip(" %xX")).replace(",", ""))
            if key.startswith("median_pe_") and (value <= 0 or raw.endswith("%")):
                failures.append({"metric": key, "reason": "Historical PE must be a positive multiple"})
                continue
            if not math.isfinite(value):
                failures.append({"metric": key, "reason": "Non-finite ratio"})
                continue
            matches[key].append((value, label, raw))
    result = {}
    for key, candidates in matches.items():
        if len(candidates) != 1:
            if key in OPTIONAL_LABELS and not candidates:
                continue
            failures.append({"metric": key, "reason": "Missing or ambiguous exact Screener.in ratio label", "matched_rows": len(candidates)})
            continue
        value, label, raw = candidates[0]
        if key not in ("peg", "enterprise_value", "ev_ebitda") and value < 0:
            failures.append({"metric": key, "reason": "Negative nonsensical non-PEG ratio"})
            continue
        result[key] = {"value": value, "label": label, "raw": raw}
    return result, failures
