import csv
import json
import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, call

from collectors.common import utc
from engine.daily_check import Check, TRACKED, flags, previous, run_check
from engine.daily_check.markets import Settlement, fetch_markets, settlement
from engine.daily_check.reports import Report, parse, fetch_reports

FIXTURES = Path(__file__).parent / "fixtures"
NY = Check("KNYC", date(2026, 12, 15))
CHI = Check("KMDW", NY.day)


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def reports_api(check=NY):
    recorded = fixture("daily_cli.json")[check.station]
    api = Mock()
    api.get.side_effect = [(recorded["list"], None), (recorded["product"], None)]
    return api


def market_api(check=NY):
    api = Mock()
    api.get.return_value = (fixture("daily_markets.json")[check.event], None)
    return api


class ClimateClock(TestCase):
    def test_climate_days_keep_fixed_standard_midnight_across_dst(self):
        self.assertEqual(set(TRACKED), {"KNYC", "KMDW"})
        for day in (date(2025, 3, 9), date(2025, 6, 2), date(2025, 11, 2)):
            for station, hour in (("KNYC", 5), ("KMDW", 6)):
                check = Check(station, day)
                self.assertEqual(check.start.hour, hour)
                self.assertEqual(check.end - check.start, timedelta(hours=24))
                self.assertEqual(previous(station, check.deadline), check)
        self.assertEqual(NY.deadline, utc("2026-12-16T14:00Z"))
        self.assertEqual(CHI.deadline, utc("2026-12-16T15:00Z"))
        self.assertEqual(Check("KNYC", date(2025, 6, 2)).deadline, utc("2025-06-03T13:00Z"))

    def test_not_due_and_retry_across_midnight(self):
        self.assertIsNone(previous("KMDW", CHI.deadline - timedelta(seconds=1)))
        self.assertEqual(previous("KNYC", utc("2026-12-17T06:00Z"), scheduled=True), NY)
        self.assertEqual(previous("KNYC", utc("2026-01-01T14:00Z")).event, "KXHIGHNY-25DEC31")


class DailySources(TestCase):
    def test_recorded_jsonld_and_finalized_events(self):
        for check, high in ((NY, 65), (CHI, 33)):
            nws = reports_api(check)
            report, = fetch_reports(nws, check.station, check.end, check.deadline)
            self.assertEqual(nws.get.call_args_list, [
                call("/products/types/CLI/locations/" + check.station[1:]),
                call("/products/" + report.product_id),
            ])
            self.assertEqual((report.day, report.high), (check.day, high))
            api = market_api(check)
            result = settlement(fetch_markets(api, check.event, check.station))
            api.get.assert_called_once_with("/markets", event_ticker=check.event)
            self.assertEqual(result.high, high)
            self.assertEqual(list(flags(check, [report], high, 24, result)), [])

    def test_preliminary_missing_negative_record_and_station(self):
        product = fixture("daily_cli.json")["KNYC"]["product"]
        text = product["productText"]
        for token, expected in (("MM", None), ("-7R", -7)):
            self.assertEqual(parse(dict(product, productText=text.replace("65 ", token + " ")),
                                   "KNYC").high, expected)
        self.assertIsNone(parse(dict(product, productText=text.replace("YESTERDAY", "TODAY")), "KNYC"))
        with self.assertRaises(ValueError):
            parse(product, "KMDW")
        with self.assertRaises(ValueError):
            parse(dict(product, productText=text.replace("MAXIMUM", "UNKNOWN")), "KNYC")

    def test_wrong_date_and_late_correction(self):
        wrong = Report("old", NY.end, NY.day - timedelta(days=1), 90)
        late = Report("new", NY.deadline + timedelta(seconds=1), NY.day, 65)
        found = list(flags(NY, [wrong], 65, 22, None))
        self.assertEqual([kind for kind, _, _ in found], ["missing_report", "wrong_day_report"])
        self.assertEqual(found[1][2]["reported_date"], "2026-12-14")
        self.assertIsNone(found[1][2]["cli_high_f"])
        found = list(flags(NY, [late], 63, 22, None))
        self.assertEqual([kind for kind, _, _ in found], ["missing_report", "report_vs_obs"])
        on_time = Report("original", NY.deadline, NY.day, 64)
        self.assertEqual(list(flags(NY, [on_time, late], 65, 24, None)), [])

    def test_out_of_order_issues_ignore_next_morning(self):
        product = fixture("daily_cli.json")["KNYC"]["product"]
        correction = dict(product, id="corrected", issuanceTime=NY.deadline.isoformat(),
                          productText=product["productText"].replace("65 ", "66 "))
        tomorrow = dict(product, id="tomorrow", issuanceTime=(NY.end + timedelta(days=1)).isoformat())
        api = Mock()
        api.get.side_effect = [({"@graph": [tomorrow, correction, product]}, None),
                               (correction, None), (product, None)]
        issued = fetch_reports(api, "KNYC", NY.end, NY.end + timedelta(hours=26))
        self.assertEqual([r.high for r in issued], [65, 66])

    def test_conflicting_partial_and_wrong_event(self):
        rows = fetch_markets(market_api(), NY.event, NY.station)
        self.assertIsNone(settlement([dict(rows[0], status="closed"), *rows[1:]]))
        self.assertIsNone(settlement([dict(r, expiration_value="") for r in rows]))
        self.assertEqual(settlement([dict(r, expiration_value="0") for r in rows]).high, 0)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            settlement([dict(rows[0], expiration_value="2"), *rows[1:]])
        with self.assertRaises(ValueError):
            fetch_markets(market_api(), CHI.event, CHI.station)
        with self.assertRaises(ValueError):
            fetch_markets(market_api(), NY.event, CHI.station)


class Comparisons(TestCase):
    def test_thresholds_directions_and_both_bracket_results(self):
        result = settlement(fetch_markets(market_api(), NY.event, NY.station))  # 65 in 64–65
        report = Report("example", NY.deadline, NY.day, 64)
        found = list(flags(NY, [report], Decimal("66.00"), 24, result))
        self.assertEqual([(k, v) for k, v, _ in found],
                         [("report_vs_obs", -2), ("settlement_mismatch", 1)])
        detail = found[1][2]
        self.assertEqual(detail["settlement_source"], "The Weather Company")
        self.assertIn("differs from NWS", detail["message"])
        self.assertEqual(detail["delta_f_by_reference"], {"cli": 1, "obs": -1})
        self.assertEqual(detail["bracket_changed_by_reference"], {"cli": False, "obs": True})
        self.assertEqual(list(flags(NY, [report], Decimal("65.99"), 24, None)), [])
        self.assertEqual(list(flags(NY, None, Decimal("64.01"), 24, result)), [])

    def test_switch_missing_references_and_unknown_winner(self):
        for day, provider in [(date(2026, 8, 13), "NWS CLI"), (date(2026, 8, 14), "The Weather Company")]:
            check = Check("KNYC", day)
            report = Report("id", check.end, day, 70)
            row, = flags(check, [report], None, 0, Settlement(Decimal(69), None))
            self.assertEqual(row[1], -1)
            self.assertEqual(row[2]["settlement_source"], provider)
            self.assertIsNone(row[2]["bracket_changed"])
        self.assertEqual(list(flags(NY, None, None, 0, Settlement(Decimal(69), None))), [])

    def test_tails_exclude_equality_and_round_fractional_observations_only_for_brackets(self):
        result = Settlement(Decimal(66), {"ticker": "KXHIGHNY-25JUN02-T72"})
        self.assertFalse(result.changed(Decimal("71.06")))
        self.assertTrue(result.changed(72))
        self.assertTrue(result.changed(Decimal("71.5")))


class DailyRun(TestCase):
    def setUp(self):
        # Exercise the actual filters and conditional inserts offline. SQLite
        # needs placeholder translation and has no PostgreSQL advisory locks.
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE observations (station_id, ts, temp_f NUMERIC, product);
            CREATE TABLE anomalies (ts, station_id, kind, delta_f NUMERIC, replay, detail);
            CREATE TABLE markets (venue, station_id, ticker);
        """)
        self.db.create_function("hashtext", 1, lambda s: 1)
        self.db.create_function("pg_advisory_xact_lock", 2, lambda *args: None)
        self.store = Mock()
        self.store.transaction.return_value = self.db
        self.store.execute.side_effect = self.execute

    def execute(self, sql, params):
        args = [str(v) if isinstance(v, Decimal) or hasattr(v, "isoformat") else v for v in params]
        return self.db.execute(sql.replace("%s", "?").replace("::jsonb", ""), args)

    def test_june_2_missing_then_settled_reruns(self):
        check = Check("KNYC", date(2025, 6, 2))
        with Path("docs/data/nyc-2025/knyc-hourly-2025-06-02.csv").open() as f:
            obs = [("KNYC", str(utc(r["observed_utc"])), r["temp_f"], "hourly")
                   for r in csv.DictReader(f)]
        self.db.executemany("INSERT INTO observations VALUES (?,?,?,?)", obs + [
            ("KNYC", str(check.start), 55, "hourly"), ("KNYC", str(check.end), 99, "hourly"),
            ("KNYC", str(check.start), 87, "daily_climate_report"),
            ("KMDW", str(check.start), 88, "hourly"), ("KNYC", str(check.start), None, "hourly"),
        ])
        rows = fixture("daily_markets.json")[check.event]["markets"]
        api, nws = Mock(), Mock()
        api.get.return_value = ({"markets": [dict(r, status="closed") for r in rows]}, None)
        # Last issue was the previous morning, covering June 1. Its 66°F
        # must never become the June 2 CLI even though the market also says 66.
        nws.get.return_value = ({"@graph": [{"id": "previous", "productCode": "CLI",
                                            "issuanceTime": "2025-06-02T06:17:00Z"}]}, None)
        self.assertTrue(run_check(self.store, nws, api, check, check.deadline - timedelta(seconds=1)))
        api.get.assert_not_called()
        self.assertFalse(run_check(self.store, nws, api, check, check.deadline))
        nws.get.assert_called_once_with("/products/types/CLI/locations/NYC")
        self.assertEqual(self.db.execute("SELECT kind FROM anomalies").fetchall(), [("missing_report",)])
        api.get.return_value = ({"markets": rows}, None)
        for _ in range(2):
            self.assertTrue(run_check(self.store, nws, api, check, utc("2025-06-03T15:00Z")))
        records = self.db.execute("SELECT kind,delta_f,detail FROM anomalies ORDER BY kind").fetchall()
        self.assertEqual([(k, v) for k, v, _ in records],
                         [("missing_report", None), ("settlement_mismatch", -3.98)])
        detail = json.loads(records[1][2])
        self.assertEqual(detail["obs_count"], 25)
        self.assertEqual(detail["obs_max_f"], 69.98)
        self.assertEqual(detail["delta_basis"], "obs")
        self.assertIsNone(detail["cli_high_f"])
        self.assertFalse(detail["bracket_changed"])

    def test_misdated_report_does_not_become_a_reference_or_collide_with_replay(self):
        self.db.execute("""INSERT INTO anomalies (station_id, kind, replay, detail)
                           VALUES ('KNYC', 'missing_report', 1, '{"climate_date":"2026-12-15"}')""")
        product = fixture("daily_cli.json")["KNYC"]["product"]
        product["productText"] = product["productText"].replace("DECEMBER 15", "DECEMBER 14")
        nws = Mock()
        nws.get.side_effect = [({"@graph": [product]}, None), (product, None)] * 2
        with self.assertLogs(level="WARNING"):
            for _ in range(2):
                self.assertTrue(run_check(self.store, nws, market_api(), NY, NY.deadline))
        kinds = self.db.execute("SELECT kind, replay FROM anomalies ORDER BY kind, replay").fetchall()
        self.assertEqual(kinds, [("missing_report", 0), ("missing_report", 1), ("wrong_day_report", 0)])

    def test_network_failure_is_not_an_absent_report(self):
        nws = Mock()
        nws.get.side_effect = RuntimeError("retry budget exhausted")
        with self.assertLogs(level="WARNING"):
            self.assertFalse(run_check(self.store, nws, market_api(), NY, NY.deadline))
        self.assertFalse(self.db.execute("SELECT * FROM anomalies").fetchall())

    def test_no_market_and_known_market_during_outage(self):
        api, nws = Mock(), Mock()
        api.get.return_value = ({"markets": []}, None)
        self.assertTrue(run_check(self.store, nws, api, NY, NY.deadline))
        nws.get.assert_not_called()
        self.db.execute("INSERT INTO markets VALUES ('kalshi', 'KNYC', 'KXHIGHNY-26DEC15-B64.5')")
        api.get.side_effect = TimeoutError()
        nws.get.return_value = ({"@graph": []}, None)
        with self.assertLogs(level="WARNING"):
            self.assertFalse(run_check(self.store, nws, api, NY, NY.deadline))
        self.assertEqual(self.db.execute("SELECT kind FROM anomalies").fetchall(), [("missing_report",)])
