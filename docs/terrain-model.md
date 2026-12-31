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
| 2 | First the quick check (below). Then it runs both versions on the full square with few start cells, with no comparison, and works out what the full square needs. At the end it tries the speed check | When one of them fails, or the full square needs more than 5 hours, or 8 GiB of memory |
| 3 | First the speed check. Then the check on the full square | When its machine is too slow, or after 315 minutes |

Stage 3 needs `stage_2_run`: the number of a run of stage 2 that a person has
read. That run must have passed, with the same files. A run that breaks, or that
reaches a limit, is no pass and no fail.

**A "no" of stage 2 is an answer.** Nobody starts it again and again until a fast machine
turns up: a person reads it and decides what changes. A stop by the speed check of stage 3
is different. No map exists then, so nobody can choose between two maps, and stage 3 may
start again on another machine. Each try stays in the list of runs, with its counts and
the model of its processor.

**The quick check** takes some minutes. It looks if the two elevation sources
and the public map answer. It does not ask the service of the tree canopy: when that one
fails, it shows in the sample. Then both versions run from start to end on a made-up hill (`made_up.py`), with their own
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
- The flow of v2.0 can leave out the start zones at the east edge. Then it has fewer
  parts than expected (`parts`, `parts_expected`). That is a fault.
- The flow of v3.0 must run for each flow tile and scenario (18 runs in the full square),
  and work through each chunk that its start cells need (`all_chunks`).
- In both programs a start cell is the first cell of its own path, so the flow leaves a
  count in it. After each flow, `run.py` looks at every start cell. One without a count is a
  fault (`every_start_cell`).
- Other packages, other commits, or other inputs than the ones that stage 2 had are a
  fault. `INPUTS` in `run.py` has the SHA-256 of the two elevation files and of the tree canopy
  in the square.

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

The check stops when the log does not say 4 processes, or when the sample has a flow tile
with less than 200 start cells. For the full square, `least_release_cells` shows it.
More processes need more memory. The measured peak is the sum of all processes, so it has
the four too, and the limits stay.

### The minutes of the full square

`sample.py` runs both programs on the real inputs of the full square, with all their parts,
but it lets them calculate only a few start cells of each part (`flow_sample.py`). The flow of
the start cells needs most of the time. All else runs as in stage 3: the same grids,
start zones, parts, arrays, merging and files. `trial.py` makes the forecast:

| Part | In the forecast | Why |
| --- | --- | --- |
| Start cells | The high end of the 95% range of the sample | A path can be 100 times as long as another one, so the mean of a sample can be too low |
| All else that ran | 2 times its minutes | It ran as in stage 3, but only once, so it has no range. Our own number |
| Classes of version 2.0 | The higher of 2 times its minutes, and 100,000 patches or the number in the sample | It goes over the whole grid for each patch of its map, and few start cells give another map. 100,000 is one patch for 20 cells of the grid. Our own number |
| The machine | 1.25 times the sum | Below |

- **The sample:** 500 start cells in each of the 16 parts of version 2.0, and 4 in each
  chunk of the 18 flow runs of version 3.0. The seed is 20261231, the day of this rule. It
  was written down before the run, and it is not the one of the first measurements.
- **The range:** each part is a group of its own. Its mean stands for all its start cells,
  and the spread in the part gives its error. The errors of all parts add up as squares,
  and the high end is the sum plus 1.96 errors. With made-up times that are more uneven
  than the real ones, the true sum was above the high end in fewer than 7 of 100 tries.
  With a range of more than 10%, the sample is too small, and that is a fault.
- **4 processes:** the parts go to the processes in the way of the programs. One process
  can still work when the others have nothing left.
- **It is a gate.** Fewer than 5,000 start cells, a missing run, part or time, another
  number of chunks, 0 start cells, or a memory that nobody measured is a fault and no pass.

**The machine.** GitHub gives each run another machine of the same kind. The same tests
with the same files took 47 and 87 seconds on two of them. A flat factor for that must be
large, and it is still a guess: 1.5 on these high values would probably refuse a square
that fits. So stage 3 first times its own machine (the speed check). It takes every fifth
start cell of the sample of version 2.0, the same ones as stage 2, for about a minute. The
forecast then changes with their time. When it is above 5 hours, stage 3 stops before the
map. The 1.25 stays on top, for what changes during the run. Stage 2 tries the speed
check on its own machine, where both times must agree.

**The sample never gets into a map.** With few start cells, the map would be far too easy.
So the sample is in files of its own. `run.py`, which makes the map, does not know them, and
it proves each start cell (above). What the programs make of the sample is no map: nobody
reads it, nothing is compared, and it is deleted.

**The memory.** The parent process of version 3.0 keeps the arrays of all chunks of a flow
tile until the tile is done. So the sample has all chunks of all tiles, and few start
cells in each. The highest memory of all processes together, times 1.1, must be below the
8 GiB that stage 3 may use for a pass. It cannot show three things: a start cell with a
longer path than all in the sample, the pages of the arrays that only more start cells
fill (for version 2.0 at most about 0.5 GiB in 4 processes), and one array for each start
cell that version 3.0 keeps until its chunk ends (AvaFrame `flowCore.py` 509, 677). The
last one is about 1 MiB for each of up to 71 start cells in 4 processes: 0.3 GiB.

#### This rule came after the first measurements

An earlier rule ran both versions on a tile of 2 km and multiplied the result. On
2026-12-31, two jobs on the same kind of machine timed some start cells, chosen by chance:

| | Tile of 2 km | Full square |
| --- | --- | --- |
| v2.0: start cells | 142,353 | 309,869 |
| v2.0: start cells that were timed | 2,459 | 5,156 |
| v2.0: seconds for one, and the standard error | 0.189 (0.006) | 0.127 (0.003) |
| v2.0: minutes of the flow | 112 to 117 | 164 to 170 |
| v3.0: minutes with 4 processes, from some chunks | about 14 | about 15 to 20 |

- The old rule could not pass. Version 2.0 needs about 115 minutes on the tile, and the
  rule counted that 9.9 times. The start cells say 1.5 times: the tile lies on the ground
  with the most start cells and the longest paths.
- **So we knew that the new rule would point to a yes, about 3 hours and 15 minutes, when
  we wrote it.** That is why it uses high values, its numbers were fixed before its first
  run, and nobody lowers them after a run.
- It is better for one reason: it measures the ground that the old rule guessed. The old
  one knew nothing outside its tile, and counted all of it twice.
- The limits did not change: 5 hours, 8 GiB for a pass, 95% of the cells.

#### The first run of this rule: no pass

On 2026-12-31 the new stage 2 ran in a test job on the same kind of machine. No constant
changed because of it.

| | Version 3.0 | Version 2.0 |
| --- | --- | --- |
| Start cells that were timed, of all | 16,216 of 222,227, in all 18 runs | 8,000 of 309,869, in all 16 parts |
| Minutes of all start cells, the high end | 50.8 | 151.8 |
| All else, counted twice | 5.1 | 5.3 |
| Classes, for 100,000 patches (the sample had 9,929) | | 10.6 |

- **Time: 280 minutes** with the factor of 1.25, below the limit of 300. The speed check on
  the same machine gave 1.001 times the seconds.
- **Memory: far above the limit.** The check counted 31,753 MiB for version 3.0. It adds
  up the processes, and a page that 5 of them share counts 5 times. The real use was
  about 13,000 MiB. That is above 8 GiB too, and near the hard limit of the container.
- The 50.8 minutes are too high. At the end of each chunk, version 3.0 cleans up its
  memory once, and the sample counts that with its last start cell. Without it, the start
  cells need about 14 minutes. This fault is on the careful side.

Then the same sample of version 3.0 ran in other ways. "Returned" means that freed memory
goes back at once (`MALLOC_MMAP_THRESHOLD_`):

| Processes | Chunks for a tile, at most | Freed memory | As the check counts, MiB | Real, MiB | Minutes of the start cells |
| --- | --- | --- | --- | --- | --- |
| 4 | 500 | kept | 31,536 | 13,087 | 14 |
| 2 | 500 | kept | 17,525 | 11,398 | 17 |
| 4 | 500 | returned | 13,439 | 8,991 | 13 |
| 2 | 500 | returned | 11,013 | 8,758 | 17 |
| 1 | 500 | returned | 11,303 | 10,146 | 31 |
| 4 | 200 | returned | 6,181 | 4,018 | 18 |

Fewer processes do not help enough: the parent process alone keeps the results of 500
chunks, about 7,000 MiB. Fewer chunks help. 500 is a number of the flow program for the
memory of a computer (`maxChunks` in `com4FlowPyCfg.ini`), not one of the terrain model. On the
made-up hill, 4 chunks in place of 11 gave the same class in each cell, and other
rounding in the sums (at most 0.000001 in `routFluxSum`). Nobody has tried that on real
ground. **None of this is in the check yet, so stage 2 stops at the memory.**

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

In the check, the public map would show this one. Without it, nobody would see it, and
it can make a map too easy. So it must be solved first:

- **Patches with the numbers 256, 512 and so on.** The classes of version 2.0 number the
  patches of the map, and the numbers go to `fillnodata` of rasterio 1.4.3 as a mask
  (v2.0 `AutoATES_classifier.py` 324-341). That mask has 8 bits, so each 256th number
  becomes 0. The patch then counts as a hole and gets the class of the ground around it.
  Read in the code, not tried.
