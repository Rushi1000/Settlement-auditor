"""https://www.weather.gov/documentation/services-web-api"""

import logging
from decimal import InvalidOperation

from collectors.common import error_message, number, run, utc

STATIONS = ("KNYC", "KMDW", "KHOU", "KMIA", "KLAX")


def parse(data, station):
    props = data["properties"]
    if props["station"].rstrip("/").split("/")[-1] != station:
        raise ValueError("station mismatch")
    temp = props.get("temperature")
    if station == "KNYC" and (temp is None or temp.get("value") in (None, "")):
        return utc(props["timestamp"]), None
    if temp["unitCode"] != "wmoUnit:degC":
        raise ValueError("expected Celsius")
    celsius = number(temp["value"])
    return utc(props["timestamp"]), None if celsius is None else celsius * 9 / 5 + 32


def collect(api, db, station):
    data, received = api.get(f"/stations/{station}/observations/latest")
    observed, fahrenheit = parse(data, station)
    if station == "KNYC" and fahrenheit is None:
        history, received = api.get("/stations/KNYC/observations", limit=5)
        readings = []
        for feature in history["features"]:
            try:
                ts, value = parse(feature, station)
            except (AttributeError, InvalidOperation, KeyError, TypeError, ValueError, OverflowError) as exc:
                logging.warning("Skipping KNYC history entry (%s)", error_message(exc))
                continue
            if value is not None:
                readings.append((ts, value))
        if not readings:
            logging.warning("No usable KNYC temperature in the latest five reports")
            return
        observed, fahrenheit = max(readings, key=lambda reading: reading[0])

    db.execute(
        """INSERT INTO observations
           (ts, fetched_at, station_id, temp_f, product, is_final)
           VALUES (%s, %s, %s, %s, 'hourly', FALSE)
           ON CONFLICT (station_id, ts, product) DO NOTHING""",
        (observed, received, station, fahrenheit),
    )


if __name__ == "__main__":
    run("https://api.weather.gov", 1, STATIONS, 60, collect)
