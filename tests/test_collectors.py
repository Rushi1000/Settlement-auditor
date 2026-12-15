import json
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, Mock, call, patch

from collectors import common
from collectors.kalshi_poller import __main__ as kalshi
from collectors.nws_observer import __main__ as nws


def fixture(name):
    return json.loads((Path(__file__).parent / "fixtures" / name).read_text())


def response(status, data=None, **headers):
    result = Mock(status_code=status, headers=headers)
    result.json.return_value = data
    return result


class Collectors(TestCase):
    def setUp(self):
        self.now = 0
        self.clock = self.enterContext(patch.object(common, "time"))
        self.clock.monotonic.side_effect = lambda: self.now
        self.clock.sleep.side_effect = self.advance
        self.db = MagicMock(closed=False)
        self.client = Mock()
        self.weather = fixture("nws.json")
        self.page = fixture("kalshi.json")

    def advance(self, seconds):
        self.now += seconds

    def test_observation(self):
        self.client.get.return_value = response(200, self.weather)
        nws.collect(common.PublicAPI(self.client, 1), self.db, "KIXD")
        self.client.get.assert_called_once_with(
            "/stations/KIXD/observations/latest", params={}
        )
        sql, (ts, fetched, station, temp) = self.db.execute.call_args.args
        self.assertIn("'hourly', FALSE", sql)
        self.assertEqual(ts, datetime(2024, 6, 6, 17, 53, tzinfo=UTC))
        self.assertIs(fetched.tzinfo, UTC)
        self.assertEqual((station, temp), ("KIXD", Decimal("82.04")))

    def test_repeated_observation_keeps_first_fetch(self):
        first = datetime(2024, 6, 6, 17, 54, tzinfo=UTC)
        api = Mock()
        api.get.side_effect = [(self.weather, first), (self.weather, first.replace(minute=55))]
        nws.collect(api, self.db, "KIXD")
        nws.collect(api, self.db, "KIXD")

        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("""CREATE TABLE observations (
            ts TEXT, fetched_at TEXT, station_id TEXT, temp_f NUMERIC,
            product TEXT, is_final BOOLEAN
        )""")
        migration = Path(__file__).resolve().parents[1] / "db/migrations/002_observations_unique.sql"
        conn.execute(migration.read_text())
        # Replay both PostgreSQL inserts with SQLite placeholders and scalar values.
        self.assertEqual(self.db.execute.call_count, 2)
        for write in self.db.execute.call_args_list:
            sql, (ts, fetched, station, temp) = write.args
            conn.execute(sql.replace("%s", "?"),
                         (ts.isoformat(), fetched.isoformat(), station, str(temp)))
        rows = conn.execute("SELECT fetched_at FROM observations").fetchall()
        self.assertEqual(rows, [(first.isoformat(),)])

    def test_units_and_null(self):
        temp = self.weather["properties"]["temperature"]
        for value, expected in [(0, 32), (-40, -40), (None, None)]:
            temp["value"] = value
            self.assertEqual(nws.parse(self.weather, "KIXD")[1], expected)
        temp["unitCode"] = "wmoUnit:degF"
        with self.assertRaises(ValueError):
            nws.parse(self.weather, "KIXD")

    def test_bad_station_response_does_not_stop_next_station(self):
        self.client.get.side_effect = [
            response(200, {}), response(200, self.weather), KeyboardInterrupt,
        ]
        with self.assertLogs(level="WARNING"), self.assertRaises(KeyboardInterrupt):
            common.poll(common.PublicAPI(self.client, 1), self.db,
                        ("KNYC", "KIXD"), 60, nws.collect)
        self.db.execute.assert_called_once()
        self.assertEqual(self.now, 60)
        self.assertEqual(self.clock.sleep.call_args_list[:2], [call(0), call(1)])

    def test_backoff_and_reset(self):
        self.client.get.side_effect = [
            TimeoutError(), response(503), response(200, self.weather)
        ]
        with patch.object(common.random, "uniform", side_effect=lambda a, b: b):
            with self.assertLogs(level="WARNING"):
                api = common.PublicAPI(self.client, 1)
                nws.collect(api, self.db, "KIXD")
        self.assertEqual(self.clock.sleep.call_args_list, [call(0), call(1.5), call(3)])
        self.assertEqual(api.failures, 0)

    def test_rate_limit_shared_across_series(self):
        limited = response(429, **{"retry-after": "12", "x-ratelimit-remaining": "0"})
        self.client.get.side_effect = [limited] * 3 + [response(200, self.page)]
        api = common.PublicAPI(self.client, 2)
        with self.assertLogs(level="INFO") as logged:
            with self.assertRaises(RuntimeError):
                kalshi.collect(api, self.db, "KXHIGHCHI")
            kalshi.collect(api, self.db, "KXHIGHNY")
        self.assertIn("x-ratelimit-remaining", str(logged.output))
        self.assertEqual(self.now, 36)

    def test_pages_and_prices(self):
        markets = self.page["markets"]
        self.client.get.side_effect = [
            response(200, {"markets": [None, markets[0]], "cursor": "next"}),
            response(200, self.page),
        ]
        with self.assertLogs(level="WARNING"):
            kalshi.collect(common.PublicAPI(self.client, 2), self.db, "KXHIGHNY")
        self.assertEqual(self.now, 2)
        self.client.get.assert_called_with("/markets", params={
            "status": "open", "series_ticker": "KXHIGHNY", "limit": 1000,
            "cursor": "next",
        })
        writes = self.db.cursor.return_value.__enter__.return_value.executemany
        upsert, first, _, second = writes.call_args_list
        self.assertIn("ON CONFLICT", upsert.args[0])
        self.assertNotIn("station_id", upsert.args[0])
        self.assertEqual(upsert.args[1][0][1], datetime(2026, 12, 16, 4, 59, tzinfo=UTC))
        self.assertEqual(len(first.args[1]) + len(second.args[1]), 6)
        ts, ticker, bid, ask, last = second.args[1][-1]
        self.assertIs(ts.tzinfo, UTC)
        self.assertEqual(ticker, "KXHIGHNY-26DEC15-B64.5")
        self.assertEqual((bid, ask, last), tuple(map(Decimal, ("0.88", "0.90", "0.88"))))

    def test_series_schedule(self):
        starts = []

        def record(path, params):
            if len(starts) == 4:
                raise KeyboardInterrupt
            starts.append((self.now, params["series_ticker"]))
            return response(200, self.page)

        self.client.get.side_effect = record
        with self.assertRaises(KeyboardInterrupt):
            common.poll(common.PublicAPI(self.client, 2), self.db,
                        kalshi.SERIES, 5, kalshi.collect)
        self.assertEqual(starts, [(0, "KXHIGHNY"), (2, "KXHIGHCHI"),
                                  (5, "KXHIGHNY"), (7, "KXHIGHCHI")])

    def test_missing_quote_and_offset(self):
        market = self.page["markets"][0]
        market["yes_bid_dollars"] = None
        market["close_time"] = "2026-12-15T23:59:00-05:00"
        _, close, quotes = kalshi.parse(market)
        self.assertIsNone(quotes[0])
        self.assertEqual(close, datetime(2026, 12, 16, 4, 59, tzinfo=UTC))
