# The pages and their server

`serve` is a small server of plain Python. It reads `results.json`, asks our
router for the drives, and lets `rules.py` make the call. It writes no file.

| Route | Answer |
| --- | --- |
| `GET /healthz` | 200 when the server runs, also with no results |
| `GET /` | The page, one app with an address for each level |
| `GET /api/results` | [results.json](results-json.md), plus `snow_by_elevation` for each resort and day |
| `POST /api/call` | The call for `{"date": "2027-01-05", "starts": [{"lat": 47.04, "lon": -122.9, "limit_min": 240}]}` |
| `GET /vendor/...`, `GET /tiles/z/x/y.png` | The map library, the fonts and the elevation tiles |

## The call

One to six starts, each in Washington or Oregon, with a limit of 15 to 600
minutes. The answer has:

| Field | Meaning |
| --- | --- |
| `pick`, `reason` | The resort, or `null` with the reason: `no_new_snow`, `no_resort_in_limits` (then `nearest`), `no_open_resort`, `drives_not_known`, `no_forecast`, `forecasts_too_old` |
| `confidence`, `confidence_before_steps`, `confidence_steps` | The level, the level from the votes alone, and each step down |
| `backers` | The centers that back the pick |
| `runner_up` | The answer of the same rule when the pick is closed |
| `drives[]` | For each start the state of each resort. Only the first start gets minutes (design, section 4.1.4) |
| `ranking[]` | Each resort in the order of the rule |
| `flips` | The same rule again, with less snow at the pick, or with another limit for the first start |

## Old forecasts

When `run_at` is older than 12 hours, the page says so at the top. When it is
older than 24 hours there is no pick and no list, only "The forecasts are too
old", and the server does not ask the router.

## Privacy

The starts are in the storage of the browser. The page sends them for one
answer, and the server keeps them in memory for that request only. The access
log has the method, the route, the status and the time. A test looks for the
starts in the logs, in each answer and in each file. A point on the map is
rounded to about 1 km before it leaves the phone.

## The map data

`python3 -m ski_planner.web.assets FOLDER` fetches it in the image build. The
browser calls no third party, and the content policy of the page forbids it.

| Part | Source | License |
| --- | --- | --- |
| MapLibre GL JS 6.23.1 | npm, with the checksum of the registry | BSD 3-Clause |
| Barlow Condensed, Atkinson Hyperlegible Next | npm (Fontsource), with checksums | SIL Open Font License 1.1 |
| Elevation tiles | [Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) on AWS Open Data | Open data, with the [credits](https://github.com/tilezen/joerd/blob/master/docs/attribution.md) that the page shows |

There are TILE_COUNT tiles, TILE_SIZE in total: Washington and Oregon to zoom 8, and 4 to
5 km to each side of a resort at zoom 13. One checksum covers
all tiles. After a change of the register or of the zooms, the command prints
the new one.

## Snow by height

The 3D view colors the land by height. The server takes the median and the
temperature at the middle height, and uses `snow.py` for the share of snow and
for the change with height. It is an estimate. Below a snow share of 0.2 at the
middle height there is no layer.

## Tests

`tests/test_web.py` runs with the unit tests. `tests/page/page_test.py` opens the
pages in Chromium on a phone size and a desk size, in the workflow `page.yaml`,
and keeps the pictures as an artifact.
