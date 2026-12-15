# Rules for coding agents (Codex, Claude) and humans

Project: Settlement Source Auditor. Read-only checks on whether Kalshi weather
markets settle on trustworthy data under stable rules. Full plan:
https://claude.ai/artifact/2tsh1KBNkHYLA4TBon3s9N

## Hard rules
- Read-only, public data only. No trading code, no order endpoints, no API keys,
  no Kalshi accounts (including demo accounts).
- Write every API client from scratch against the official docs. Never copy
  code from, clone, or run existing Kalshi/Polymarket bot repos or packages.
- Do not use FRED as a data source (its terms forbid this use).
- Pin every dependency to an exact version; check new ones on https://osv.dev.
- Poll politely: exponential backoff on errors and HTTP 429; send a descriptive
  User-Agent to api.weather.gov.
- Store all timestamps in UTC. Convert only in dashboards.

## Layout
- `collectors/` services that fetch data (one folder per service/container)
- `engine/` rulebook parser, anomaly engine, replay mode
- `db/migrations/` numbered SQL files; the schema is shared, change it only
  together in a reviewed PR
- `dashboards/` exported Grafana JSON
- `deploy/` container configs, systemd units
- `docs/` architecture, findings, write-ups

## Workflow
- Branch per change, merge through a pull request, review each other's code,
  including agent-written code.
- Every client needs tests that run without network access (use recorded
  fixtures in `tests/fixtures/`).
- Config comes from environment variables, never committed files. There are no
  secrets in this project; if something seems to need one, stop and ask.
