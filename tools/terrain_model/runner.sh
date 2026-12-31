#!/usr/bin/env bash
# One stage of the terrain check on a machine of GitHub (docs/terrain-model.md).
#   runner.sh 1 | 2 | 3
# The programs of others run in a container with a hard memory limit. It gets no
# token, and it can write only into three new folders.
set -euo pipefail

stage=$1
image=docker.io/mambaorg/micromamba:2.3.0-debian12-slim@sha256:d008b2611d604c4e0c8e3652c7f9dca7cd65a103d68a2db30112702078a45c7a
memory=$((14 * 1024 ** 3))
most_install_minutes=20
most_install_mib=8192
base=$RUNNER_TEMP/terrain
mkdir "$base" "$base/work" "$base/tmp" "$base/out"

used() { df --output=used --block-size=1M "$base" | tail -n 1 | tr -d ' '; }

# Minutes, then the words for inside.sh.
contained() {
  local minutes=$1
  shift
  timeout --kill-after=1m "$minutes"m docker run --rm --init --name terrain \
    --memory "$memory" --memory-swap "$memory" --cpus 4 --pids-limit 1024 \
    --read-only --cap-drop ALL --security-opt no-new-privileges \
    --user "$(id -u):$(id -g)" \
    --volume "$PWD/tools:/tools:ro" --volume "$base/work:/work" \
    --volume "$base/tmp:/tmp" --volume "$base/out:/out" \
    --env "MEMORY_BYTES=$memory" --env HOME=/work --env MAMBA_ROOT_PREFIX=/work/mamba \
    --env MPLCONFIGDIR=/tmp/matplotlib --env NUMBA_CACHE_DIR=/tmp/numba \
    --env PYTHONDONTWRITEBYTECODE=1 \
    --env OMP_NUM_THREADS=1 --env OPENBLAS_NUM_THREADS=1 --env MKL_NUM_THREADS=1 \
    --entrypoint /bin/bash "$image" /tools/terrain_model/inside.sh "$@"
}
trap 'docker rm --force terrain >/dev/null 2>&1 || true' EXIT

before=$(used)
started=$SECONDS
contained "$most_install_minutes" install
minutes=$(((SECONDS - started + 59) / 60))
disk=$(($(used) - before))
echo "Installed: $minutes minutes, $disk MiB of disk."
pass=true
if ((minutes > most_install_minutes || disk > most_install_mib)); then pass=false; fi
if [[ "$stage" == 1 || "$pass" == false ]]; then
  printf '{"stage": 1, "finished": true, "minutes": %d, "disk_mib": %d, "pass": %s}\n' \
    "$minutes" "$disk" "$pass" >"$base/out/result.json"
  [[ "$pass" == true ]]
  exit
fi

# A tile that needs an hour is already over the stop rule for the full square.
case "$stage" in
  2)
    # Some minutes on a made-up hill, before the long part.
    contained 20 check
    contained 60 tile
    ;;
  3) contained 325 full ;;
  *) echo "Unknown stage."; exit 1 ;;
esac
