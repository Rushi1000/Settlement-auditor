#!/bin/sh
# Run as root inside the collectors container (CT 200).
# Expects /etc/settlement-auditor/env to exist with AUDITOR_DB_URL=... (mode 600).
set -eu
id auditor >/dev/null 2>&1 || useradd --system --home /opt/settlement-auditor --shell /usr/sbin/nologin auditor
test -f /etc/settlement-auditor/env || { echo "missing /etc/settlement-auditor/env"; exit 1; }
chown root:auditor /etc/settlement-auditor/env && chmod 640 /etc/settlement-auditor/env
cp /opt/settlement-auditor/deploy/systemd/sa-*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now sa-nws_observer.service sa-kalshi_poller.service
systemctl --no-pager status sa-nws_observer.service sa-kalshi_poller.service | grep -E 'Active|sa-'
