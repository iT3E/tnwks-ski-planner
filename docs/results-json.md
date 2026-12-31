# results.json, schema 1

The command `poc` writes this file to the folder `RESULTS_DIR`. It writes a
temporary file first and then renames it, so a reader never sees half a file.
A new schema number means that a field changed its meaning or went away.

A missing value is `null`. It is never 0, and never a value of an earlier read.

| Field | Meaning |
| --- | --- |
| `run_at` | Start of the read, in UTC |
| `resorts[]` | `id`, `name`, `state`, `lat`, `lon`, `base_m`, `mid_m`, `top_m`, and `url` for the page of the resort |
| `days[]` | Up to 7 ski days, the next one first. A day with no vote at all is not in the list |
| `days[].date` | The ski day. Its snow falls in the 24 hours that end at 07:00 on this date, in the time of the mountains |
| `votes` | One entry for each of `ecmwf`, `noaa`, `canada`, `dwd` and `ukmo`, or `null` |
| `votes.*.cm` | New snow at the middle height, with one decimal |
| `votes.*.model` | The model that gave the vote. NOAA and Canada have a second model for later days |
| `votes.*.source_time` | Start of the model run that gave the vote, in UTC |
| `votes.*.source_time_basis` | How we know `source_time`. `stated`: the source gives it. `estimated`: the source gives no usable time, and we compute it from the end of the forecast. `run_before`: the newest run does not reach this day, so the vote is from the run before it, and `source_time` is the newest run minus 6 hours |
| `votes.*.read_at`, `url` | Time of our read, and the page of the source |
| `median_cm` | The median of the votes that arrived |
| `temp_c` | The median of the votes: mean air temperature of the 24 hours at the middle height |
| `wind_kmh` | The median of the votes: strongest wind of one hour, 10 m above the ground of the model |
| `snow_line_m` | Our estimate from `temp_c`: the height where half of the water falls as snow |
| `station` | New snow at the station in the last 24 hours that are complete. `time` is the time of the last reading, which is at 07:00 or less than 3 hours before it. It is a measured value of the past, and the same for each day |
| `report` | `state` is `link_only` or `read`. `fields` is empty for `link_only` |

The file has no pick, no backers and no confidence. They depend on the drives,
so the server computes them with `ski_planner/rules.py` for each request:

```python
votes = {c: v and v["cm"] for c, v in resort["votes"].items()}
rules.decide([rules.Resort(id=resort["id"], votes=votes, drives={"a": 95})], {"a": 180})
```

`drives` holds the minutes of each start, `None` for a drive that nobody
knows, and `rules.NO_ROUTE` where no road goes. `ski_planner/router.py` asks
the router for them and rounds them.

`examples/results.json` is a file that `poc` made from real answers of the
sources of 2026-12-30. The page can use it with no cluster and no network.
