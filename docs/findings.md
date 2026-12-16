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

Using GHCN-Daily would change **one winner in 2,858 checkable city-days**. On
February 22, 2025, Central Park’s published 39°F put the winner at 38–39°F
(`KXHIGHNY-25FEB22-B38.5`). The later 40°F record puts it at 40–41°F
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

## Central Park daily reports · February 20–March 3, 2025

**All 12 settlements matched the full-day NWS reports available before
settlement.** For February 22, the [daily report issued February 23 at
06:18 UTC](https://mesonet.agron.iastate.edu/api/1/nwstext/202502230618-KOKX-CDUS41-CLINYC)
gave 39°F. [Kalshi settled the 38–39°F contract](https://external-api.kalshi.com/trade-api/v2/historical/markets/KXHIGHNY-25FEB22-B38.5)
at 17:41 UTC on February 23. The historical comparison uses a later
GHCN-Daily snapshot showing 40°F.

We matched the [archived CLINYC texts](data/nyc-2025/feb-20-mar-3.txt) by
the Central Park **climate summary date**. For each day, we checked the
latest `YESTERDAY` maximum issued before the winning market’s
[`settlement_ts`](https://docs.kalshi.com/api-reference/historical/get-historical-market).
Afternoon `TODAY` reports cover only part of the day. For February 21 the
first full-day report at 06:29 UTC on February 22 showed `MM` (missing).
The 10:33 UTC reissue gave 36°F before settlement at 17:00 UTC.
The [comparison CSV](data/nyc-2025/settlements.csv) links each market and
the daily report used.

Five highs changed in subsequent NWS monthly climate tables (CF6NYC).
The [March 1](https://mesonet.agron.iastate.edu/api/1/nwstext/202503011010-KOKX-CXUS51-CF6NYC)
and [March 3](https://mesonet.agron.iastate.edu/api/1/nwstext/202503031010-KOKX-CXUS51-CF6NYC)
tables at 10:10 UTC still showed the original values. The
[March 4 release at 06:47 UTC](https://mesonet.agron.iastate.edu/api/1/nwstext/202503040647-KOKX-CXUS51-CF6NYC?nolimit=true)
contains both February and March tables. All five revised highs agree
with GHCN-Daily.

| Climate date | CLINYC, Kalshi and earlier CF6 | March 4 CF6 and GHCN-Daily |
|---|---:|---:|
| February 21 | 36°F | 35°F |
| February 22 | 39°F | 40°F |
| February 24 | 48°F | 49°F |
| February 28 | 50°F | 51°F |
| March 2 | 34°F | 33°F |

NWS marked both versions of the February table `#FINAL-02-25#`.
The [saved bulletins](data/nyc-2025/supporting-bulletins.txt) document
changes to CF6 after settlement. They do not establish whether GHCN-Daily
itself changed or whether NWS reissued the daily reports with those highs.

## June 2, 2025: missing report

**The settled value matches the prior day's report.** [Kalshi’s June 2
Central Park market](https://external-api.kalshi.com/trade-api/v2/historical/markets/KXHIGHNY-25JUN02-T72)
recorded 66°F at 14:59:59 UTC on June 3. The most recent archived CLINYC
at that time was issued June 2 at 06:17 UTC and explicitly covers **June 1**.
We found no archived CLINYC for the June 2 climate day. The June 4 CF6NYC
lists **71°F** for June 2. Both temperatures win the **below 72°F**
contract. The records do not establish how Kalshi obtained 66°F.

The [Central Park evidence ZIP](data/nyc-2025/Central-Park-2025-NWS-NOAA-evidence.zip)
contains 56 public NWS bulletin files and four NOAA data files for the
February, March and June 2025 checks. Its SHA-256 checksum is
`847151b339231653effa07dc9c7a66aa8c486e298f723e9196ab237f3d9ddcdb`.

### NWS products issued June 1–4, 2025

We searched the Iowa Environmental Mesonet (IEM) archive by product and
UTC issue date across all offices. The [seven bulletins](data/nyc-2025/june-1-4.txt)
include four CLINYC daily reports and three CF6NYC monthly tables.
Kalshi’s rules specify the NWS daily report.
The [inventory CSV](data/nyc-2025/june-1-4.csv) lists every date and
high in each bulletin, including all 31 May rows.

| Issued (UTC) | NWS product | Climate dates covered | Maximum °F |
|---|---|---|---|
| June 1 06:21 | [CLINYC](https://mesonet.agron.iastate.edu/api/1/nwstext/202506010621-KOKX-CDUS41-CLINYC) | May 31, full day | 67 |
| June 1 09:10 | [CF6NYC](https://mesonet.agron.iastate.edu/api/1/nwstext/202506010910-KOKX-CXUS51-CF6NYC) | May 1–31 | May 31 was 67. Monthly peak 85 on May 3 |
| June 1 20:42 | [CLINYC](https://mesonet.agron.iastate.edu/api/1/nwstext/202506012042-KOKX-CDUS41-CLINYC) | June 1, partial day | 66 |
| June 2 06:17 | [CLINYC](https://mesonet.agron.iastate.edu/api/1/nwstext/202506020617-KOKX-CDUS41-CLINYC) | June 1, full day | 66 |
| June 2 09:10 | [CF6NYC](https://mesonet.agron.iastate.edu/api/1/nwstext/202506020910-KOKX-CXUS51-CF6NYC) | June 1 only | 66 |
| June 3 | No [CLINYC](https://mesonet.agron.iastate.edu/api/1/nws/afos/list.json?pil=CLINYC&date=2025-06-03) or [CF6NYC](https://mesonet.agron.iastate.edu/api/1/nws/afos/list.json?pil=CF6NYC&date=2025-06-03) found | — | — |
| June 4 20:35 | [CLINYC](https://mesonet.agron.iastate.edu/api/1/nwstext/202506042035-KOKX-CDUS41-CLINYC) | June 4, partial day | 83 |
| June 4 23:28 | [CF6NYC](https://mesonet.agron.iastate.edu/api/1/nwstext/202506042328-KOKX-CXUS51-CF6NYC) | June 1, 2 and 3 | 66, **71**, 79 respectively |

We also checked CLINYC through June 9 for a delayed June 2 summary.
An archive gap alone cannot prove that no report was issued. NWS Mount
Holly [assumed backup duties](https://mesonet.agron.iastate.edu/api/1/nwstext/202506021239-KVUY-NOUS71-ADMERH)
during a New York office system upgrade on June 2. New York
[reported resuming normal operations](https://mesonet.agron.iastate.edu/api/1/nwstext/202506042143-KVUY-NOUS71-ADMERH)
on June 4. The notices do not explain the missing daily report.

### KNYC observations for June 2

The [24 hourly METARs](data/nyc-2025/knyc-hourly-2025-06-02.csv) from
[NOAA Global Hourly](https://noaa-global-hourly-pds.s3.amazonaws.com/2025/72505394728.csv)
cover the Central Park climate day starting June 2 at 05:00 UTC and
ending just before June 3 at 05:00 UTC. The highest hourly reading was
21.1°C (70°F) at 19:51 and 20:51 UTC. The station recorded the daily
high between hourly readings.

| METAR time (UTC) | Period | Maximum group | Maximum °C | Rounded °F |
|---|---|---|---:|---:|
| June 2 05:51 | 6 hours, overlaps June 1 | `10178` | 17.8 | 64 |
| June 2 11:51 | 6 hours | `10144` | 14.4 | 58 |
| June 2 17:51 | 6 hours | `10211` | 21.1 | 70 |
| June 2 23:51 | 6 hours | `10217` | **21.7** | **71** |
| June 3 04:51 | 24 hours | `402170117` | **21.7** | **71** |

[Five-minute KNYC observations](https://www.ncei.noaa.gov/data/automated-surface-observing-system-five-minute/access/2025/06/asos-5min-KNYC-202506.dat)
also [recorded 21.7°C](data/nyc-2025/knyc-5min-peaks-2025-06-02.txt)
at 19:35, 20:20 and 20:40 UTC. That converts to 71.06°F.

The [NWS regional temperature table](https://mesonet.agron.iastate.edu/api/1/nwstext/202506031325-KOKX-ASUS61-RTPOKX)
on June 3 listed 71°F for Central Park under yesterday’s highs. The
archive time (13:25 UTC) and bulletin header (13:27 UTC) both precede
settlement by more than 90 minutes.
That preliminary table corroborates the observations but cannot fill the
gap in the market’s specified daily report.

## Daily CLI and settlement check · verified December 16, 2026

The [NWS OpenAPI specification](https://api.weather.gov/openapi.json)
documents two JSON-LD operations. The [NWS API guide](https://www.weather.gov/documentation/services-web-api)
describes the identifying User-Agent. A [read-only verification run](https://github.com/Rushi1000/Settlement-auditor/actions/runs/49898534872)
checked the schema and both locations.

- `products_type_location` lists [NYC](https://api.weather.gov/products/types/CLI/locations/NYC)
  and [MDW](https://api.weather.gov/products/types/CLI/locations/MDW) products.
  `TextProductCollection.@graph` contains metadata including `id`, `productCode`,
  `issuingOffice` and `issuanceTime`. Each list returned 14 products that day.
- `product` at `GET /products/{productId}` returns `TextProduct.productText`.
  Check the CLI identifier, the date in `CLIMATE SUMMARY FOR` and the
  observed `MAXIMUM` in the `TEMPERATURE (F)` section for `YESTERDAY`.
  The [Central Park report](https://api.weather.gov/products/0d035927-0b43-4fe6-bafe-4b9fb9234b6d)
  issued December 16 at 07:11 UTC covered December 15 and gave 65°F.
  The [Midway report](https://api.weather.gov/products/c115ef5a-ea2a-4b06-a6d6-b6741990a01f)
  issued at 06:35 UTC gave 33°F for the same day. The API serves recent
  products. [Recorded excerpts](../tests/fixtures/daily_cli.json) preserve these examples.

[Kalshi Get Markets](https://docs.kalshi.com/api-reference/market/get-markets)
returns the whole event in one response when `event_ticker` is the only
filter. The [New York](https://external-api.kalshi.com/trade-api/v2/markets?event_ticker=KXHIGHNY-26DEC15)
and [Chicago](https://external-api.kalshi.com/trade-api/v2/markets?event_ticker=KXHIGHCHI-26DEC15)
events each returned six finalized markets. Their numeric `expiration_value`
fields agreed with the respective CLI highs. The `result` field identifies
the Yes winner. The rules on both events name The Weather Company.

### How to read the flags

The check uses standard-time days year-round, starting at 05:00 UTC for
KNYC and 06:00 UTC for KMDW. The next midnight is excluded. The reporting
deadline follows the local wall clock, including daylight saving time.

| Kind | Trigger | Meaning of `delta_f` |
|---|---|---|
| `missing_report` | No matching full-day CLI issued by 09:00 local the next morning | NULL |
| `wrong_day_report` | A full-day CLI issued in the following climate day names a different date | NULL |
| `report_vs_obs` | Absolute difference of at least 2°F | CLI minus hourly maximum |
| `settlement_mismatch` | Absolute difference of at least 1°F from either available NWS value | Settlement minus the reference in `detail.delta_basis` |

A misdated report can trigger both report flags. A late report can supply
a maximum while the missed deadline remains flagged. The latest matching
full-day issuance supplies the value. `MM` means the value is unavailable.
Request or parsing failures are logged and retried. Only successful lists
can establish a missing report.

One settlement flag records both comparisons. The CLI takes priority for
`delta_f` when both exceed the threshold. `detail.delta_f_by_reference`
keeps each available difference. `bracket_changed` follows `delta_basis`,
and `bracket_changed_by_reference` gives each outcome, with null for an
unknown result. Only the bracket check rounds hourly highs to whole °F,
with halves rounded away from zero. A difference from NWS alone does
not establish a settlement error. `settlement_source` is NWS CLI through
August 13, 2026 and The Weather Company from August 14.

In the June 2 replay, the first check flags the missing report. Once the
market settles at 66°F the hourly maximum of 69.98°F produces a second
flag with `delta_f = -3.98` and an unchanged winner. The 71.06°F six-hour
maximum above is separate from the hourly readings stored by the observer.
