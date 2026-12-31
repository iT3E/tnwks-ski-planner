#!/usr/bin/env bash
# TEMPORARY, goes away before the review. How long does one start cell of version 2.0
# take? In the container and on the kind of machine of the terrain check. Counts and
# seconds only: it makes no class and compares nothing.
set -uo pipefail
image=$(sed -n 's/^image=//p' tools/terrain_model/runner.sh)
memory=$((14 * 1024 ** 3))
base=$RUNNER_TEMP/terrain
mkdir -p "$base/work" "$base/tmp" "$base/out"
contained() {
  local minutes=$1
  shift
  timeout --kill-after=1m "$minutes"m docker run --rm --init --name terrain \
    --memory "$memory" --memory-swap "$memory" --cpus 4 --pids-limit 1024 \
    --read-only --cap-drop ALL --security-opt no-new-privileges \
    --user "$(id -u):$(id -g)" \
    --volume "$PWD/tools:/tools:ro" --volume "$PWD/tests/page:/timing:ro" \
    --volume "$base/work:/work" --volume "$base/tmp:/tmp" --volume "$base/out:/out" \
    --env "MEMORY_BYTES=$memory" --env HOME=/work --env MAMBA_ROOT_PREFIX=/work/mamba \
    --env MPLCONFIGDIR=/tmp/matplotlib --env NUMBA_CACHE_DIR=/tmp/numba \
    --env PYTHONDONTWRITEBYTECODE=1 \
    --env OMP_NUM_THREADS=1 --env OPENBLAS_NUM_THREADS=1 --env MKL_NUM_THREADS=1 \
    --env GDAL_DATA=/work/env/share/gdal --env PROJ_DATA=/work/env/share/proj \
    --env PATH=/work/env/bin:/usr/local/bin:/usr/bin:/bin \
    --entrypoint /bin/bash "$image" "$@"
}
nproc
contained 6 /tools/terrain_model/inside.sh install 2>&1 | tail -3
contained 18 /tools/terrain_model/inside.sh sample
echo "sample: exit code $?"
contained 6 /tools/terrain_model/inside.sh speed /out/result.json
echo "speed: exit code $?"
python3 tools/terrain_model/report.py "$base/out/result.json" "$RUNNER_TEMP/counts.json"
contained 4 -c 'python /timing/terrain_timing.py proof'
echo "exit code $?"
