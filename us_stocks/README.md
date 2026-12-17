# US stock collection (initial implementation)

Manual workflow: US Stocks - Yahoo Finance Data Collection.

Configure repository secrets US_UNIVERSE_URL (authenticated HTTPS endpoint serving the deduplicated IBKR workbook), US_OUTPUT_URL (authenticated private JSON ingestion endpoint), and US_DATA_TOKEN (bearer credential for both endpoints). Set US_YAHOO_AUTHORIZED=true only after confirming data usage rights. Never commit the workbook or collected Yahoo data to this public repository.

The receiver must upsert by exchange and ticker, merge partial refreshes, and retain previously successful snapshots on failed or incomplete refreshes. The receiver is not implemented here.

Use validate mode first with batch_size=25 and offset=0. Continue with offsets on the same immutable workbook. Full mode collects statements and daily price history. Validation checks provider exchange and equity type; ambiguous identities require further review. No automatic full-universe scheduling yet.

Current scope: initial Yahoo provider, manual batching, synthetic parser tests. Actual workbook header compatibility, live provider calls, ingestion integration, SEC EDGAR fallback, automatic checkpointing, news, derived financial ratios and technical indicators, UI and screening engine integration remain to be tested or implemented. Do not enable production until verified.
