#!/bin/sh
# Runs inside the db container (201). Creates a read-only role for Grafana.
# The password is generated here and never leaves the homelab.
set -eu

PWFILE=/root/grafana-ro-password
if [ ! -s "$PWFILE" ]; then
  (umask 077; tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32 > "$PWFILE")
fi
PW=$(cat "$PWFILE")

cd /tmp
runuser -u postgres -- psql -q -v ON_ERROR_STOP=1 -d auditor -v pw="$PW" <<'SQL'
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'grafana_ro') THEN
    CREATE ROLE grafana_ro LOGIN;
  END IF;
END $$;
ALTER ROLE grafana_ro PASSWORD :'pw';
ALTER ROLE grafana_ro SET default_transaction_read_only = on;
ALTER ROLE grafana_ro SET statement_timeout = '10s';
GRANT CONNECT ON DATABASE auditor TO grafana_ro;
GRANT USAGE ON SCHEMA public TO grafana_ro;
GRANT SELECT ON markets, prices, observations, anomalies, rule_snapshots, station_neighbors TO grafana_ro;
SQL

HBA=$(runuser -u postgres -- psql -tAc 'SHOW hba_file')
if ! grep -q 'grafana_ro' "$HBA"; then
  echo 'host    auditor    grafana_ro    10.0.20.0/24    scram-sha-256' >> "$HBA"
fi
runuser -u postgres -- psql -qtAc 'SELECT pg_reload_conf()' >/dev/null
echo "grafana_ro ready (read-only)."
