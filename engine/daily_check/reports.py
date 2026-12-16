"""Read full-day NWS CLIs from the JSON-LD product collection and detail API."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import quote

from collectors.common import utc

MONTHS = "JANUARY FEBRUARY MARCH APRIL MAY JUNE JULY AUGUST SEPTEMBER OCTOBER NOVEMBER DECEMBER".split()


@dataclass(frozen=True)
class Report:
    product_id: str
    issued: datetime
    day: date
    high: int | None


def parse(product, station):
    text = product["productText"].upper()
    codes = re.findall(r"(?m)^\s*CLI([A-Z]{3})\s*$", text)
    if product["productCode"] != "CLI" or codes != [station[1:]]:
        raise ValueError(f"Unexpected CLI product for {station}")
    # Afternoon reports have the same climate date but only cover part of it.
    if "VALID TODAY AS OF" in text:
        return None
    summary = re.search(r"CLIMATE SUMMARY FOR\s+([A-Z]+)\s+(\d{1,2}),?\s+(\d{4})", text)
    observed = re.search(r"TEMPERATURE \(F\)\s+(TODAY|YESTERDAY)\s+MAXIMUM\s+"
                         r"(MM|[-+]?\d+R?)(?=\s|$)", text)
    if not summary or not observed:
        raise ValueError(f"Unrecognized {station} climate summary")
    if observed[1] == "TODAY":
        return None
    day = date(int(summary[3]), MONTHS.index(summary[1]) + 1, int(summary[2]))
    high = None if observed[2] == "MM" else int(observed[2].removesuffix("R"))
    return Report(product["id"], utc(product["issuanceTime"]), day, high)


def fetch_reports(api, station, end, now):
    """Look only at issuances after climate midnight, including later corrections."""
    data, _ = api.get(f"/products/types/CLI/locations/{station[1:]}")
    entries = data["@graph"]
    if not isinstance(entries, list):
        raise ValueError("Invalid NWS product list")
    found = []
    for item in entries:
        issued = utc(item["issuanceTime"])
        if not end <= issued < end + timedelta(days=1) or issued > now:
            continue
        product_id = item["id"]
        if item["productCode"] != "CLI" or not product_id:
            raise ValueError(f"Invalid CLI metadata for {station}")
        product, _ = api.get("/products/" + quote(product_id, safe=""))
        if product["id"] != product_id or utc(product["issuanceTime"]) != issued:
            raise ValueError(f"Inconsistent NWS product {product_id}")
        report = parse(product, station)
        if report is not None:
            found.append(report)
    return sorted(found, key=lambda r: r.issued)
