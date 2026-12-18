"""Load one past market day into the database so the dashboard can replay it.

    python -m engine.replay.backfill 2025-06-02 [KXHIGHNY]

Reads only public data: Kalshi historical markets and 1-minute candlesticks
(https://docs.kalshi.com/api-reference/historical/get-historical-market-candlesticks)
and the archived NWS readings already in docs/data/. Writes markets, prices,
observations and one anomalies row (replay=true) holding the settlement, so
the dashboard can mark when and at what value the market settled.
"""

import csv
import json
import logging
import re
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from collectors.common import PublicAPI, USER_AGENT, number, utc

BASE = "https://external-api.kalshi.com/trade-api/v2"
CITIES = {"KXHIGHNY": ("KNYC", "America/New_York"), "KXHIGHCHI": ("KMDW", "America/Chicago")}
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
DATA = Path(__file__).resolve().parents[2] / "docs" / "data"


def event_ticker(series, day):
    return f"{series}-{day:%y}{MONTHS[day.month - 1]}{day:%d}"


def window(day, tz):
    """10:00 the day before to 12:00 the day after, local time (matches timelapse.sh)."""
    zone = ZoneInfo(tz)
    start = datetime.combine(day - timedelta(days=1), datetime.min.time(), zone).replace(hour=10)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), zone).replace(hour=12)
    return start.astimezone(UTC), end.astimezone(UTC)


def markets(api, event):
    for path in ("/historical/markets", "/markets"):
        page, _ = api.get(path, event_ticker=event, limit=100)
        found = [m for m in page.get("markets", []) if m.get("event_ticker") == event]
        if found:
            return found
    raise ValueError(f"no markets for {event}")


def candles(api, market, series, start, end):
    params = dict(start_ts=int(start.timestamp()), end_ts=int(end.timestamp()), period_interval=1)
    for path in (f"/historical/markets/{market}/candlesticks",
                 f"/series/{series}/markets/{market}/candlesticks"):
        try:
            data, _ = api.get(path, **params)
        except ValueError:
            continue
        rows = []
        for c in data.get("candlesticks", []):
            ts = datetime.fromtimestamp(int(c["end_period_ts"]), UTC)
            rows.append((ts, market, number(c["yes_bid"]["close"]),
                         number(c["yes_ask"]["close"]), number((c.get("price") or {}).get("close"))))
        return rows
    return []


def settlement(found):
    winners = [m for m in found if m.get("result") == "yes"]
    values = {m.get("expiration_value") for m in found if m.get("expiration_value") not in (None, "")}
    stamps = [m["settlement_ts"] for m in found if m.get("settlement_ts")]
    if len(values) != 1 or not stamps:
        raise ValueError(f"unclear settlement (values={sorted(values)})")
    return dict(settled_high_f=float(number(values.pop())),
                settlement_ts=min(utc(s) for s in stamps).isoformat(),
                winning_ticker=winners[0]["ticker"] if len(winners) == 1 else None)


T_GROUP = re.compile(r"\bT([01])(\d{3})([01])\d{3}\b")


def readings(station, day):
    """Archived readings for the day: hourly METAR CSV plus any five-minute peaks file."""
    rows = []
    for folder in DATA.glob("*"):
        hourly = folder / f"{station.lower()}-hourly-{day.isoformat()}.csv"
        if hourly.exists():
            for r in csv.DictReader(hourly.open()):
                if r.get("temp_f"):
                    rows.append((utc(r["observed_utc"].replace("Z", "+00:00")), number(r["temp_f"]), "hourly"))
        peaks = folder / f"{station.lower()}-5min-peaks-{day.isoformat()}.txt"
        if peaks.exists():
            for line in peaks.read_text().splitlines():
                stamp = re.search(rf"{station} (\d{{2}})(\d{{2}})(\d{{2}})Z", line)
                temp = T_GROUP.search(line)
                if not (stamp and temp):
                    continue
                dd, hh, mm = map(int, stamp.groups())
                celsius = int(temp.group(2)) / 10 * (-1 if temp.group(1) == "1" else 1)
                ts = datetime(day.year, day.month, dd, hh, mm, tzinfo=UTC)
                rows.append((ts, number(round(celsius * 9 / 5 + 32, 2)), "5min"))
    return rows


def load(db, series, day, found, prices, obs, settled, now):
    station, _ = CITIES[series]
    tickers = [m["ticker"] for m in found]
    with db.transaction(), db.cursor() as cur:
        cur.execute("SELECT count(*) FROM prices WHERE ticker = ANY(%s)", (tickers,))
        if cur.fetchone()[0]:
            raise ValueError("prices already stored for this event; refusing to mix with live data")
        cur.executemany(
            """INSERT INTO markets (ticker, venue, close_time, station_id)
               VALUES (%s, 'kalshi', %s, %s) ON CONFLICT (ticker) DO NOTHING""",
            [(m["ticker"], utc(m["close_time"]) if m.get("close_time") else None, station) for m in found])
        cur.executemany(
            "INSERT INTO prices (ts, ticker, yes_bid, yes_ask, last_price) VALUES (%s, %s, %s, %s, %s)", prices)
        cur.executemany(
            """INSERT INTO observations (ts, fetched_at, station_id, temp_f, product, is_final)
               VALUES (%s, %s, %s, %s, %s, TRUE) ON CONFLICT (station_id, ts, product) DO NOTHING""",
            [(ts, now, station, temp, product) for ts, temp, product in obs])
        high = max((float(t) for _, t, _ in obs), default=None)
        detail = dict(settled, climate_date=day.isoformat(), event_ticker=event_ticker(series, day),
                      obs_high_f=high, source="backfill")
        delta = None if high is None else settled["settled_high_f"] - round(high)
        kind = "settlement_mismatch" if delta else "settlement_match"
        cur.execute("""DELETE FROM anomalies WHERE station_id = %s AND replay
                       AND detail->>'source' = 'backfill' AND detail->>'climate_date' = %s""",
                    (station, day.isoformat()))
        cur.execute("""INSERT INTO anomalies (ts, station_id, kind, delta_f, replay, detail)
                       VALUES (%s, %s, %s, %s, TRUE, %s)""",
                    (utc(settled["settlement_ts"]), station, kind, delta, json.dumps(detail)))
    return kind, delta


def main(argv=sys.argv[1:]):
    import os

    import httpx
    import psycopg

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    day = date.fromisoformat(argv[0])
    series = argv[1] if len(argv) > 1 else "KXHIGHNY"
    station, tz = CITIES[series]
    start, end = window(day, tz)
    with httpx.Client(base_url=BASE, headers={"User-Agent": USER_AGENT}, timeout=30) as client:
        api = PublicAPI(client, 1, httpx.RequestError)
        found = markets(api, event_ticker(series, day))
        prices = [row for m in found for row in candles(api, m["ticker"], series, start, end)]
    settled = settlement(found)
    obs = readings(station, day)
    logging.info("%d markets, %d price minutes, %d readings, settled %s°F",
                 len(found), len(prices), len(obs), settled["settled_high_f"])
    with psycopg.connect(os.environ["AUDITOR_DB_URL"]) as db:
        kind, delta = load(db, series, day, found, prices, obs, settled, datetime.now(UTC))
    logging.info("Loaded. Recorded %s (delta %s°F).", kind, delta)


if __name__ == "__main__":
    main()
