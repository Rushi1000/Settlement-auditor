"""https://www.weather.gov/documentation/services-web-api"""

import logging
from decimal import InvalidOperation

from collectors.common import error_message, number, run, utc

STATIONS = ("KNYC", "KMDW", "KHOU", "KMIA", "KLAX")


def parse(data, station):
    props = data["properties"]
    if props["station"].rstrip("/").split("/")[-1] != station:
        raise ValueError("station mismatch")
    temp = props.get("temperature") or {}
    empty = temp.get("value") in (None, "")
    unit = temp.get("unitCode")
    if unit != "wmoUnit:degC" and not (empty and unit is None):
        raise ValueError("expected Celsius")
    if empty:
        return utc(props["timestamp"]), None
    celsius = number(temp["value"])
    return utc(props["timestamp"]), celsius * 9 / 5 + 32


def collect(api, db, station):
    data, received = api.get(f"/stations/{station}/observations/latest")
    observed, fahrenheit = parse(data, station)
    if fahrenheit is None:
        history, received = api.get(f"/stations/{station}/observations", limit=5)
        readings = []
        for feature in history["features"]:
            try:
                ts, value = parse(feature, station)
            except (AttributeError, InvalidOperation, KeyError, TypeError, ValueError, OverflowError) as exc:
                logging.warning("Skipping %s history entry (%s)", station, error_message(exc))
                continue
            if value is not None:
                readings.append((ts, value))
        if not readings:
            logging.warning("No usable %s temperature in the latest five reports", station)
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
