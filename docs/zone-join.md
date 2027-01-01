# The zones and bands that a place touches

`ski_planner/zone_join.py` joins the area of a place with the outlines of the zones of the
avalanche centers and with the elevation. It gives each zone and elevation band that the area
touches.

**It is off.** No code calls it, and it sends no request. `NEAR` is `None`, because the Design Doc
has no number for it, and without it each answer is "not known". The tests use made-up outlines,
areas and heights. No real outline or place is in this repository.

```python
zones = ZoneMap([Zone("sample-center", "Example Zone", parts, Limits(5000, 6000, FEET))])
found = join(Area([Leg(line, each_side_m=200.0)], slopes), zones, ground, NEAR)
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
| `Ground` | Heights in metres on a UTM grid (WGS 84), rows from north to south. The terrain tool uses the same kind of grid. It must reach one cell past the area |
| `Near` | A distance and a height in metres, each over 0. So close to an edge counts as both sides |

Lists, tuples and arrays of the standard library are good for each list. An input of a wrong kind
gives "not known", with the fault of that input.

## The rules

- A cell of the grid belongs to the area as soon as the area touches it. So the area can be up to
  one cell larger, and never smaller.
- An area that touches an edge, or is not farther from it than `Near`, belongs to both zones. The
  same holds for the two bands at a limit.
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
| `near_not_decided` | There is no `Near`, one of its two values is not a number over 0, or its distance is wider than the whole grid |
| `outline_broken` | Lines of one part cross or touch, a ring is open, a hole is outside its ring or in another hole, a value is no longitude or latitude, a name is missing, or a zone is of a wrong kind. **One broken outline makes the map not known for each place**, because nobody can say where that zone is |
| `area_broken` | A line or a slope of the area has no good form, or there is no leg. With the legs lost, an answer for a slope alone would look complete |
| `ground_broken` | The grid has no form that can be read, it is more than 7 degrees from the middle of its UTM zone, its corner is no place on a UTM grid, or its cells are under 1 m or over 100 m |
| `outside_the_outlines` | A piece of the area, or ground near it, is in no outline |
| `elevation_missing` | The area goes past the grid, a cell of the area or one beside it has no height, or a height under -100 m or over 4,400 m |
| `band_limits_missing` | A zone that the area touches has no limits, limits with no unit or an unknown one, or wrong ones |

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

1. **The distance and the height for "near".** The Design Doc has none. `NEAR` waits for them. The
   hook may use only `NEAR`, and never a value that is stored with a place or a map.
2. **The heights of the bands for each zone.** The Design Doc has none. The bands in the list of
   the places are written by hand, and such a list is never proven. The reader of the heights takes
   the unit from the source. `Limits` has two numbers, so it can not hold a gap or an overlap
   between the published ranges. What to do with such ranges is open.
3. **Real outlines.** Nothing reads them yet. Neighbours whose common border does not fit, also
   by 1 or 2 cm, or a ring that touches itself, would make places "not known". Only the first real
   outlines can show if that happens.
4. **The elevation** of each place. Nothing loads it yet. A source in NAD 83 is 1 to 2 m off from
   WGS 84, so it must be changed first. This module can not see a wrong "no data" value of 0 or a
   grid that is upside down: both give a wrong band. So the loader must take the "no data" value,
   the direction of the rows and the unit from the file, and compare some points with known heights.
5. **The hook.** `ratings_page.rule_places` must turn each `Touched` into a `Touch`, and set
   `bands_proven` only when there is no fault. A reader of the areas must change feet to metres.
