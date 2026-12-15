"""Extract explicit station identifiers from Kalshi temperature rules."""

import re

# Candidate stations from docs/findings.md are checks, never defaults.
EXPECTED = {
    "KXHIGHNY": "KNYC",
    "KXHIGHCHI": "KMDW",
    "KXHIGHHOU": "KHOU",
    "KXHIGHMIA": "KMIA",
    "KXHIGHLAX": "KLAX",
}
IDENTIFIER = re.compile(r"\b(?:CLI([A-Z]{3})|(K[A-Z]{3}))\b")


def settlement_station(market):
    series = market["ticker"].partition("-")[0]
    expected = EXPECTED.get(series)
    if not expected:
        raise ValueError(f"unverified series {series}")

    stations = set()
    for field in ("rules_primary", "rules_secondary"):
        text = market.get(field)
        if text is None:
            continue
        if not isinstance(text, str):
            raise ValueError(f"invalid {field}")
        for climate, icao in IDENTIFIER.findall(text):
            # Only accept the CLI suffix convention for the checked US stations.
            stations.add(icao or "K" + climate)

    if not stations:
        raise ValueError("no station identifier in market rules")
    if len(stations) > 1:
        raise ValueError(f"conflicting station identifiers: {sorted(stations)}")
    station = stations.pop()
    if station != expected:
        raise ValueError(f"rules specify {station}, expected {expected}")
    return station
