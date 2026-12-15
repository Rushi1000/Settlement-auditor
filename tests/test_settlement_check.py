import csv
import json
from datetime import date
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from collectors.nws_climate import cf6, history
from engine.settlement_check.__main__ import INPUT, bracket_changed, compare

FIXTURE = Path(__file__).parent / "fixtures/nws_climate_2026-12-15.json"
NY = history.STATIONS["KXHIGHNY"]
CHI = history.STATIONS["KXHIGHCHI"]


class ClimateHistory(TestCase):
    def setUp(self):
        self.snapshot = json.loads(FIXTURE.read_text())

    def test_recorded_sources(self):
        api = Mock()
        api.get.side_effect = [
            ([r for r in self.snapshot["ncei"] if r["STATION"] == station], None)
            for station in (NY, CHI)
        ]
        records = list(history.fetch(api))
        self.assertEqual(len(records), 230)
        for request in api.get.call_args_list:
            self.assertEqual(request.kwargs["units"], "standard")
            self.assertEqual(request.kwargs["dataTypes"], "TMAX")
        highs = history.parse(self.snapshot)
        self.assertEqual(len(highs), 246)
        self.assertEqual(highs[history.START, NY], (84, "GHCN-Daily"))
        self.assertEqual(highs[date(2026, 12, 6), CHI], (52, "GHCN-Daily"))
        self.assertEqual(highs[history.END, CHI], (38, "CF6-preliminary"))
        self.assertEqual(highs[history.END, NY], (65, "CF6-preliminary"))

    def test_cf6_identity_and_missing_data(self):
        text = self.snapshot["cf6"][NY]
        api = Mock()
        api.get.return_value = (f'<pre class="glossaryProduct">{text}</pre>', None)
        self.assertEqual(cf6.report(api, NY), text)
        with self.assertRaises(ValueError):
            cf6.maxima(text, CHI)
        with self.assertRaises(ValueError):
            cf6.maxima(text.replace("DECEMBER", "NOVEMBER"), NY)
        del self.snapshot["cf6"][NY]
        with self.assertRaisesRegex(ValueError, "Missing climate"):
            history.parse(self.snapshot)

    def test_reject_bad_quality_and_duplicates(self):
        row = self.snapshot["ncei"][0]
        with self.assertRaisesRegex(ValueError, "quality"):
            history.ncei_highs([dict(row, TMAX_ATTRIBUTES=",X,1")])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            history.ncei_highs([row, row])

    def test_reproduce_export(self):
        with INPUT.open() as source:
            rows = list(compare(csv.DictReader(source), history.parse(self.snapshot)))
        with Path("docs/data/settlement-vs-nws-2026-12-15.csv").open() as output:
            self.assertEqual(list(csv.DictReader(output)),
                             [{k: str(v) for k, v in row.items()} for row in rows])


class Brackets(TestCase):
    def test_bounded(self):
        for high in (80, 81):
            self.assertFalse(bracket_changed("B80.5", 80, high))
        for high in (79, 82):
            self.assertTrue(bracket_changed("B80.5", 81, high))
        self.assertFalse(bracket_changed("B-0.5", -1, 0))

    def test_both_tails_exclude_threshold(self):
        for settled, same, opposite in [(79, 78, 81), (81, 82, 79)]:
            self.assertFalse(bracket_changed("T80", settled, same))
            self.assertTrue(bracket_changed("T80", settled, 80))
            self.assertTrue(bracket_changed("T80", settled, opposite))

    def test_reject_ambiguous_or_inconsistent_winner(self):
        for strike in ("T80", "B90.5", "X80"):
            with self.assertRaises(ValueError):
                bracket_changed(strike, 80, 81)

    def test_date_join_diff_sign_and_day_boundary(self):
        with INPUT.open() as source:
            first = list(csv.DictReader(source))[:2]
        highs = {(history.START, CHI): (81, "test"), (history.START, NY): (85, "test")}
        ny, chicago = compare(first, highs)
        self.assertEqual(ny["diff_f"], -1)
        self.assertTrue(ny["bracket_changed"])
        self.assertFalse(chicago["bracket_changed"])
        self.assertTrue(chicago["possible_day_boundary"])
        with self.assertRaises(ValueError):
            list(compare(first + first, highs))
        with self.assertRaises(ValueError):
            list(compare(first[:1], highs))
