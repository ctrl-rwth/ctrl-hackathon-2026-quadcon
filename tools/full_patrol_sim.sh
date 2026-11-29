#!/usr/bin/env bash
# The whole patrol in simulation, start to end, in one command:
#
#     tools/full_patrol_sim.sh [site] [output folder] [more options of tools/run_patrol.py]
#     tools/full_patrol_sim.sh s1                          # -> out/patrol/full_s1
#     tools/full_patrol_sim.sh default out/x --max-waypoints 40     # a short try
#
#   1. taught route      tools/sim_teach.py drives the mapping tour (the teleoperator's stand-in)
#   2. map               ssp/mapping.py builds the map from that drive
#   3. localise          ssp/localize.py: every scan against the built map
#   4. follow the route  ssp/follow.py + ssp/mission.py, steered by LiDAR scans and IMU samples only
#   5. at each ladder    stop at 1.5 m for the full view, then at 0.5 m in front of the label
#                        (config/nav.patrol.yaml; fallbacks 1.7 and 2.0 m when 1.5 m is not free)
#   6. record -> PDF     LadderRecord -> the team's Java protocol -> German form per ladder
#   7. report            tools/patrol_report.py: found against ground truth, contacts, labels, time
#
# The run is recorded: <out>/view.rrd.   Replay:  python tools/view.py <out>
# Nothing is sent anywhere: no Telegram, no paid call. One heavy job: do not start two.
# It is slow: on a laptop the walk ran at a fraction of real time (29 Nov: site s1, a taught route of 223 m
# with 12 ladders, was stopped unfinished after 31 minutes of walking). For a short try give
# --max-waypoints, and --teach <out>/teach to use a mapping drive that is there already.
# PYTHON=... chooses the interpreter (default .venv/bin/python of this repository, else python3).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HERE"
PY="${PYTHON:-$([ -x .venv/bin/python ] && echo "$HERE/.venv/bin/python" || echo python3)}"
site="${1:-s1}"; [ $# -ge 1 ] && shift
out="${1:-out/patrol/full_$site}"; [ $# -ge 1 ] && shift
mkdir -p "$out"
echo "full patrol in simulation: site $site -> $out  (log: $out/run.log)"
PYTHONUNBUFFERED=1 "$PY" tools/run_patrol.py --source sim --site "$site" --out "$out" --config config/nav.patrol.yaml "$@" 2>&1 | tee "$out/run.log" | grep --line-buffered -E "^(ladder|teach|map|route|waypoint|REFUSED|ERROR|Traceback)|inspect|wall" || true
sync
"$PY" tools/patrol_report.py "$out"
echo "replay: $PY tools/view.py $out"
