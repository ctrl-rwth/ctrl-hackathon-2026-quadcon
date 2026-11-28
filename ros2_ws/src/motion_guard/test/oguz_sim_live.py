"""Watch the guard live in Oguz's MuJoCo site: a 3D window, the B2, real ladders, the LiDAR.

    mjpython oguz_sim_live.py --oguz ../oguz-sim            # macOS (mjpython comes with mujoco)
    python   oguz_sim_live.py --oguz ../oguz-sim            # Linux
    options: --auto      play the route from oguz_sim_check.py by itself, again and again
             --no-guard  same, but commands go straight to the robot (to compare)
             --headless  no window: print the decisions only (for tests)

Keys (click the 3D view first), as in Oguz's tools/sim_teleop.py:
    UP / DOWN    faster forward / backward      LEFT / RIGHT   turn
    , / .        sidestep left / right          ENTER          stop
    SPACE        e-stop                         R              reset the e-stop

In the window: the guard's stop zone (red) and slow zone (yellow) on the floor in front of the
robot, and a small cube for each 10 cm cell where the LiDAR sees something at obstacle height.
Top left: the guard's state. The same Python code runs in the ROS 2 node on the robot.
"""
import argparse
import math
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # this package (motion_guard)
sys.path.insert(0, str(HERE))         # oguz_sim_check.py, for the scripted route

DT = 0.05          # s per tick: 20 Hz like the guard node
LIDAR_EVERY = 2    # one LiDAR revolution every 2 ticks = 10 Hz
KEY_SPACE, KEY_R, KEY_ENTER = 32, 82, 257
KEY_RIGHT, KEY_LEFT, KEY_DOWN, KEY_UP, KEY_COMMA, KEY_PERIOD = 262, 263, 264, 265, 44, 46
RED, YELLOW, GREEN = (0.85, 0.2, 0.15), (0.95, 0.7, 0.1), (0.2, 0.7, 0.3)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--oguz", required=True, help="folder with Oguz's code (branch oguz/sim-e2e)")
    ap.add_argument("--auto", action="store_true", help="play the scripted route by itself")
    ap.add_argument("--no-guard", action="store_true", help="send commands straight to the robot")
    ap.add_argument("--headless", action="store_true", help="no window, print the decisions only")
    ap.add_argument("--seconds", type=float, default=0.0, help="stop after this long (0 = never)")
    a = ap.parse_args()
    sys.path.insert(0, str(Path(a.oguz).resolve()))

    import mujoco
    from sim import layout as L
    from sim.robot import SimRobot
    from motion_guard.cloud_utils import side_distances
    from motion_guard.guard_core import GuardConfig, Inputs, MotionGuard, Velocity, tilt_from_quaternion
    import oguz_sim_check as route

    robot = SimRobot(site=L.default_site(), build_dir=Path(a.oguz) / "out" / "sim_build", seed=1)
    if a.auto:
        robot.set_pose(*route.START)
    guard = MotionGuard(GuardConfig())
    inputs = Inputs(now=0.0)
    keys = {"v": 0.0, "w": 0.0, "lat": 0.0}
    state = {"estop": False, "points": np.empty((0, 3)), "decision": None, "last_level": None,
             "start_tick": 0}  # tick at which the scripted route (re)started
    route_seconds = sum(row[0] for row in route.SCRIPT)
    clamp = lambda x, lim: max(-lim, min(lim, round(x, 2)))

    def on_key(key):
        if key == KEY_UP:
            keys["v"] = clamp(keys["v"] + 0.1, 1.0)
        elif key == KEY_DOWN:
            keys["v"] = clamp(keys["v"] - 0.1, 1.0)
        elif key == KEY_LEFT:
            keys["w"] = clamp(keys["w"] + 0.2, 1.2)
        elif key == KEY_RIGHT:
            keys["w"] = clamp(keys["w"] - 0.2, 1.2)
        elif key == KEY_COMMA:
            keys["lat"] = clamp(keys["lat"] + 0.1, 0.5)
        elif key == KEY_PERIOD:
            keys["lat"] = clamp(keys["lat"] - 0.1, 0.5)
        elif key == KEY_ENTER:
            keys.update(v=0.0, w=0.0, lat=0.0)
        elif key == KEY_SPACE:
            state["estop"] = True
        elif key == KEY_R:
            state["estop"] = False

    def scripted_command(t):
        """(vx, vy, wz, lidar works?, phase) of the scripted route at time t."""
        start = 0.0
        for seconds, vx, wz, lidar_ok, phase in route.SCRIPT:
            if t < start + seconds:
                return vx, 0.0, wz, lidar_ok, phase
            start += seconds
        return 0.0, 0.0, 0.0, True, "End of the route"

    def step(tick):
        """One control cycle: read the sensors, ask the guard, move the robot."""
        t = round(tick * DT, 3)
        if a.auto:
            vx, vy, wz, lidar_ok, phase = scripted_command(round((tick - state["start_tick"]) * DT, 3))
        else:
            vx, vy, wz, lidar_ok, phase = keys["v"], keys["lat"], keys["w"], True, "keyboard"
        asked = Velocity(vx, vy, wz)

        if tick % LIDAR_EVERY == 0 and lidar_ok:
            points = route.scan_in_body_frame(robot)
            g = route.GUARD
            inputs.distances = side_distances(points, g["half_length"], g["half_width"], g["z_min"],
                                              g["z_max"], g["margin"], g["ignore"])
            inputs.cloud_time = t
            band = points[(points[:, 2] > g["z_min"]) & (points[:, 2] < g["z_max"])
                          & (np.abs(points[:, 0]) < 3.0) & (np.abs(points[:, 1]) < 3.0)]
            state["points"] = np.unique(np.round(band / 0.1), axis=0) * 0.1  # 10 cm cells
        elif not lidar_ok:
            state["points"] = np.empty((0, 3))

        w, x, y, z = robot.data.xquat[robot.base_id]
        inputs.now, inputs.cmd, inputs.cmd_time = t, asked, t
        inputs.tilt_deg, inputs.state_time = tilt_from_quaternion(w, x, y, z), t
        inputs.estop = state["estop"]
        if a.no_guard:
            from motion_guard.guard_core import Decision
            decision = Decision(asked, "NO GUARD", [])
        else:
            decision = guard.step(inputs)
        before = (robot.pose.x, robot.pose.y)
        out = decision.cmd
        robot.drive(out.x, out.wz, DT, lateral=out.y)
        moved = math.hypot(robot.pose.x - before[0], robot.pose.y - before[1])
        blocked = abs(out.x) > 0 and moved < 0.5 * abs(out.x) * DT
        if blocked:
            decision.reasons = decision.reasons + ["CONTACT: the robot hit something"]
        state["decision"], state["phase"], state["asked"] = decision, phase, asked

        # Terminal: one line when the state or the kind of reason changes (not every centimetre).
        kind = (decision.level, tuple(r.split()[0] for r in decision.reasons), phase)
        if kind != state["last_level"]:
            print(f"t={t:5.1f}s  {phase[:44]:<44} asked v{vx:+.2f} w{wz:+.2f}  "
                  f"allowed v{out.x:+.2f} w{out.wz:+.2f}  {decision.level} {', '.join(decision.reasons)}")
            state["last_level"] = kind

    def draw(scn):
        """Guard zones and LiDAR cells into a MuJoCo scene (the window's extra geoms)."""
        scn.ngeom = 0
        p, d = robot.pose, state["decision"]
        level = d.level if d else "IDLE"
        c, s = math.cos(p.yaw), math.sin(p.yaw)
        mat = np.array([c, -s, 0, s, c, 0, 0, 0, 1], dtype=float)

        def box(center_body, half, rgba):
            if scn.ngeom >= scn.maxgeom:
                return
            bx, by, bz = center_body
            pos = np.array([p.x + c * bx - s * by, p.y + s * bx + c * by, bz])
            mujoco.mjv_initGeom(scn.geoms[scn.ngeom], mujoco.mjtGeom.mjGEOM_BOX,
                                np.array(half, dtype=float), pos, mat, np.array(rgba, dtype=np.float32))
            scn.ngeom += 1

        stop_alpha = 0.75 if level == "STOP" else 0.35
        slow_alpha = 0.7 if level == "SLOW" else 0.25
        box((0.825, 0.0, 0.01), (0.225, 0.40, 0.004), (*RED, stop_alpha))     # 0.60..1.05 m
        box((1.425, 0.0, 0.01), (0.375, 0.40, 0.004), (*YELLOW, slow_alpha))  # 1.05..1.80 m
        base_z = float(robot.data.xpos[robot.base_id][2])
        for bx, by, bz in state["points"][:600]:
            box((bx, by, base_z + bz), (0.03, 0.03, 0.03), (0.15, 0.55, 0.9, 0.9))

    def status_text():
        d = state.get("decision")
        if d is None:
            return "starting", ""
        dist = inputs.distances
        front = "free" if dist is None or math.isinf(dist.front) else f"{dist.front:.2f} m"
        left = (f"{d.level}  {', '.join(d.reasons)[:60]}\n"
                f"asked   {state['asked'].x:+.2f} m/s  {state['asked'].wz:+.2f} rad/s\n"
                f"allowed {d.cmd.x:+.2f} m/s  {d.cmd.wz:+.2f} rad/s\n"
                f"front {front}   e-stop {'ON' if state['estop'] else 'off'}\n{state['phase'][:60]}")
        return left, ""

    print(__doc__)
    t_end = time.monotonic() + a.seconds if a.seconds else None
    tick = 0
    if a.headless:
        scn = mujoco.MjvScene(robot.model, maxgeom=2000)  # exercise the drawing code too
        while t_end is None or time.monotonic() < t_end:
            step(tick)
            draw(scn)
            tick += 1
            if a.auto and tick * DT > route_seconds + 1.0:
                break
        robot.close()
        return 0

    import mujoco.viewer
    with mujoco.viewer.launch_passive(robot.model, robot.data, key_callback=on_key,
                                      show_left_ui=False, show_right_ui=False) as viewer:
        viewer.cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
        viewer.cam.trackbodyid = robot.base_id
        # Behind the robot and above it (azimuth 0 looks along +x, where the route starts going).
        viewer.cam.distance, viewer.cam.elevation, viewer.cam.azimuth = 6.0, -50, -20
        viewer.opt.geomgroup[3] = 0  # hide the B2's collision boxes
        while viewer.is_running() and (t_end is None or time.monotonic() < t_end):
            t0 = time.perf_counter()
            with viewer.lock():
                step(tick)
                draw(viewer.user_scn)
            left, right = status_text()
            viewer.set_texts((mujoco.mjtFontScale.mjFONTSCALE_150, mujoco.mjtGridPos.mjGRID_TOPLEFT,
                              left, right))
            viewer.sync()
            tick += 1
            if a.auto and (tick - state["start_tick"]) * DT > route_seconds + 3.0:
                with viewer.lock():
                    robot.set_pose(*route.START)  # play the route again, as long as the window is open
                state["start_tick"] = tick
                print("--- the route starts again")
            time.sleep(max(0.0, DT - (time.perf_counter() - t0)))
    robot.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
