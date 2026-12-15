"""Join the frozen Kalshi export with the same station's climate day."""

import argparse
import csv
import json
import re
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from collectors.nws_climate.history import STATIONS, parse

INPUT = Path("docs/data/settlements-2026-12-15.csv")
CITIES = {"KXHIGHNY": "New York", "KXHIGHCHI": "Chicago"}
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def bracket_changed(strike, settled, nws):
    """Test membership in the original winner. Only that ticker is exported."""
    if re.fullmatch(r"B-?\d+\.5", strike):
        midpoint = Decimal(strike[1:])
        if abs(midpoint - settled) != Decimal("0.5"):
            raise ValueError(f"{settled} outside winning bracket {strike}")
        return abs(midpoint - nws) > Decimal("0.5")
    if re.fullmatch(r"T-?\d+", strike):
        threshold = int(strike[1:])
        # Both tails use T. The known winner determines the strict inequality.
        if settled < threshold:
            return nws >= threshold
        if settled > threshold:
            return nws <= threshold
    raise ValueError(f"Invalid or ambiguous winner {strike} for {settled}")


def compare(rows, highs):
    seen = set()
    for row in rows:
        day = date.fromisoformat(row["event_date"])
        series = row["series"]
        station = STATIONS[series]
        key = day, station
        winner = row["winning_ticker"]
        prefix = f"{series}-{day.year % 100:02}{MONTHS[day.month - 1]}{day.day:02}-"
        if key in seen or row["status"] != "ok" or not winner.startswith(prefix):
            raise ValueError(f"Invalid or duplicate settlement {series} {day}")
        seen.add(key)
        settled = Decimal(row["high_f"])
        if not settled.is_finite() or settled != int(settled):
            raise ValueError(f"Expected whole Fahrenheit high for {winner}")
        nws, source = highs[key]
        diff = int(settled) - nws
        changed = bracket_changed(winner[len(prefix):], int(settled), nws)
        # Any discrepancy merits a day-boundary check. No TWC cutoff is assumed.
        yield dict(event_date=day, city=CITIES[series], series=series, station_id=station,
                   source=source, winning_ticker=winner, kalshi_high_f=int(settled),
                   nws_high_f=nws, diff_f=diff, bracket_changed=changed,
                   possible_day_boundary=diff != 0)
    if seen != highs.keys():
        raise ValueError(f"Missing settlements: {sorted(highs.keys() - seen)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="JSON from collectors.nws_climate.history")
    args = parser.parse_args()
    highs = parse(json.loads(args.snapshot.read_text()))
    with INPUT.open(newline="") as source:
        rows = list(compare(csv.DictReader(source), highs))
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
