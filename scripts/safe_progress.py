"""Run a scraper with strictly allowlisted public progress and private diagnostics."""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

PATTERNS = {
    "premium": re.compile(r"^Premium (\d+) / (\d+) "),
    "history": re.compile(r"^History (\d+) / (\d+) "),
    "pre-ipo": re.compile(r"^(\d+)/(\d+) "),
    "pre-ipo-public": re.compile(r"^(\d+)/(\d+) "),
    "market-cap": re.compile(r"^(\d+)/(\d+) "),
}
EVENT = re.compile(r"^SAFE_PROGRESS (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)$")


def public_event(line, engine):
    """Return only numeric counts, never arbitrary input or company text."""
    m = EVENT.fullmatch(line.strip())
    if m:
        processed, total, success, partial, failed, cached, ratios = map(int, m.groups())
        if 0 <= processed <= total <= 1000000 and success + partial + failed + cached == processed and 0 <= ratios <= 3 * processed:
            return processed, total, success, partial, failed, cached, ratios
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", required=True, choices=["premium", "history", "recycling", "pre-ipo", "pre-ipo-public", "market-cap"])
    parser.add_argument("--log", required=True)
    parser.add_argument("--error-log", required=True)
    parser.add_argument("script")
    args = parser.parse_args()
    start = time.monotonic()
    last = start
    counts = None
    lock = threading.Lock()
    finished = threading.Event()

    def elapsed():
        return int(time.monotonic() - start)

    def heartbeat():
        while not finished.wait(30):
            with lock:
                p = f"{counts[0]}/{counts[1]}" if counts else "not yet reported"
                print(f"Heartbeat: scraper process active | elapsed {elapsed()}s | processed {p} | last progress {int(time.monotonic()-last)}s ago", flush=True)

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    path = Path(args.log)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as private, open(args.error_log, "w", encoding="utf-8") as raw:
            with subprocess.Popen([sys.executable, "-u", args.script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", env=env, bufsize=1) as proc:
                for line in proc.stdout:
                    raw.write(line)
                    raw.flush()
                    # Store structured company details only, not arbitrary tracebacks,
                    # raw HTTP responses, session cookies or environment dumps.
                    if line.startswith("PRIVATE_PROGRESS "):
                        try:
                            event = json.loads(line[len("PRIVATE_PROGRESS "):])
                            if isinstance(event, dict):
                                safe = {k: event[k] for k in ("company", "status", "metrics", "reason") if k in event}
                                private.write(json.dumps(safe, ensure_ascii=False) + "\n")
                                private.flush()
                        except (ValueError, TypeError):
                            pass
                    if args.engine == "history":
                        if line.strip() == "SAFE_HISTORY_AUTH_OK":
                            print("History API service authentication verified.", flush=True)
                        elif line.strip() in ("SAFE_HISTORY_AUTH_FAILED oidc_identity_unavailable", "SAFE_HISTORY_AUTH_FAILED service_identity_rejected", "SAFE_HISTORY_AUTH_FAILED probe_failed"):
                            reason = line.strip().split()[-1]
                            message = {"oidc_identity_unavailable": "GitHub OIDC identity unavailable; check id-token permission.", "service_identity_rejected": "History API rejected service identity; check the deployed API and workflow trust.", "probe_failed": "History API authentication preflight failed; check the API deployment and connectivity."}[reason]
                            print(message + " Refresh aborted.", flush=True)
                        else:
                            failure = re.fullmatch(r"SAFE_HISTORY_FAILURE (rate_limited|access_denied|timeout|api_unavailable|extraction_failed) (\d{1,6})", line.strip())
                            if failure:
                                print(f"History refresh failure category: {failure.group(1)} ({int(failure.group(2))} companies).", flush=True)
                    if args.engine == "market-cap":
                        master = re.fullmatch(r"SAFE_MASTER (nse|bse) (\d{1,6})", line.strip())
                        unavailable = re.fullmatch(r"SAFE_MASTER_UNAVAILABLE (nse|bse)", line.strip())
                        if master:
                            print(f"Exchange master {master.group(1).upper()}: {int(master.group(2))} ISIN mappings loaded.", flush=True)
                        elif unavailable:
                            print(f"Exchange master {unavailable.group(1).upper()}: download or schema validation failed.", flush=True)
                        backoff = re.fullmatch(r"SAFE_BACKOFF (\d{1,4})", line.strip())
                        if backoff and 1 <= int(backoff.group(1)) <= 1200:
                            print(f"Provider HTTP 429: pausing for {int(backoff.group(1))} seconds per retry policy.", flush=True)
                        elif line.strip() == "SAFE_TIMEOUT":
                            print("Provider request timed out; recording retryable failure.", flush=True)
                        elif line.strip() in ("Screener paused access: HTTP 403", "Screener paused access: HTTP 429"):
                            print("Provider denied or rate-limited further requests; stopping safely.", flush=True)
                    event = public_event(line, args.engine)
                    if event:
                        p, n, ok, partial, bad, cached, ratios = event
                        with lock:
                            counts = (p, n)
                            last = time.monotonic()
                            pct = 100*p/n if n else 100
                            print(f"Progress {p}/{n} ({pct:.1f}%) | successful {ok} | partial {partial} | failed {bad} | cached {cached} | ratios {ratios} | elapsed {elapsed()}s", flush=True)
                    else:
                        m = PATTERNS.get(args.engine)
                        match = m.match(line) if m else None
                        if match and args.engine not in ("premium", "history"):
                            p, n = map(int, match.groups())
                            if 0 <= p <= n <= 1000000:
                                with lock:
                                    counts = (p, n)
                                    last = time.monotonic()
                                    print(f"Progress {p}/{n} ({100*p/n if n else 100:.1f}%) | elapsed {elapsed()}s", flush=True)
                return proc.wait()
    finally:
        finished.set()
        thread.join(timeout=1)


if __name__ == "__main__":
    sys.exit(main())
