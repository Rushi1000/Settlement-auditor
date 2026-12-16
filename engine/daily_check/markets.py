"""One public event lookup per station, never the binary dollar payout."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from collectors.common import number
from engine.rulebook_parser import IDENTIFIER, settlement_station
from engine.settlement_check.__main__ import bracket_changed
from engine.settlement_check.history import contains


@dataclass(frozen=True)
class Settlement:
    high: Decimal
    winner: dict | None

    def changed(self, reference):
        if reference is None or self.winner is None:
            return None
        # Observations can be fractional. Contract buckets are whole degrees.
        whole = Decimal(reference).to_integral_value(rounding=ROUND_HALF_UP)
        match = contains(self.winner, whole)
        if match is not None:
            return not match
        try:
            strike = self.winner["ticker"].rsplit("-", 1)[1]
            return bracket_changed(strike, self.high, whole)
        except ValueError:
            return None


# Older NWS rules named the station in prose. An explicit code always wins.
STATION_NAMES = {"KNYC": "Central Park, New York", "KMDW": "Chicago Midway, IL"}


def fetch_markets(api, event, station):
    # Get Markets returns an unpaged event when event_ticker is the sole filter.
    page, _ = api.get("/markets", event_ticker=event)
    rows = page["markets"]
    if not isinstance(rows, list) or page.get("cursor"):
        raise ValueError(f"Incomplete market response for {event}")
    for row in rows:
        if row["event_ticker"] != event or not row["ticker"].startswith(event + "-"):
            raise ValueError(f"Unexpected market for {event}")
        primary = row.get("rules_primary") or ""
        secondary = row.get("rules_secondary") or ""
        if IDENTIFIER.search(primary) or IDENTIFIER.search(secondary):
            if settlement_station(row) != station:
                raise ValueError(f"Unexpected station for {event}")
        elif STATION_NAMES[station] not in primary:
            raise ValueError(f"Unverified station for {event}")
    return rows


def settlement(rows):
    if not rows or any(row["status"] != "finalized" for row in rows):
        return None
    values = {number(row["expiration_value"]) for row in rows
              if row.get("expiration_value") not in (None, "")}
    if not values:
        return None
    if len(values) != 1:
        raise ValueError("Conflicting expiration values")
    winners = [row for row in rows if row["result"] == "yes"]
    return Settlement(values.pop(), winners[0] if len(winners) == 1 else None)
