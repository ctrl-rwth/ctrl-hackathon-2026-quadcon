#!/usr/bin/env bash
# From an extracted bag folder to the demo video and the map picture:
#
#     tools/make_demo_video.sh <extracted bag folder, e.g. out/bag/tour3> [walk-by output folder]
#
#   walk.mp4   the camera frames with the tracked ladder boxes, ladder id and verdict, people pixelated
#   map.png    the map with the driven path and the ladder positions
#
# Both are written to <walk-by folder>/demo. The walk-by folder defaults to out/walkby/<name>; if it is not
# there yet, the free walk-by is run first (tools/walk_by.py: no paid call, no Telegram), and before that the
# odometry and the map if they are missing. One heavy job at a time: do not start two of these.
# PYTHON=... chooses the interpreter (default .venv/bin/python of this repository, else python3).
set -euo pipefail
[ $# -ge 1 ] || { sed -n 2,12p "$0"; exit 2; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HERE"
PY="${PYTHON:-$([ -x .venv/bin/python ] && echo "$HERE/.venv/bin/python" || echo python3)}"
folder="${1%/}"; name="$(basename "$folder")"
walk="${2:-out/walkby/$name}"
[ -f "$folder/frames.csv" ] || { echo "$folder is not an extracted bag (no frames.csv): run tools/extract_frames.py <bag> $folder first" >&2; exit 1; }
[ -f "$folder/odometry/trajectory.csv" ] || "$PY" tools/run_odometry.py "$folder"
[ -f "$folder/map/meta.json" ]           || "$PY" tools/build_map.py "$folder"
[ -f "$walk/tracks.json" ]               || "$PY" tools/walk_by.py --folder "$folder" --out "$walk"
exec "$PY" tools/demo_video.py "$folder" --walkby "$walk"
