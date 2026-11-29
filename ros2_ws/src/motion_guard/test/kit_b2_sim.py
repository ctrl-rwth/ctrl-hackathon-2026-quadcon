"""The kit's B2, made to walk and to see: the closest test to the real robot we have.

The SMAROBIX kit simulates the B2 with Unitree's own model and scene, but without Unitree's
walking controller (the "sport" service) and without a LiDAR. This node adds exactly those two:

  /api/sport/request  Move (1008) / StopMove (1003), the real Unitree messages
                      -> the body moves at that speed. Kinematic: the legs trot for show,
                         there is no leg physics.
  LiDAR               the bag's 32 rings (measured by Oguz on rosbag2_2026_11_28-00_48_42),
                      on the B2's head -> /scan_cloud (PointCloud2, frame base_link, 10 Hz)
  robot state         -> /lowstate (IMU, motors, battery) and /sportmodestate, 50 Hz

So the REAL motion_guard and sport_bridge run against it unchanged, with drive:=true, as on the
robot. Use its own DDS domain so it never mixes with the kit's simulator (domain 1):

    ROS_DOMAIN_ID=2 DISPLAY=:2 python3 kit_b2_sim.py [--auto] [--headless] [--seconds N]

--auto plays a route by itself (publishes /cmd_vel_nav, like navigation would), again and again.
Window keys (click the view first): arrows = navigation, ENTER stop, SPACE e-stop, R reset.
"""
import argparse
import json
import math
import threading
import time

import mujoco
import numpy as np
import rclpy
from geometry_msgs.msg import Twist
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py.point_cloud2 import create_cloud_xyz32
from std_msgs.msg import Bool, Header, String
from std_srvs.srv import Trigger
from unitree_api.msg import Request
from unitree_go.msg import LowState, SportModeState

SCENE = "/opt/unitree_mujoco/unitree_robots/b2/scene.xml"
DT = 0.02                 # s, 50 Hz
LIDAR_EVERY = 5           # ticks: 10 Hz
BASE_HEIGHT = 0.62        # m, the kit's B2 standing (from /sportmodestate)
STAND = (0.0, 0.67, -1.34)  # hip, thigh, calf (rad): the kit's stand pose (from /lowstate)
MOVE_HOLD = 0.5           # s a Move keeps the robot walking. ASSUMPTION: check on the real B2
LOW_OBSTACLE = 0.12       # m: things lower than this are stepped over, not hit
START = (0.35, 0.0, 0.0)  # x, y, yaw: at 0.0 the rear legs are inside the big block
LIDAR_IN_BASE = (0.34, 0.0, 0.10)  # head of the B2 model; height 0.72 m above the floor as in the bag
LIDAR_ELEVATIONS_DEG = (-52.75, -50.99, -48.19, -45.26, -42.40, -39.11, -36.29, -33.23, -30.41,
                        -27.36, -24.66, -21.62, -18.78, -15.75, -12.75, -9.80, -7.85, -6.49, -5.10,
                        -3.93, -2.65, -1.32, 0.0, 1.32, 2.65, 3.95, 5.43, 6.92, 8.84, 10.86, 12.96,
                        14.86)
LIDAR_AZIMUTH_STEP_DEG = 0.2
LIDAR_BLIND_REAR_DEG = 45.0   # the bag has no points beyond +-135 deg from straight ahead
LIDAR_RANGE = (0.2, 40.0)
LEGS = ("FR", "FL", "RR", "RL")  # Unitree's motor order in LowState

# --auto: (seconds, forward m/s, turn rad/s, caption)
ROUTE = [
    (10.0, 0.5, 0.0, "Walk over three 8 cm bars (stepped over), towards the stairs"),
    (3.0, 0.5, 0.0, "Navigation still asks 0.5 m/s in front of the stairs"),
    (7.0, 0.0, 0.5, "Turn round on the spot"),
    (9.0, 0.5, 0.0, "Walk towards the big block"),
    (2.0, 0.0, 0.0, "End of the route, it starts again"),
]
KEY_SPACE, KEY_R, KEY_ENTER = 32, 82, 257
KEY_RIGHT, KEY_LEFT, KEY_DOWN, KEY_UP = 262, 263, 264, 265


def lidar_rays():
    """Unit ray directions in the LiDAR frame (x forward, z up), skipping the blind rear."""
    az = np.radians(np.arange(-180.0, 180.0, LIDAR_AZIMUTH_STEP_DEG))
    az = az[np.abs(az) <= math.radians(180.0 - LIDAR_BLIND_REAR_DEG)]
    el = np.radians(np.array(LIDAR_ELEVATIONS_DEG))
    A, E = np.meshgrid(az, el)
    return np.column_stack([(np.cos(E) * np.cos(A)).ravel(), (np.cos(E) * np.sin(A)).ravel(),
                            np.sin(E).ravel()])


class KitB2:
    """The B2 in the kit's scene, moved kinematically, with contact check and a LiDAR."""

    def __init__(self):
        self.model = mujoco.MjModel.from_xml_path(SCENE)
        self.data = mujoco.MjData(self.model)
        m = self.model
        self.base = m.body("base_link").id
        self.qadr = {n: m.joint(n).qposadr[0] for n in
                     [f"{leg}_{part}_joint" for leg in LEGS for part in ("hip", "thigh", "calf")]}
        self.root = m.joint("floating_base_joint").qposadr[0]
        # World geoms the legs cannot step over (the floor and the 8 cm bars do not count).
        self.tall = {g for g in range(m.ngeom) if m.geom_bodyid[g] == 0 and m.geom_type[g] != 0
                     and m.geom_pos[g][2] + m.geom_size[g][2] > LOW_OBSTACLE}
        self.rays = lidar_rays()
        self.x = self.y = self.yaw = 0.0
        self.phase = 0.0
        self.set_pose(*START, moving=False)

    def set_pose(self, x, y, yaw, moving):
        q = self.data.qpos
        q[self.root:self.root + 3] = (x, y, BASE_HEIGHT)
        q[self.root + 3:self.root + 7] = (math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2))
        for k, leg in enumerate(LEGS):
            # a light trot for the eye: diagonal pairs (FR+RL, FL+RR) swing together
            ph = self.phase + (0.0 if leg in ("FR", "RL") else math.pi)
            swing = 1.0 if moving else 0.0
            q[self.qadr[f"{leg}_hip_joint"]] = STAND[0]
            q[self.qadr[f"{leg}_thigh_joint"]] = STAND[1] + 0.18 * swing * math.sin(ph)
            q[self.qadr[f"{leg}_calf_joint"]] = STAND[2] - 0.30 * swing * max(0.0, math.sin(ph + math.pi / 2))
        self.data.qvel[:] = 0.0
        mujoco.mj_forward(self.model, self.data)
        self.x, self.y, self.yaw = x, y, yaw

    def touching(self):
        """True if a robot collision geom overlaps something it cannot step over."""
        d, m = self.data, self.model
        for i in range(d.ncon):
            g1, g2 = d.contact[i].geom1, d.contact[i].geom2
            robot1, robot2 = m.geom_bodyid[g1] != 0, m.geom_bodyid[g2] != 0
            if (robot1 and g2 in self.tall) or (robot2 and g1 in self.tall):
                return True
        return False

    def walk(self, vx, vy, wz, dt):
        """Move at the body velocity for dt. Returns False (and stays) if it would hit something."""
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        nx, ny = self.x + (vx * c - vy * s) * dt, self.y + (vx * s + vy * c) * dt
        nyaw = self.yaw + wz * dt
        moving = abs(vx) + abs(vy) + abs(wz) > 1e-6
        old = (self.x, self.y, self.yaw, self.phase)
        self.phase += (math.hypot(vx, vy) * 9.0 + abs(wz) * 2.0) * dt / 0.1
        self.set_pose(nx, ny, nyaw, moving)
        if moving and self.touching():
            self.phase = old[3]
            self.set_pose(old[0], old[1], old[2], False)
            return False
        return True

    def scan(self):
        """One LiDAR revolution: points in the body frame (x forward, y left, z up)."""
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        R = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
        origin = np.array([self.x, self.y, BASE_HEIGHT]) + R @ np.array(LIDAR_IN_BASE)
        world_dirs = np.ascontiguousarray(self.rays @ R.T)
        n = len(self.rays)
        geomid = np.zeros(n, np.int32)
        dist = np.zeros(n)
        group = np.array([1, 0, 0, 0, 0, 0], np.uint8)  # world geoms only (the robot is in 1 and 3)
        mujoco.mj_multiRay(self.model, self.data, origin, world_dirs.reshape(-1), group, 1, -1,
                           geomid, dist, None, n, LIDAR_RANGE[1])
        ok = (geomid >= 0) & (dist > LIDAR_RANGE[0])
        return (np.array(LIDAR_IN_BASE) + self.rays[ok] * dist[ok, None]).astype(np.float32)


class SportService(Node):
    """Plays the robot's side of ROS 2: sport requests in, sensors and state out."""

    def __init__(self):
        super().__init__("kit_b2_sim")
        self.move = (0.0, 0.0, 0.0)
        self.move_time = -1e9
        self.status = None
        self.status_time = -1e9
        self.create_subscription(Request, "/api/sport/request", self.on_request, 10)
        self.create_subscription(String, "/safety/status", self.on_status, 10)
        self.low_pub = self.create_publisher(LowState, "/lowstate", 10)
        self.sport_pub = self.create_publisher(SportModeState, "/sportmodestate", 10)
        self.cloud_pub = self.create_publisher(PointCloud2, "/scan_cloud", 10)
        self.nav_pub = self.create_publisher(Twist, "/cmd_vel_nav", 10)
        self.caption_pub = self.create_publisher(String, "/demo/caption", 10)
        self.estop_pub = self.create_publisher(Bool, "/safety/estop", 10)
        self.reset_client = self.create_client(Trigger, "/safety/reset")

    def on_request(self, msg: Request):
        api = msg.header.identity.api_id
        if api == 1008:
            p = json.loads(msg.parameter or "{}")
            self.move = (float(p.get("x", 0.0)), float(p.get("y", 0.0)), float(p.get("z", 0.0)))
            self.move_time = time.monotonic()
        elif api == 1003:
            self.move, self.move_time = (0.0, 0.0, 0.0), time.monotonic()

    def on_status(self, msg: String):
        self.status = json.loads(msg.data)
        self.status_time = time.monotonic()

    def fresh_status(self):
        """The guard's last status, or None if it is older than 1 s (guard not running)."""
        if self.status is None or time.monotonic() - self.status_time > 1.0:
            return None
        return self.status

    def command(self):
        """The walking command the robot follows now: the last Move, if it is recent enough."""
        if time.monotonic() - self.move_time > MOVE_HOLD:
            return 0.0, 0.0, 0.0
        return self.move

    def publish_state(self, robot: KitB2, vx, vy, wz):
        quat = [math.cos(robot.yaw / 2), 0.0, 0.0, math.sin(robot.yaw / 2)]  # Unitree order w, x, y, z
        low = LowState()
        low.imu_state.quaternion = quat
        low.imu_state.gyroscope = [0.0, 0.0, wz]
        low.imu_state.accelerometer = [0.0, 0.0, 9.81]
        low.imu_state.rpy = [0.0, 0.0, robot.yaw]
        for k, leg in enumerate(LEGS):
            for j, part in enumerate(("hip", "thigh", "calf")):
                motor = low.motor_state[3 * k + j]
                motor.q = float(robot.data.qpos[robot.qadr[f"{leg}_{part}_joint"]])
                motor.temperature = 40
        low.bms_state.soc = 80
        self.low_pub.publish(low)
        sport = SportModeState()
        sport.imu_state.quaternion = quat
        sport.imu_state.rpy = [0.0, 0.0, robot.yaw]
        sport.position = [robot.x, robot.y, BASE_HEIGHT]
        c, s = math.cos(robot.yaw), math.sin(robot.yaw)
        sport.velocity = [vx * c - vy * s, vx * s + vy * c, 0.0]
        sport.yaw_speed = wz
        sport.body_height = BASE_HEIGHT
        self.sport_pub.publish(sport)

    def publish_cloud(self, points):
        header = Header(stamp=self.get_clock().now().to_msg(), frame_id="base_link")
        self.cloud_pub.publish(create_cloud_xyz32(header, points))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--auto", action="store_true", help="play the route by itself, again and again")
    ap.add_argument("--headless", action="store_true", help="no window")
    ap.add_argument("--light", action="store_true", help="draw the B2 as simple shapes (no GPU)")
    ap.add_argument("--seconds", type=float, default=0.0, help="stop after this long (0 = never)")
    a = ap.parse_args()

    rclpy.init()
    ros = SportService()
    executor = SingleThreadedExecutor()
    executor.add_node(ros)
    threading.Thread(target=executor.spin, daemon=True).start()

    robot = KitB2()
    keys = {"v": 0.0, "w": 0.0}
    state = {"tick": 0, "route_start": 0, "points": np.empty((0, 3), np.float32), "caption": "",
             "asked": (0.0, 0.0), "contact": False, "last_line": None}
    route_seconds = sum(r[0] for r in ROUTE)

    def on_key(key):
        clamp = lambda x, lim: max(-lim, min(lim, round(x, 2)))
        if key == KEY_UP:
            keys["v"] = clamp(keys["v"] + 0.1, 0.8)
        elif key == KEY_DOWN:
            keys["v"] = clamp(keys["v"] - 0.1, 0.8)
        elif key == KEY_LEFT:
            keys["w"] = clamp(keys["w"] + 0.2, 1.0)
        elif key == KEY_RIGHT:
            keys["w"] = clamp(keys["w"] - 0.2, 1.0)
        elif key == KEY_ENTER:
            keys.update(v=0.0, w=0.0)
        elif key == KEY_SPACE:
            ros.estop_pub.publish(Bool(data=True))
        elif key == KEY_R:
            ros.reset_client.call_async(Trigger.Request())

    def navigation():
        """What 'navigation' asks for now: the scripted route or the arrow keys."""
        if not a.auto:
            return keys["v"], keys["w"], "keyboard: arrows to drive, SPACE e-stop, R reset"
        t = (state["tick"] - state["route_start"]) * DT
        start = 0.0
        for seconds, v, w, caption in ROUTE:
            if t < start + seconds:
                return v, w, caption
            start += seconds
        state["route_start"] = state["tick"]  # route over: back to the start, play it again
        robot.phase = 0.0
        robot.set_pose(*START, moving=False)
        print("--- the route starts again", flush=True)
        return 0.0, 0.0, ROUTE[0][3]

    def tick(data_lock):
        with data_lock():  # the window reads the same MuJoCo data
            v, w, caption = navigation()
            vx, vy, wz = ros.command()  # what the guard + bridge let through
            moved = robot.walk(vx, vy, wz, DT)
        state["asked"], state["caption"] = (v, w), caption
        if state["tick"] % 2 == 0:  # navigation at 25 Hz
            nav = Twist()
            nav.linear.x, nav.angular.z = v, w
            ros.nav_pub.publish(nav)
            ros.caption_pub.publish(String(data=caption))
        state["contact"] = not moved
        ros.publish_state(robot, vx, vy, wz)
        if state["tick"] % LIDAR_EVERY == 0:
            points = robot.scan()  # world geoms do not move, so no lock needed
            ros.publish_cloud(points)
            band = points[(points[:, 2] > -0.45) & (points[:, 2] < 0.40)
                          & (np.abs(points[:, 0]) < 3.0) & (np.abs(points[:, 1]) < 3.0)]
            state["points"] = np.unique(np.round(band / 0.1), axis=0) * 0.1
        st = ros.fresh_status() or {"level": "no guard", "reasons": []}
        line = (st.get("level"), tuple(r.split()[0] for r in st.get("reasons", [])), caption,
                state["contact"])
        if line != state["last_line"]:
            print(f"t={state['tick'] * DT:6.1f}s  {caption[:46]:<46} asked v{v:+.2f} w{w:+.2f}  "
                  f"robot v{vx:+.2f} w{wz:+.2f}  guard {st.get('level', '-')} {', '.join(st.get('reasons', []))}"
                  f"{'  CONTACT' if state['contact'] else ''}", flush=True)
            state["last_line"] = line
        state["tick"] += 1

    def draw(scn):
        scn.ngeom = 0
        level = (ros.fresh_status() or {}).get("level", "IDLE")
        c, s = math.cos(robot.yaw), math.sin(robot.yaw)
        mat = np.array([c, -s, 0, s, c, 0, 0, 0, 1], dtype=float)

        def box(bx, by, bz, half, rgba):
            if scn.ngeom >= scn.maxgeom:
                return
            pos = np.array([robot.x + c * bx - s * by, robot.y + s * bx + c * by, bz])
            mujoco.mjv_initGeom(scn.geoms[scn.ngeom], mujoco.mjtGeom.mjGEOM_BOX,
                                np.array(half, float), pos, mat, np.array(rgba, np.float32))
            scn.ngeom += 1

        box(0.825, 0.0, 0.005, (0.225, 0.40, 0.003), (0.85, 0.2, 0.15, 0.8 if level == "STOP" else 0.35))
        box(1.425, 0.0, 0.005, (0.375, 0.40, 0.003), (0.95, 0.7, 0.1, 0.75 if level == "SLOW" else 0.25))
        for bx, by, bz in state["points"][:700]:
            box(bx, by, BASE_HEIGHT + bz, (0.03, 0.03, 0.03), (0.15, 0.55, 0.9, 0.9))

    def texts():
        st = ros.fresh_status() or {"level": "no guard", "reasons": []}
        vx, _, wz = ros.command()
        return (f"guard {st.get('level', 'waiting for /safety/status')}  {', '.join(st.get('reasons', []))[:55]}\n"
                f"navigation asks  v {state['asked'][0]:+.2f} m/s   w {state['asked'][1]:+.2f} rad/s\n"
                f"robot walks      v {vx:+.2f} m/s   w {wz:+.2f} rad/s\n"
                f"{'CONTACT: the robot hit something' if state['contact'] else ''}\n{state['caption'][:60]}")

    print(__doc__, flush=True)
    end = time.monotonic() + a.seconds if a.seconds else None
    stop = threading.Event()

    def simulate(data_lock):
        """The robot's own clock: 50 Hz in real time, whatever the window is doing.
        A slow window must never make the robot's data late, or the guard (rightly) stops it."""
        while not stop.is_set() and (end is None or time.monotonic() < end):
            t0 = time.perf_counter()
            tick(data_lock)
            time.sleep(max(0.0, DT - (time.perf_counter() - t0)))
        stop.set()

    sim_lock = threading.Lock()  # guards robot.data between the simulation and the copy below
    try:
        if a.headless:
            simulate(lambda: sim_lock)
        else:
            import mujoco.viewer
            # The window gets its own copy of the data: its (slow, software) rendering holds the
            # viewer's lock, and the simulation must never wait for it.
            view_data = mujoco.MjData(robot.model)
            with mujoco.viewer.launch_passive(robot.model, view_data, key_callback=on_key,
                                              show_left_ui=False, show_right_ui=False) as viewer:
                viewer.cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
                viewer.cam.trackbodyid = robot.base
                # behind the robot, a little to its left, looking along +x (the stairs)
                viewer.cam.distance, viewer.cam.elevation, viewer.cam.azimuth = 5.5, -30, -35
                viewer.opt.geomgroup[3] = 0  # hide the collision shapes
                if a.light:  # simple shapes instead of the B2's meshes: much faster without a GPU
                    viewer.opt.geomgroup[1], viewer.opt.geomgroup[3] = 0, 1
                threading.Thread(target=simulate, args=(lambda: sim_lock,), daemon=True).start()
                while viewer.is_running() and not stop.is_set():
                    with sim_lock:
                        qpos = robot.data.qpos.copy()
                    with viewer.lock():
                        view_data.qpos[:] = qpos
                        mujoco.mj_forward(robot.model, view_data)
                        draw(viewer.user_scn)
                    # Outside the lock: set_texts takes the viewer's lock itself (inside, it can deadlock).
                    viewer.set_texts((mujoco.mjtFontScale.mjFONTSCALE_150,
                                      mujoco.mjtGridPos.mjGRID_TOPLEFT, texts(), ""))
                    viewer.sync()
                    time.sleep(0.1)  # 10 frames per second is enough to watch
                stop.set()
    except KeyboardInterrupt:
        stop.set()
    finally:
        executor.shutdown()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
