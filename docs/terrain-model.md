# The terrain model

The terrain class comes from two versions of an open model, AutoATES (Design
Doc 0024, sections 4.1.3 and 5.3). For Oregon outside Mt. Hood there is no
public map, so we run both versions. This page is about the first step: a run on
one square of 10 km near Mt. Hood, where a public map exists. **No class of this
model is in the app.**

## Frozen version 1

`tools/terrain_model/frozen.json` holds each version, setting and data file. It
was frozen on 2026-12-31, before any comparison, and has published defaults only.
A change of any value is a new version, and needs a new check.

| Part | Version | License |
| --- | --- | --- |
| AutoATES v2.0 | `3afcb49ae8c8a2385666f6fb4b999c69c82b1e83` | GPL-3.0 |
| AutoATES v3.0 | `5558c16469173cd14725576c1a5a60b7a8e14628` | MIT |
| AvaFrame, for the flow of v3.0 | 1.13 | EUPL |

The job downloads these programs and runs them as they are. This repository has
no copy of them.

| Data | File | Size | License and credit |
| --- | --- | --- | --- |
| Elevation for v2.0: USGS 3DEP, 1/3 arc-second | `n46w122`, 2026-11-09 | 449 MB | Public domain. U.S. Geological Survey |
| Elevation for v3.0: AW3D30, 30 m | `N045W122` | 24 MB | Free of charge, with the credit © JAXA |
| Tree canopy: NLCD 2021, v2025-6 | A cut-out by the image service | Less than 2 MB | No permission or fee, with a citation. USDA Forest Service |
| Public map: NWAC AutoATES maps, v.2026.12 | About 220 map tiles | A few MB | CC BY 4.0, a private author with no link to NWAC |

## The check

Each version is compared alone, cell by cell, in the square. It passes when 95%
of the cells of **both** versions are equal to the public map, and the memory
stays below 8 GiB. The result has counts and a pass or a fail, and no class.

A pixel of the public map with an unknown color counts as not equal.

## How to run it

The workflow `Terrain check` runs it on a machine of GitHub (4 cores, 16 GB).
It starts by hand only, from `main`. It has a token that can only read, no secret,
and no map or class in the log or the files: the only file it keeps has counts.
The programs of others run in a container with a hard limit of 14 GiB, and get no
token. The limit of 8 GiB for a pass stays, so a run can finish and still fail.

| Stage | What it does | It stops |
| --- | --- | --- |
| 1 | Installs the packages and the code | Above 20 minutes or 8 GiB of disk |
| 2 | First the quick check (below). Then it runs both versions on one tile of 2 km, with no comparison, and works out what the full square needs | When the quick check fails, or the full square needs more than 5 hours or 12 GiB |
| 3 | Runs the check on the full square | After 325 minutes |

Stage 3 needs `stage_2_run`: the number of a run of stage 2 that a person has
read. That run must have passed, with the same files. A run that breaks, or that
reaches a limit, is no pass and no fail.

**The quick check** takes some minutes. It looks if each source answers. Then both
versions run from start to end on a made-up hill (`made_up.py`), with their own
settings and the same way to compare as the full square, but with a made-up public
map. So a fault of a program shows before the long part.

When one version breaks, the other one still runs. The minutes and the memory of both
stay in the result, which says that it is not finished. That is no pass and no fail.
The log names the version and the step, and no value of a map.

Some faults of the two programs are silent. The check looks for them:

- v3.0 goes on when the runout of one of its two scenarios breaks, and makes the
  classes from the other one. We take this as a fault.
- The flow of v2.0 ends as if all was well when it has no result, and goes on with no
  forest when it cannot read it. We take both as a fault.
- The flow of v2.0 can leave out the start zones at the east edge. Then `parts` is less
  than `parts_expected` in the result.

### The minutes of the full square

Stage 2 gives two estimates (`trial.py`), and `new_estimate_decides` says which one
counts. They tell if stage 3 can end in time. They say nothing about the terrain. The
limits did not change. The new estimate was written after version 3.0 had needed about
19 minutes for the tile, and **before anybody knew the minutes of version 2.0**.

- **Old:** version 3.0 cuts the full square into 9 flow tiles that overlap, so all their
  cells are 13.4 times those of the trial. For version 2.0, the area is 5.4 times as large.
- **New:** from what the programs do at the frozen versions, as in the table.

| What the code does | Where | In the estimate |
| --- | --- | --- |
| v3.0: a flow tile blanks the start cells at its edges, and the next one starts there. So each start cell runs once, although the tiles overlap | AvaFrame `splitAndMerge.py` 143-162, `com4FlowPy.py` 491-493 | Start cells grow with the area (2.8 times), and not with the 9 tiles |
| v3.0: each start cell makes one array of the size of the tile, and adds it at the end | AvaFrame `flowCore.py` 509, 677, 682-683 | All of its time counts 1.55 times: 500 x 500 cells and not 401 x 401 |
| v3.0: each chunk has its own arrays, and they are merged one by one. A chunk has 50 start cells, with 4 to 500 chunks for a tile | AvaFrame `flowCore.py` 231-257, 295-344, 787-802 | The higher of start cells and chunks |
| v3.0: each tile has its own files and processes | AvaFrame `flowCore.py` 231, 347; `splitAndMerge.py` 213-215 | 1 minute for each more tile and scenario: 16 minutes. Our own number |
| v3.0: start zones and classes go over the grid, or over each zone once | v3.0 `praUtils.py` 151-186, `praSegmentation.py` 251-295, `atesPostProcess.py` 59-79 | They grow with the area. We count them as the flow, which is more |
| v2.0: the flow has one grid and no tiles, and no large array for a start cell | v2.0 `flow_core.py` 300-383 | Grows with the start cells |
| v2.0: the wind shelter goes over each cell | v2.0 `PRA_AutoATES-v2.0.py` 181-185 | Grows with the area |
| v2.0: for each patch of its map it compares the whole grid | v2.0 `AutoATES_classifier.py` 329-332 | Patches times cells. Stage 2 measures this step alone (`classes_minutes`). The old estimate was too low here |

**What the code cannot tell** is the ground outside the trial: it can have more start cells,
or longer paths. The edge of the trial also cuts some paths short. So all ground outside
the trial counts twice (`DENSER`). This is our own number. The old estimate had no such
part for version 2.0.

With this, version 3.0 counts about 7 to 8 times its minutes on the tile, plus 16. With more
than 25,000 start cells in the trial it is more, up to 14 times: the trial has 500 chunks
at most, and the code does not tell how much of the time the merging takes. Version 2.0
counts 9.9 times, and its classes 54 times. Without `classes_minutes` there is no new
estimate, and the old one counts.

When the time limit ends a version, the result says "not finished, more than N minutes".
That is no pass.

## What can lower the match

- The tree canopy is a newer edition of the same year. The author of the public
  map does not name his edition.
- He does not name his start zone settings for v2.0 beyond the cutoff. We use the
  defaults of the program.
- He cut the land into other pieces, so the edges of small areas can differ.
- v3.0 asks for a fast engine of the flow program that AvaFrame 1.13 does not have. So
  the slow one runs. Its authors say that both give the same result.
- His map is on the grid of web maps. We read the pixel at the center of a cell.

A result below 95% is a fail. The settings do not change to reach the bar.
