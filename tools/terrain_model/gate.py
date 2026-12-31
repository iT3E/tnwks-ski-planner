"""May this stage start? Read by the workflow before anything else runs.

Stage 3 needs the number of a run of stage 2 that a person has read. That run
must have passed its stop rules, with the same files as now. All else is refused.
"""

import json
import os
import re
import subprocess
import sys
import urllib.request

WORKFLOW = ".github/workflows/terrain-check.yaml"
FILES = ("tools/terrain_model", WORKFLOW)
TITLE = "Terrain check, stage "


def refusal(ref: str, stage: str, number: str) -> str | None:
    """Why the inputs are not enough. None means that they are."""
    if ref != "refs/heads/main":
        return "the check runs from main only"
    if stage not in ("1", "2", "3"):
        return "the stage is 1, 2 or 3"
    if stage != "3":
        return "stage_2_run is for stage 3 only" if number else None
    if not re.fullmatch(r"[0-9]{6,20}", number):
        return "stage 3 needs stage_2_run, the number of the run of stage 2 that was read"
    return None


def refusal_of_run(run: dict, same_files: bool) -> str | None:
    """Why this run does not open stage 3. A missing field refuses too."""
    if str(run.get("path")).split("@")[0] != WORKFLOW or run.get("head_branch") != "main":
        return "this run is not a terrain check from main"
    if run.get("event") != "workflow_dispatch" or run.get("display_title") != TITLE + "2":
        return "this run is not a stage 2"
    if run.get("conclusion") != "success":
        return "this stage 2 did not pass its stop rules"
    if not same_files:
        return "the files of the check changed after this stage 2"
    return None


def same_files(commit: object) -> bool:
    if not re.fullmatch(r"[0-9a-f]{40}", str(commit)):
        return False
    words = ["git", "diff", "--quiet", str(commit), "HEAD", "--", *FILES]
    return subprocess.run(words, check=False).returncode == 0


def main() -> int:
    stage, number = os.environ["STAGE"], os.environ["STAGE_2_RUN"].strip()
    why = refusal(os.environ["GITHUB_REF"], stage, number)
    if why is None and stage == "3":
        api = f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}"
        request = urllib.request.Request(
            f"{api}/actions/runs/{number}",
            headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}"},
        )
        with urllib.request.urlopen(request, timeout=60) as answer:
            run = json.load(answer)
        why = refusal_of_run(run, same_files(run.get("head_sha")))
    print(f"Refused: {why}." if why else f"Stage {stage} may start.")
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main())
