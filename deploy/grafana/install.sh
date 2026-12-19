#!/bin/sh
# Runs inside the grafana container (202), Debian 12.
# Expects /root/grafana-ro-password (pushed by host-setup.sh) and /root/live.json.
set -eu

apt-get update -q
apt-get install -y -q ca-certificates curl gnupg
install -d -m 0755 /etc/apt/keyrings
curl -fsSL https://apt.grafana.com/gpg.key | gpg --dearmor --yes -o /etc/apt/keyrings/grafana.gpg
echo "deb [signed-by=/etc/apt/keyrings/grafana.gpg] https://apt.grafana.com stable main" \
  > /etc/apt/sources.list.d/grafana.list
apt-get update -q
apt-get install -y -q grafana

# Secrets live in one root-only file that systemd reads. Nothing is committed.
ENVFILE=/etc/grafana/auditor.env
if [ ! -s "$ENVFILE" ]; then
  ADMIN=$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 20)
  (umask 077; printf '%s' "$ADMIN" > /root/grafana-admin-password)
  (umask 077; {
    echo "AUDITOR_RO_PW=$(cat /root/grafana-ro-password)"
    echo "GF_SECURITY_ADMIN_PASSWORD=$ADMIN"
    echo "GF_ANALYTICS_REPORTING_ENABLED=false"
    echo "GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=/var/lib/grafana/dashboards/auditor/live.json"
  } > "$ENVFILE")
fi
rm -f /root/grafana-ro-password
# Read-only viewing without a login, so the timelapse's headless browser can
# render the dashboard. Viewers can't edit anything; all data shown is public.
for kv in GF_AUTH_ANONYMOUS_ENABLED=true GF_AUTH_ANONYMOUS_ORG_ROLE=Viewer GF_AUTH_ANONYMOUS_HIDE_VERSION=true; do
  grep -q "^${kv%%=*}=" "$ENVFILE" || echo "$kv" >> "$ENVFILE"
done

install -d /etc/systemd/system/grafana-server.service.d
printf '[Service]\nEnvironmentFile=%s\n' "$ENVFILE" \
  > /etc/systemd/system/grafana-server.service.d/auditor.conf

cat > /etc/grafana/provisioning/datasources/auditor.yaml <<'YAML'
apiVersion: 1
datasources:
  - name: Auditor DB
    uid: auditor
    type: grafana-postgresql-datasource
    url: 10.0.20.104:5432
    user: grafana_ro
    isDefault: true
    editable: false
    jsonData:
      database: auditor
      sslmode: disable
      postgresVersion: 1600
      timescaledb: true
      maxOpenConns: 5
    secureJsonData:
      password: ${AUDITOR_RO_PW}
YAML

cat > /etc/grafana/provisioning/dashboards/auditor.yaml <<'YAML'
apiVersion: 1
providers:
  - name: auditor
    folder: Settlement Auditor
    type: file
    allowUiUpdates: false
    options:
      path: /var/lib/grafana/dashboards/auditor
YAML

# Root-owned and read-only: newer Grafana versions can write a provisioned
# dashboard back to its file, which dropped the hidden replay variables once.
install -d -o root -g root -m 0755 /var/lib/grafana/dashboards/auditor
install -o root -g root -m 0444 /root/live.json /var/lib/grafana/dashboards/auditor/live.json

systemctl daemon-reload
systemctl enable grafana-server >/dev/null 2>&1
systemctl restart grafana-server

for _ in $(seq 1 30); do
  curl -fs http://localhost:3000/api/health >/dev/null && break
  sleep 2
done
printf 'Database check: '
curl -fs -u "admin:$(cat /root/grafana-admin-password)" \
  http://localhost:3000/api/datasources/uid/auditor/health || echo "FAILED"
echo
echo "Grafana: http://$(hostname -I | awk '{print $1}'):3000  (user admin, password in /root/grafana-admin-password)"
