#!/usr/bin/env bash
# Rebuild the Java protocol jar from protocol/src WITHOUT gradle, on a machine that has a JDK
# and an older ladder-protocol.jar (this laptop has no gradle):
#
#     tools/rebuild_protocol_jar.sh
#
# The normal build is `gradle -p protocol jar`; use that where gradle exists. This script
# compiles every main source file against the libraries that are inside the existing jar
# (PDFBox, gson, ZXing: the jar is self-contained), and puts the new classes into a copy of it.
# Resources (the form template, the ladder catalog) are taken from protocol/src/main/resources.
# The old jar is kept as protocol/build/libs/ladder-protocol.before.jar.
# The team's Java tests are NOT run by this script (they need JUnit, which gradle fetches).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HERE"
JAR=protocol/build/libs/ladder-protocol.jar
[ -f "$JAR" ] || { echo "no $JAR to take the libraries from: build once with gradle -p protocol jar" >&2; exit 1; }
command -v javac >/dev/null || { echo "javac not found (a JDK 17 or newer is needed)" >&2; exit 1; }
W=protocol/build/manual
rm -rf "$W" && mkdir -p "$W/classes"
javac --release 17 -encoding UTF-8 -nowarn -cp "$JAR" -d "$W/classes" $(find protocol/src/main/java -name '*.java')
cp -r protocol/src/main/resources/. "$W/classes/"
cp "$JAR" "$W/ladder-protocol.jar"
(cd "$W/classes" && jar uf ../ladder-protocol.jar .)
cp "$JAR" protocol/build/libs/ladder-protocol.before.jar
mv "$W/ladder-protocol.jar" "$JAR"
echo "rebuilt $JAR ($(find protocol/src/main/java -name '*.java' | wc -l) source files); the old one is protocol/build/libs/ladder-protocol.before.jar"
