# Verification findings

## api.weather.gov (checked 2026-12-15)
- No API key. A User-Agent header identifying the app is required; requests
  without one get 403. Use: `SettlementAuditor/0.1 (https://github.com/Rushi1000/settlement-auditor)`.
- Rate limit is not published. Throttled requests clear within about 5 s.
  Plan: max 1 request/second, back off on 429/5xx.
- Observations: `/stations/{id}/observations` and `/stations/{id}/observations/latest`.
- Source: https://www.weather.gov/documentation/services-web-api

## What Kalshi daily temperature markets settle on (checked 2026-12-15)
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
