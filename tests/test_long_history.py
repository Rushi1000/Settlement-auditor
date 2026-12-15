from datetime import date
from unittest import TestCase

from engine.settlement_check.history import check, group


def winner(value="", **changes):
    market = dict(ticker="HIGHNY-22JAN01-B40.5", expiration_value=value,
                  result="yes", strike_type="between", floor_strike=40, cap_strike=41)
    return market | changes


class History(TestCase):
    def test_legacy_prefix_and_overlap(self):
        groups = group([winner(), winner(), winner(ticker="KXHIGHNY-26DEC14-B40.5")],
                       "KXHIGHNY")
        self.assertEqual(len(groups[date(2022, 1, 1)]), 1)
        self.assertIn(date(2026, 12, 14), groups)

    def test_empty_value_can_still_have_wrong_winner(self):
        row = check([winner()], (42, "GHCN-Daily"))
        self.assertEqual(row["status"], "no_value")
        self.assertIsNone(row["diff_f"])
        self.assertTrue(row["bracket_changed"])
        self.assertTrue(check([winner(strike_type="less", cap_strike=42)],
                              (42, "GHCN-Daily"))["bracket_changed"])
        self.assertFalse(check([winner(strike_type="greater", floor_strike=39)],
                               (40, "GHCN-Daily"))["bracket_changed"])

    def test_same_bracket_and_different_high(self):
        row = check([winner("41.00")], (40, "GHCN-Daily"))
        self.assertEqual(row["diff_f"], 1)
        self.assertFalse(row["bracket_changed"])
        self.assertTrue(row["possible_day_boundary"])

    def test_no_market_or_observation(self):
        self.assertIsNone(check([], (42, "GHCN-Daily"))["bracket_changed"])
        self.assertIsNone(check([winner("41")], (None, None))["diff_f"])

    def test_conflicting_highs(self):
        row = check([winner("40"), winner("42", result="no")], (40, "GHCN-Daily"))
        self.assertIsNone(row["diff_f"])
        self.assertIn("conflicting_values", row["status"])

    def test_archive_overlap_ignores_metadata_but_flags_conflicting_values(self):
        for second, expected in [("40", "ok"), ("41", "duplicate_conflict")]:
            records = group([winner("40"), winner(second, volume=77)], "KXHIGHNY")
            result = check(records[date(2022, 1, 1)].values(), (40, "GHCN-Daily"))
            self.assertIn(expected, result["status"])
            if second == "41":
                self.assertIsNone(result["diff_f"])
                self.assertIsNone(result["bracket_changed"])

    def test_numeric_legacy_dates(self):
        for code in ("20220101", "220101", "2022JAN01", "2022-01-01"):
            data = group([winner(ticker=f"HIGHNY-{code}-B40.5")], "KXHIGHNY")
            self.assertEqual(list(data), [date(2022, 1, 1)])

    def test_recorded_legacy_outcomes(self):
        import json
        from pathlib import Path
        records = json.loads(Path("tests/fixtures/legacy_events.json").read_text())
        groups = group([r for r in records if r["ticker"].startswith("HIGHCHI")], "KXHIGHCHI")
        for day, high in [(date(2021, 10, 1), 86), (date(2022, 4, 2), 45)]:
            row = check(groups[day].values(), (high, "GHCN-Daily"))
            self.assertIn("result_value_conflict", row["status"])
            self.assertIs(row["bracket_changed"], False)
        row = check(groups[date(2024, 2, 28)].values(), (53, "GHCN-Daily"))
        self.assertEqual(row["markets"], 12)
        self.assertIs(row["bracket_changed"], False)
