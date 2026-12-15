"""Compare complete daily weather history, including legacy HIGH series."""

import csv
import json
import sys
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import InvalidOperation
from pathlib import Path

from collectors.common import PublicAPI, USER_AGENT, number
from collectors.kalshi_poller.settlements import BASE, MONTHS, SERIES, settled
from collectors.nws_climate import history

START = date(2021, 1, 1)
CAPTURE = Path("tests/fixtures/nws_climate_2026-12-15.json")


def climate(api):
    # Annual requests keep the response below the NCEI service row limit.
    highs = {}
    for year in range(START.year, history.END.year + 1):
        end = min(history.END, date(year, 12, 31))
        records = history.fetch(api, date(year, 1, 1), end)
        highs.update(history.ncei_highs(records, START))
    for key, value in history.parse(json.loads(CAPTURE.read_text())).items():
        highs.setdefault(key, value)
    return highs


def group(markets, series):
    groups = defaultdict(dict)
    for market in markets:
        ticker = market["ticker"]
        prefix, _, suffix = ticker.partition("-")
        if prefix not in (series, series[2:]):
            print("UNPARSED", ticker, file=sys.stderr)
            continue
        # Chicago issued two separate events on February 28, 2024.
        if prefix == "HIGHCHI" and suffix.startswith("2-24FEB28-"):
            suffix = suffix[2:]
        match = re.match(r"(?:20)?([0-9]{2})-?([A-Z]{3}|[0-9]{2})-?([0-9]{2})-", suffix)
        if not match:
            print("UNPARSED", ticker, market.get("event_ticker"), file=sys.stderr)
            continue
        year, month, day_num = match.groups()
        try:
            month_num = int(month) if month.isdigit() else MONTHS.index(month) + 1
            day = date(2000 + int(year), month_num, int(day_num))
        except ValueError:
            print("UNPARSED", ticker, market.get("event_ticker"), file=sys.stderr)
            continue
        if START <= day <= history.END:
            # Recent and archived copies can differ in unrelated metadata.
            fields = ("result", "expiration_value", "strike_type", "floor_strike", "cap_strike")
            record = {k: market.get(k) for k in fields}
            record["ticker"] = ticker
            record["yes_sub_title"] = market.get("yes_sub_title")
            previous = groups[day].setdefault(ticker, record)
            if previous != record:
                previous["conflict"] = True
    return groups


def contains(market, high):
    kind = market.get("strike_type")
    low = number(market.get("floor_strike"))
    top = number(market.get("cap_strike"))
    if kind == "less" and top is not None:
        return high < top
    if kind == "greater" and low is not None:
        return high > low
    if kind == "between" and low is not None and top is not None:
        return low <= high <= top
    return None


def check(markets, weather):
    nws, source = weather
    conflict = any(m.get("conflict") for m in markets)
    winners = [m for m in markets if m["result"] == "yes" and not conflict]
    issues = ["duplicate_conflict"] if conflict else []
    values = set()
    for m in markets:
        raw = m.get("expiration_value")
        if raw not in (None, ""):
            try:
                values.add(number(raw))
            except (InvalidOperation, ValueError):
                issues.append("invalid_value")
    if len(values) > 1:
        issues.append("conflicting_values")
    high = next(iter(values)) if len(values) == 1 and not issues else None
    if not markets:
        issues.append("no_market")
    elif high is None and not issues:
        issues.append("no_value")
    if nws is None:
        issues.append("no_noaa")
    diff = high - nws if high is not None and nws is not None else None
    winner = changed = None
    if len(winners) == 2 and len({w["ticker"].rsplit("-", 1)[0] for w in winners}) == 2:
        winner = "|".join(sorted(w["ticker"] for w in winners))
        issues.append("two_events")
        if nws is not None:
            matches = [contains(w, nws) for w in winners]
            if None not in matches:
                changed = not all(matches)
    elif len(winners) == 1:
        win = winners[0]
        winner = win["ticker"]
        match = contains(win, nws) if nws is not None else None
        # For discrepancies with no structured strikes, verify explicit
        # inclusive labels on all legacy binary contracts, including No.
        if match is None and diff:
            decisions = []
            for contract in markets:
                label = contract.get("yes_sub_title") or ""
                bound = re.fullmatch(r"(-?\d+)° or (higher|lower)", label)
                if not bound or contract["result"] not in ("yes", "no"):
                    break
                limit = int(bound[1])
                def agrees(value):
                    yes = value >= limit if bound[2] == "higher" else value <= limit
                    return yes == (contract["result"] == "yes")
                decisions.append(agrees(nws))
                if not agrees(high):
                    issues.append("result_value_conflict")
            else:
                match = all(decisions)
        if match is not None:
            changed = not match
        elif nws is not None:
            issues.append("unknown_strike")
        if high is not None and contains(win, high) is False:
            issues.append("winner_value_conflict")
    elif markets:
        issues.append("winner_count")
    return dict(markets=len(markets), winning_ticker=winner, kalshi_high_f=high,
                nws_high_f=nws, source=source, diff_f=diff, bracket_changed=changed,
                possible_day_boundary=(diff != 0 if diff is not None else changed),
                status="|".join(sorted(set(issues))) or "ok")


def compare(api):
    highs = climate(api)
    for series in SERIES:
        groups = group(settled(api, series), series)
        station = history.STATIONS[series]
        for i in range((history.END - START).days + 1):
            day = START + timedelta(days=i)
            result = check(groups[day].values(), highs.get((day, station), (None, None)))
            yield dict(event_date=day, series=series, station_id=station, **result)


def main():
    import httpx

    with httpx.Client(base_url=BASE, headers={"User-Agent": USER_AGENT}, timeout=60) as client:
        rows = list(compare(PublicAPI(client, 2, httpx.RequestError)))
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
