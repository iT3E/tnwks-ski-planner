# The outside sources

| Source | Host, port 443 | What we read | Terms |
| --- | --- | --- | --- |
| Open-Meteo | `api.open-meteo.com` | Seven models, one request each for all resorts, and the time of each run | Free for non-commercial use, below 10,000 calls a day, with credit (CC BY 4.0). [Terms](https://open-meteo.com/en/terms) |
| USDA SNOTEL | `wcc.sc.egov.usda.gov` | Water in the snow at 14 stations, one request | Public data of the United States. The host has no robots file |

Each request names `tnwks-ski-planner`. The reader waits one second between two
requests to a host, waits 30 seconds for an answer, tries three times at most,
and follows `Retry-After`. It calls no other host, also after a redirect.

## Choices

- **The robots file of Open-Meteo.** On 2026-12-30 the file of the API host said
  `Disallow: /` for each reader. The terms of the same service offer the API for
  our use. A robots file speaks to crawlers of pages, so for this one host the
  terms decide. The setting is `api_hosts` in `ski_planner/__main__.py`.
- **The time of a run.** Open-Meteo has a file with the time of the last run of
  each model. On 2026-12-30 the file of GEM Global was from May, although the
  forecast was new. A file that ends before the forecast does not describe it.
  The time is then the last hour of the forecast minus the length of a run.
- **An old run.** A run older than 24 hours is a missing vote.
- **A day that is not whole.** A model with one missing hour in the 24 hours
  gives no vote for that day.
- **Station values.** We use the gain of water in the snow, and never the depth.
  A depth sensor can jump. A loss counts as no new snow.
- **Points and heights** of the resorts come from Wikipedia and Wikidata, read
  on 2026-12-30. They match the distances to the stations in the research.
