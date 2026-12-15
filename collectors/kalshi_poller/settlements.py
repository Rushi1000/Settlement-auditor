"""Export daily highs from public Kalshi markets and historical/markets."""

import csv
import logging
import sys
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import InvalidOperation

from collectors.common import PublicAPI, USER_AGENT, number
from collectors.kalshi_poller.__main__ import BASE, SERIES

START = date(2026, 8, 14)
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def settled(api, series):
    # Only the recent endpoint supports a status filter.
    for path in ("/markets", "/historical/markets"):
        params = {"series_ticker": series, "limit": 1000}
        if path == "/markets":
            params["status"] = "settled"
        cursors = set()
        while True:
            page, _ = api.get(path, **params)
            for market in page["markets"]:
                if market["status"] == "finalized":
                    yield market
            cursor = page.get("cursor")
            if not cursor:
                break
            if cursor in cursors:
                raise ValueError(f"repeated cursor for {series} on {path}")
            cursors.add(cursor)
            params["cursor"] = cursor


def daily(api, through):
    groups = defaultdict(dict)
    for series in SERIES:
        for market in settled(api, series):
            # The archive also returns legacy HIGHNY / HIGHCHI contracts.
            if not market["ticker"].startswith(series + "-"):
                continue
            prefix, code = market["event_ticker"].split("-")
            ticker = market["ticker"]
            if prefix != series or not ticker.startswith(f"{prefix}-{code}-"):
                raise ValueError(f"unexpected market {ticker}")
            day = date(2000 + int(code[:2]), MONTHS.index(code[2:5]) + 1, int(code[5:]))
            if START <= day <= through:
                group = groups[day, series]
                record = (market.get("expiration_value"), market["result"])
                if group.setdefault(ticker, record) != record:
                    raise ValueError(f"conflicting copies of {ticker}")

    for offset in range((through - START).days + 1):
        day = START + timedelta(days=offset)
        for series in SERIES:
            group = groups[day, series]
            winners = [t for t, (_, result) in group.items() if result == "yes"]
            values = set()
            issues = set()
            for raw, _ in group.values():
                try:
                    if raw in (None, ""):
                        issues.add("missing_value")
                    else:
                        values.add(number(raw))
                except (ValueError, InvalidOperation):
                    issues.add("invalid_value")
            if not group:
                issues.add("no_settled_markets")
            elif len(winners) != 1:
                issues.add("winner_count")
            if len(values) > 1:
                issues.add("conflict")
            high = next(iter(values)) if len(values) == 1 else ""
            yield day, series, high, len(group), "|".join(sorted(winners)), "|".join(sorted(issues)) or "ok"


def main():
    import httpx

    logging.basicConfig(level=logging.INFO)
    with httpx.Client(base_url=BASE, headers={"User-Agent": USER_AGENT}, timeout=30) as client:
        api = PublicAPI(client, 2, httpx.RequestError)
        rows = list(daily(api, datetime.now(UTC).date() - timedelta(days=1)))
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(("event_date", "series", "high_f", "markets", "winning_ticker", "status"))
    out.writerows(rows)


if __name__ == "__main__":
    main()
