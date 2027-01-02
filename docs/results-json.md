# results.json, schema 1

The command `poc` writes this file to the folder `RESULTS_DIR`. It writes a
temporary file first and then renames it, so a reader never sees half a file.
A new schema number means that a field changed its meaning or went away.

A missing value is `null`. It is never 0, and never a value of an earlier read.

The values are metric, as the sources give them, and they are not rounded. No
person sees this file: the server changes it to US units, and rounds snow one
time, to 0.1 in. See [web.md](web.md).

| Field | Meaning |
| --- | --- |
| `run_at` | Start of the read, in UTC |
| `resorts[]` | `id`, `name`, `state`, `lat`, `lon`, `base_m`, `mid_m`, `top_m`, and `url` for the page of the resort |
| `days[]` | Up to 7 ski days, the next one first. A day with no vote at all is not in the list |
| `days[].date` | The ski day. Its snow falls in the 24 hours that end at 07:00 on this date, in the time of the mountains |
| `votes` | One entry for each of `ecmwf`, `noaa`, `canada`, `dwd` and `ukmo`, or `null` |
| `votes.*.cm` | New snow at the middle height, in cm |
| `votes.*.model` | The model that gave the vote. NOAA and Canada have a second model for later days |
| `votes.*.source_time` | Start of the model run that gave the vote, in UTC |
| `votes.*.source_time_basis` | How we know `source_time`. `stated`: the source gives it. `estimated`: the source gives no usable time, and we compute it from the end of the forecast. `run_before`: the newest run does not reach this day, so the vote is from the run before it, and `source_time` is the newest run minus 6 hours |
| `votes.*.read_at`, `url` | Time of our read, and the page of the source |
| `median_cm` | The median of the votes that arrived, for a reader of the file. The server computes its own from the votes in inches |
| `temp_c` | The median of the votes: mean air temperature of the 24 hours at the middle height |
| `wind_kmh` | The median of the votes: strongest wind of one hour, 10 m above the ground of the model |
| `gusts_kmh` | For each center: the strongest gust of the whole date at 10 m, or `null`. It is no part of a vote. When the model of the vote ends before midnight, the next model of the center gives it. A file from before version 0.44 does not have the field |
| `snow_line_m` | Our estimate from `temp_c`: the height where half of the water falls as snow |
| `station` | New snow at the station in the last 24 hours that are complete. `time` is the time of the last reading, which is at 07:00 or less than 3 hours before it. It is a measured value of the past, and the same for each day |
| `report` | `state` is `link_only` or `read`, and `url` is the page of the resort. `fields` is empty for `link_only`, and when we could not read the report |
| `report.fields.open_status` | `open`, `closed` or `not_known`, for this ski day. No reader gives `closed` today, and a count of zero is `not_known`. A report tells about today, so it counts for the next ski day only. Later days are `not_known` |
| `report.fields.time`, `read_at` | Time of the report as the resort states it, and time of our read, in UTC |
| `report.fields.new_24h_cm`, `new_48h_cm`, `new_72h_cm` | New snow that the resort reports. It states inches, and the file has them in cm |
| `report.fields.base_cm`, `top_cm` | Depth of the snow at the base and at the top |
| `report.fields.lifts_open`, `trails_open` | Open lifts or trails |
| `report.fields.none_open`, `none_open_time` | `lifts` or `trails` when the report counts zero of them, else `null`, and the time of that count. The time is `null` when the resort gives none. Both are for the next ski day only, as `open_status` is. A zero goes away when its own time is over 24 hours old, or our read when it has no time. The age of the other parts of the report does not count |

The file has no pick, no backers and no confidence. They depend on the drives,
so the server computes them with `ski_planner/rules.py` for each request:

```python
votes = {c: v and units.snow_in(v["cm"]) for c, v in resort["votes"].items()}
rules.decide([rules.Resort(id=resort["id"], votes=votes, drives={"a": 95})], {"a": 180})
```

`drives` holds the minutes of each start, `None` for a drive that nobody
knows, and `rules.NO_ROUTE` where no road goes. `ski_planner/router.py` asks
the router for them and rounds them.

`examples/results.json` is a file that `poc` made from real answers of the
sources of 2026-12-30, when it still rounded to 0.1 cm. The page can use it with no cluster and no network.
Its two reports are real too. We recorded them four hours after the forecasts,
in the evening, so Mt. Bachelor counts zero open lifts in it.

## An old report

A report that is older than 24 hours, or that gives no time, keeps only its
`time` and `read_at`. The numbers are `null` and the status is `not_known`. The
server and the page check the age again when a person looks.
