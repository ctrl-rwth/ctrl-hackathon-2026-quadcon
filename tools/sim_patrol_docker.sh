#!/usr/bin/env bash
# The whole patrol in simulation, in the SMAROBIX kit's Docker container, with the kit's B2 model:
# survey the site, inspect every ladder from all sides as soon as it is found, read its label,
# go home, write the report (Java protocol: verdicts, CSV, nesseler PDFs). Watch it on the kit's
# noVNC page. Run from the repository root, with the kit's containers up (docker compose up -d).
#
#   bash tools/sim_patrol_docker.sh                 # site "default", no window: watch patrol_replay.mp4
#   bash tools/sim_patrol_docker.sh s1              # another site
#   bash tools/sim_patrol_docker.sh default --window   # 3D window on the kit desktop: give Docker
#                                                      # 6 GB of memory first, or it freezes
#
# First run: installs Java 17, PyTorch (CPU), Ultralytics, MuJoCo in the container (~2 GB, ~10 min).
# The report is copied back to out/patrol/<site>-<time>/ in this repository.
set -euo pipefail
SITE="${1:-default}"; shift || true
C=unitree-robot                       # the kit's robot container: it has the virtual desktop (:2)
W=/tmp/patrol                         # work folder inside the container
RUN="$SITE-$(date +%H%M)"

echo "== copy the team's code into $C"
docker exec $C bash -c "rm -rf $W/repo && mkdir -p $W/repo"
tar -c sim ssp tools config protocol/src protocol/examples protocol/build.gradle protocol/settings.gradle \
    ros2_ws/src/motion_guard requirements.txt requirements-sim.txt | docker exec -i $C tar -x -C $W/repo
echo "== the kit's B2 model into the site simulation (what tools/fetch_b2_model.sh fetches from GitHub)"
docker exec $C bash -c "mkdir -p $W/repo/sim/assets/b2 && cp -r /opt/unitree_mujoco/unitree_robots/b2/. $W/repo/sim/assets/b2/"

if ! docker exec $C test -x $W/venv/bin/python; then
  echo "== first run: install Java, PyTorch (CPU), Ultralytics, MuJoCo (~10 min)"
  docker exec $C bash -c "export DEBIAN_FRONTEND=noninteractive; apt-get update -qq && apt-get install -y -qq --no-install-recommends openjdk-17-jdk-headless >/dev/null
    python3 -m venv $W/venv
    $W/venv/bin/pip install -q --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu
    $W/venv/bin/pip install -q --no-cache-dir ultralytics mujoco opencv-python-headless pypdf reportlab pyyaml rosbags anthropic
    mkdir -p $W/jars && cd $W/jars && for a in com/google/code/gson/gson/2.11.0/gson-2.11.0.jar \
      org/apache/pdfbox/pdfbox/3.0.3/pdfbox-3.0.3.jar org/apache/pdfbox/pdfbox-io/3.0.3/pdfbox-io-3.0.3.jar \
      org/apache/pdfbox/fontbox/3.0.3/fontbox-3.0.3.jar commons-logging/commons-logging/1.3.4/commons-logging-1.3.4.jar \
      com/google/zxing/core/3.5.3/core-3.5.3.jar; do curl -fsSLO https://repo1.maven.org/maven2/\$a; done"
fi

echo "== build the Java protocol jar (what 'gradle -p protocol jar' does, without Gradle)"
docker exec $C bash -c "set -e; P=$W/repo/protocol; B=\$P/build; rm -rf \$B; mkdir -p \$B/classes \$B/libs \$B/fat
  CP=\$(ls $W/jars/*.jar | tr '\n' ':')
  javac --release 17 -encoding UTF-8 -d \$B/classes -cp \"\$CP\" \$(find \$P/src/main/java -name '*.java')
  cp -r \$P/src/main/resources/. \$B/classes/
  cd \$B/fat && for j in $W/jars/*.jar; do jar xf \$j; done && rm -f META-INF/*.SF META-INF/*.DSA META-INF/*.RSA META-INF/MANIFEST.MF
  cp -r \$B/classes/. \$B/fat/ && printf 'Main-Class: quadcon.protocol.Main\n' > \$B/manifest.txt
  jar cfm \$B/libs/ladder-protocol.jar \$B/manifest.txt -C \$B/fat ."

echo "== pause the kit's own simulator while the patrol runs (it needs the CPU); resumed at the end"
docker exec $C bash -c "pkill -STOP -f /opt/kit/robot/sim.py; pkill -STOP -f stand_b2.py" || true
trap 'docker exec $C bash -c "pkill -CONT -f /opt/kit/robot/sim.py; pkill -CONT -f stand_b2.py" || true' EXIT

MODE=--headless
if [[ " $* " == *" --window "* ]]; then MODE=""; set -- "${@/--window/}"; fi
if [ -n "$MODE" ]; then SHOW="no window"; else SHOW="window on the kit noVNC page"; fi
echo "== patrol on site $SITE ($SHOW) ..."
echo "   watch it live in another terminal:  docker exec -it $C python3 $W/repo/tools/patrol_view.py $W/out/$RUN"
docker exec $C bash -c "cd $W/repo && DISPLAY=:2 MUJOCO_GL=egl $W/venv/bin/python -u tools/sim_patrol_live.py \
  --site $SITE --out $W/out/$RUN --fast $MODE $* 2>&1 | grep -vE 'Ultralytics|Settings|━'"

echo "== report -> out/patrol/$RUN"
mkdir -p out/patrol
docker cp $C:$W/out/$RUN out/patrol/$RUN
docker exec $C rm -rf $W/out/$RUN/sim_build
echo "open out/patrol/$RUN/patrol_replay.mp4, protocol.csv, pdf/, scene3d/ (docs/SCENE3D.md)"
