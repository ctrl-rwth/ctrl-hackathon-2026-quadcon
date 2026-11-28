#!/usr/bin/env bash
# Fetch Unitree's B2 MuJoCo model (BSD-3-Clause) into sim/assets/b2/. About 31 MB, not committed.
# Without it the simulation runs with a box stand-in that carries the same sensor head.
set -euo pipefail
dest="$(cd "$(dirname "$0")/.." && pwd)/sim/assets/b2"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
git clone --quiet --depth 1 --filter=blob:none --sparse https://github.com/unitreerobotics/unitree_mujoco.git "$tmp/repo"
git -C "$tmp/repo" sparse-checkout set unitree_robots/b2
mkdir -p "$dest"
cp -r "$tmp/repo/unitree_robots/b2/." "$dest/"
cp "$tmp/repo/LICENSE" "$dest/LICENSE"
echo "B2 model in $dest"
