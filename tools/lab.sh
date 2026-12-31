#!/usr/bin/env bash
# Temporary: the steps that need the internet. The branch removes it at the end.
set -uo pipefail
out="$1"; mkdir -p "$out"; log="$out/log.txt"
node=node:26-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e
{
  echo "== lock"
  docker run --rm -v "$PWD/web:/w" -w /w "$node" sh -c \
    'npm install --package-lock-only --ignore-scripts --no-audit --no-fund 2>&1 | tail -20; npm audit 2>&1 | tail -12; chmod a+r package-lock.json; npm --version'
  echo "== osm"
  python3 tools/osm_snapshot.py crystal-mountain 46.905,-121.525,46.965,-121.445 --tags
  echo "== trees"
  python3 -m pip install -q numpy pillow 2>&1 | tail -2
  python3 tools/tree_cover.py crystal-mountain --preview "$out/p1.jpg"
  [ -f "$out/p1-near.jpg" ] && mv "$out/p1-near.jpg" "$out/p2.jpg"
  echo "== terrain"
  time python3 -m ski_planner.web.mountains "$RUNNER_TEMP/m"
  ls -l "$RUNNER_TEMP/m" mountains web
  for f in "$RUNNER_TEMP"/m/*; do echo "$f gzip $(gzip -9c "$f" | wc -c)"; done
} >"$log" 2>&1
list=""
for f in web/package-lock.json mountains/crystal-mountain.osm.json mountains/crystal-mountain.trees.bin mountains/crystal-mountain.trees.json; do
  [ -f "$f" ] && list="$list $f"
done
# shellcheck disable=SC2086
tar -cJf - $list | base64 -w 0 >"$out/files.b64"
# shellcheck disable=SC2086
{ wc -c "$out/files.b64"; sha256sum $list; } >>"$log"
split -b 34000 -d -a 2 "$out/files.b64" "$out/f"
cut -c1-400 "$log" | split -b 34000 -d -a 2 - "$out/l"
for f in "$out"/f[0-9][0-9] "$out"/l[0-9][0-9]; do mv "$f" "$f.txt"; done
ls -l "$out"
