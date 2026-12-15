# Homelab deployment (Phase 1)

| Container | ID | Node | VLAN | IP | Role |
|---|---|---|---|---|---|
| collectors | 200 | Dell-EMC | 20 (Server) | 10.0.20.103 (DHCP) | pollers, repo at /opt/settlement-auditor |
| db | 201 | Dell-EMC | 20 (Server) | 10.0.20.104 (DHCP) | Postgres 16 + TimescaleDB, db `auditor` |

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
