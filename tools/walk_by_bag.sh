#!/usr/bin/env bash
# One command from a recorded bag to one PDF per ladder (and, if asked, a Telegram message each):
#
#     tools/walk_by_bag.sh <bag folder> [--paid] [--send] [more options of tools/walk_by.py]
#
#   1. tools/extract_frames.py   bag -> out/bag/<name>/ (colour, depth, clouds, IMU)
#   2. tools/run_odometry.py     the LiDAR's pose per scan (odometry/trajectory.csv): the patrol needs it
#   3. tools/build_map.py        the map of the drive (map/): for looking at, and for the navigation
#   4. tools/walk_by.py          per ladder: two images, the team's detector and checker, PDF, Telegram
#
# Without --paid and --send nothing is sent anywhere and nothing costs money (ssp/walkby.py).
# A step whose output is there already is not done again. PYTHON=... chooses the interpreter
# (default: .venv/bin/python of this repository, else python3).
# Needs the Java protocol built once (gradle -p protocol jar) and the packages of
# requirements-vision.txt; the first run downloads the detector's weights.
set -euo pipefail
[ $# -ge 1 ] || { sed -n 2,14p "$0"; exit 2; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bag="$1"; shift
name="$(basename "$bag")"
cd "$HERE"
PY="${PYTHON:-$([ -x .venv/bin/python ] && echo "$HERE/.venv/bin/python" || echo python3)}"     # as the other scripts in tools/
[ -f "out/bag/$name/frames.csv" ]              || "$PY" tools/extract_frames.py "$bag" "out/bag/$name" --every 3
[ -f "out/bag/$name/odometry/trajectory.csv" ] || "$PY" tools/run_odometry.py "out/bag/$name"
[ -f "out/bag/$name/map/meta.json" ]           || "$PY" tools/build_map.py "out/bag/$name"
exec "$PY" tools/walk_by.py --folder "out/bag/$name" --out "out/walkby/$name" "$@"
