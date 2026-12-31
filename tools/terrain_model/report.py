"""The result of a run for the public page of the run: counts only.

    python tools/terrain_model/report.py RESULT.json COUNTS.json

A name that is not on the list, or a text, stops the report. So no class and no
place can get into it by a later change.
"""

import json
import re
import sys
from pathlib import Path

NAMES = {
    *("stage", "finished", "pass", "frozen_version", "versions", "v2", "v3"),
    *("minutes", "disk_mib", "peak_memory_mib", "memory_limit_mib", "memory_pass"),
    *("release_cells", "chunks", "full_square", "memory_mib", "limit_minutes"),
    *("limit_memory_mib", "may_miss_memory_bar", "cells", "equal", "ours_easier"),
    *("ours_harder", "public_unreadable", "share_equal", "no_value_of_ours"),
    *("public_tiles_missing", "parts", "parts_expected", "more_than_minutes"),
    *("made_up_hill", "processes", "least_release_cells"),
    *("classes_minutes", "minutes_old_estimate", "minutes_new_estimate"),
}


def rows(result: dict, before: str = "") -> list[tuple[str, str]]:
    """Each count with its name. Raises for all that is not on the list."""
    found = []
    for name, value in result.items():
        if name not in NAMES:
            raise ValueError("the result has a name that is not on the list")
        if isinstance(value, dict):
            found += rows(value, f"{before}{name}.")
        elif isinstance(value, (bool, int, float)) or (
            name == "frozen_version" and re.fullmatch(r"\d{1,3}", str(value))
        ):
            found.append((before + name, json.dumps(value)))
        else:
            raise ValueError("the result has a value that is not a number")
    return found


def main() -> int:
    source, target = map(Path, sys.argv[1:3])
    if not source.exists():
        print("**No result.** The run broke, or it reached a limit. This is no pass and no fail.")
        return 1
    result = json.loads(source.read_text())
    table = rows(result)
    target.write_text(json.dumps(result, indent=1) + "\n")
    if not result.get("finished"):
        print("**The run did not finish.** This is no pass and no fail.\n")
        if result.get("made_up_hill"):
            print("It ended in the quick check, before the tile.\n")
        for version, one in result.get("versions", {}).items():
            if "more_than_minutes" in one:
                print(f"{version}: not finished, more than {one['more_than_minutes']} minutes.\n")
    print("| Count | Value |\n| --- | --- |")
    print("\n".join(f"| {name} | {value} |" for name, value in table))
    return 0


if __name__ == "__main__":
    sys.exit(main())
