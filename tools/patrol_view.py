#!/usr/bin/env python3
"""Watch a patrol live in the terminal, from its scene3d/ files (docs/SCENE3D.md).

    python3 tools/patrol_view.py out/patrol/<run>          # redraws every 2 s, Ctrl-C to stop

Top view: what the LiDAR has explored (. floor seen, # obstacle), the path (o), the robot (arrow),
where it is going (*), and the ladders: L yellow = found, blue = inspected, then green / orange /
red = OK / PLEASE_CHECK / NOT_OK. Needs only numpy: works for the simulation and the real robot,
and shows the web team what is in the files.
"""
import json
import math
import struct
import sys
import time
from pathlib import Path

import numpy as np

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
COL = {"found": "\033[33m", "inspected": "\033[34m", "OK": "\033[32m", "PLEASE_CHECK": "\033[33;1m",
       "NOT_OK": "\033[31m", "path": "\033[32m", "robot": "\033[97;1m", "goal": "\033[32;1m"}
LEVEL = {"OK": "\033[42;30m", "SLOW": "\033[43;30m", "STOP": "\033[41;97m", "IDLE": "\033[47;30m"}
ARROWS = "→↗↑↖←↙↓↘"
WIDTH = 100                                   # characters across the map


def read_ply(path: Path) -> np.ndarray:
    data = path.read_bytes()
    end = data.index(b"end_header\n") + len(b"end_header\n")
    n = int(next(l for l in data[:end].decode().splitlines() if l.startswith("element vertex")).split()[-1])
    return np.frombuffer(data[end:end + 12 * n], "<f4").reshape(n, 3)


def draw(run: Path) -> str:
    scene = json.loads((run / "scene3d" / "scene.json").read_text())
    pts = read_ply(run / "scene3d" / "map_points.ply")
    if len(pts) == 0:
        return "waiting for the first LiDAR map ..."
    x0, y0 = pts[:, 0].min() - 0.5, pts[:, 1].min() - 0.5
    x1, y1 = pts[:, 0].max() + 0.5, pts[:, 1].max() + 0.5
    cell = (x1 - x0) / WIDTH                  # metres per character across
    rows = int((y1 - y0) / (2 * cell)) + 1    # a character is about twice as tall as wide
    grid = [[" "] * WIDTH for _ in range(rows)]

    def put(x, y, ch):
        c, r = int((x - x0) / cell), rows - 1 - int((y - y0) / (2 * cell))
        if 0 <= r < rows and 0 <= c < WIDTH:
            grid[r][c] = ch

    floor = pts[pts[:, 2] < 0.05]
    walls = pts[(pts[:, 2] > 0.15) & (pts[:, 2] < 1.5)]
    for x, y in floor[::4, :2]:
        put(x, y, DIM + "." + RESET)
    for x, y in walls[:, :2]:
        put(x, y, DIM + "#" + RESET)
    for _, x, y, _ in scene.get("trajectory", []):
        put(x, y, COL["path"] + "o" + RESET)
    robot = scene.get("robot") or {}
    if robot.get("goal"):
        put(*robot["goal"], COL["goal"] + "*" + RESET)
    for k, lad in enumerate(scene.get("ladders", []), 1):
        key = lad["verdict"] or lad["status"]
        put(*lad["position"], COL.get(key, "") + BOLD + "L" + RESET)
    if robot.get("pose"):
        x, y, yaw = robot["pose"]
        put(x, y, COL["robot"] + ARROWS[int(round(yaw / (math.pi / 4))) % 8] + RESET)

    level = robot.get("guard_level", "-")
    ladders = scene.get("ladders", [])
    views = sum(len(l.get("views", [])) for l in ladders)
    lines = [f"{BOLD} PATROL{RESET} {scene.get('site', '')}   t = {robot.get('t', 0):5.0f} s   "
             f"guard {LEVEL.get(level, '')} {level} {RESET}   {'DONE' if scene.get('done') else 'running'}",
             f" {robot.get('phase', '')}", ""]
    lines += ["".join(row) for row in grid]
    lines += ["", f" ladders {len(ladders)}: " + "  ".join(
        f"{COL.get(l['verdict'] or l['status'], '')}{l['id']} {l['verdict'] or l['status']}{RESET}" for l in ladders),
              f" {views} views with camera pose for perception, {scene['map_points']['count']} LiDAR map points, "
              f"guard stops {scene.get('guard', {}).get('stops', {})}, contacts {scene.get('guard', {}).get('contacts', 0)}",
              f"{DIM} updated {scene.get('updated', '')}   . floor seen  # obstacle  o path  * goal  L ladder{RESET}"]
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    run = Path(sys.argv[1])
    try:
        while True:
            try:
                frame = draw(run)
            except (FileNotFoundError, ValueError, json.JSONDecodeError, StopIteration, struct.error):
                frame = f"waiting for {run}/scene3d/ ..."
            print("\033[H\033[2J" + frame, flush=True)
            time.sleep(2.0)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
