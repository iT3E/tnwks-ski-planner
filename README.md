# tnwks-ski-planner

A private page that helps a small group to choose a ski day in Washington and
Oregon. Five weather centers vote, the drive of each person counts, and the
page says how sure the answer is. The design is effort 0024 in tnwks-coe.

## Commands

| Command | What it does |
| --- | --- |
| `poc` | Reads the forecasts and the snow stations, and writes [results.json](docs/results-json.md) |
| `serve` | The pages and the call for the starts of a group. [docs/web.md](docs/web.md) has the routes |

| Variable | Default | Meaning |
| --- | --- | --- |
| `RESULTS_DIR` | `/results` | Folder for `results.json`. User 10001 must be able to write there |
| `INTERVAL_MINUTES` | empty | Empty runs one time. A number, 60 or more, repeats the read |
| `ROUTER_URL` | the router in the cluster | Address of the Valhalla route call, for the server |
| `DEPART_AT` | `06:00` | Local time of the start of a drive, for the server |
| `CONTACT` | empty | Text for the name that each request carries |
| `PORT` | `8080` | Port of the server |
| `ASSETS_DIR` | `/app/assets` | Map library, fonts and elevation tiles, from the image build |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `DATABASE_URI` | empty | Empty stores nothing. An address of PostgreSQL, from a Secret, stores each read, call and score |
| `PLACES_FILE` | empty | Empty is off. Path of a private list of backcountry places. [docs/places.md](docs/places.md) has the form |
| `PLACE_VOTES` | empty | `on` adds the five votes of each place for the cautions to `places.json`. Each other value is off. Update the web service first. [docs/places.md](docs/places.md#the-votes-for-the-cautions) |
| `BACKCOUNTRY_SAMPLE` | empty | `on` shows invented backcountry places on `/next/`, to try the screen on the dev site. Nothing else turns it on. With real data set up as well, the app stops at its start |

The image runs as user 10001 with a read-only file system. It needs no secret
when it stores nothing. [docs/stored-results.md](docs/stored-results.md) has the tables.
[docs/sources.md](docs/sources.md) lists the outside hosts and our choices.
[docs/spot-ground.md](docs/spot-ground.md) has the command that makes the ground of a place for the 3D view.

## The code

| File | Part |
| --- | --- |
| `rules.py`, `snow.py`, `skiday.py` | The rules: pure functions, with no network and no clock |
| `resorts.toml`, `closures.toml` | The register of resorts and stations, and the passes that close in winter |
| `fetch.py`, `open_meteo.py`, `snotel.py`, `reports.py` | The readers of the sources |
| `router.py` | The client of our router |
| `poc.py` | The file for the page |
| `places.py`, `place_weather.py`, `place_page.py` | The backcountry places: the list, their weather, and the drives |
| `commands.py`, `store.py`, `postgres.py`, `migrations/` | The storage and the score |
| `web/` | The server, the pages and the fetch of the map data |

Tests: `python3 -m unittest discover -s tests -t tests`, or `task test` for the
image.

## Workflow

This repo follows the app-repo standard in
[iT3E/app-repo-template](https://github.com/iT3E/app-repo-template), with
CI from [iT3E/github-workflows](https://github.com/iT3E/github-workflows);
`AGENTS.md` has the short version.

- Changes go through PRs, never straight to `main`. Merge only when every
  check is green (`gh-merge-safe.sh <pr> iT3E/tnwks-ski-planner`).
- `task precommit:init` installs the hooks: betterleaks, the privacy
  denylist (staged files, git identity, commit message) and ruff format.
- Each PR adds a Changie fragment (`changie new`) or carries the
  `skip-changelog` label. Merging fragments cuts a release (`vX.Y.Z` tag,
  GitHub Release, image `:X.Y.Z`).
- Renovate keeps dependencies current. Patch, digest and non-0.x minor
  updates merge themselves once CI is green; majors wait for review on the
  Renovate Dashboard issue. Template releases arrive as their own
  `renovate/template` PRs.
