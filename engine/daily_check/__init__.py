"""Cross-check the previous local standard climate day against NWS and Kalshi."""

import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from collectors.common import error_message, number
from collectors.kalshi_poller.settlements import MONTHS, SERIES, START as TWC_START
from collectors.nws_observer.__main__ import STATIONS
from engine.rulebook_parser import EXPECTED
from .markets import fetch_markets, settlement
from .reports import fetch_reports

# UTC hour of standard midnight stays fixed. The 09:00 local deadline follows DST.
CLOCKS = {"KNYC": (5, "America/New_York"), "KMDW": (6, "America/Chicago")}
TRACKED = {EXPECTED[s]: s for s in SERIES if EXPECTED[s] in STATIONS and EXPECTED[s] in CLOCKS}


@dataclass(frozen=True)
class Check:
    station: str
    day: date

    @property
    def event(self):
        code = f"{self.day.year % 100:02}{MONTHS[self.day.month - 1]}{self.day.day:02}"
        return f"{TRACKED[self.station]}-{code}"

    @property
    def start(self):
        return datetime.combine(self.day, time(CLOCKS[self.station][0]), UTC)

    @property
    def end(self):
        return self.start + timedelta(days=1)

    @property
    def deadline(self):
        zone = ZoneInfo(CLOCKS[self.station][1])
        return datetime.combine(self.end.date(), time(9), zone).astimezone(UTC)


def previous(station, now, scheduled=False):
    today = (now.astimezone(UTC) - timedelta(hours=CLOCKS[station][0])).date()
    check = Check(station, today - timedelta(days=1))
    if now >= check.deadline:
        return check
    # A persistent timer or a pending settlement retry may run after midnight.
    if scheduled:
        return Check(station, check.day - timedelta(days=1))
    return None


def flags(check, issued, obs, count, settled):
    """A failed NWS request (None) is distinct from a successful empty list."""
    correct = [r for r in issued or [] if r.day == check.day]
    report = correct[-1] if correct else None
    cli = report.high if report else None
    detail = dict(climate_date=check.day.isoformat(), event_ticker=check.event,
                  product="CLI" + check.station[1:], deadline_utc=check.deadline.isoformat(),
                  settlement_source="The Weather Company" if check.day >= TWC_START else "NWS CLI",
                  cli_high_f=cli, obs_max_f=obs, obs_count=count,
                  report_id=report.product_id if report else None,
                  issued_utc=report.issued.isoformat() if report else None)
    if issued is not None:
        if not any(r.issued <= check.deadline for r in correct):
            yield "missing_report", None, detail
        for other in reversed(issued):
            if other.day != check.day:
                yield "wrong_day_report", None, dict(
                    detail, reported_date=other.day.isoformat(), report_id=other.product_id,
                    issued_utc=other.issued.isoformat(), reported_high_f=other.high)
                break
    if cli is not None and obs is not None and abs(cli - obs) >= 2:
        yield "report_vs_obs", cli - obs, detail
    if settled is None:
        return

    deltas = {name: settled.high - val for name, val in (("cli", cli), ("obs", obs))
              if val is not None}
    mismatches = [name for name, delta in deltas.items() if abs(delta) >= 1]
    if mismatches:
        basis = mismatches[0]
        changes = {"cli": settled.changed(cli), "obs": settled.changed(obs)}
        yield "settlement_mismatch", deltas[basis], dict(
            detail, message="Settled high differs from NWS",
            settled_high_f=settled.high, delta_basis=basis, delta_f_by_reference=deltas,
            winning_ticker=settled.winner["ticker"] if settled.winner else None,
            bracket_changed=changes[basis], bracket_changed_by_reference=changes)


def save(db, check, now, findings):
    if not findings:
        return
    # anomalies has no unique key. Serialize writers for this station/day before
    # reading existing flags in a separate READ COMMITTED statement.
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtext(%s), %s)",
                   (f"daily_check:{check.station}", check.day.toordinal()))
        for kind, delta, detail in findings:
            db.execute(
                """INSERT INTO anomalies (ts, station_id, kind, delta_f, replay, detail)
                   SELECT %s, %s, %s, %s, FALSE, %s::jsonb
                   WHERE NOT EXISTS (
                       SELECT 1 FROM anomalies
                       WHERE station_id = %s AND kind = %s AND replay = FALSE
                         AND detail->>'climate_date' = %s)""",
                (now, check.station, kind, delta, json.dumps(detail, default=float, allow_nan=False),
                 check.station, kind, check.day.isoformat()),
            )


def run_check(db, nws, kalshi, check, now):
    """Return False when the timer should retry. Never wait on HTTP inside a transaction."""
    if now < check.deadline:
        return True
    settled = None
    try:
        rows = fetch_markets(kalshi, check.event, check.station)
    except Exception as exc:
        logging.warning("%s markets: %s", check.event, error_message(exc))
        rows = None
    if not rows:
        known = db.execute(
            """SELECT 1 FROM markets WHERE venue = 'kalshi' AND station_id = %s
               AND ticker LIKE %s LIMIT 1""", (check.station, check.event + "-%")
        ).fetchone()
        if not known:
            return rows is not None
    else:
        try:
            settled = settlement(rows)
        except (ValueError, ArithmeticError) as exc:
            logging.warning("%s settlement: %s", check.event, error_message(exc))
    try:
        issued = fetch_reports(nws, check.station, check.end, now)
    except Exception as exc:
        logging.warning("%s reports: %s", check.event, error_message(exc))
        issued = None
    obs, count = db.execute(
        """SELECT max(temp_f), count(temp_f) FROM observations
           WHERE station_id = %s AND product = 'hourly' AND ts >= %s AND ts < %s""",
        (check.station, check.start, check.end),
    ).fetchone()
    obs = number(obs)
    if obs is None:
        logging.warning("%s has no usable hourly observations", check.event)
    findings = list(flags(check, issued, obs, count, settled))
    save(db, check, now, findings)
    logging.info("%s observations=%d settlement=%s flags=%s", check.event, count,
                 settled.high if settled else "pending", [f[0] for f in findings])
    return issued is not None and settled is not None
