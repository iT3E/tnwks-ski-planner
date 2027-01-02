# Map data of the resorts

A resort with files here gets its 3D map on the page. The image build reads
these files (`ski_planner/web/mountains.py`), and the browser gets the result from
our own server.

| File | What | Made by | License |
| --- | --- | --- | --- |
| `<resort>.osm.json` | Runs and lifts, a dated copy | `tools/osm_snapshot.py` | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| `<resort>.trees.bin`, `.trees.json` | Tree cover, 4 steps for each cell of 5 m (6.25 m on the largest map) | `tools/tree_cover.py` | Public domain |

The runs and lifts are © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
Each `.osm.json` file is a database under the Open Database License. The license
of the code in this repository does not cover it. The page shows the credit.

The tree cover comes from the aerial photos of the USDA (National Agriculture
Imagery Program), a work of the US government. The credit is "USDA NAIP".

The files here are of the first rules of the tool. They can show a lake or a cliff in the shade as forest. Make
them again with the rules of today ([spot-ground.md](../docs/spot-ground.md#the-trees-and-when-there-are-none))
before you trust them there. That alone takes no trees off level water: the map build does not have that rule
yet, only the command for one place.

## What a map copy leaves out

Each file has the list `left_out` with the ID, the name and the reason: lines for
ski tours and hikes, connections, lifts that are not in use, lines with no
difficulty, and each line that the map or its name calls backcountry.

`IN_BOUNDS` in `tools/osm_snapshot.py` is a short list of exceptions by OSM ID,
with the reason: runs that the map marks only with the grooming "backcountry",
and that the resort's own trail map names as a run, with a run line or a
difficulty mark. A name that stands on the trail map only as an area, or as a run
that is "non-designated", is no reason, and a list of another site is none. The
lines are those of OpenStreetMap, and nothing is copied from the trail maps.

## The maps

"Left out" counts the lines that the map marks as backcountry. The page says the
number under the map.

| Resort | Runs | Lifts | Left out | Map of | Photos of |
| --- | --- | --- | --- | --- | --- |
| 49 Degrees North | 84 | 7 | 4 | 2026-12-31 | 2023 |
| Anthony Lakes | 23 | 3 | 0 | 2026-12-31 | 2024 |
| Bluewood | 38 | 4 | 5 | 2026-12-31 | 2023 and 2024 |
| Crystal Mountain | 142 | 11 | 9 | 2026-12-31 | 2023 |
| Hoodoo | 50 | 6 | 0 | 2026-12-31 | 2024 |
| Loup Loup | 19 | 3 | 0 | 2026-12-31 | 2023 |
| Mission Ridge | 69 | 7 | 0 | 2026-12-31 | 2023 |
| Mt. Baker | 56 | 10 | 16 | 2026-12-31 | 2023 |
| Mt. Hood Skibowl | 73 | 9 | 0 | 2026-12-31 | 2024 |
| Mt. Spokane | 65 | 8 | 5 | 2026-12-31 | 2023 |
| Stevens Pass | 90 | 14 | 27 | 2026-12-31 | 2023 |
| Summit at Snoqualmie | 139 | 26 | 66 | 2026-12-31 | 2023 |
| Timberline | 60 | 11 | 0 | 2026-12-31 | 2024 |
| White Pass | 55 | 8 | 18 | 2026-12-31 | 2023 |
| Willamette Pass | 31 | 6 | 4 | 2026-12-31 | 2024 |

A resort without files here has no map yet, and the page says so.

## Crystal Mountain

Copied on 2026-12-31. The map has 151 ways of the type downhill, 9 chairlifts, 1
gondola and 1 moving carpet in the box. The page shows 142 runs, 8 of them open
bowls. Four of the runs are exceptions: Bear Pits, I-5, Niagaras and Snorting Elk Bowl. The photos are of August 2023.
