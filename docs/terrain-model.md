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

**The quick check** takes some minutes. It looks if the two elevation sources
and the public map answer. It does not ask the service of the tree canopy: when that one
fails, it shows in the tile. Then both versions run from start to end on a made-up hill (`made_up.py`), with their own
settings and the same way to compare as the full square, but with a made-up public
map. So a fault of a program shows before the long part.
When this check breaks or is cut, the file with the counts stays. It has the mark
`made_up_hill` and says "not finished", also when the check itself went well.

When one version breaks, the other one still runs. The minutes and the memory of both
stay in the result, which says that it is not finished. That is no pass and no fail.
The log names the version and the step, and no value of a map.

Some faults of the two programs are silent. The check looks for them:

- v3.0 goes on when the runout of one of its two scenarios breaks, and makes the
  classes from the other one. We take this as a fault.
- The flow of v2.0 ends as if all was well when it has no result, and goes on with no
  forest when it cannot read it. We take both as a fault.
- A run without a start cell ends as if all was well, with a map that is too easy. Each
  version must have more than 0 (`release_cells`), also on the hill.
- A memory that nobody measured to the end, or a peak of 0, is a fault.
- The flow of v2.0 can leave out the start zones at the east edge. Then `parts` is less
  than `parts_expected` in the result.

### The cores

The flow of version 2.0 starts one process for each core by itself: 4, with up to 16
parts of the start cells (v2.0 `main.py` 547-552). AvaFrame takes only half of the cores
that it sees (`CPUPercent = 50`, `cfgUtils.py` 919-928), so version 3.0 had 2 processes.
`run.py` tells it 8 cores, for this one program only, and it starts 4. No setting of the
model changes, and neither does the result:

- The start cells are cut by the number of chunks alone (AvaFrame `flowCore.py`,
  `split_release`). That number is the start cells divided by 50, and at least the
  number of processes (787-802). So from 200 start cells on, 2 and 4 processes give the
  same chunks.
- Each start cell begins with its own empty list of cells (501-510), and knows nothing
  of another one.
- `pool.map` gives the chunks back in their order, and they are merged in that order.

The check stops when the log does not say 4 processes, or when the trial has a flow tile
with less than 200 start cells. For the full square, `least_release_cells` shows it.
More processes need more memory. The measured peak is the sum of all processes, so it has
the four too, and the limits stay.

### The minutes of the full square

Stage 2 gives two estimates (`trial.py`). They tell if stage 3 can end in time, and say
nothing about the terrain. **The new one alone decides.** The old one is only shown: the
frozen programs disprove it in both directions, too high for version 3.0 and too low
for the classes of version 2.0. The limits did not change. The new estimate was written
after version 3.0 had needed about 19 minutes for the tile. That it decides alone was
fixed **before anybody knew any minutes of version 2.0**.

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
counts 9.9 times, and its classes 54 times. Without `classes_minutes` the
stage is not finished.

When the time limit ends a version, the result says "not finished, more than N minutes".
That is no pass.

### What a sample says

Written after the rules above, and it changes none of them. On 2026-12-31 a job on the
same kind of machine (4 cores) made the real start zones, and then timed some start cells
that were chosen by chance, with all cores busy. It made no classes.

| | Tile of stage 2 | Full square |
| --- | --- | --- |
| v2.0: start cells | 142,353 | 309,869 |
| v2.0: start cells that were timed | 2,459 | 5,156 |
| v2.0: seconds for one, and the standard error | 0.189 (0.006) | 0.127 (0.003) |
| v2.0: minutes of the flow | 112 to 117 | 164 to 170 |
| v2.0: minutes of the start zones | 0.4 | 2 |
| v3.0: minutes with 4 processes, from some chunks | about 14 | about 15 to 20 |

- **The full square may fit:** about 3 hours and 15 minutes for both versions, with a limit
  of 5 hours. Other machines of the same kind can be a quarter slower or faster.
- **Stage 2 cannot pass as it is.** Its tile lies on the ground with the most start cells
  and the longest paths. Version 2.0 needs about 115 minutes there, and the step ends
  after 60. Without that limit, the new estimate would give more than 1,000 minutes: it
  counts 9.9 times the tile, and the sample says 1.5 times.
- 4 processes are not twice as fast as 2 for version 3.0. The flow of the tile needed
  about 10 minutes and not 14, for the longer one of its two scenarios.
- Not measured: the classes of version 2.0 on real ground. Its loop needs less than 1
  minute for 10,000 patches of the full square. Also not measured: the memory of the full
  square, and one of the 18 flow runs of version 3.0.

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

## Before a use without the public map

In the check, the public map would show these two. Without it, nobody would see them, and
both can make a map too easy. So each one must be solved first:

- **Missing parts.** The flow of version 2.0 can end with fewer parts of the start zones
  than expected, such as 13 of 16. Today this is a count for the reader (`parts`). It must
  become a fault.
- **Patches with the numbers 256, 512 and so on.** The classes of version 2.0 number the
  patches of the map, and the numbers go to `fillnodata` of rasterio 1.4.3 as a mask
  (v2.0 `AutoATES_classifier.py` 324-341). That mask has 8 bits, so each 256th number
  becomes 0. The patch then counts as a hole and gets the class of the ground around it.
  Read in the code, not tried.
