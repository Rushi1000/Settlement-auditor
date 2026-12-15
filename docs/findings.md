# Verification findings

## api.weather.gov (checked 2026-12-15)
- No API key. A User-Agent header identifying the app is required; requests
  without one get 403. Use: `SettlementAuditor/0.1 (https://github.com/Rushi1000/settlement-auditor)`.
- Rate limit is not published. Throttled requests clear within about 5 s.
  Plan: max 1 request/second, back off on 429/5xx.
- Observations: `/stations/{id}/observations` and `/stations/{id}/observations/latest`.
- Source: https://www.weather.gov/documentation/services-web-api

## CORRECTION (2026-12-15, later): Kalshi settles on The Weather Company
Since Aug 14, 2026, Kalshi daily high/low temperature markets settle on The
Weather Company (TWC) data, not the NWS Daily Climate Report, under a Kalshi–TWC
data partnership. The station is still named by its NWS climate code (e.g.
`New York City (CLINYC)`, `Chicago (CLIMDW)`); only the reporting authority
changed. Live rules text captured in `tests/fixtures/kalshi_rules.json` reads
"...according to The Weather Company". Polymarket US daily temperature markets
still settle on the NWS CLI. Precipitation/snow on Kalshi still use NWS.

Impact on the project:
- The settlement number now comes from a proprietary feed the public cannot
  query directly. That makes an independent audit more valuable, not less.
- New core check: compare each settled Kalshi market's final value (from the
  public API, field to verify: `expiration_value`) with the NWS CLI high for the
  same station and day. Disagreements = "settlement source divergence".
- Cross-venue check: same city/day on Polymarket US (NWS CLI) vs Kalshi (TWC).
- Sources: https://nextpredict.io/prediction-markets/weather/kalshi-weather-markets/ ,
  https://arxiv.org/html/2609.23969v1

## (Superseded) What Kalshi daily temperature markets settled on before Aug 14, 2026
- Settlement source is the NWS Daily Climate Report (CLI) for the station named
  in each market's rules; hourly-temperature markets use The Weather Company
  instead (out of scope).
- CLI reports use local standard time, even during daylight saving time.
- Kalshi says settlement may be delayed when (a) the CLI high is inconsistent
  with the 6-hr/24-hr METAR highs, or (b) the final CLI high is lower than a
  preliminary report. Both are checks the anomaly engine should implement:
  `metar_inconsistency` and `preliminary_vs_final`.
- The settling station is often not the main airport. Known traps:
  Chicago = Midway (KMDW, not O'Hare), Houston = Hobby (KHOU, not IAH),
  Dallas = DFW (not Love Field), NYC = Central Park (KNYC).
- Sources: https://help.kalshi.com/markets/popular-markets/weather-markets ,
  https://www.oddsshopper.com/articles/prediction-markets/kalshi-settlement-station-trap

## Candidate 5 cities (confirm station from each market's rules text)
| City | Series | Expected station | Why |
|---|---|---|---|
| New York | KXHIGHNY | KNYC Central Park | highest volume |
| Chicago | KXHIGHCHI | KMDW Midway | station trap |
| Houston | KXHIGHHOU (verify) | KHOU Hobby | station trap |
| Miami | KXHIGHMIA (verify) | KMIA | high volume, warm in winter |
| Los Angeles | KXHIGHLAX (verify) | KLAX | high volume |

The rulebook parser should read the station from the API rules field and fail
loudly if it differs from this table.

## First live run (2026-12-15)
- NWS: all five stations return 200. `/observations/latest` lags about an hour
  (obs 14:20 UTC first seen 15:18 UTC). KNYC's latest report had a null
  temperature; add a fallback to the most recent non-null reading in
  `/stations/KNYC/observations?limit=5`.
- Kalshi: 24 requests in 60 s (0.4 req/s) to `/markets`, all 200, and no
  rate-limit headers were returned at all. 0.4 req/s is safe; keep backoff.
- Open KXHIGH markets were for the next day (e.g. KXHIGHCHI-26DEC16-B33.5).
  Brackets are `B<mid>` (2°F ranges) and `T<n>` (tails).
- `last_price_dollars` is `0.0000` for markets that have never traded. The
  engine must treat 0 as "no trade", not a real price.
- Volume estimate: ~12 markets × every 5 s ≈ 200k price rows/day. Add a
  TimescaleDB compression policy on `prices` in week 2.
