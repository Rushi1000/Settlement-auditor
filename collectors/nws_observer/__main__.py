"""https://www.weather.gov/documentation/services-web-api"""

from collectors.common import number, run, utc

STATIONS = ("KNYC", "KMDW", "KHOU", "KMIA", "KLAX")


def parse(data, station):
    props = data["properties"]
    if props["station"].rstrip("/").split("/")[-1] != station:
        raise ValueError("station mismatch")
    temp = props["temperature"]
    if temp["unitCode"] != "wmoUnit:degC":
        raise ValueError("expected Celsius")
    celsius = number(temp["value"])
    return utc(props["timestamp"]), None if celsius is None else celsius * 9 / 5 + 32


def collect(api, db, station):
    data, received = api.get(f"/stations/{station}/observations/latest")
    observed, fahrenheit = parse(data, station)
    db.execute(
        """INSERT INTO observations
           (ts, fetched_at, station_id, temp_f, product, is_final)
           VALUES (%s, %s, %s, %s, 'hourly', FALSE)
           ON CONFLICT (station_id, ts, product) DO NOTHING""",
        (observed, received, station, fahrenheit),
    )


if __name__ == "__main__":
    run("https://api.weather.gov", 1, STATIONS, 60, collect)
