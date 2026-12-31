"""May this stage start? Read by the workflow before anything else runs.

Stage 3 needs the number of a run of stage 2 that a person has read. That run
must have passed its stop rules, with the same files as now. All else is refused.
"""

import io
import json
import os
import re
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

import trial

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


def refusal_of_counts(counts: dict) -> str | None:
    """Has this result of stage 2 all that the speed check of stage 3 needs?"""
    passed = counts.get("stage") == 2 and counts.get("finished") is True
    if not passed or counts.get("pass") is not True:
        return "the counts of this stage 2 are no pass"
    if counts.get("settings") != trial.SETTINGS_V3:
        return "this stage 2 had other settings for version 3.0"
    need = counts.get("full_square", {}).get("minutes_before_factor")
    timed = counts.get("versions", {}).get("v2", {})
    if not need or not timed.get("speed_seconds") or not timed.get("speed_mark"):
        return "this stage 2 has no times for the speed check"
    return None


def asked(address: str) -> bytes:
    request = urllib.request.Request(address)
    # Not sent again after a redirect: the files are at another host.
    request.add_unredirected_header("Authorization", f"Bearer {os.environ['GH_TOKEN']}")
    with urllib.request.urlopen(request, timeout=60) as answer:
        return answer.read()


def counts_of_run(run_address: str) -> dict:
    """The counts that this run kept, the last ones if it kept some twice."""
    kept = json.loads(asked(f"{run_address}/artifacts?per_page=100"))["artifacts"]
    kept = [x for x in kept if x["name"].startswith("counts") and not x["expired"]]
    if not kept:
        return {}
    body = asked(max(kept, key=lambda x: x["created_at"])["archive_download_url"])
    if body.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(body)) as file:
            body = file.read("counts.json")
    return json.loads(body)


def main() -> int:
    stage, number = os.environ["STAGE"], os.environ["STAGE_2_RUN"].strip()
    why = refusal(os.environ["GITHUB_REF"], stage, number)
    if why is None and stage == "3":
        api = f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}"
        address = f"{api}/actions/runs/{number}"
        run = json.loads(asked(address))
        why = refusal_of_run(run, same_files(run.get("head_sha")))
        if why is None:
            counts = counts_of_run(address)
            why = refusal_of_counts(counts)
            # runner.sh gives it to the speed check.
            Path(os.environ["RUNNER_TEMP"], "stage_2.json").write_text(json.dumps(counts))
    print(f"Refused: {why}." if why else f"Stage {stage} may start.")
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main())
