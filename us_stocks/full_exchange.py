"""Run the existing checkpointed SEC sequence for exactly one exchange."""
import os
import re
import time
from pathlib import Path
from collect import universe
from collect_sequence import run


def collect_exchange():
    exchange = os.environ.get('EXCHANGE')
    if exchange not in ('NYSE', 'NASDAQ') or os.environ.get('MODE') != 'full' or os.environ.get('US_DATA_PROVIDER') != 'sec':
        raise ValueError('Expected one exchange and full SEC mode')
    base = os.environ['COLLECTION_ID']
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}', base):
        raise ValueError('Invalid refresh ID')
    rows = universe(Path(os.environ['US_UNIVERSE_PATH']).read_bytes(), exchange)
    if not rows or any(row['exchange'] != exchange for row in rows):
        raise ValueError('Invalid exchange universe')
    base = f'{exchange.lower()}-{base}'
    failures = 0
    for offset in range(0, len(rows), 1000):
        for attempt in range(3):
            os.environ.update(OFFSET=str(offset), BATCH_SIZE='200', BATCH_COUNT='5', COLLECTION_ID=f'{base}-g{offset}')
            try:
                run()
                break
            except (SystemExit, Exception) as exc:
                if isinstance(exc, SystemExit) and exc.code != 1:
                    raise
                if attempt == 2:
                    failures += 1
                else:
                    time.sleep(30 * (attempt + 1))
    print(f'US_FULL_REFRESH total={len(rows)} failed_groups={failures}', flush=True)
    return failures == 0


if __name__ == '__main__':
    try:
        raise SystemExit(0 if collect_exchange() else 1)
    except Exception:
        print('US_ERROR=RuntimeError', flush=True)
        raise SystemExit(1) from None
