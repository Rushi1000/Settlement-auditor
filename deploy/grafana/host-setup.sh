#!/bin/sh
# Run on the Dell-EMC Proxmox host as root. Copies scripts out of the
# collectors container (200), so nothing is downloaded on the host itself.
#   pct exec 200 -- cat /opt/settlement-auditor/deploy/grafana/host-setup.sh > /root/grafana-setup.sh
#   sh /root/grafana-setup.sh
set -eu

SRC=200 DB=201 CT=202
REPO=/opt/settlement-auditor
TEMPLATE=local:vztmpl/debian-12-standard_12.12-1_amd64.tar.zst

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
pct pull $SRC $REPO/deploy/grafana/db-reader.sh "$TMP/db-reader.sh"
pct pull $SRC $REPO/deploy/grafana/install.sh "$TMP/install.sh"
pct pull $SRC $REPO/dashboards/live.json "$TMP/live.json"

if ! pct status $CT >/dev/null 2>&1; then
  STORAGE=$(pct config $SRC | sed -n 's/^rootfs: \([^:]*\):.*/\1/p')
  pct create $CT $TEMPLATE --hostname grafana --cores 2 --memory 1024 \
    --rootfs "$STORAGE:8" --net0 name=eth0,bridge=vmbr0,tag=20,ip=dhcp \
    --unprivileged 1 --features nesting=1 --onboot 1
fi
pct start $CT 2>/dev/null || true
for _ in $(seq 1 30); do
  pct exec $CT -- sh -c 'hostname -I | grep -q 10.0.20.' 2>/dev/null && break
  sleep 2
done

pct push $DB "$TMP/db-reader.sh" /root/db-reader.sh
pct exec $DB -- sh /root/db-reader.sh

pct exec $DB -- cat /root/grafana-ro-password > "$TMP/ro"
pct push $CT "$TMP/ro" /root/grafana-ro-password --perms 0600
pct push $CT "$TMP/live.json" /root/live.json
pct push $CT "$TMP/install.sh" /root/install.sh
pct exec $CT -- sh /root/install.sh
