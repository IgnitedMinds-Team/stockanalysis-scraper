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
NUMBER = re.compile(r"^[-+]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\d*\.\d+)\s*(?:%|x)?$", re.I)


def parse_ratio_rows(rows):
    """Return (verified fields, failures). Reject missing or ambiguous ratios.

    rows = [{"label": "PEG Ratio", "value": "0.94"}, ...] captured
    from two separate, paired DOM nodes under #top-ratios li.
    """
    matches = {key: [] for key in LABELS}
    failures = []
    for row in rows:
        label = " ".join(str(row.get("label") or "").split())
        raw = str(row.get("value") or "").strip().replace("\u2212", "-")
        for key, pattern in LABELS.items():
            if not pattern.fullmatch(label):
                continue
            if not NUMBER.fullmatch(raw):
                failures.append({"metric": key, "reason": "Non-numeric or mixed value for exact label"})
                continue
            value = float(raw.rstrip(" %xX").replace(",", ""))
            if not math.isfinite(value):
                failures.append({"metric": key, "reason": "Non-finite ratio"})
                continue
            matches[key].append((value, label, raw))
    result = {}
    for key, candidates in matches.items():
        if len(candidates) != 1:
            failures.append({"metric": key, "reason": "Missing or ambiguous exact Screener.in ratio label", "matched_rows": len(candidates)})
            continue
        value, label, raw = candidates[0]
        if key != "peg" and value < 0:
            failures.append({"metric": key, "reason": "Negative nonsensical non-PEG ratio"})
            continue
        result[key] = {"value": value, "label": label, "raw": raw}
    return result, failures
