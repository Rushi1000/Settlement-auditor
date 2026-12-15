# Phase 1 checklist

## Verify before building (days 1–2)
- [ ] Historical station data covers Paris CDG, spring 2026 (replay hero clip)
- [x] api.weather.gov: User-Agent only? rate limits? (see findings.md)
- [x] Kalshi unauthenticated rate limit: no headers returned; 0.4 req/s fine (findings.md)
- [ ] Does Kalshi expose earlier versions of a market's rules?
- [ ] Polymarket API terms on age/location for read-only use
- [ ] Pick 5 cities + exact settling station from each rulebook (candidates in findings.md)
- [ ] Sanity-check the 2°F neighbour threshold on real data

## Week 1 – infrastructure (homelab)
- [x] Omada VLAN 50 "Collectors" 10.0.50.0/24 (tagged only)
- [ ] Tag VLAN 50 on SG300 uplink + Dell EMC port (retry on-site; see deploy/homelab.md)
- [x] Unprivileged LXC for collectors (CT 200, on VLAN 20 for now)
- [x] Postgres + TimescaleDB LXC on Dell EMC (CT 201), `db/migrations/001` applied
- [x] Collector → DB login verified
- [x] Time sync (containers use host chrony)
- [ ] Firewall: collectors VLAN → internet + DB port only
- [ ] Nightly backup / Parquet export

## Week 1 – code
- [ ] Python project + test setup
- [ ] Kalshi client (public endpoints, backoff)
- [ ] NWS client (User-Agent, backoff)
