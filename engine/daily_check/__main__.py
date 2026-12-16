"""Check yesterday once. A pending settlement or transient failure exits 75."""

import argparse
import logging
import os
from datetime import UTC, datetime

from collectors.common import PublicAPI, USER_AGENT, error_message
from collectors.kalshi_poller.__main__ import BASE
from . import TRACKED, previous, run_check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--station", choices=TRACKED, help="default: all tracked stations")
    parser.add_argument("--scheduled", action="store_true",
                        help="use the last 09:00 deadline for timer retries after midnight")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    dsn = os.environ.get("AUDITOR_DB_URL")
    if not dsn:
        parser.error("Set AUDITOR_DB_URL")

    import httpx
    import psycopg

    headers = {"User-Agent": USER_AGENT}
    retry = False
    try:
        with (
            psycopg.connect(dsn, autocommit=True) as db,
            httpx.Client(base_url="https://api.weather.gov", timeout=30,
                         headers=headers | {"Accept": "application/ld+json"}) as client,
            httpx.Client(base_url=BASE, headers=headers, timeout=30) as exchange,
        ):
            nws = PublicAPI(client, 1, httpx.RequestError)
            kalshi = PublicAPI(exchange, 2, httpx.RequestError)
            for station in [args.station] if args.station else TRACKED:
                now = datetime.now(UTC)
                check = previous(station, now, args.scheduled)
                if check is None:
                    logging.info("%s not due yet", station)
                    continue
                try:
                    if not run_check(db, nws, kalshi, check, now):
                        retry = True
                except Exception as exc:
                    logging.error("%s failed: %s", station, error_message(exc))
                    retry = True
    except psycopg.Error as exc:
        logging.error("Database unavailable: %s", error_message(exc))
        retry = True
    return 75 if retry else 0


if __name__ == "__main__":
    raise SystemExit(main())
