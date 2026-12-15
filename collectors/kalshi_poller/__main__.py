"""https://docs.kalshi.com/api-reference/market/get-markets"""

import logging
from decimal import InvalidOperation

from collectors.common import error_message, number, run, utc
from engine.rulebook_parser import settlement_station

BASE = "https://external-api.kalshi.com/trade-api/v2"
SERIES = ("KXHIGHNY", "KXHIGHCHI")
_reported_tickers: set[str] = set()
FIELDS = ("yes_bid_dollars", "yes_ask_dollars", "last_price_dollars")


def parse(market):
    ticker = market["ticker"]
    if not isinstance(ticker, str) or not ticker.strip():
        raise ValueError("missing ticker")
    quotes = tuple(number(market.get(field)) for field in FIELDS)
    if any(q is not None and not 0 <= q <= 1 for q in quotes):
        raise ValueError("invalid dollar quote")
    return ticker, utc(market["close_time"]), quotes


def collect(api, db, series):
    params = {"series_ticker": series, "status": "open", "limit": 1000}
    cursors = set()
    seen = set()
    while True:
        page, received = api.get("/markets", **params)
        rows = []
        for market in page["markets"]:
            try:
                ticker, close, quotes = parse(market)
            except (KeyError, TypeError, ValueError, InvalidOperation, OverflowError) as exc:
                logging.warning("Skipping invalid market in %s (%s)", series, error_message(exc))
                continue
            if ticker not in seen:
                seen.add(ticker)
                try:
                    station = settlement_station(market)
                except ValueError as exc:
                    if ticker not in _reported_tickers:
                        logging.error("Unverified station for %s (%s)", ticker, error_message(exc))
                        _reported_tickers.add(ticker)
                    station = None
                rows.append((ticker, close, station, quotes))

        # Never hold a transaction open while waiting for another page.
        if rows:
            with db.transaction(), db.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO markets (ticker, venue, close_time, station_id)
                       VALUES (%s, 'kalshi', %s, %s)
                       ON CONFLICT (ticker) DO UPDATE
                       SET close_time = EXCLUDED.close_time,
                           station_id = COALESCE(EXCLUDED.station_id, markets.station_id)
                       WHERE markets.close_time IS DISTINCT FROM EXCLUDED.close_time
                          OR (EXCLUDED.station_id IS NOT NULL
                              AND markets.station_id IS DISTINCT FROM EXCLUDED.station_id)""",
                    [(ticker, close, station) for ticker, close, station, _ in rows],
                )
                cursor.executemany(
                    """INSERT INTO prices (ts, ticker, yes_bid, yes_ask, last_price)
                       VALUES (%s, %s, %s, %s, %s)""",
                    [(received, ticker, *quotes) for ticker, _, _, quotes in rows],
                )
        token = page.get("cursor")
        if not token:
            return
        if not isinstance(token, str) or token in cursors:
            raise ValueError("invalid pagination cursor")
        cursors.add(token)
        params["cursor"] = token


if __name__ == "__main__":
    run(BASE, 2, SERIES, 5, collect)
