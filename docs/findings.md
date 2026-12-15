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

## Kalshi / TWC vs NOAA daily highs · December 15, 2026

[All 246 comparisons](data/settlement-vs-nws-2026-12-15.csv) matched across
123 dates from August 14 through December 14 inclusive. **Dates with a
different winning bracket — none in New York and none in Chicago.**

| City and climate code | NCEI station metadata | Days compared | Nonzero differences | Max absolute difference | Changed winners |
|---|---|---:|---:|---:|---:|
| Central Park · CLINYC | [USW00094728](https://www.ncei.noaa.gov/cdo-web/datasets/GHCND/stations/GHCND%3AUSW00094728/detail) | 123 | 0 | 0°F | 0 |
| Chicago Midway · CLIMDW | [USW00014819](https://www.ncei.noaa.gov/cdo-web/datasets/GHCND/stations/GHCND%3AUSW00014819/detail) | 123 | 0 | 0°F | 0 |

The [NCEI Access Data Service](https://www.ncei.noaa.gov/support/access-data-service-api-user-documentation)
returned [GHCN-Daily](https://www.ncei.noaa.gov/pub/data/ghcn/daily/readme.txt)
TMAX in standard units through December 6 ([230 records](https://github.com/Rushi1000/Settlement-auditor/actions/runs/49580800162)).
For December 7–14, 16 values are **preliminary**. They come from column 2
of [NWS monthly climate reports](https://www.weather.gov/btv/product_descriptions)
[CF6NYC and CF6MDW](https://github.com/Rushi1000/Settlement-auditor/actions/runs/49581039299).
All 12 overlapping station-days agreed. Recheck the preliminary rows when
NCEI publishes them.

We joined the [settlements](data/settlements-2026-12-15.csv) by city and
weather date. `diff_f` is Kalshi minus NOAA. For 207 bounded winners, both
integers adjacent to the ticker midpoint win. For 39 tails, the settled
high identifies which side of the strict threshold won. Equality loses.
The CSV tests whether the original winner would lose using NOAA's high.

NWS climate days run midnight to midnight local standard time year-round.
During daylight saving time that corresponds to 1 a.m. to 1 a.m. on local
clocks. TWC's cutoff is unknown. Every nonzero difference is flagged for
possible day-boundary review without shifting dates or adjusting highs.
No rows triggered this flag. Agreement here does not establish TWC's cutoff.

Replay offline from the repository root with
`python -m engine.settlement_check tests/fixtures/nws_climate_2026-12-15.json`.
To refresh, run `python -m collectors.nws_climate.history > climate.json`
then `python -m engine.settlement_check climate.json`. The live CF6 fallback
requires December 2026 reports. Missing coverage stops the export.

## Historical comparison · January 1, 2021 through December 14, 2026

**One confirmed bracket change** among 2,858 checkable city-days. On
February 22, 2025, Central Park's archived 39°F put the winner at 38–39°F
(`KXHIGHNY-25FEB22-B38.5`). NOAA's 40°F puts it at 40–41°F
(`KXHIGHNY-25FEB22-B40.5`). The largest difference, 5°F on June 2, 2025,
left both values below 72°F. All differences predate the TWC switch.
A later climate record may differ from the report available at settlement.
This comparison cannot establish that an original settlement was wrong.

[Daily results](data/settlement-vs-nws-2021-2026.csv) use the same stations,
units and date convention as above. The first returned events were August 6,
2021 in New York and August 19 in Chicago. Of 4,348 city-days, 455 had no
returned markets and 132 more lacked numeric expiration values. Of 3,761
comparable highs, 11 differed (0.29%). Blank bracket results are unverified,
including older binary events without a unique Yes winner or strike metadata.

| Date | City | Kalshi °F | NOAA °F | Difference °F | Winner changed |
|---|---|---:|---:|---:|---|
| 2021-10-01 | Chicago | 84 | 86 | -2 | No, archive conflict |
| 2022-04-02 | Chicago | 47 | 45 | 2 | No, archive conflict |
| 2023-01-04 | Chicago | 46 | 45 | 1 | No |
| 2023-03-02 | Chicago | 39 | 38 | 1 | No |
| 2025-02-21 | New York | 36 | 35 | 1 | No |
| 2025-02-22 | New York | 39 | 40 | -1 | Yes |
| 2025-02-24 | New York | 48 | 49 | -1 | No |
| 2025-02-28 | New York | 50 | 51 | -1 | No |
| 2025-03-02 | New York | 34 | 33 | 1 | No |
| 2025-06-02 | New York | 66 | 71 | -5 | No |
| 2026-01-04 | Chicago | 33 | 34 | -1 | No |

On October 1, 2021, Chicago's over-84 contract settled Yes despite an
archived value of 84. On April 2, 2022, over-45 settled No despite a value
of 47. NOAA agrees with the outcomes in both cases. On February 28, 2024,
Chicago had two events and both winners agree with 53°F.

[Public archive run](https://github.com/Rushi1000/Settlement-auditor/actions/runs/49584636075) and
[event checks](https://github.com/Rushi1000/Settlement-auditor/actions/runs/49585097662)
cover the legacy HIGHNY/HIGHCHI series and current KX tickers. The second
check supplied the extra Chicago event and historical threshold labels.
Run `python -m engine.settlement_check.history > history.csv` to refresh.
The historical export retains the prior NOAA capture for missing recent
dates, including 16 preliminary CF6 highs in this run.
