# Settlement Source Auditor

Is this prediction market settled on trustworthy data, under stable rules?

The auditor watches Kalshi daily high-temperature markets, pulls the official
weather station readings each market settles on, compares that station with its
neighbours, and flags divergences and rule-text changes. Everything uses
public, read-only data. No accounts, no trading.

## Components (Phase 1)

| Component | Folder | Source |
|---|---|---|
| Kalshi poller | `collectors/kalshi_poller` | Kalshi public REST market data |
| Station + neighbour observer | `collectors/nws_observer` | api.weather.gov |
| RuleDiff snapshotter | `collectors/rule_snapshotter` | Kalshi rules text, Polymarket Gamma API |
| Rulebook parser | `engine/rulebook_parser` | Kalshi contract terms |
| Anomaly engine | `engine/anomaly` | Postgres + TimescaleDB |
| Replay mode | `engine/replay` | Historical station data |

Runs on a 3-node Proxmox homelab: collectors on an isolated VLAN, the database
and engine on the storage node, Grafana dashboards and Discord alerts.

## Status

Phase 1 (Dec 15 – Jan 4): in progress. See `docs/phase1-checklist.md`.

## Rules

See [AGENTS.md](AGENTS.md). Short version: read-only, public data, clients
written from scratch, no secrets.

## Run the collectors

From the repo root in a Python 3.11 virtual environment, run
`python -m pip install '.[dev]'`. Apply migrations 001 and 002 in
`db/migrations/` in order, once each, to a TimescaleDB database. If 001 is
already installed, apply only 002 before starting the updated observer.
Existing duplicate station, time and product combinations must be resolved
before creating the unique index. Keep the earliest `fetched_at` for each.
Set `AUDITOR_DB_URL` in each process environment. Start one instance of each
in separate terminals.

- `python -m collectors.nws_observer` checks KNYC, KMDW, KHOU, KMIA and KLAX
  once a minute, spacing requests at least one second apart. Repeated polls
  of the same hourly observation preserve its first UTC fetch time.
  If a station has no temperature, the observer checks its five most recent reports
  and saves the newest usable reading. If none qualify, it skips that poll.
- `python -m collectors.kalshi_poller` staggers KXHIGHNY and KXHIGHCHI by
  two seconds. Each series targets a five-second interval. Prices are decimal
  dollars at UTC receipt time. Pagination and retries can delay samples.
  Missing quotes remain NULL. The rulebook parser checks explicit CLI or
  ICAO station codes from both rules fields against the expected series station.
  Missing, conflicting or unexpected codes log once per ticker per process.
  The last verified station stays in place. New markets remain unassigned
  until verification succeeds. Price sampling continues. A station identifier
  alone does not establish which provider supplies the final settlement value.

Collector logs include error messages for public requests and parsing failures.
Database errors show the exception type and SQLSTATE when available.

Both use public GET requests. Stop with Ctrl+C. Run `python -m pytest`
offline without a database or environment settings.
