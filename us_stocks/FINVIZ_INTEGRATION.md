# NASDAQ-100 Finviz readiness (free-only)

Public-page feasibility, 25 December 2026: all 93 approved ticker pages were
accessible and identified as NASDAQ/NDX. Number with displayed numeric data:
market cap 93, trailing P/E 85, forward P/E 90, PEG 88, debt/equity 88,
institutional ownership 93, insider ownership 93. This is page visibility,
not verified publishable coverage. Negative earnings/growth can make ratios
not applicable; provider and SEC evidence may disagree.

No automated Finviz network client or scheduled workflow is enabled.
Finviz's documented API is an Elite feature. Free page viewing does not
establish permission to collect automatically, store, display or redistribute.
Request written no-cost authorization covering all of these uses, including
Excel export, source attribution, and permissible access method/rate. Do not
copy data into the private branch until authorized. Do not bypass access
restrictions or use account/API credentials without authorization.

## Offline staging contract (after permission)

The provider must supply (or expressly permit obtaining and normalizing) a
dated JSON delivery:
- root: version=1, source="https://finviz.com/", permission_ref (nonsecret
  reference to the reviewed written grant), as_of (YYYY-MM-DD end-of-day
  quote date), collected_at (UTC ISO timestamp), records (exact approved 93).
- each row: ticker, exchange="NASDAQ", cik (SEC matched integer),
  currency="USD", as_of; metrics close, market_cap (USD, not billions),
  shares_outstanding (shares), trailing_pe, eps_ttm (USD/share), forward_pe,
  eps_next_year (USD/share), eps_growth_3_5y (%), peg, debt_to_equity,
  institutional_holding (%), insider_holding (%). Use JSON null for
  genuinely absent metrics; never substitute zero. Include all keys.

Set US_FINVIZ_PERMISSION_REF to the reviewed nonsecret permission reference
in the protected staging environment, then run:

    python us_stocks/nasdaq100_finviz.py <isolated-theme-dir> <approved-roster-json> <authorized-delivery-json>

The importer verifies every security against the existing SEC collection, enforces
the exact 93 ticker roster, current dates and numeric/null schema, and atomically
stages finviz-market.json in the isolated theme directory. It does not publish.
Validate against the website candidate and independently dated market feed;
review rejected ratios and coverage changes before publishing the single cache
file. Consumer also requires US_FINVIZ_PERMISSION_REF to match the snapshot.
Removing the environment setting disables the Finviz overlay immediately on
next uncached request. SEC history remains unchanged. No account/signup or
payment is needed for the offline tests.

Next steps after written permission: implement only the agreed acquisition
method, test actual delivery across all 93, resolve market-cap/share-class
discrepancies, run the full protected regression, then approve deployment.
