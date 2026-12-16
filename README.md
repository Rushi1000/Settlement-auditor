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

## Export daily settlements

From the same environment, run
`python -m collectors.kalshi_poller.settlements > settlements.csv`.
This one-time public export needs no database. It pages through both
[recent](https://docs.kalshi.com/api-reference/market/get-markets) and
[archived](https://docs.kalshi.com/api-reference/historical/get-historical-markets)
markets for KXHIGHNY and KXHIGHCHI, deduplicating by ticker.

Each row covers one series and weather event date from August 14, 2026
through yesterday UTC. The date comes from the event ticker, even if
settlement happened the next day. `high_f` is Kalshi's numeric
`expiration_value`, never the binary dollar payout or a bracket midpoint.
A missing or conflicting set of temperatures leaves the high blank.
Review any status other than `ok` for gaps, partial values or unexpected
winner counts. This checks consistency within Kalshi, not agreement with
independent station data.

The [December 15 export](docs/data/settlements-2026-12-15.csv) covers 123 dates per
series, August 14 through December 14, 2026. The [public verification run](https://github.com/Rushi1000/Settlement-auditor/actions/runs/49579770483)
found six finalized markets and one winner on all 246 series-days.

## Daily climate and settlement check

With the same virtual environment, migrations and `AUDITOR_DB_URL`, run
`python -m engine.daily_check` to check the previous climate day for
KNYC and KMDW. Use `--station KNYC` or `--station KMDW` to select one.
Each station becomes due at 09:00 local time. The checker looks up the
corresponding public Kalshi event and uses the collector’s verified market
rows as a fallback to run the NWS checks during a market API outage.

The check reads only `hourly` observations in the station's standard-time
day and writes [flags](docs/findings.md#how-to-read-the-flags) to `anomalies`.
It retains the first live flag per station, climate date and kind. A
PostgreSQL transaction advisory lock serializes concurrent inserts without
a schema change. A rerun can add a later settlement flag.

Exit 75 indicates a pending settlement or a failed check. The
[systemd timers](deploy/homelab.md#daily-climate-check) handle retries.
