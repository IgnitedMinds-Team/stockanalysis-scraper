"""Private portfolio progress transport; no scraping or credential access at import."""
import base64
import datetime
import json
import urllib.error
import urllib.request

ROOT = "https://api.github.com/repos/IgnitedMinds-Team/stockanalysis/contents/data/portfolio-"
BRANCH = "portfolio-runtime-data"

def write_private_json(token, kind, request_id, payload, opener=None):
    """Use object metadata for SHA lookup, including existing files above 1 MB."""
    opener = opener or urllib.request.urlopen
    url = ROOT + kind + "/" + request_id + ".json"
    headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github.object+json",
               "User-Agent": "EquiSightPortfolioProgress", "Content-Type": "application/json"}
    for attempt in range(3):
        try:
            with opener(urllib.request.Request(url + "?ref=" + BRANCH, headers=headers), timeout=15) as response:
                sha = json.load(response)["sha"]
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            sha = None
        body = {"message": "Portfolio refresh " + kind, "branch": BRANCH,
                "content": base64.b64encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).decode()}
        if sha:
            body["sha"] = sha
        try:
            with opener(urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="PUT"), timeout=15):
                return
        except urllib.error.HTTPError as error:
            if error.code not in (409, 422) or attempt == 2:
                raise

def publish_portfolio_progress(token, request_id, total, processed, available, failed,
                               records=None, phase="core", research_processed=0, writer=None):
    """Keep polled counts small; full partial recovery evidence lives in a separate private file."""
    writer = writer or write_private_json
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    summary = {"schema_version": 2, "request_id": request_id, "total": total,
               "processed": processed, "available": available, "failed": failed,
               "updated_at": now, "phase": phase, "research_processed": research_processed}
    # Counts are published independently so even a failed snapshot does not hide live progress.
    try:
        writer(token, "progress", request_id, summary)
    except Exception:
        print("Private progress update unavailable", flush=True)
    if records is not None:
        snapshot = {"schema_version": 2, "request_id": request_id, "updated_at": now,
                    "records": [r for r in records if r and r["status"] in ("Available", "Partial")]}
        try:
            writer(token, "partials", request_id, snapshot)
        except Exception:
            print("Private partial evidence update unavailable", flush=True)
