# EquiSight 93-stock official Finnhub API recovery

Finnhub free pricing is personal-use, not a commercial redistribution license:
https://finnhub.io/pricing and https://finnhub.io/register.
The user requires free-only sources. The API key does not establish usage rights.
Before live collection for this application, obtain a no-cost written grant covering
the intended use, automated retrieval, storage, website display and Excel export.
Record its nonsecret reference as US_FINNHUB_PERMISSION_REF (protected GitHub
environment variable and matching Vercel environment variable). Do not use a
placeholder as authorization. If permission is unavailable, leave both disabled.
No scraping Finviz, premium-endpoint retries or paid upgrade is configured.

The workflow checks the exact 93 custom theme rows against current SEC identity,
requests profile2, metric and quote at the pilot's <=48 requests/minute rate,
checks USD/NASDAQ ticker, timestamp, numeric ranges and price/EPS/share arithmetic.
The audit reports aggregate field counts without persisting or logging vendor
values. Only an explicitly approved publish run stages and publishes the
separate Finnhub cache, after testing the website consumer. No SEC history
is overwritten. No publication is enabled by default.

The consumer requires the matching reviewed reference and fresh snapshot,
independent same-date quote confirmation and compatible security type/currency.
Provider trailing P/E is separate from SEC trailing P/E; compare only same-date
same-SIC vendor peers excluding the subject with at least five distinct issuers.
Prefer an existing SEC-comparable group if the vendor lacks peers.
Forward P/E is a vendor forecast ratio with unspecified forecast horizon; never
infer raw EPS or claim a next-year or NTM period. pegTTM is shown only as a labelled
unscored ratio; it does not establish an analyst forecast PEG. Annual D/E
is displayed as a fallback only and not misrepresented as SEC historical data.
Vendor TTM EPS, TTM ROE and annual operating margin are available for validation,
but cannot replace SEC historical series. 13F ownership subset is never total
institutional ownership. Missing data, stale data and negative earnings are not
converted into fabricated values. SEC historical EPS, ROCE and OPM remain
independent evidence; existing SEC/13F recovery workflows remain available.

After both PRs are reviewed, run consolidated regression and the workflow in
audit mode. Review coverage and source discrepancies before a separate explicit
publication approval. Existing production data remains unchanged by the audit.
