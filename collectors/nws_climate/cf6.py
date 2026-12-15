"""NWS preliminary monthly climate report, column 2 (daily maximum °F)."""

import html
import re
from datetime import date

URL = "https://forecast.weather.gov/product.php"
OFFICES = {"USW00094728": ("NYC", "OKX"), "USW00014819": ("MDW", "LOT")}


def report(api, station):
    location, office = OFFICES[station]
    page, _ = api.get(URL, as_text=True, site=office, issuedby=location,
                      product="CF6", format="TXT", version=1, glossary=0)
    for block in re.findall(r"<pre\b[^>]*>(.*?)</pre>", page, re.I | re.S):
        text = html.unescape(re.sub(r"<[^>]*>", "", block))
        if re.search(rf"(?m)^\s*CF6{location}\s*$", text):
            return text
    raise ValueError(f"Missing CF6{location} report")


def maxima(text, station):
    """Parse only the December 2026 observations, never summary statistics."""
    code = "CF6" + OFFICES[station][0]
    if not (re.search(rf"(?m)^\s*{code}\s*$", text)
            and re.search(r"MONTH:\s+DECEMBER\b", text)
            and re.search(r"YEAR:\s+2026\b", text)
            and "TEMPERATURE IN F" in text):
        raise ValueError(f"Expected December 2026 {code}")
    _, header, table = text.partition("DY MAX MIN")
    if not header:
        raise ValueError(f"Missing {code} header")
    highs = {}
    for line in table.splitlines()[1:]:
        if highs and line.startswith("==="):
            break
        fields = line.split()
        if len(fields) < 3 or not fields[0].isdigit() or fields[1] == "M":
            continue
        day = date(2026, 12, int(fields[0]))
        if day in highs:
            raise ValueError(f"Duplicate {code} date {day}")
        highs[day] = int(fields[1])
    return highs
