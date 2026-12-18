import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, Mock

from engine.replay import backfill

DAY = date(2025, 6, 2)
FIX = json.loads((Path(__file__).parent / "fixtures" / "backfill_jun02.json").read_text())


class Backfill(TestCase):
    def test_event_ticker_and_window(self):
        self.assertEqual(backfill.event_ticker("KXHIGHNY", DAY), "KXHIGHNY-25JUN02")
        start, end = backfill.window(DAY, "America/New_York")
        self.assertEqual(start, datetime(2025, 6, 1, 14, tzinfo=UTC))   # 10:00 EDT
        self.assertEqual(end, datetime(2025, 6, 3, 16, tzinfo=UTC))     # 12:00 EDT

    def test_markets_filters_event_and_falls_back(self):
        api = Mock()
        api.get.side_effect = [({"markets": []}, None), ({"markets": FIX["markets"]}, None)]
        found = backfill.markets(api, "KXHIGHNY-25JUN02")
        self.assertEqual([m["ticker"] for m in found], ["KXHIGHNY-25JUN02-T72", "KXHIGHNY-25JUN02-B72.5"])
        self.assertEqual(api.get.call_args_list[0].args[0], "/historical/markets")

    def test_candles_use_closing_quotes(self):
        api = Mock()
        api.get.return_value = (FIX["candlesticks"], None)
        start, end = backfill.window(DAY, "America/New_York")
        rows = backfill.candles(api, "KXHIGHNY-25JUN02-T72", "KXHIGHNY", start, end)
        self.assertEqual(api.get.call_args.kwargs["period_interval"], 1)
        self.assertEqual(rows[0], (datetime(2025, 6, 2, 14, tzinfo=UTC), "KXHIGHNY-25JUN02-T72",
                                   Decimal("0.6100"), Decimal("0.6300"), Decimal("0.6200")))
        self.assertIsNone(rows[1][4])

    def test_settlement(self):
        s = backfill.settlement(FIX["markets"][:2])
        self.assertEqual(s["settled_high_f"], 66.0)
        self.assertEqual(s["winning_ticker"], "KXHIGHNY-25JUN02-T72")
        self.assertTrue(s["settlement_ts"].startswith("2025-06-03T14:59:59"))

    def test_settlement_rejects_conflicting_values(self):
        bad = [dict(FIX["markets"][0]), dict(FIX["markets"][1], expiration_value="67")]
        with self.assertRaises(ValueError):
            backfill.settlement(bad)

    def test_archived_readings_reach_71(self):
        obs = backfill.readings("KNYC", DAY)
        self.assertEqual(sum(1 for o in obs if o[2] == "hourly"), 24)
        peaks = [o for o in obs if o[2] == "5min"]
        self.assertEqual(len(peaks), 3)
        self.assertEqual(peaks[0][0], datetime(2025, 6, 2, 19, 35, tzinfo=UTC))
        self.assertEqual(max(o[1] for o in obs), Decimal("71.06"))

    def test_load_records_mismatch_at_settlement_time(self):
        db = MagicMock()
        cur = db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = (0,)
        settled = backfill.settlement(FIX["markets"][:2])
        obs = backfill.readings("KNYC", DAY)
        kind, delta = backfill.load(db, "KXHIGHNY", DAY, FIX["markets"][:2], [], obs, settled,
                                    datetime(2026, 12, 18, tzinfo=UTC))
        self.assertEqual((kind, delta), ("settlement_mismatch", -5.0))
        sql, (ts, station, k, d, detail) = cur.execute.call_args.args
        self.assertIn("INSERT INTO anomalies", sql)
        self.assertEqual(ts, datetime(2025, 6, 3, 14, 59, 59, 362500, tzinfo=UTC))
        self.assertEqual(json.loads(detail)["climate_date"], "2025-06-02")

    def test_load_refuses_to_mix_with_live_prices(self):
        db = MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value = (5,)
        with self.assertRaises(ValueError):
            backfill.load(db, "KXHIGHNY", DAY, FIX["markets"][:2], [], [],
                          backfill.settlement(FIX["markets"][:2]), datetime.now(UTC))
