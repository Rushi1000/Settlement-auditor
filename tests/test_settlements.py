import json
from datetime import timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from collectors.kalshi_poller.settlements import START, daily, settled


def page(*markets, cursor=""):
    return {"markets": markets, "cursor": cursor}, None


def bracket(suffix, value, result="no"):
    return dict(event_ticker="KXHIGHNY-26AUG14", ticker=f"KXHIGHNY-26AUG14-{suffix}",
                status="finalized", result=result, expiration_value=value)


class SettlementHistory(TestCase):
    def test_boundary_pagination_overlap_and_empty_days(self):
        api = Mock()
        winner = bracket("B80.5", "80", "yes")
        prior = dict(winner, event_ticker="KXHIGHNY-26AUG13", ticker="KXHIGHNY-26AUG13-B80.5")
        api.get.side_effect = [
            page(winner, cursor="more"), page(prior, dict(winner, status="active")),
            page(winner, bracket("T81", "80.0"), dict(prior, ticker="HIGHNY-24OCT23-T78")), page(), page(),
        ]
        rows = list(daily(api, START + timedelta(days=1)))
        self.assertEqual(rows[0], (START, "KXHIGHNY", 80, 2, winner["ticker"], "ok"))
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r[-1] == "no_settled_markets" for r in rows[1:]))
        self.assertEqual(api.get.call_args_list[1].kwargs["cursor"], "more")
        self.assertNotIn("status", api.get.call_args_list[2].kwargs)

    def test_missing_conflicting_and_zero_values(self):
        for raw, high, status in [
            (["", None], "", "missing_value"),
            (["0", "0.0"], 0, "ok"),
            (["71", "72"], "", "conflict"),
            (["unknown"], "", "invalid_value"),
        ]:
            with self.subTest(raw=raw):
                api = Mock()
                markets = [bracket(str(i), v, "no" if i else "yes") for i, v in enumerate(raw)]
                api.get.side_effect = [page(*markets), page(), page(), page()]
                row = next(daily(api, START))
                self.assertEqual((row[2], row[-1]), (high, status))

    def test_repeated_cursor_is_an_error(self):
        api = Mock()
        api.get.return_value = page(cursor="repeat")
        with self.assertRaisesRegex(ValueError, "repeated cursor"):
            list(settled(api, "KXHIGHNY"))

    def test_recorded_temperature_is_not_the_payout(self):
        path = Path(__file__).parent / "fixtures" / "settled_markets.json"
        recent, archived = json.loads(path.read_text())
        api = Mock()
        api.get.side_effect = [page(recent), page(archived), page(), page()]
        rows = list(daily(api, START + timedelta(days=122)))
        self.assertEqual([row[2] for row in rows if row[3]], [77, 65])
        self.assertEqual(recent["settlement_value_dollars"], "0.0000")
