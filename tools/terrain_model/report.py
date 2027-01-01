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
    *("limit_memory_mib", "cells", "equal", "ours_easier"),
    *("ours_harder", "public_unreadable", "share_equal", "no_value_of_ours"),
    *("public_tiles_missing", "parts", "parts_expected", "more_than_minutes"),
    *("made_up_hill", "processes", "least_release_cells", "done_cells", "patch_ms"),
    *("flow_runs", "all_release_cells", "sample_cells", "sample_minutes"),
    *("flow_minutes", "flow_minutes_high", "start_cells", "other_steps", "classes"),
    *("machine_factor", "minutes_before_factor", "patches", "speed", "speed_seconds"),
    *("speed_mark", "cpu", "seconds", "share"),
    *("finished_runs", "all_chunks", "chunks_expected", "clean_up", "clean_up_minutes"),
    *("unseen_mib", "settings", "most_chunks", "return_from_bytes"),
    "classes_minutes",
    *("inputs", "input_0", "input_1", "input_2", "input_3", "input_4", "easier", "harder"),
    *("canopy_without_value", "canopy_equal_to_service"),
}
# The only texts, and what each may have.
TEXTS = {
    "frozen_version": r"\d{1,3}",
    "speed_mark": r"[0-9a-f]{16}",
    "cpu": r"[\w ()@.-]{1,80}",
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
            name in TEXTS and re.fullmatch(TEXTS[name], str(value))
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
            where = "on the made-up hill, before the square"
            where = where if result.get("stage") == 4 else "in the quick check, before the sample"
            print(f"It ended {where}.\n")
        if result.get("speed", {}).get("pass") is False:
            print("The speed check stopped it: this machine is too slow. No map was made.\n")
        for version, one in result.get("versions", {}).items():
            if "more_than_minutes" in one:
                print(f"{version}: not finished, more than {one['more_than_minutes']} minutes.\n")
    print("| Count | Value |\n| --- | --- |")
    print("\n".join(f"| {name} | {value} |" for name, value in table))
    return 0


if __name__ == "__main__":
    sys.exit(main())
