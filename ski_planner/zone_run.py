"""The join in a process of its own (docs/zone-join.md). zone_caller.py starts it.

One large area needs more memory than all the rest of the collector. So this process has a limit
of its own: when it is too much, it ends alone, and the weather goes on.

It gets its work on the standard input and gives the rows on the standard output. It has no
address of the database and no way to a center. What it writes on an error is a name of ours or
the class of the error, because a text can hold the ID of a place.
"""

import json
import os
import resource
import sys
from collections.abc import Mapping
from pathlib import Path

from ski_planner import (
    elevation_list,
    place_join,
    place_zones,
    places,
    zone_inputs,
    zone_outlines,
)

MEMORY_BYTES = 900 * 1024 * 1024
NICE = 10  # the weather and the forecast go first


class ChangedError(Exception):
    """The place has other inputs than the collector has seen."""


def rows(work: Mapping) -> list[dict]:
    """The one row of the place. All places are read, because an ID can be there two times."""
    listed = places.load(Path(work["places"]))
    files = zone_inputs.load(Path(work["areas"]), Path(work["elevation_list"]))
    versions = work["versions"]
    made = place_zones.rows_of(
        place_join.Inputs(
            places=listed,
            areas=files.areas,
            outlines=zone_outlines.zone_map(work["zones"]),
            outlines_version=versions["outlines"],
            limits_version=place_join.NO_LIMITS,
            elevation=elevation_list.Heights(listed, files.areas, files.tiles),
            only=(work["place"],),
        )
    )
    # A file can change after the collector has read it.
    if len(made) != 1 or not place_zones.fits(made[0], versions):
        raise ChangedError
    return made


def main() -> int:
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    os.nice(NICE)
    try:
        answer = {"rows": rows(json.load(sys.stdin))}
    except Exception as e:  # noqa: BLE001  the parent logs the class, and no text
        answer = {"error": type(e).__name__}
    json.dump(answer, sys.stdout)
    return 1 if "error" in answer else 0


if __name__ == "__main__":
    sys.exit(main())
