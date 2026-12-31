# Map data of the resorts

A resort with files here gets its 3D map on the page. The image build reads
these files (`ski_planner/web/mountains.py`), and the browser gets the result from
our own server.

| File | What | Made by | License |
| --- | --- | --- | --- |
| `<resort>.osm.json` | Runs and lifts, a dated copy | `tools/osm_snapshot.py` | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| `<resort>.trees.bin`, `.trees.json` | Tree cover, 4 steps for each cell of 5 m | `tools/tree_cover.py` | Public domain |

The runs and lifts are © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
Each `.osm.json` file is a database under the Open Database License. The license
of the code in this repository does not cover it. The page shows the credit.

The tree cover comes from the aerial photos of the USDA (National Agriculture
Imagery Program), a work of the US government. The credit is "USDA NAIP".

## What a map copy leaves out

Each file has the list `left_out` with the ID, the name and the reason: lines for
ski tours and hikes, connections, lifts that are not in use, lines with no
difficulty, and each line that the map or its name calls backcountry.

`IN_BOUNDS` in `tools/osm_snapshot.py` is a short list of exceptions by OSM ID,
with the reason: runs that the map marks only with the grooming "backcountry",
and that public run lists of the resort name. The lines are those of
OpenStreetMap, and nothing is copied from the run lists.

## Crystal Mountain

Copied on 2026-12-31. The map has 151 ways of the type downhill, 9 chairlifts, 1
gondola and 1 moving carpet in the box. The page shows 141 runs, 8 of them open
bowls. Three of the runs are exceptions: Bear Pits, Niagaras and Snorting Elk Bowl. The photos are of August 2023.
