#!/usr/bin/env bash
# In the container of runner.sh: install the pinned packages, or run a stage.
#   inside.sh install | check | sample | full | self_hill | self
#   inside.sh speed COUNTS_OF_STAGE_2
set -euo pipefail

avaframe=https://files.pythonhosted.org/packages/b7/8e/becfa6e9d0cfda4b613a4583f480fd6b5973e7abdfdd05657c0133c0c898/avaframe-1.13-cp312-cp312-manylinux_2_34_x86_64.whl
avaframe_sha256=0305ff972388af5877b3f9882cbcfae2ea1b1d0123fd51e14f6f20852d246f83
tools=/tools/terrain_model

# Without the hard limit nothing runs.
if [[ "$(cat /sys/fs/cgroup/memory.max)" != "$MEMORY_BYTES" ]]; then
  echo "The memory limit is not active."
  exit 1
fi

# The programs of GDAL find their data through these two.
export PATH="/work/env/bin:$PATH"
export GDAL_DATA=/work/env/share/gdal PROJ_DATA=/work/env/share/proj

if [[ "$1" == install ]]; then
  micromamba create -y -q -p /work/env -f "$tools/environment.yaml"
  python -m pip install -q --no-deps --no-index --no-cache-dir \
    "avaframe @ $avaframe#sha256=$avaframe_sha256"
  micromamba clean -a -y -q
  python "$tools/fetch.py" /work/code
  cd /work/code/v3
  python -c "import autoates.comAutoATES.comAutoATES, avaframe.com4FlowPy.flowCore, rasterio"
  echo "The packages and the code are installed."
  exit
fi
words=(--stage "$1" --code /work/code --work "/work/$1" --result /out/result.json)
case "$1" in
  check) python "$tools/run.py" "${words[@]}" ;;
  full) python "$tools/run.py" "${words[@]}" --speed /out/speed.json ;;
  sample) python "$tools/sample.py" "${words[@]}" ;;
  speed) python "$tools/sample.py" "${words[@]}" --speed /out/speed.json --before "$2" ;;
  self_hill | self) python "$tools/self_check.py" "${words[@]}" ;;
  *) echo "Unknown step."; exit 1 ;;
esac
