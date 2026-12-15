"""NOAA NCEI Access Data Service, GHCN-Daily in standard (°F) units."""

import json
from datetime import date, timedelta

from collectors.common import PublicAPI, USER_AGENT
from collectors.nws_climate import cf6

URL = "https://www.ncei.noaa.gov/access/services/data/v1"
START = date(2026, 8, 14)
END = date(2026, 12, 14)
STATIONS = {"KXHIGHNY": "USW00094728", "KXHIGHCHI": "USW00014819"}


def fetch(api, start=START, end=END):
    for station in STATIONS.values():
        records, _ = api.get(
            URL, dataset="daily-summaries", stations=station, dataTypes="TMAX",
            startDate=start.isoformat(), endDate=end.isoformat(),
            units="standard", format="json", includeAttributes="true",
        )
        if not isinstance(records, list) or any(r["STATION"] != station for r in records):
            raise ValueError(f"Unexpected NCEI response for {station}")
        yield from records


def expected():
    return {(START + timedelta(days=i), station)
            for i in range((END - START).days + 1) for station in STATIONS.values()}


def ncei_highs(records, start=START):
    highs = {}
    for row in records:
        day, station = date.fromisoformat(row["DATE"]), row["STATION"]
        if station not in STATIONS.values() or not start <= day <= END:
            raise ValueError(f"Unexpected record {day} {station}")
        if row.get("TMAX") in (None, "", "-9999"):
            continue
        # GHCN attributes: measurement flag, quality flag, source, optional time.
        flags = row["TMAX_ATTRIBUTES"].split(",")
        if len(flags) < 3 or flags[1].strip():
            raise ValueError(f"Check TMAX quality for {station} {day}: {flags}")
        if (day, station) in highs:
            raise ValueError(f"Duplicate NCEI record {day} {station}")
        highs[day, station] = (int(row["TMAX"]), "GHCN-Daily")
    return highs


def parse(snapshot):
    highs = ncei_highs(snapshot["ncei"])
    for station, text in snapshot["cf6"].items():
        for day, high in cf6.maxima(text, station).items():
            if day <= END:
                highs.setdefault((day, station), (high, "CF6-preliminary"))
    missing = expected() - highs.keys()
    if missing:
        raise ValueError(f"Missing climate highs: {sorted(missing)}")
    return highs


def main():
    import httpx

    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60) as client:
        api = PublicAPI(client, 2, httpx.RequestError)
        records = list(fetch(api))
        gaps = expected() - ncei_highs(records).keys()
        reports = {s: cf6.report(api, s) for s in sorted({s for _, s in gaps})}
    snapshot = {"ncei": records, "cf6": reports}
    parse(snapshot)
    print(json.dumps(snapshot))


if __name__ == "__main__":
    main()
