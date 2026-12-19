# Homelab deployment (Phase 1)

| Container | ID | Node | VLAN | IP | Role |
|---|---|---|---|---|---|
| collectors | 200 | Dell-EMC | 20 (Server) | 10.0.20.103 (DHCP) | pollers, repo at /opt/settlement-auditor |
| db | 201 | Dell-EMC | 20 (Server) | 10.0.20.104 (DHCP) | Postgres 16 + TimescaleDB, db `auditor` |
| grafana | 202 | Dell-EMC | 20 (Server) | DHCP | Grafana, live dashboard on port 3000 |

Both: Debian 12, unprivileged, nesting=1, onboot. Time comes from the host's
chrony (containers share the host clock).

## Database
- Database and role: `auditor`. Password lives only in `/root/auditor-db-password`
  inside container 201 and in the owners' password managers. Never commit it.
- `pg_hba.conf` allows `auditor` from 10.0.20.0/24 only (scram-sha-256).
- Schema: `db/migrations/001_initial_schema.sql` applied 2026-12-15.
- Collectors read the connection string from the env var `AUDITOR_DB_URL`.

## Planned
- Move collectors to VLAN 50 (Collectors, 10.0.50.0/24) once the SG300 tags
  VLAN 50 on GE1 (uplink) and GE5 (Dell-EMC). First attempt on 2026-12-15 cut
  untagged VLAN 1 on the SG300; retry on-site only, never save before verifying.
  When moved: add `host auditor auditor 10.0.50.0/24 scram-sha-256` to pg_hba.
- DHCP reservations for both containers.
- Nightly `pg_dump` + Parquet export to tank/backups.

## Running the collectors 24/7 (systemd)
On the Dell-EMC host, write the DB URL into the collectors container without
typing the password, then install:
```
pct exec 200 -- mkdir -p /etc/settlement-auditor
pct exec 200 -- sh -c "echo AUDITOR_DB_URL=postgresql://auditor:$(pct exec 201 -- cat /root/auditor-db-password)@10.0.20.104/auditor > /etc/settlement-auditor/env"
pct exec 200 -- sh -c "cd /opt/settlement-auditor && git pull && .venv/bin/pip -q install . && sh deploy/systemd/install.sh"
```
Logs: `pct exec 200 -- journalctl -u sa-nws_observer -u sa-kalshi_poller -f`

## Live dashboard (Grafana, container 202)
Grafana reads the database through `grafana_ro`, a role that can only SELECT
(`default_transaction_read_only`, 10 s statement timeout). Its password is
generated in container 201 (`/root/grafana-ro-password`) and copied straight
into container 202; the Grafana admin password is generated in 202
(`/root/grafana-admin-password`). Neither is committed.

On the Dell-EMC host, after `git pull` in container 200:
```
pct exec 200 -- cat /opt/settlement-auditor/deploy/grafana/host-setup.sh > /root/grafana-setup.sh
sh /root/grafana-setup.sh
```
It creates CT 202 if missing, sets up the read-only role and `pg_hba` line,
installs Grafana from apt.grafana.com and provisions `dashboards/live.json`.
Safe to re-run. To update the dashboard later, re-run the same two commands.

## Timelapse videos (container 202)
`deploy/timelapse/timelapse.sh` replays a market day from stored data: each
frame is the dashboard redrawn "as of" that moment (hidden `asof` variable),
captured with headless Chromium and joined with ffmpeg. Grafana allows
anonymous read-only viewing so the headless browser can load it.
Give CT 202 2 GB first: `pct set 202 --memory 2048`. On the Dell-EMC host:
```
pct pull 200 /opt/settlement-auditor/deploy/timelapse/timelapse.sh /root/timelapse.sh
pct push 202 /root/timelapse.sh /root/timelapse.sh
pct exec 202 -- sh /root/timelapse.sh 2026-12-16 KXHIGHNY 5 test      # one frame
pct exec 202 -- systemd-run --unit=timelapse --collect sh /root/timelapse.sh 2026-12-16
pct exec 202 -- journalctl -u timelapse --no-pager -n 3                  # progress
```

### Replaying a past day (e.g. June 2, 2025)
Load the day once from public data (Kalshi historical candlesticks plus the
archived NWS readings in docs/data/), then make the video:
```
pct exec 200 -- sh -c 'set -a; . /etc/settlement-auditor/env; cd /opt/settlement-auditor && .venv/bin/python -m engine.replay.backfill 2025-06-02'
pct exec 202 -- systemd-run --unit=timelapse --collect sh /root/timelapse.sh 2025-06-02
```
Backfilled rows are ordinary rows for a past date; the settlement is an
`anomalies` row with `replay = true` and `detail.source = 'backfill'`.

`nohup … &` inside `pct exec` does not survive: the job is killed when
`pct exec` returns. Use `systemd-run` as above. The dashboard file in CT 202
is root-owned and read-only (`0444`) so Grafana can't rewrite it; the script
also checks that Grafana still serves the replay variables before each frame.

### Chart-only version for social posts
`VIEW=chart` renders only the temperature chart (`viewPanel=7`), full screen at
1.5x scale so the labels are readable on a phone, and writes
`/root/timelapse-<date>-<city>-chart.mp4`:
```
pct exec 202 -- systemd-run --unit=timelapse --collect --setenv=VIEW=chart sh /root/timelapse.sh 2025-06-02
```
