# The ground of a real place for the 3D view

`ski_planner/spot_ground.py` makes the files that the 3D view of a backcountry place reads
([web.md](web.md#the-3d-view-of-a-spot)): the heights, the trees where somebody made them, and the lines
of its routes. It makes them **before** somebody opens the page, and never in a request.

**The view is a picture of the ground. It is no avalanche rating.** Nothing from here goes into a
terrain class, a caution or a rank. A test holds that no rule reads these files and that this command
reads no rule.

**Nothing calls it yet.** It is a command for a person or a job, and no setting turns it on. The page
shows no real place today: the server has no address for these files, and no answer names one.

```sh
python3 -m ski_planner.spot_ground --places places.json --elevation elevation.json \
  --sources sources.json --trees trees --out land PLACE-ID
```

All paths come from outside. The command asks no other host and needs the standard library only. It
can take more than one ID. The files show where the places of a private list are, so keep the inputs and
the folder out of this repository, out of the image and out of pull requests.

## The input

| Input | Form |
| --- | --- |
| `--places` | The list of [places.md](places.md). Only the entry with the ID is read in full, so a fault in an other entry does not count |
| `--elevation` | The list of the elevation files of [zone-join.md](zone-join.md#who-fills-it), with the SHA-256 and the known points of each file. The first file that has all of the land counts |
| `--sources` | Where each elevation file comes from, by its SHA-256. The form is below |
| `--trees` | Can be left out. A folder with `ID.trees.json` and `ID.trees.bin` from `tools/tree_cover.py ID --places LIST --out FOLDER` |
| `--out` | The folder that the page reads. All places go into the same one |

```json
{"schema": 1, "files": {"SHA-256 of the file": {
  "title": "USGS 3DEP, 1/3 arc-second", "url": "https://example.org/", "date": "2026-05-01"
}}}
```

**No source, no files.** A source needs a title, an address with `https://` and a date. The page shows the
title and the address under the view. The date is the one of the elevation file, and not of the run.

**How to make an elevation file.** The source is the 10 m model of the USGS, in EPSG:6318. The target is
EPSG:6339 (zone 10) or EPSG:6340 (zone 11). Never take EPSG:32610:
[zone-join.md](zone-join.md) says why.

```sh
gdalwarp -s_srs EPSG:6318 -t_srs EPSG:6339 -tr 10 10 -tap -r bilinear \
  -co COMPRESS=DEFLATE -co TILED=YES SOURCE.tif tile-1.tif
```

**Take the 10 m model itself.** A file with larger cells is refused. But the command can not see it when
somebody made cells of 10 m out of a file with 30 m: such a file looks right, and its cliffs and gullies are
gone.

**The line of a route** is the field `line` of the route in the list of places:

```json
{"line": {"up": [[-124.90, 44.00], [-124.89, 44.01]], "down": null, "sketch": true}}
```

The line is made up, and its points are in the open sea.

- `up` goes from the start to the end, and `down` from the end to the start. Each point is longitude and
  latitude. `down` can be left out: then nobody knows the way down.
- **A line is a sketch** unless the entry says `"sketch": false`. Say that only for a line that a source
  gives.
- A route without a line gets none, and the other routes keep theirs. A place with no line at all
  still has its ground.
- The line is in no answer of the page, and it makes no drawn area and no zone old.

## The output

`ID.json` and `ID.bin` for each place, and `index.json` with the IDs of all places that have both. The form is
the one of the resort maps. The land is the lines and the point of the place with 1,000 m around
them, 3 km wide at least and 24.8 km at most. A cell has 10, 12.5, 20, 25 or 50 m: the smallest one that
gives no more cells than the largest resort map. The source has cells of 10 m.

- **The same input gives the same bytes.** No file has the time of the run.
- **Each place is alone.** A new entry is made by the same command, with no change of code, of the image
  or of an other place.
- **A place that fails** says why, with its ID and no name or point. The others go on, and the command
  ends with 1. The place then has no files, also none of an older run, so no old picture stays beside a
  new entry. To take a place away, take it out of the list and run the command with its ID.
- **A run that is stopped** leaves no old text beside new heights, and `index.json` names no place
  without its files. Run the command again.
- **A fault in a file that all places need** ends the command with 2, and nothing changes. So does one
  folder for both `--trees` and `--out`.

| Reason | Meaning |
| --- | --- |
| `place_not_in_the_list`, `place_two_times_in_the_list`, `entry_broken`, `id_is_reserved` | The entry can not be used. `index` is no ID for a place, because of `index.json` |
| `land_too_large` | A line goes more than 11.4 km from the middle. Often it is a wrong point |
| `no_elevation_file_for_this_land` | No file has all of the land. Its box can end beside the place |
| `elevation_has_no_source` | The sources have no entry for this file |
| `elevation_is_an_other_file` | The file is not there, or it has an other SHA-256 |
| `known_point_missed` and the others of [zone-join.md](zone-join.md) | The check of the elevation file did not pass |
| `ground_has_a_hole` | One height of the land is missing. Nothing is filled in |
| `ground_too_coarse` | The cells of the file are larger than 10 m. The size stands beside it |
| `ground_too_steep` | The heights jump by thousands of meters from cell to cell. The file is broken there |
| `disk_error` | The files could not be written. The place has none now |
| `disk_error_folder_not_clean` | The old files or `index.json` could not be changed either. Look at the folder, and run the command again |
| `trees_broken`, `trees_of_an_other_land` | Make the trees again. The land changes with the lines |

## Not run yet

The tests use made-up ground only. Nobody has run these yet, so they can be wrong:

- a browser that opens a folder of this command;
- the trees with the rules below. Their tests use made-up photos, and a few lines stand in for numpy;
- the trees of a large place. See the next part.

Take a line out only when it was run.

## What ran, and what was wrong

On 2 January 2027 a job ran all steps for three invented places on real ground: a file of the USGS, the
`gdalwarp` line, `tools/tree_cover.py` with `--places` and this command.

- **The ground was right** for all three. The largest miss at a known point was 1.37 m.
- **The trees were wrong.** The first rules drew three lakes and some cliffs in the shade as forest.
- **The large place**, 9.8 x 8 km, did not finish its trees in the 600 s of the job.

**So use `--trees` for a real place only after a new run with the rules below was looked at.** Until then
leave it out. The ground without trees is a full result: the command ends with 0, and the page draws it.

## The trees, and when there are none

`tools/tree_cover.py` looks for the colors of a conifer. Water, a cliff in the shade and the shade in a
forest have them too. So two rules come after that, and both only take trees away:

| Rule | Where | Why |
| --- | --- | --- |
| A dark spot is forest only where enough crowns stand around it that the sun reaches | `tree_cover.py`, from the photo | In full shade a photo shows no difference between a tree, a rock and water. In a forest some crowns always have sun, also on a north slope. A cliff, a gully and a lake have none |
| Level water has no trees | This command, from the heights | The USGS makes each lake of 0.8 hectares or more exactly flat. No land is that flat |

**Where the photo can not tell, there are no trees.** The line that the command prints says how much of the
land that is, and how much is level water. It can take real trees away: in a forest in deep shade, and up to
one cell of the ground at the shore of a lake. A smaller pond, running water and a lake that the file does not have
as flat are left to the first rule.

The numbers in the rules are ours, with the reason beside each one in the code. They were compared with the
public photos of 2023 in 33 small windows, and not yet with a whole map. All 12 windows with no trees,
on a lake and on a cliff in the shade, had no crown at all. Of 21 windows in a forest on a north slope, 18 had
enough. The other 3 had too few of the 16 pixels that we looked at.

Files of other rules have an other number in `rules`. The command leaves such trees out, says so, and makes
the ground.

**How long it takes.** In that run 95 % of the time of the trees was waiting for the photos, at about 3.4 MB/s.
They have cells of 0.3 m, and the tool read them all for pixels of 1 or 2 m: 738 MB for the small place and
1,452 MB for the middle one. The large one needed about 6 GB, or half an hour. The files hold smaller
copies of themselves, and the tool now reads the one that is just fine enough: a quarter of the pixels for the
first two places, and a sixteenth for the large one. That should be 2 to 3 minutes for the large place. It is
computed and not measured. The tool prints the time of each photo and of the rules.

## What the check of the ground shows, and what not

It is the check of `elevation_file.py`, the same one as for the zones, and no weaker one. It compares the
file with known points, for example survey marks, and permits 5 m.

**It finds** a wrong or a shifted file: an other place, an other unit, rows upside down, or a move of 5
cells to one side.

**It does not show:**

- **Steep ground.** One cell is 10 m wide. A cliff, a cornice, a gully or a short steep part can be
  missing in the picture, or look too gentle. Heights are also drawn 1.4 times as tall, so the eye can
  not read a slope angle.
- **That this place is right.** The known points can be many miles from it.
- **A small shift** of 1 or 2 cells.
- **The lines.** Nobody checks here that a line lies on its trail. A line that is no sketch is as good as
  its source.
- **The trees.** They come from an aerial photo of one summer. They say nothing about today. No tree in the
  picture does not mean that there is none.
- **Snow.** The ground is bare.
