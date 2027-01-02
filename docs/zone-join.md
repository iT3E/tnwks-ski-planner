# The zones and bands that a place touches

`ski_planner/zone_join.py` joins the area of a place with the outlines of the zones of the
avalanche centers and with the elevation. It gives each zone and elevation band that the area
touches.

**It is off.** Only [the table](#the-table) uses it, and nothing fills that table before
[its settings](#who-fills-it) are there. `NEAR` is the 10,000 ft of section 4.1.3 of the Design Doc, and it has no height. The
tests use made-up outlines, areas and heights. No real outline or place is in this repository.

```python
zones = ZoneMap([Zone("sample-center", "Example Zone", parts, Limits(5000, 6000, FEET))])
found = join(Area([Leg(line, each_side_m=200.0)], slopes), zones, ground)
found.touched  # Touched(center, zone, band), or nothing when there is a fault
found.fault    # None, or why it is not known
```

## The input

| Input | Form |
| --- | --- |
| `Leg` | A line of `[longitude, latitude]`, and the width in metres on **each** side of it |
| Slopes | One ring each. The last point can be left out. An area with a slope also needs a leg |
| `Zone` | The center, the name, and the parts as in a GeoJSON MultiPolygon: the outer ring, and then the holes. The last point of a ring is its first one |
| `Limits` | For one zone: below `low` is below treeline, over `high` is above treeline, and between them is near treeline. The unit is required, `FEET` or `METRES`, as the source states it. The module changes it to metres, in one place |
| `Ground` | Heights in metres on a UTM grid (WGS 84), rows from north to south. The terrain tool uses the same kind of grid. It must reach one cell past the area, and it must be larger than the distance of `Near` |
| `Near` | A distance in metres, and a height or none, each over 0. So close to an edge counts as both sides. With no height, all bands of a zone count |

Lists, tuples and arrays of the standard library are good for each list. An input of a wrong kind
gives "not known", with the fault of that input.

## The files

Two readers turn files into this input. Only the code that [fills the table](#who-fills-it) calls
them, so they are off too. They open one file, send no request and need the standard library only.
No real file is in this repository.

### Elevation

`ski_planner/elevation_file.py` reads a GeoTIFF into a `Ground`. The terrain tool has a reader, but it
needs rasterio and numpy, is made for one fixed square, and does not check the unit or the datum.

```python
found = elevation_file.load(path, known_points, Stated(height_unit=METRES), box)
found.ground  # or None
found.fault   # None, or why it is not known
```

The file must say each of these things. For what it does not say, the caller can give the words of
the source in `Stated`. When both speak and do not agree, the file is refused.

| What | Rule | Fault |
| --- | --- | --- |
| Grid | UTM, north half, square cells, not turned. A grid in degrees is refused | `grid_not_known` |
| Unit of the grid | Metres. A cell size in feet can look like one in metres, so a unit that is missing is refused too | `grid_unit_not_known` |
| Datum | WGS 84, or NAD83(2011), which is moved to WGS 84 (EPSG 8970). Only "NAD83" is not enough: the source must say that it is the version of 2011 | `datum_not_known` |
| Corner | The edge or the middle of the first cell | `corner_not_known` |
| Direction of the rows | From the north, or from the south when the file has it in its matrix. Then the rows are turned. A negative size of a cell is refused, because programs do not agree on it | `row_direction_not_known` |
| Unit of the heights | Metres, feet or US survey feet. All that the file says on it must agree. A scale or an offset is refused | `height_unit_not_known` |
| "No data" value | The declared one. A mask is refused | `no_data_value_not_known` |

A cell with the "no data" value has no height, and a place that touches it is "not known". The same is true for a
cell with a height of 0 or less, over 4,400 m, or of 9999 in the unit of the file, declared or not.

**Known points.** A file can say a wrong thing about itself. So the caller gives three or more
points with a known height in metres: `KnownPoint(lon, lat, height_m, datum)`. If one of them misses
by more than `LIMIT_M`, the file is refused (`known_point_missed`).

- **The limit** is 5 m, the constant `LIMIT_M` in the module, and no argument, so no caller can take a
  wider one. With `None` there, each file gives `limit_not_decided`. Read
  [what it shows and what not](#what-the-limit-shows).
- **The datum** of each point is `WGS84` or `NAD83_2011`, as its source says it. A point in NAD83(2011) is
  moved to WGS 84 by the code that moves the grid. Only "NAD83", or another datum, gives
  `known_points_not_usable`. The two are 1 to 2 m apart, and neither the file nor the heights would
  show that.
- **The points must be able to find a fault.** If they fit as well with the rows upside down, with
  feet for metres or metres for feet, or moved by 5 cells to one of the four sides, the answer is
  `known_points_prove_nothing`. A point that leaves the file with such a move shows nothing. The 5
  cells are our own choice, with no source. A shift of fewer cells can stay unseen.
- A point outside the file or beside a hole is refused too.

#### What the limit shows

The 5 m are our own choice, with no source. They were proposed after the misses of run 1, on another
file, and fixed before runs 2 and 3, which tried them on public files of 10 m with public survey marks.
Run 2 stayed open, because a mark stood on a building and not on the ground. So marks on built things
were ruled out before run 3, and that one passed: the largest miss was 1.4 m of the 8 marks that the
reader got, and 3.6 m of all 99 that fit the rule for the marks.

**It finds a wrong or a shifted file**: an other place, an other unit, rows upside down, or a move of 5
cells to one side.

**It does not show:**

- **Steep ground.** No mark of the run that passed was on steep ground. In the run before it, 5 of 7
  marks there missed by more than 5 m. So a good file can be refused when a known point is on steep ground. That
  is the safe side. Do not raise the limit for it, and add no exception.
- **A wrong slope.** All points can fit, and a short steep part can still read too gentle, because one
  cell is 10 m wide.
- **A small shift.** With the marks moved by 1 or 2 cells to the south or to the west, the file that
  passed was still taken.

**A refusal is never a gentler answer.** Each place that needs the file is "not known". It is the same
as a place with no answer at all: it has no zone, no band and no level, and a High of a center stops
the call for all places.

**How to make the file.** Say to the program that changes the grid that the source is EPSG:6318,
which is NAD83(2011) in degrees, and take EPSG:6339 (zone 10) or 6340 (zone 11) as the target. Then it
does not change the datum, and only this reader moves the grid. Do not take EPSG:32610 as the target for a
source in NAD83: the file then says WGS 84 and can be 1 to 2 m off, and nobody sees it.

The reader knows files with no packing, LZW and Deflate, in strips or tiles, with 16, 32 or 64 bits.
Others give `elevation_form_not_known`. A made-up grid of 24 x 24 km with cells of 10 m takes about
5 seconds and 50 MB in blocks of some rows. With all rows in one block it takes more than 300 MB, and
the largest file about 400 MB, so give a job room for that. With a box it reads only the blocks that
the box needs. 25 million cells is the most. A packed block that holds more than its cells is
read up to its last cell and no further.

### Areas

`ski_planner/area_file.py` reads the drawn areas, a JSON file with `schema` 2. The widths there are in
feet (`width_ft`), on each side of the line, and here they become metres. Each of these makes the area
`area_broken`, and nothing is repaired:

- a width with an other name, two names or none, or one that is no number over 0
- a line with one point, or a slope that is no ring or touches itself
- a missing list of lines or slopes, a name that is there two times, or an other version of the
  method

Only that area is broken. The others stay good. An entry of `no_corridor` gives `area_missing`. A file
with an other `schema`, without one of its lists, or with an area that has no ID or the ID of an other
one gives no area at all.

Each record of an area also needs the first three of these, and can have the last one:

```json
{
  "drawn_for": "the fingerprint of the route, 64 hex digits",
  "sources_read": {"https://example.org/a": true, "https://example.org/b": false},
  "not_covered": [{"text": "What the area does not cover.", "way_missing": false}],
  "text_was_cut": false
}
```

- **`not_covered`** has each text on what the area does not cover, with a mark. `way_missing` is
  `true` when it is a way of this route that the area does not have, and `false` when it is anything
  else. **A person must set each mark,** and somebody who does not know the class of the route. No
  code guesses it from the text. A text with no mark, or with an other value, name or field beside
  it, counts as a missing way. So does a record with no list, or with an entry that has no text. An
  empty list says that nothing is missing.
- **`sources_read`** has each source that the list has for this route, by its address, and no other
  one. `true` is for a source that somebody read in full. One that was read in part is `false`. With
  a source too many or too few, with no such field or with a value that is no `true` or `false`, the
  number is not known, and the place is incomplete. So a new source in the list is seen. With no
  source at `true`, nothing that we read can cover the way, and that is a fault of the route too.
- **`drawn_for`** is the fingerprint of the route that the area was drawn for, letter by letter.
  `area_file.fingerprint(place, route)` makes it from what the list says on the way, its goal and the
  ground on it or beside it:
  - of the place: the name, the point and the height
  - of the route: the ID, the name, `trailhead`, `distance`, `gain`, `high_point`, `turn_around`,
    `steepest`, `aspects`, `elevation_bands`, `hazards` and `sources_disagree`
  - of the winter access: `plowed`, `text` and `parking`

  A change of one of them means that somebody must look at the area again. Each route has its own, so
  a change of one route touches no other area. A change of the place touches the areas of all its
  routes. The list has no line of a route, so code can not compare the two shapes.
- These fields do not count: the ID of the place, which the join compares by itself, the center, if
  there is a forecast, the snow station, the sources and how good they are, the season, the time
  when a road is closed, the `area` that groups the places, `good_for`, `climb_measured_ft`,
  `climb_published_ft`, `miles_up` and `terrain_class`. A test fails for a new field of the list until somebody has decided on it.
- **Make the fingerprints from the list as it was when the area was drawn.** One from the list of
  today also says "drawn for this form" where the route changed after the drawing. If the old list
  is not there, a person must look at each route.
- **`text_was_cut`** says that the text that the area was drawn from was cut. It changes no answer. The
  person who sets the marks should know it, because a way can be missing for that reason. With no
  such field, or an other value than `true` or `false`, it is `None`.

The reader carries the texts as they are, also beside a broken area.

## A place with several areas

`ski_planner/place_join.py` joins all areas of each place. It is off too: see [the table](#the-table).

```python
found = join_places(Inputs(places, ..., areas, ..., zones, ..., elevation))
found[0].touches   # Touch(zone, band, centers), or nothing when the place is not known
found[0].faults    # the faults of the place as a whole
found[0].routes    # for each route its fault or None, and its texts with their marks, and text_was_cut
found[0].versions  # what the answer rests on
found[0].sources_not_read  # how many listed sources nobody read in full, or None
found[0].is_incomplete     # only a drawing is missing, and nothing else is wrong
```

It starts from the routes in the list of places, and never from the file of the areas. Each area is
joined alone, all with the same outlines and the same `NEAR`. The place touches all that one of its
areas touches. **It is known only when each of its routes is known and the place has no fault of its
own.** If not, it has no zone and no band at all, and each route still has its own reason.

| Fault of a route | When |
| --- | --- |
| `area_missing` | The file has no area for the route, or says that there is none |
| `area_broken` | The area is broken, or the whole file is |
| `area_of_an_other_place` | The file has the area under an other place |
| `area_not_for_this_form_of_the_route` | The fingerprint in the file is not the one of the route in the list, or there is none |
| `way_of_the_route_missing` | A mark of its texts says so, or not each text has a good mark |
| `sources_not_read_not_known` | The file does not say for each source of the route if somebody read it |
| `no_source_of_the_route_read` | Nobody read a source of the route in full |
| `route_twice_in_the_list` | Two routes of the list have this ID, also in two places. Each of them has the fault |
| `elevation_missing` | There is no elevation for the route |
| all others | The fault of the reader of the elevation, or of the join of this one area |

| Fault of a place | When |
| --- | --- |
| `place_twice_in_the_list` | Two places have this ID |
| `place_without_a_route` | There is no area to ask for |
| `area_not_in_the_list` | The file has a route of this place that the list does not know |
| `area_of_nobody` | The file has an area of a place that is not in the list. Nobody can say if that place has left the list, or if an ID is wrong and a route is lost. So each place has this fault. `areas_of_nobody(...)` gives their number |
| `center_with_no_outline` | One of the centers of `places.AVALANCHE_CENTERS` has no zone in the outlines. Each place has this fault |
| `center_of_the_list_not_touched` | The areas do not touch the center that the list names |
| `center_touched_and_the_list_says_none` | The list says `none`, and the areas touch a zone. The list is wrong |
| `center_touched_and_the_list_says_not_known` | The list says `not_known`, and the areas touch a zone. A person must put the center into the list |
| `two_utm_zones` | The elevation of its routes is in two UTM zones |
| `two_elevation_versions` | The elevation of its routes has two versions. Two parts of one file are good |
| `version_missing` | An input has no version, or one that is no SHA-256 |
| `limits_version_does_not_fit` | It says `no_limits` and a zone has heights of the bands, or it is a SHA-256 and no zone has any |

**A place with incomplete data** (section 4.1.3). `is_incomplete` is true when each fault of the
routes is one of these: `area_missing`, `area_broken`, `way_of_the_route_missing`,
`area_not_for_this_form_of_the_route`, `sources_not_read_not_known` and
`no_source_of_the_route_read`. The place shows "A High may apply here too. We cannot tell.", and it
does not stop the ranks of the other places. **Each other fault keeps the old rule:** a High then
stops the call for all places. So a place is not incomplete when one more thing is wrong: a fault of
the place, the whole file of the areas broken, an area outside the outlines, no elevation, or no
center in the list. Such a fault would stay with a good drawing too.

**The sources that nobody read.** `sources_not_read` counts each source of the place one time, also
when two routes list it. When one route says "read" and the other one "not read", it counts as not
read. A place can be known with a number over 0, and the page then shows "We could not read N of
its sources". With no number the place is incomplete.

**The centers.** The outlines must have a zone of each center in `places.AVALANCHE_CENTERS`, with the
same IDs. The caller can not ask for fewer. Where the zones of two centers lie over each other, the
ground is covered also when one of them is missing, and nothing else shows it. The center that the
list has for a place is compared only when all its routes are known, because before that nobody can
say which centers it touches.

Two centers are no fault. All zones of both count. When they have a zone with the same name, it is
one `Touch` with both centers in the bands that both have there, so that both must have a level.

**The versions.** They are those of each place, and not of a whole file: the SHA-256 of its own areas,
of the entry of its elevation file, and of the outlines. So a new place, or a new route, makes only
that place "not known" until its new answer is there. A change of the outlines is for all places.
An answer also has the version of the heights of the bands, the centers that must have an outline,
the value of `NEAR`, and `RULE`, the version of the rule in the code. It also has the three numbers
of the check with known points: `LIMIT_M`, `SHIFT_CELLS` and `LEAST_POINTS`. When that check gets
stricter, an answer from a file that it would now refuse is old. An answer with other versions
than those of now is old, and nobody may use it. A version is the SHA-256 of what was read, and the
caller makes it. That of the elevation must also cover the known points and what the caller states
about the file, because they change what the reader gives. The heights of the bands have
`limits_version`, also when they come from the same file as the outlines. With no heights it is the
text `no_limits`, and never empty.

`RULE` goes up when one of these can give an other answer for the same input: `place_join.py`,
`zone_join.py`, `area_file.py`, `elevation_file.py`, `elevation_list.py`, `zone_outlines.py`,
`utm.py`, `units.py`, and `BANDS` of `places.py`. A test has the hash of each of them. After a change
it fails, until somebody has decided if `RULE` goes up and has put in the new hash.

## The table

`ski_planner/place_zones.py` keeps the answer for each place in the table `place_zones`, from the
migration `0007_place_zones.sql`. **It is empty while [the settings](#who-fills-it) are not there.**
The limit for the known points of the elevation (`LIMIT_M`) has a number, and that alone turns
nothing on.

| Column | What |
| --- | --- |
| `place_id` | One row for each place of the list |
| `state` | `known`, `incomplete` or `not_known` |
| `touches` | The zone, the band and the centers, when the place is known. Else an empty list |
| `sources_not_read` | The number, or null. A place that is known always has it |
| `faults` | Why it is not known: the faults of the place, and of each route |
| `listed` | A SHA-256 of the place as the list gives it. The climb, `miles_up`, `terrain_class` and `good_for` of a route are not in it, because they change no ground. Each other field of a route is |
| `versions` | What the answer rests on |
| `stored_at` | The time of the write |

- **The write.** The new row of a place takes the position of its old one in one step. It touches no
  row of an other place. The outlines are never stored.
- **The delete.** Each turn of the forecast loop, also with the part off, deletes what nobody may
  keep: all rows when the avalanche part is off or a setting is missing, the row of each place that left
  the list, and each row whose place, areas or elevation file are not those of now. When the list can
  not be read, the rows stay. The backups keep a deleted row for up to 30 days.
- **The read.** The page reads the table together with the copy of the forecast, in one wait. It
  takes a row only for the same form of the place, and only from the same `RULE`, `NEAR`, centers
  and numbers for the elevation as in its own code. An old, odd or missing row is "not known", and a
  High then stops the call for all places.
- **The ground of now.** For each answer the page reads the file of the areas and the list of the
  elevation files again. It uses a row only when both are the same for this place. So it sees a change
  at once, with no restart, and also when the collector does not run. The outlines are too large for
  that: the copy of the forecast has their SHA-256, from the same read as the levels. With no hash
  there, no row counts.

### Who fills it

`ski_planner/zone_caller.py`, in the collector, after each turn of the forecast loop. It looks for
each place whose row does not fit the files and the outlines of now, and runs the join for those
places only. It needs all of these settings. With one of them missing nothing runs: no file is
opened, no process starts and no request goes out.

| Setting | Who | What |
| --- | --- | --- |
| `AVALANCHE_DATA`, `DATABASE_URI` and `PLACES_FILE` | Both | As in [backcountry-page.md](backcountry-page.md) |
| `AREAS_FILE` | Both | The path of the file of [the areas](#areas) |
| `ELEVATION_LIST` | Both | The path of the list of the elevation files. The files are in the same folder. The page reads the list only |
| `AVALANCHE_MAP_ZONES` | Collector | Each zone that the maps must have, as `center/name` with `;` between them. The centers are the IDs of `places.AVALANCHE_CENTERS` |

**The outlines** come from the maps of all centers in `AVALANCHE_CENTERS`, in the same read as the
levels. Each center has its own limit of 8 reads a day. When a map is missing, can not be read, or
does not have exactly the zones of the setting, there are no outlines, and each place is "not known"
until the next good read. It is never "no center". With the same outlines after that, the old rows
count again and no join runs. The outlines are in the memory of the collector only. So after a restart
the join waits for the next read, up to 3 hours.

**One process for each place** (`ski_planner/zone_run.py`), with 900 MiB of memory at most, a low
priority and no address of the database. The weather and the forecast go on beside it. An area of 10 km (6 miles) on a side with cells of
10 m took 24 seconds and 633 MB. **So the container of the collector needs 900 MiB more than it has for
itself.** With less, Kubernetes can end all of the container and not this process alone. After 30
minutes it must end. A place that fails is tried 3 times, one time in each turn, and then one time a
day. It holds up no other place. The log has the number of places and the kind of the fault, and
never an ID or a name.

**The list of the elevation files:**

```json
{"schema": 1, "files": [{
  "file": "tile-1.tif", "sha256": "...", "box": [-150.6, 30.2, -150.2, 30.6],
  "known": [{"lon": -150.5, "lat": 30.3, "height_m": 1200.0, "datum": "WGS84"}],
  "stated": {"height_unit": "m", "datum": "WGS84"}
}]}
```

The numbers are made up, and the place is far out in the ocean. `box` is the west, south, east
and north edge of the good cells in degrees. `known` are the known points, and `stated` is what the
source says and the file does not. All routes of a place use the same file: the first one of the
list that has all of its ground, also the ground that is near.

**A new or a changed place.** No restart and no switch is necessary. Do it in this order:

1. When no elevation file has its ground, put the new file into the folder. After that, put its entry
   **at the end of the list.** At the front, it can become the file of an old place, which then needs
   a new answer.
2. Put the place or the route into the list of the places. **Always the list first and then the
   area.**
3. **For a new place, wait until the page shows it.** The page takes its places from the last read of
   the weather, so this can take about 6 hours. In that time each other place keeps its answer.
4. Put its area into the file of the areas, with the new fingerprint. Without an area the place is
   incomplete.

**When somebody does not wait:** the page reads the file of the areas at once, and its own list does
not have the new place yet. An area of a place that is not in the list makes each place "not known",
and then a High stops the call for all places. It ends by itself at the next read of the weather, or
when somebody takes the area out again.

After step 4 the next turn of the collector finds the area, at most one hour later. Each other place
keeps its answer. Until the new answer is there, this place is "not known", and then the old rule is
there: a High stops the call for all places.

A new route of a place that the page shows needs no wait, because its area belongs to a place that
both lists have. Only this place is "not known", from the next turn of the collector or from the new
area on, until the page has the next read of the weather and the collector has the new answer. The
same holds for an other change of a place in the list.

A place in a new zone needs the name of the zone in `AVALANCHE_ZONES`, or it has no level. That is a
setting, so it needs a restart. The log says how many such zones there are.

**Never write a new elevation file over an old one.** The page and the collector look at the list
only, so the old answer would stay. Give it a new name and change the entry. When somebody must do it
with the same name, turn the avalanche part off before that and on again after it.

**A place that leaves the list.** Its areas leave the file too: first take them out of the file, and
then the place out of the list. No wait is necessary between the two, and each other place keeps its
answer. The page still has the place until the next read of the weather, about 6 hours at most. In
that time it is "not known", and a High stops the call for all places. A wait does not change that.

**In the other order, or with an area that stays,** the file has an area of a place that is not in the
list. That makes each place "not known" from the next turn of the collector on. The reason: with a
wrong ID, a route can be lost in the list, and nobody can see of which place. The log says how many
such areas there are, without an ID. When the last one is gone, each place needs a new answer, one
after the other.

## The rules

- A cell of the grid belongs to the area as soon as the area touches it. So the area can be up to
  one cell larger, and never smaller.
- An area that touches an edge, or is not farther from it than `Near`, belongs to both zones. The
  same holds for the two bands at a limit.
- **All bands of a zone count** while the zone has no published heights, or while `Near` has no
  height, as today. So a High in one band counts for low ground of that zone too. The two rules
  below and the one on the height count only after that.
- A band counts only for the zone where that ground is. High ground in one zone gives no high band
  to the other one.
- The ground between the middles of two cells counts too, as a smooth surface.
- **Ground outside the heights that a center publishes still has a band.** Ground below the lowest
  published height takes the lowest band, and ground above the highest one takes the highest band.
  The answer is never "no band", and it does not say that the ground is outside. The Design Doc does
  not have this rule yet.
- All of the area must be in the outlines, and so must the ground that is near it. One piece
  outside, a hole or a gap between two outlines makes the place "not known". It never says "no
  zone", and it never takes the nearest zone.
- An outline can have long lines. One that is far from the place is cut into pieces of 1 degree, so
  that its bend on the grid does not bring it to the wrong side of the place.
- One fault gives no zone at all, so that nobody takes half a list for the whole one.

| Fault | When |
| --- | --- |
| `near_not_decided` | There is no `Near`, or its distance or its height is no number over 0. No height is no fault |
| `near_wider_than_the_grid` | The distance of `Near` is wider than the whole grid. The place needs a larger grid |
| `outline_broken` | Lines of one part cross or touch, a ring is open, a hole is outside its ring or in another hole, a value is no longitude or latitude, a name is missing, a zone is of a wrong kind, or an outline close to the place goes more than 45 degrees from the middle of the grid. **One broken outline makes the map not known for each place**, because nobody can say where that zone is |
| `area_broken` | A line or a slope of the area has no good form, or there is no leg. With the legs lost, an answer for a slope alone would look complete |
| `ground_broken` | The grid has no form that can be read, it is more than 7 degrees from the middle of its UTM zone, its corner is no place on a UTM grid, or its cells are under 1 m or over 100 m |
| `outside_the_outlines` | All of the area is in no outline, and near to none |
| `partly_outside_the_outlines` | The area touches a zone or is near to one, and a piece of it, or ground near it, is in no outline |
| `elevation_missing` | The area goes past the grid, a cell of the area or one beside it has no height, or a height under -100 m or over 4,400 m |
| `band_limits_missing` | A zone that the area touches has limits with no unit or an unknown one, or wrong ones. No limits at all are no fault: all bands count |

The calculation has a precision of 1 cm. A gap between two outlines that is wider than about 2 cm
always makes the place "not known". A narrower gap can do that too: one of 1 cm did in a trial. That
is no limit for "near".

## What it costs

Measured in the sandbox for one made-up place of 25 square km (10 square miles), with two zones of
4,800 points each. It is needed one time for each place and map, and never for a page. The
distances are there to show the cost only. None of them is a proposal for "near".

| Grid, 24 x 24 km | Cells of the area | Distance of `Near` | Time | Memory without the grid |
| --- | --- | --- | --- | --- |
| 10 m | 254,000 | almost 0 | 2.4 seconds | 103 MB |
| 10 m | 254,000 | 3 km | 8 seconds | 335 MB |
| 30 m | 28,800 | almost 0 | 0.3 seconds | 12 MB |
| 30 m | 28,800 | 3 km | 0.9 seconds | 32 MB |

An area that goes past the grid ends at once, before the first cell.

The check of the outlines takes 0.1 seconds, one time for all places. With 20,000 points for each
zone it takes 0.2 seconds. It needs the standard library only, and no new package.

## Open

1. **The height for "near", and the outer edge.** The Design Doc has the distance from the border of
   two zones, and `NEAR` has it. It has no number for the height, and it does not say how far from the
   outer edge of all zones a place must be. There the code takes the same 10,000 ft, and a place that
   is closer is "not known". Then a High stops the call for all places. `NEAR` is a constant in the
   module and no argument, so no caller can use a value of its own.
2. **The heights of the bands for each zone.** The Design Doc has none, so all bands count. The bands in the list of
   the places are written by hand, and such a list is never proven. The reader of the heights takes
   the unit from the source. `Limits` has two numbers, so it can not hold a gap or an overlap
   between the published ranges. What to do with such ranges is open.
3. **Real outlines.** Nobody has looked at the real maps: if the two other centers give outlines there,
   and if the IDs of `MAPS` in `backcountry/feed.py` are right. The join sees only that a center has no
   zone at all, so `AVALANCHE_MAP_ZONES` must name each zone of the maps. Neighbours whose common border does not fit, also
   by 1 or 2 cm, or a ring that touches itself, would make places "not known". Only the first real
   outlines can show if that happens.
4. **The elevation** of each place. The reader was tried on public files, but on none that the places need.
   - There are no known points for the places yet.
   - [The limit](#what-the-limit-shows) says nothing about steep ground, a wrong slope or a small shift.
   - The points do not find all faults. On flat ground they do not see a shift of half a cell,
     and a shift of fewer than 5 cells is not tested. And
     a hole that is filled with a height that can be real is not seen at all.
   - The common elevation of 10 m is a grid in degrees. A person must first change it to UTM.
   - WGS 84 and NAD83(2011) move against each other by about 2 cm a year. The change is the one
     of 2010, so it is some tenths of a metre off now.
5. **The levels of the other centers.** The maps of all centers are read for the outlines. The levels
   come from one center only, so a place that touches a zone of an other one has no level.
6. **What the Design Doc does not say** for a place with several areas: two UTM zones, two versions
   of the elevation, an ID that is there two times, and a place with no route. Each is "not known"
   here. One grid for all routes of a place closes the first two.
7. **The marks and the fingerprints.** A person must set each mark, and the final file needs the
   fingerprints. Before that, no place is known. After it, each change of the fields in the fingerprint
   costs this work again. No page shows the texts.
8. **A proof that no center publishes a forecast.** The hook may use one only for a place whose only
   faults are `outside_the_outlines`. `partly_outside_the_outlines` is no such place.
