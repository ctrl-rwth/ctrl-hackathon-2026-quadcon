#!/usr/bin/env bash
# One camera frame from the robot -> detector -> checks -> the German form (-> Telegram):
#
#     ROBOT=icom@<robot address> tools/snap_and_report.sh [--paid] [--send] [--seconds 2]
#     SNAP_FROM=<folder with frames> tools/snap_and_report.sh [--paid] [--send]     # frames that are here already
#
#   1. robot PC, sensor shell (ROS_DOMAIN_ID 1, default RMW): ros/snap.py saves 2 s of the colour topic.
#      The script is sent over ssh; nothing has to be installed or copied to the robot first.
#   2. the frames are copied to out/snap/<time>/frames
#   3. the sharpest frame is kept (tools/sharpest_frame.py)
#   4. tools/photos_to_pdf.py: the team's detector, the DO NOT USE block check, and with --paid the two
#      paid checkers (at most 3 requests), then the team's rules and the form
#   5. with --send the Java protocol sends the form to Telegram (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)
#
# Without --paid and --send nothing costs money and nothing leaves the laptop. Laptop shell, repository
# root. PYTHON=... chooses the interpreter. ROS_SETUP on the robot defaults to /opt/ros/humble/setup.bash.
# When a step fails the script stops and says which one; DEMO.md lists what to check.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HERE"
PY="${PYTHON:-$([ -x .venv/bin/python ] && echo "$HERE/.venv/bin/python" || echo python3)}"
paid=(); send=(); seconds=2
while [ $# -gt 0 ]; do
    case "$1" in
        --paid) paid=(--paid --max-calls 3) ;;
        --send) send=(--send) ;;
        --seconds) seconds="$2"; shift ;;
        *) sed -n 2,18p "$0"; exit 2 ;;
    esac
    shift
done
stamp="$(date +%Y%m%d_%H%M%S)"
out="out/snap/$stamp"
mkdir -p "$out"
if [ -n "${SNAP_FROM:-}" ]; then
    echo "1-2. frames taken from $SNAP_FROM"
    mkdir -p "$out/frames" && cp "$SNAP_FROM"/* "$out/frames/"
else
    [ -n "${ROBOT:-}" ] || { echo "ROBOT is not set (ROBOT=<user>@<address of the robot PC>), and SNAP_FROM is not given" >&2; exit 2; }
    remote="/tmp/ssp_snap_$stamp"
    echo "1. robot ($ROBOT): $seconds s of the colour camera -> $remote"
    ssh -o ConnectTimeout=8 "$ROBOT" "bash -c 'source ${ROS_SETUP:-/opt/ros/humble/setup.bash} && export ROS_DOMAIN_ID=1 && unset RMW_IMPLEMENTATION CYCLONEDDS_URI && python3 - --seconds $seconds --out $remote'" < ros/snap.py \
        || { echo "FAILED at step 1: no frame from the robot (see the line above)" >&2; exit 1; }
    echo "2. copying the frames"
    scp -q -r "$ROBOT:$remote" "$out/frames" || { echo "FAILED at step 2: the frames could not be copied from $ROBOT:$remote" >&2; exit 1; }
    ssh -o ConnectTimeout=8 "$ROBOT" "rm -rf $remote" || true
fi
echo "3. the sharpest frame"
"$PY" tools/sharpest_frame.py "$out/frames" "$out/frame.jpg" || { echo "FAILED at step 3: no usable picture in $out/frames" >&2; exit 1; }
echo "4. checks and form$([ ${#paid[@]} -gt 0 ] && echo ' (paid checkers on)')$([ ${#send[@]} -gt 0 ] && echo ' (Telegram on)')"
"$PY" tools/photos_to_pdf.py --full "$out/frame.jpg" --out "$out/report" "${paid[@]}" "${send[@]}" 2>&1 | grep -v -i "warn" \
    || { echo "FAILED at step 4: see $out/report" >&2; exit 1; }
echo "done: $out/report/pdf/"
