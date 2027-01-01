#!/usr/bin/env bash
# TEMPORARY, goes away before the review. Stage 2 as the workflow starts it.
set -uo pipefail
bash tools/terrain_model/runner.sh 2
echo "stage 2: exit code $?"
out="$RUNNER_TEMP/terrain/out"
python3 tools/terrain_model/report.py "$out/result.json" "$RUNNER_TEMP/counts.json"
cd tools/terrain_model
python3 -c "import gate, json, sys; print('GATE', gate.refusal_of_counts(json.load(open(sys.argv[1]))))" "$RUNNER_TEMP/counts.json"
echo "LEFT $(ls "$RUNNER_TEMP/terrain/work" | tr '\n' ' ')"
