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
| 4 | Version 3.0 against itself, with other inputs ([its own part](#stage-4-version-30-against-itself)). It does not read the public map | By itself before 300 minutes, and at 8 GiB of memory |
| 5 | Not built yet: the rule for "Slope above" against our own runs ([its own part](#stage-5-the-rule-for-slope-above)) | At once, with "not on main yet" |

Stage 3 needs `stage_2_run`: the long number at the end of the run's address, of a
stage 2 that a person has read. The short number after the # and the whole address are
refused. That run must have passed, with the same files. A run that breaks, or that
reaches a limit, is no pass and no fail.

**Merge nothing that touches `tools/terrain_model` or
`.github/workflows/terrain-check.yaml` between the start of stage 2 and the end of
stage 3**, also no update of a pinned action. Stage 3 takes a stage 2 with the same files
only, so after such a merge the long stage 2 must run again. It holds until the end of
stage 3, because a stage 3 that stops starts again with the same stage 2.

Stage 3 downloads the counts of stage 2. So stage 2 first tries this way with the smallest
`.jpg` or `.json` file that the repository keeps, and prints only its size. When that
fails, it stops before the long part. This is no "no" of stage 2. When no such file is
kept, it says so and goes on: then the first try is in stage 3. A run of stage 1 leaves
such a file.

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
  count in it. After each flow, `run.py` looks for a start cell without a count. One is a
  fault (`every_start_cell`). This finds a flow that calculated only some of its start
  cells. It is no proof for each single one, because the path of another start cell can
  leave a count in it too.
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

### The memory of version 3.0

The flow of version 3.0 cuts the start cells of a tile into chunks, and its parent process
keeps the results of all chunks until the tile is done. With its own number of at most 500
chunks that needs more than 8 GiB. So stage 2 and stage 3 set two things, and stop when
they do not work (`SETTINGS_V3` in `trial.py`):

- **At most 200 chunks for a tile** (`maxChunks` in `com4FlowPyCfg.ini` of AvaFrame).
- **Freed memory goes back at once** (`MALLOC_MMAP_THRESHOLD_`, 65536 bytes).

Both are for the memory of the computer. Neither is a setting of the terrain model, and
both were fixed before anybody compared a result with the public map. The start cells do
not depend on each other, and each one is in exactly one chunk. But the sums of the flow
are added up in another order, so they can differ by rounding, and the classes compare
one of them with fixed limits.

We tried it on the real ground of the full square, with the same quarter of the start cells
(55,406 of 222,227, chosen before the cut) and with 200 and 500 chunks. Of 446,224 cells,
**no class changed**. The numbers of passes, the angles and the lengths were equal in each
cell. Four kinds of sums differed by rounding, all in the extreme scenario, by at most
0.00005% of the value:

| Sum | Cells that differ | Largest difference |
| --- | --- | --- |
| `routFluxSum`, which the classes use | 6,167 | 0.00012 |
| The same as an area | 4,735 | 0.094 |
| `zDeltaSum` | 5,580 | 0.031 |
| `depFluxSum` | 1,061 | 0.000004 |

This is good evidence and no proof: a quarter of the start cells adds up fewer values than
the full run.

A pass of stage 2 is bound to both: they are in its counts, and stage 3 refuses the counts
of a run with others. The speed check runs only version 2.0, which has no such settings.

### The minutes of the full square

`sample.py` runs both programs on the real inputs of the full square, with all their parts,
but it lets them calculate only a few start cells of each part (`flow_sample.py`). The flow of
the start cells needs most of the time. All else runs as in stage 3: the same grids,
start zones, parts, arrays, merging and files. `trial.py` makes the forecast:

| Part | In the forecast | Why |
| --- | --- | --- |
| Start cells | The high end of the 95% range of the sample | A path can be 100 times as long as another one, so the mean of a sample can be too low |
| Clean-up of version 3.0 after each chunk | 2 times its minutes | It runs once for each chunk of the full square, and the sample has all chunks |
| All else that ran | 2 times its minutes | It ran as in stage 3, but only once, so it has no range. Our own number |
| Classes of version 2.0 | The higher of 2 times its minutes, and 100,000 patches or the number in the sample | It goes over the whole grid for each patch of its map, and few start cells give another map. 100,000 is one patch for 20 cells of the grid. Our own number |
| The machine | 1.25 times the sum | Below |

- **The sample:** 500 start cells in each of the 16 parts of version 2.0, and 12 in each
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
it looks for start cells that were left out (above). What the programs make of the sample is no map: nobody
reads it, nothing is compared, and it is deleted.

**The memory.** The parent process of version 3.0 keeps the arrays of all chunks of a flow
tile until the tile is done. So the sample has all chunks of all tiles, and few start
cells in each. Stage 2 checks this sum against the 8 GiB (8,192 MiB) that stage 3 may use for a pass:

- the highest memory of all processes together, times 1.1. A page that some processes
  share counts for each of them, in stage 3 too. So the number is higher than the real use.
- 0.7 GiB (717 MiB) for what the sample cannot show. Version 3.0 keeps one array for each
  start cell until its chunk ends (AvaFrame `flowCore.py` 509, 677). The largest tile has
  35,346 start cells. In 200 chunks that is up to 178 for one, and 4 chunks run at once.
  An array has 500 x 500 cells of 4 bytes, 0.95 MiB: 679 MiB together, or 712 MiB with
  1 MiB for an array. We take the highest of these numbers, and more when a chunk is larger.

It cannot show a start cell with a longer path than all in the sample.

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
- **The 50.8 minutes were a fault of our timer.** At the end of each chunk, version 3.0
  cleans up its memory once (`gc.collect()`). The timer added that to the last of the 4
  start cells of the chunk, and so the forecast counted it about 12 times. Now the time of
  the start cells ends at that call, and the clean-up counts once for each chunk. The
  adding of one array for each start cell comes before the call, and stays with the start
  cells. This repairs a measurement. No margin changed.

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

The minutes in this table are a plain average of all timed start cells. That is wrong for
200 chunks: there, the small chunks with slow start cells (25 ms) count as much as the
large ones with fast start cells (2 ms). With a weight for each chunk, as the forecast
always had, both need the same on one machine: 49.2 core minutes with 200 chunks, and 49.7
with 500. So 200 chunks are not slower.

Fewer processes do not help enough: the parent process alone keeps the results of 500
chunks, about 7,000 MiB. Fewer chunks help, so the check has them now (above).

#### The run with the final code: a pass

On 2027-01-01 the job ran `runner.sh 2`, as the workflow starts it, with 200 chunks,
returned memory, the repaired timer and 12 start cells in each chunk.

| | Version 3.0 | Version 2.0 |
| --- | --- | --- |
| Start cells that were timed, of all | 31,368 of 222,227 | 8,000 of 309,869 |
| Minutes of all start cells, the high end | 13.8 (before: 50.8) | 106.5 (before: 151.8) |
| Clean-up, counted twice | 2.2 | 0 |
| All else, counted twice | 3.1 | 3.3 |
| Classes, for 100,000 patches | | 8.3 |
| Highest memory, MiB | 6,344 | 2,343 |

- **Time: 172 minutes**, 137.2 before the factor of 1.25. The limit is 300.
- **Memory: 7,696 MiB**, 6,344 times 1.1 plus 717. The limit is 8,192.
- **Most of the lower time of version 2.0 is the machine, not the code.** It needed 126.8
  seconds for the same start cells that took 180.8 seconds in the run before, 1.43 times as
  long. So 1.25 alone would not cover two machines, and the speed check is needed. On the
  slower machine the forecast would be about 245 minutes.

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

## The result of stage 3: a fail

The [run of 2027-01-01](https://github.com/iT3E/tnwks-ski-planner/actions/runs/53091316621)
finished, with frozen version 1. Version 2.0 is above 95% and version 3.0 is below it.
Both must pass, so the check has failed.

| | Version 2.0 | Version 3.0 |
| --- | --- | --- |
| Cells | 1,000,000 | 110,889 |
| Equal to the public map | 951,871 (95.19%) | 99,446 (89.68%) |
| Ours is easier | 22,687 (2.27%) | 3,725 (3.36%) |
| Ours is harder | 25,442 (2.54%) | 7,718 (6.96%) |
| Highest memory, MiB | 2,401 | 6,082 |
| Minutes | 143.2 | 20.7 |

The bar stays at 95%, both versions stay, and no value changes because of this result.
Until a check passes, Oregon outside Mt. Hood has no class of this model.

**The likely cause is the 30 m grid. It is not proven.** The author of the public map does
not publish where his grid lines are, or how he brought the elevation onto them. Two grids
of 30 m can be up to half a cell apart, and then a cell covers other ground. On made-up
rough ground, a simple copy of the model changed 7 to 13% of its cells by this alone. That
explains how many cells differ, but not fully why ours is harder twice as often as easier.
No fault was found in the run itself.

## Stage 4: version 3.0 against itself

This part was written before the first run of stage 4.

It runs version 3.0 five times on the same square, in the same way as stage 3. Each run has
another input, and is compared with the first one. The inputs and their sources are in
`tools/terrain_model/self_check.json`:

| Input | What is different from stage 3 |
| --- | --- |
| `input_0` | Nothing. The others are compared with it |
| `input_1` | The grid lines are at whole multiples of 30 m, 10 m further north |
| `input_2` | The grid is moved by half a cell in both directions, the most that is possible |
| `input_3` | As `input_2`, and the elevation is smoothed twice, as version 3.0 does when it gets an outline |
| `input_4` | The tree canopy comes from the file of the Forest Service, not from its image service |

The result has counts only: cells, equal, easier and harder, seen from `input_0`. The cells
are always those of the frozen square. For a moved grid, the class is that of the cell
which holds the center of the frozen cell. For `input_2` and `input_3` that center is the
corner of four cells, and the one to the south-east is read. That is the largest distance
that two grids can have, not a usual one.

Nobody had seen the form of the canopy file when this was written. So the log first says
what it is: its entries, the size of the cells, the projection and the size of the raster.
When it is not the file that we expect, `input_4` fails with that form in the log, and the
other inputs still run. `canopy_without_value` counts the cells for which the file has no
value, with the edge around the square. They count as no trees, so a high number means that
`input_4` says little. `canopy_equal_to_service` counts the cells where the file and the image
service have the same percent, of 446,224 cells with the edge. It is a count only, with no
limit.

When only `input_4` fails, the run is red and says that it did not finish, but the counts of
`input_1` to `input_3` stay valid: they are compared with `input_0` of the same run, and none of
them uses the file. Then `input_4` must run again, and `input_0` with it, because no classes are
kept. The change that repairs it can take the other three out of `self_check.json`, so that two
inputs run and not five.

**What it can say**

- How much version 3.0 changes when only the grid, the smoothing or the source of the
  canopy changes.
- If `input_1` or `input_2` alone changes more than 5% of the cells, two correct runs on
  different grids can miss 95%. **Then an equal grid is a condition for the 95% check.**
  It is no reason for a lower bar.

**What it can not say**

- Which grid or which canopy the public map has, or why stage 3 failed.
- Which input is better, or closer to the public map. It does not read that map.
- Whether the model is right about the ground.

**It chooses no value.** `frozen.json` stays version 1. An input does not become a setting
because of its counts. There is no pass and no fail.

It can not read the public map: in this program its address is removed, each function that
reads it is a fault, and only the sources of the input can be opened. A test holds that.

Before the square, all five inputs run on the made-up hill. There `input_4` is the same as
`input_0`, so each cell must be equal. If not, the stage stops, because a program that does
not repeat itself would make the counts useless.

When a later input breaks, the counts of the finished ones stay, and the run says that it
did not finish. An input starts only when 1.25 times the longest one so far still fits.
The log has the minutes of each. We expect about 2 to 2.5 hours: version 3.0 took 20.7
minutes in stage 3, so five take about 104, and the install, the hill and the canopy file
come on top. Those three are not measured. On a slow machine the five can take about 190.

AW3D30 version 4.1 is not an input. Its maker gives the files to registered users only, and
the open source that we use has version 3.2.

The merge of stage 4 changed files in `tools/terrain_model`, so a stage 2 from before it
does not open stage 3 any more.

## Stage 5: the rule for "Slope above"

Only the form of the workflow has this stage so far. It stops at once and is not green,
until the rule and its count are on `main`.

The rule will warn for a place when ground of 18 degrees or steeper stands above one of its
cells, and the straight line from there down to the cell is 18 degrees or steeper. Before
the rule is used, its warnings are compared with the cells that our own runs of both
versions reach. The public map is not used. One missed cell keeps the rule off. Missing
elevation is never "no slope above": it is not known.

**Start cells need their own count.** In both versions a start cell is the first cell of its
own path, so it is in the rasters of the counts and of the flow. Its travel angle stays 0,
unless the path of another start cell comes down to it. A start cell at the top of a slope
can have no ground above it, so the rule can not warn there. The result will show start
cells and all other reached cells apart. Which of them decides a pass is not chosen yet.

## Before a use without the public map

In the check, the public map would show this one. Without it, nobody would see it, and
it can make a map too easy. So it must be solved first:

- **Patches with the numbers 256, 512 and so on.** The classes of version 2.0 number the
  patches of the map, and the numbers go to `fillnodata` of rasterio 1.4.3 as a mask
  (v2.0 `AutoATES_classifier.py` 324-341). That mask has 8 bits, so each 256th number
  becomes 0. The patch then counts as a hole and gets the class of the ground around it.
  Read in the code, not tried.
