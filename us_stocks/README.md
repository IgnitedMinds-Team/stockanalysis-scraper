# US stock collection (initial implementation)

Manual workflow: US Stocks - Yahoo Finance Data Collection.

Configure repository secrets US_UNIVERSE_URL (authenticated HTTPS endpoint serving the deduplicated IBKR workbook), US_OUTPUT_URL (authenticated private JSON ingestion endpoint), and US_DATA_TOKEN (bearer credential for both endpoints). Set US_YAHOO_AUTHORIZED=true only after confirming data usage rights. Never commit the workbook or collected Yahoo data to this public repository.

The receiver must upsert by exchange and ticker, merge partial refreshes, and retain previously successful snapshots on failed or incomplete refreshes. The receiver is not implemented here.

Use validate mode first with batch_size=25 and offset=0. Continue with offsets on the same immutable workbook. Full mode collects statements and daily price history. Validation checks provider exchange and equity type; ambiguous identities require further review. No automatic full-universe scheduling yet.

Current scope: initial Yahoo provider, manual batching, synthetic parser tests. Actual workbook header compatibility, live provider calls, ingestion integration, SEC EDGAR fallback, automatic checkpointing, news, derived financial ratios and technical indicators, UI and screening engine integration remain to be tested or implemented. Do not enable production until verified.

### Optional independent end-of-day quote snapshot

The **US Stocks - EOD Market Quotes** workflow collects only public NYSE/NASDAQ closing prices from [post-no-preference/stocks](https://www.dolthub.com/repositories/post-no-preference/stocks) through DoltHub's public SQL API. The price data is CC BY-SA 4.0 ([license](https://creativecommons.org/licenses/by-sa/4.0/)), including adapted price datasets; EquiSight preserves source and license in the UI and Excel. No market-data credentials or Yahoo access are required. No live/intraday price is claimed. The optional market snapshot is isolated from the SEC and financial index; publish only from main, with the established private storage credentials. It does not refresh SEC data or deploy the website. Market capitalization is an estimate only when verified fresh SEC common shares outstanding, common-security identity and split checks are available. ADRs, multiple listed classes and unsuitable securities abstain from issuer valuation.
