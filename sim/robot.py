"""The simulated robot: pose control, D457 camera, Helios-style LiDAR.

Walking is NOT simulated. The base is moved kinematically (we set its pose), the legs are held
in Unitree's stand pose with a small stepping animation while it moves. This is a stage for the
perception pipeline, not a locomotion test: slip, sway and gait bounce of the real robot are
missing, so angle and depth numbers measured here are optimistic.

Sensor model:
  camera  1280 x 800 RGB, 65 deg vertical FOV (D457 RGB sheet value), depth from the same
          pose with the D457 minimum range (0.52 m) and 2 % at 4 m error as invalid/noise.
          Depth is rendered from the colour camera, i.e. already aligned to colour.
          CONFIRM on the real robot: whether depth is published aligned.
  lidar   32 rings, vertical FOV selectable (1615: -16..+15 deg; 5515: -55..+15 deg), range 0.3-30 m,
          cloud in the lidar frame (x forward, z up), with ring and relative time per point.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import mujoco
import numpy as np

from . import layout as L
from . import scene

D457_MIN_DEPTH_M = 0.52
D457_MAX_DEPTH_M = 6.0
D457_DEPTH_SIGMA_AT_4M = 0.02     # fraction of range: "below 2 % at 4 m" (organisers' sheet)
LIDAR_FOV_DEG = {"1615": (-16.0, 15.0), "5515": (-55.0, 15.0)}
ROBOT_RADIUS = 0.42               # m, circle around the body incl. legs, used for collision
FOOT_GEOMS = ("FL_foot", "FR_foot", "RL_foot", "RR_foot")


@dataclass
class Pose2D:
    x: float
    y: float
    yaw: float                    # rad


@dataclass
class Frame:
    t: float
    pose: Pose2D
    rgb: np.ndarray               # H x W x 3 uint8
    depth: np.ndarray             # H x W float32 metres, 0 = invalid
    camera_T_world: np.ndarray    # 4x4, camera frame = x right, y down, z forward (ROS optical)
    intrinsics: tuple[float, float, float, float]   # fx fy cx cy


class SimRobot:
    def __init__(self, site: L.Site | None = None, build_dir=scene.DEFAULT_BUILD_DIR, lidar_variant: str = "1615",
                 lidar_azimuth_step_deg: float = 0.4, seed: int = 0):
        self.site = site or L.default_site()
        self.model, self.info = scene.build(self.site, build_dir)
        self.data = mujoco.MjData(self.model)
        m = self.model
        self.rng = np.random.default_rng(seed)
        self.base_id = m.body(scene.ROBOT_PREFIX + "base_link").id
        self.head_id = m.body(scene.ROBOT_PREFIX + "sensor_head").id
        self.cam_id = m.camera(scene.ROBOT_PREFIX + "d457").id
        self._joint0 = m.joint(scene.ROBOT_PREFIX + "floating_base_joint").qposadr[0]
        # The box stand-in has no legs: then there is nothing to pose or animate.
        self._leg_qadr = ([m.joint(scene.ROBOT_PREFIX + n).qposadr[0] for n in self._leg_joint_names()]
                          if self.info["is_b2_model"] else [])
        self._phase = 0.0
        self.pose = Pose2D(*self.site.start_pose)
        self.time = 0.0
        self._renderer: mujoco.Renderer | None = None
        self._rays = self._lidar_rays(lidar_variant, lidar_azimuth_step_deg)
        # Only world geoms (group 0) are visible to the LiDAR; the robot's own geoms are in other groups.
        self._geomgroup = np.array([1, 0, 0, 0, 0, 0], np.uint8)
        self._place_head()
        self.set_pose(self.pose.x, self.pose.y, self.pose.yaw)

    # ------------------------------------------------------------------ setup
    @staticmethod
    def _leg_joint_names() -> list[str]:
        return [f"{leg}_{j}_joint" for leg in ("FR", "FL", "RR", "RL") for j in ("hip", "thigh", "calf")]

    def _stand_base_height(self) -> float:
        """Base height at which the feet of the stand pose touch the floor."""
        m, d = self.model, mujoco.MjData(self.model)
        for a, q in zip(self._leg_qadr, scene.STAND_POSE):
            d.qpos[a] = q
        d.qpos[self._joint0 + 2] = 1.0
        d.qpos[self._joint0 + 3] = 1.0
        mujoco.mj_kinematics(m, d)
        lows = []
        for g in range(m.ngeom):
            if m.geom_bodyid[g] and m.body(m.geom_bodyid[g]).name.endswith("_calf") and m.geom_type[g] == mujoco.mjtGeom.mjGEOM_SPHERE:
                lows.append(d.geom_xpos[g][2] - m.geom_size[g][0])
        if not lows:
            return 0.55
        return 1.0 - min(lows)

    def _place_head(self) -> None:
        """Put the sensor head so that the camera is CAMERA_HEIGHT above the floor when standing."""
        self.base_z = self._stand_base_height() if self.info["is_b2_model"] else 0.6
        m = self.model
        head_z_in_base = scene.LIDAR_HEIGHT - self.base_z
        m.body_pos[self.head_id] = [scene.HEAD_X, 0.0, head_z_in_base]

    def _lidar_rays(self, variant: str, az_step_deg: float) -> np.ndarray:
        lo, hi = LIDAR_FOV_DEG[variant]
        el = np.radians(np.linspace(lo, hi, 32))
        az = np.radians(np.arange(0.0, 360.0, az_step_deg))
        A, E = np.meshgrid(az, el)                              # (32, n_az)
        d = np.stack([np.cos(E) * np.cos(A), np.cos(E) * np.sin(A), np.sin(E)], -1)
        self._ring = np.repeat(np.arange(32)[:, None], len(az), 1).ravel()
        self._rel_time = np.tile(np.linspace(0.0, 0.1, len(az), endpoint=False), (32, 1)).ravel()
        return d.reshape(-1, 3)

    # ------------------------------------------------------------------ pose
    def collides(self, x: float, y: float) -> bool:
        """True if a circle of ROBOT_RADIUS at (x, y) overlaps a wall, obstacle or ladder footprint."""
        x0, y0, x1, y1 = self.site.bounds
        if not (x0 + ROBOT_RADIUS < x < x1 - ROBOT_RADIUS and y0 + ROBOT_RADIUS < y < y1 - ROBOT_RADIUS):
            return True
        for (cx, cy), (sx, sy), yaw in self.site.footprints():
            c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
            dx, dy = x - cx, y - cy
            lx, ly = c * dx + s * dy, -s * dx + c * dy
            ex, ey = max(abs(lx) - sx / 2, 0.0), max(abs(ly) - sy / 2, 0.0)
            if ex * ex + ey * ey < ROBOT_RADIUS ** 2:
                return True
        return False

    def set_pose(self, x: float, y: float, yaw: float, stepping: float = 0.0) -> None:
        """Teleport the base to (x, y, yaw). `stepping` in [0, 1] scales the leg animation."""
        yaw = wrap_angle(yaw)
        self.pose = Pose2D(x, y, yaw)
        q = self.data.qpos
        j = self._joint0
        q[j:j + 3] = (x, y, self.base_z)
        q[j + 3:j + 7] = (math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2))
        legs = scene.STAND_POSE.copy()
        if stepping > 0:
            for k in range(4):                       # diagonal pairs in phase: a trot
                ph = self._phase + (0.0 if k in (0, 3) else math.pi)
                legs[3 * k + 1] += 0.18 * stepping * math.sin(ph)
                legs[3 * k + 2] -= 0.30 * stepping * max(0.0, math.sin(ph + math.pi / 2))
        for a, v in zip(self._leg_qadr, legs):
            q[a] = v
        self.data.qvel[:] = 0
        mujoco.mj_forward(self.model, self.data)

    def move_to(self, x: float, y: float, yaw: float, dt: float = 0.1, check: bool = True) -> bool:
        """Move to a pose if it is free; `dt` seconds pass. Returns False (and stays) if it would collide."""
        self.time += dt
        if check and self.collides(x, y):
            return False
        step = math.hypot(x - self.pose.x, y - self.pose.y)
        self._phase += step * 9.0 + abs(wrap_angle(yaw - self.pose.yaw)) * 2.0
        self.set_pose(x, y, yaw, stepping=1.0 if step > 1e-4 or abs(wrap_angle(yaw - self.pose.yaw)) > 1e-4 else 0.0)
        return True

    def drive(self, v: float, w: float, dt: float = 0.1, lateral: float = 0.0) -> bool:
        """Velocity command in the body frame: forward `v`, sideways `lateral` (m/s), turn `w` (rad/s).
        Slides along obstacles instead of stopping dead."""
        p = self.pose
        yaw = p.yaw + w * dt
        c, s = math.cos(p.yaw), math.sin(p.yaw)
        dx, dy = (v * c - lateral * s) * dt, (v * s + lateral * c) * dt
        t = self.time
        for tx, ty in ((p.x + dx, p.y + dy), (p.x + dx, p.y), (p.x, p.y + dy), (p.x, p.y)):
            self.time = t
            if self.move_to(tx, ty, yaw, dt):
                return (tx, ty) != (p.x, p.y) or w != 0.0
        return False

    # ------------------------------------------------------------------ sensors
    def _get_renderer(self) -> mujoco.Renderer:
        if self._renderer is None:
            w, h = scene.CAMERA_RES
            self._renderer = mujoco.Renderer(self.model, h, w)
        return self._renderer

    def intrinsics(self) -> tuple[float, float, float, float]:
        w, h = scene.CAMERA_RES
        fy = (h / 2) / math.tan(math.radians(scene.CAMERA_FOVY_DEG) / 2)
        return fy, fy, w / 2, h / 2          # square pixels: fx = fy

    def camera_T_world(self) -> np.ndarray:
        """Pose of the camera in the world, ROS optical convention (x right, y down, z forward)."""
        R = self.data.cam_xmat[self.cam_id].reshape(3, 3)      # MuJoCo camera: x right, y up, -z forward
        T = np.eye(4)
        T[:3, :3] = R @ np.diag([1.0, -1.0, -1.0])
        T[:3, 3] = self.data.cam_xpos[self.cam_id]
        return T

    def capture(self) -> Frame:
        r = self._get_renderer()
        cam = scene.ROBOT_PREFIX + "d457"
        r.update_scene(self.data, camera=cam)
        rgb = r.render().copy()
        r.enable_depth_rendering()
        r.update_scene(self.data, camera=cam)
        depth = r.render().copy()
        r.disable_depth_rendering()
        # MuJoCo returns the distance along the optical axis (z-depth), like a depth camera.
        noise = self.rng.normal(0.0, 1.0, depth.shape) * depth * D457_DEPTH_SIGMA_AT_4M * (depth / 4.0)
        depth = depth + noise
        far = scene_far(self.model)
        depth[(depth < D457_MIN_DEPTH_M) | (depth > D457_MAX_DEPTH_M) | (depth > far * 0.98)] = 0.0
        return Frame(self.time, Pose2D(**vars(self.pose)), rgb, depth.astype(np.float32),
                     self.camera_T_world(), self.intrinsics())

    def lidar_scan(self, noise_m: float = 0.015) -> dict:
        """One revolution from the current pose. Points are in the lidar frame (x forward, z up)."""
        m, d = self.model, self.data
        origin = d.site_xpos[m.site(scene.ROBOT_PREFIX + "lidar").id].copy()
        R = d.site_xmat[m.site(scene.ROBOT_PREFIX + "lidar").id].reshape(3, 3)
        vec = (self._rays @ R.T).astype(np.float64)
        n = len(vec)
        geomid = np.zeros(n, np.int32)
        dist = np.zeros(n)
        mujoco.mj_multiRay(m, d, origin, vec.reshape(-1), self._geomgroup, 1, -1, geomid, dist, None, n, 30.0)
        ok = (dist > 0.3) & (geomid >= 0)
        rng = dist[ok] + self.rng.normal(0.0, noise_m, ok.sum())
        pts = self._rays[ok] * rng[:, None]
        return {"xyz": pts.astype(np.float32), "ring": self._ring[ok].astype(np.uint8),
                "time": self._rel_time[ok].astype(np.float32), "origin_world": origin, "R_world_lidar": R.copy()}

    def gravity_up_in_camera(self) -> np.ndarray:
        """Unit vector 'up' in the optical camera frame (what the D457 IMU would give; no noise)."""
        T = self.camera_T_world()
        return T[:3, :3].T @ np.array([0.0, 0.0, 1.0])

    def overview(self, width: int = 1280, height: int = 800) -> np.ndarray:
        r = mujoco.Renderer(self.model, height, width)
        r.update_scene(self.data, camera="overview")
        img = r.render().copy()
        r.close()
        return img

    def close(self) -> None:
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None


def scene_far(model: mujoco.MjModel) -> float:
    return float(model.vis.map.zfar * model.stat.extent)


def wrap_angle(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi
