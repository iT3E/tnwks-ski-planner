"""TEMPORARY, goes away before the review (terrain_timing.sh)."""

import copy
import hashlib
import re
import sys
from pathlib import Path

sys.path[:0] = ["/tools/terrain_model"]
import made_up
import run
import sample

CODE, WORK = Path("/work/code"), Path("/work/timing")


def sums() -> None:
    run.same_input = lambda name, data: print("SUM", name, hashlib.sha256(data).hexdigest())
    WORK.mkdir(exist_ok=True)
    for version in ("v2", "v3"):
        size = run.FROZEN[version]["cell_m"], run.FROZEN[version]["buffer_m"]
        run.elevation(f"dem_{version}", WORK, *size)
        run.canopy(*size)


def proof() -> None:
    """The sample on the made-up hill, but with the proof of stage 3."""
    real, child = run.every_start_cell, run.child

    def shown(code, *words):
        done = child(code, *words)
        if code == run.RUN_V3:
            print("STDOUT", repr(re.sub(r"\d", "9", done.stdout[:600])), flush=True)
        return done

    kept = copy.deepcopy(run.FROZEN)
    sample.few_only(WORK / "few", 5)
    run.every_start_cell, run.child = real, shown
    print("PROOF: both must break", run.made_up_hill(CODE, WORK / "hill"), flush=True)
    assert run.FROZEN == kept


{"sums": sums, "proof": proof}[sys.argv[1]]()
