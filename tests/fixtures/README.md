These recordings retain only fields used by the collectors.

- [NWS KIXD observation, June 6, 2024](https://github.com/weather-gov/api/discussions/726)
  from the response posted in the NWS API discussion.
- [Open KXHIGHNY markets](https://external-api.kalshi.com/trade-api/v2/markets?series_ticker=KXHIGHNY&status=open)
  retrieved December 15, 2026. All six markets in the response are included.
  The rules_primary fields retain only the original station phrase.
- [Full NY and Chicago rules](https://github.com/Rushi1000/Settlement-auditor/actions/runs/49577450464)
  captured December 15, 2026 from the public markets endpoint. The
  `kalshi_rules.json` records keep both rule strings exactly as returned.
- [NWS CLI verification](https://github.com/Rushi1000/Settlement-auditor/actions/runs/49898534872)
  on December 16, 2026. `daily_cli.json` retains the first four entries
  of each JSON-LD list and the corresponding first product through the
  temperature section for NYC and MDW.
- `daily_markets.json` keeps selected fields for all six contracts in
  each December 15 event, recorded December 16, 2026 via public Get Markets
  for [NYC](https://external-api.kalshi.com/trade-api/v2/markets?event_ticker=KXHIGHNY-26DEC15)
  and [Midway](https://external-api.kalshi.com/trade-api/v2/markets?event_ticker=KXHIGHCHI-26DEC15).
  The [June 2, 2025 Central Park event](https://external-api.kalshi.com/trade-api/v2/historical/markets?event_ticker=KXHIGHNY-25JUN02)
  in the same fixture comes from Get Historical Markets. Its rules identify
  Central Park by name. The live check only queries recent markets.
