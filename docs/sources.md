# The outside sources

| Source | Host, port 443 | What we read | Terms |
| --- | --- | --- | --- |
| Open-Meteo | `api.open-meteo.com` | Seven models, one request each for all resorts, and the time of each run | Free for non-commercial use, below 10,000 calls a day, with credit (CC BY 4.0). [Terms](https://open-meteo.com/en/terms) |
| Open-Meteo, for the time | `api.open-meteo.com` | Only with the avalanche part on: one small request an hour for one fixed point. Only the time of the answer counts | As above |
| USDA SNOTEL | `wcc.sc.egov.usda.gov` | Water in the snow at 14 stations, one request | Public data of the United States. The host has no robots file |
| Both, for the backcountry places | the same two hosts | Only with `PLACES_FILE`: seven requests with rounded points, the time of each run, and one request for the stations. [places.md](places.md) has the sum of the calls | As above |
| Mt. Bachelor | `api.mtbachelor.com` | The snow report and the status of the lifts, two requests | [Allowed](resort-terms/mt-bachelor.md) |
| Mt. Spokane | `www.mtspokane.com` | The page with the conditions, one request and the robots file | [Allowed](resort-terms/mt-spokane.md) |

Each request names `tnwks-ski-planner`. The reader waits one second between two
requests to a host, waits 30 seconds for an answer, tries three times at most,
and follows `Retry-After`. It calls no other host, also after a redirect.

## Choices

- **The robots file of Open-Meteo.** On 2026-12-30 the file of the API host said
  `Disallow: /` for each reader. The terms of the same service offer the API for
  our use. A robots file speaks to crawlers of pages, so for this host the
  terms decide. The setting is `API_HOSTS` in `ski_planner/poc.py`.
- **The robots file of Mt. Bachelor.** The host of its feed for agents has none:
  the address leads to the home page of the resort. The resort asks agents to
  use this feed, so `API_HOSTS` holds this host too.
- **The reports.** We read them four times a day at most, also with a shorter
  `INTERVAL_MINUTES`. We keep numbers and times only, and no text. A report that
  we cannot read is missing, and the others go on.
- **Open or closed.** A count of open lifts or trails above zero means open. A
  count of zero never means closed: it can be from before the lifts start, or
  from a day of strong wind. It means that we do not know, the resort stays in
  the call, and the page shows the zero. The table of lifts of Mt. Bachelor
  states no time, so the page says that and does not show the time of the snow
  report.
- **The time of a run.** Open-Meteo has a file with the time of the last run of
  each model. On 2026-12-30 the file of GEM Global was from May, although the
  forecast was new. A file that ends before the forecast does not describe it.
  The time is then the last hour of the forecast minus the length of a run.
- **A short run.** The runs of ECMWF at 06 and 18 UTC end after 144 hours, and
  Open-Meteo gives the later hours from the run before. A run file that is not
  older than 24 hours is right for the hours up to its end. A later day has the
  basis `run_before`, and its time is the time in the file minus 6 hours. The
  horizon and the limit of 24 hours count from that earlier time.
- **An old run.** A run older than 24 hours is a missing vote.
- **A day that is not whole.** A model with one missing hour in the 24 hours
  gives no vote for that day.
- **Station values.** We use the gain of water in the snow, and never the depth.
  A depth sensor can jump. A loss counts as no new snow.
- **Points and heights** of the resorts come from Wikipedia and Wikidata, read
  on 2026-12-30. They match the distances to the stations in the research.
