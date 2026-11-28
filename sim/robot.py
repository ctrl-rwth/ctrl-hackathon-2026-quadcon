"""The simulated robot: pose control, the D457 (colour + depth), the LiDAR and the IMU.

Walking is NOT simulated. The base is moved kinematically (we set its pose), the legs are held
in Unitree's stand pose with a small stepping animation, and the body gets the pitch, roll and
height oscillation that the organisers' bag shows while the real robot walks. This is a stage
for the perception pipeline, not a locomotion test: there is no slip and no foot-strike shock.

What each sensor does is set by `sim/sensors.py` (preset BAG: the bag's real values).

  colour  rendered through the real intrinsics, then lens distortion, motion blur from the turn
          rate, exposure variation and pixel noise.
  depth   rendered from its own camera 59 mm to the side (NOT aligned to colour), then
          foreground fattening, the stereo shadow (no depth where the second imager cannot see),
          range noise growing with z squared, speckle holes and the range limits.
  lidar   one revolution in firing order with the real ring angles; the pose can change during
          the revolution, so the scan is skewed like a real one and has a time per point.
  imu     orientation, angular velocity and specific force of the body. The orientation and the
          rates follow the simulated motion; the acceleration is gravity plus noise only.

Optional: people walking through the site (`SimRobot(people=2)`, sim/people.py), which the
sensors see and which the robot can collide with. Collisions are counted (`collisions`, see
`drive`). Disturbances of the base's response to commands are in sim/disturb.py and SimBase.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence, Union

import cv2
import mujoco
import numpy as np

from ssp.motion import rotation_vector

from . import layout as L
from . import scene
from . import sensors as S
from .people import Crowd, Walker, walkers as plan_walkers

ROBOT_RADIUS = 0.42               # m, circle around the body incl. legs, used for collision
G = 9.81

OBSTACLE = "obstacle"             # Collision.kind: wall, box, ladder, fixture or the site boundary
PERSON = "person"                 # Collision.kind: one of the people walking through the site


@dataclass
class Pose2D:
    x: float
    y: float
    yaw: float                    # rad


@dataclass
class Frame:
    t: float
    pose: Pose2D                  # true pose of the body
    rgb: np.ndarray               # H x W x 3 uint8, as the colour camera delivers it (distorted)
    depth: np.ndarray             # depth sensor's own grid, float32 metres, 0 = no depth
    colour_T_world: np.ndarray    # 4x4 pose of the colour optical frame in the world (truth)
    depth_T_world: np.ndarray     # 4x4 pose of the depth optical frame in the world (truth)
    yaw_rate: float = 0.0

    @property
    def camera_T_world(self) -> np.ndarray:
        return self.colour_T_world

    def up_in_colour(self) -> np.ndarray:
        """Unit vector 'up' in the colour optical frame (truth; the pipeline has to estimate it)."""
        return self.colour_T_world[:3, :3].T @ np.array([0.0, 0.0, 1.0])


@dataclass(frozen=True)
class Collision:
    """The start of one contact between the robot and something (see SimRobot.drive)."""
    t: float                                        # simulator time at the start of the step
    kind: str                                       # OBSTACLE or PERSON
    what: str                                       # name of the box, wall, ladder body or fixture, "site boundary", or the person
    velocity: tuple[float, float, float]            # (vx, vy, wz) in the body frame the base executed in that step
    command: Optional[tuple[float, float, float]]   # what the stack commanded (after watchdog and limits), if known
    pose: tuple[float, float, float]                # true (x, y, yaw) at the start of the step


def wrap_angle(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


def _rot_zyx(yaw: float, pitch: float, roll: float) -> np.ndarray:
    """Body orientation: yaw about z, then pitch about y (+ = nose down), then roll about x."""
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1.0]])
    Ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    Rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    return Rz @ Ry @ Rx


class SimRobot:
    """`people`: how many people walk through the site (routes drawn from `people_seed`, see
    sim/people.walkers), or the walkers themselves. 0 (the default) builds exactly the robot and
    site without people: same model, same scans, images and random numbers."""

    def __init__(self, site: L.Site | None = None, build_dir=scene.DEFAULT_BUILD_DIR,
                 sensors: S.Sensors | None = None, seed: int = 0,
                 people: Union[int, Sequence[Walker]] = 0, people_seed: int = 0):
        self.site = site or L.default_site()
        self.sensors = sensors or S.active()
        if isinstance(people, int):
            people = plan_walkers(self.site, people, people_seed)
        self.crowd = Crowd(people)
        self.model, self.info = scene.build(self.site, build_dir, self.sensors, walkers=self.crowd.walkers)
        self.data = mujoco.MjData(self.model)
        self.collisions: list[Collision] = []
        self.contact_steps = 0                                 # steps in which the robot was in contact (all kinds)
        self._contacts: set[tuple[str, str]] = set()           # (kind, what) touched in the last step
        self._named_footprints = self._footprint_names()
        self._person_mocap = [self.model.body(scene.PEOPLE_PREFIX + w.name).mocapid[0] for w in self.crowd.walkers]
        self._write_people(self.data)
        self._scratch = mujoco.MjData(self.model)          # for poses inside a LiDAR revolution
        m = self.model
        self.rng = np.random.default_rng(seed)
        P = scene.ROBOT_PREFIX
        self.base_id = m.body(P + "base_link").id
        self.head_id = m.body(P + "sensor_head").id
        self.cam_id = m.camera(P + "d457_colour").id
        self.depth_cam_id = m.camera(P + "d457_depth").id
        self.lidar_site = m.site(P + "lidar").id
        self._joint0 = m.joint(P + "floating_base_joint").qposadr[0]
        # The box stand-in has no legs: then there is nothing to pose or animate.
        self._leg_qadr = ([m.joint(P + n).qposadr[0] for n in self._leg_joint_names()]
                          if self.info["is_b2_model"] else [])
        self._phase = 0.0
        self.time = 0.0
        self.yaw_rate = 0.0
        self.pitch_rate = 0.0
        self._renderers: dict[tuple[int, int], mujoco.Renderer] = {}
        self._pad = scene.colour_pad(self.sensors)
        self._maps = S.distortion_maps(self.sensors.colour, self._pad)
        self._rays = S.lidar_rays(self.sensors)
        # Only world geoms (group 0) are visible to the LiDAR; the robot's own geoms are in other groups.
        self._geomgroup = np.array([1, 0, 0, 0, 0, 0], np.uint8)
        self._ladder_of_geom = self._ladder_lookup()
        self._place_head()
        self.pose = Pose2D(*self.site.start_pose)
        self._attitude = (0.0, 0.0)                            # pitch, roll of the body, rad
        self.set_pose(self.pose.x, self.pose.y, self.pose.yaw)
        self._imu_prev = self._imu_state()
        self._imu_velocity = np.zeros(3)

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
        lows = [d.geom_xpos[g][2] - m.geom_size[g][0] for g in range(m.ngeom)
                if m.geom_bodyid[g] and m.body(m.geom_bodyid[g]).name.endswith("_calf")
                and m.geom_type[g] == mujoco.mjtGeom.mjGEOM_SPHERE]
        return 1.0 - min(lows) if lows else 0.55

    def _place_head(self) -> None:
        """Put the sensor head so that the LiDAR is `lidar_height_m` above the floor when standing."""
        self.base_z = self._stand_base_height() if self.info["is_b2_model"] else 0.6
        self.model.body_pos[self.head_id] = [scene.HEAD_X, 0.0, self.sensors.lidar_height_m - self.base_z]

    def _ladder_lookup(self) -> np.ndarray:
        """geom id -> 1 + index of the ladder it belongs to in site.ladders, 0 for everything else."""
        m = self.model
        index = {f"ladder_{lad.ladder_id}": k + 1 for k, lad in enumerate(self.site.ladders)}
        return np.array([index.get(m.body(m.geom_bodyid[g]).name, 0) for g in range(m.ngeom)], np.int32)

    def _footprint_names(self) -> list[str]:
        """A name for every entry of site.footprints(), in the same order."""
        site = self.site
        names = [b.name for b in (*site.boxes, *site.distractors)] + [f"ladder_{l.ladder_id}" for l in site.ladders]
        if site.fixtures:
            from .fixtures import footprint
            names += [f.name for f in site.fixtures if footprint(f) is not None]
        return names

    def _write_people(self, data: mujoco.MjData) -> None:
        """Put the people's bodies where the crowd says they are (no kinematics: call mj_forward after)."""
        for mocap, (x, y, heading) in zip(self._person_mocap, self.crowd.poses):
            data.mocap_pos[mocap] = (x, y, 0.0)
            data.mocap_quat[mocap] = (math.cos(heading / 2), 0.0, 0.0, math.sin(heading / 2))

    def people_poses(self) -> list[tuple[str, float, float, float]]:
        """(name, x, y, heading) of every person, map frame. Truth: the navigation never sees it."""
        return [(w.name, *pose) for w, pose in zip(self.crowd.walkers, self.crowd.poses)]

    @property
    def camera_offset(self) -> float:
        """How far the colour camera is ahead of the body centre, metres."""
        return scene.HEAD_X + self.sensors.camera_ahead_of_lidar_m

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

    def obstacle_at(self, x: float, y: float) -> Optional[str]:
        """What `collides(x, y)` runs into: "site boundary", or the name of the first footprint
        (box, wall, distractor, `ladder_<id>`, fixture) the circle overlaps. None if it is free."""
        x0, y0, x1, y1 = self.site.bounds
        if not (x0 + ROBOT_RADIUS < x < x1 - ROBOT_RADIUS and y0 + ROBOT_RADIUS < y < y1 - ROBOT_RADIUS):
            return "site boundary"
        for name, ((cx, cy), (sx, sy), yaw) in zip(self._named_footprints, self.site.footprints()):
            c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
            dx, dy = x - cx, y - cy
            lx, ly = c * dx + s * dy, -s * dx + c * dy
            ex, ey = max(abs(lx) - sx / 2, 0.0), max(abs(ly) - sy / 2, 0.0)
            if ex * ex + ey * ey < ROBOT_RADIUS ** 2:
                return name
        return None

    def _blocked(self, x: float, y: float) -> bool:
        """A static obstacle, or a person the robot would run into (people.Crowd.blocking)."""
        return self.collides(x, y) or (len(self.crowd) > 0 and
                                       self.crowd.blocking(x, y, (self.pose.x, self.pose.y), ROBOT_RADIUS) is not None)

    def _hits(self, x: float, y: float) -> set[tuple[str, str]]:
        """(kind, what) of everything a move of the robot from its pose to (x, y) runs into."""
        hits = set()
        if self.collides(x, y):
            hits.add((OBSTACLE, self.obstacle_at(x, y) or "unknown"))
        if len(self.crowd):
            who = self.crowd.blocking(x, y, (self.pose.x, self.pose.y), ROBOT_RADIUS)
            if who is not None:
                hits.add((PERSON, who))
        return hits

    def _end_step(self, t: float, dt: float, before: Pose2D, hits: set, velocity: tuple, command) -> None:
        """Once per step, after the robot has moved: the people walk, then the contact count."""
        if len(self.crowd):
            self.crowd.step(dt, (self.pose.x, self.pose.y), ROBOT_RADIUS)
            self._write_people(self.data)
            mujoco.mj_forward(self.model, self.data)
        for kind, what in sorted(hits - self._contacts):
            self.collisions.append(Collision(t, kind, what, tuple(velocity), None if command is None else tuple(command),
                                             (before.x, before.y, before.yaw)))
        self.contact_steps += bool(hits)
        self._contacts = hits

    @property
    def collision_count(self) -> int:
        return len(self.collisions)

    def collision_summary(self) -> dict:
        """For a report: number of collisions, split by kind, and how long the robot was in contact."""
        return {"collisions": len(self.collisions),
                "obstacle": sum(c.kind == OBSTACLE for c in self.collisions),
                "person": sum(c.kind == PERSON for c in self.collisions),
                "contact_steps": self.contact_steps}

    def _sway(self, phase: float, stepping: float) -> tuple[float, float, float]:
        """(pitch, roll, height offset) of the body at this point of the step cycle."""
        s = self.sensors
        return (math.radians(s.sway_pitch_deg) * stepping * math.sin(2 * phase),
                math.radians(s.sway_roll_deg) * stepping * math.sin(phase),
                s.sway_height_m * stepping * math.sin(2 * phase + 1.0))

    def _write_base(self, data: mujoco.MjData, x: float, y: float, yaw: float, phase: float, stepping: float) -> None:
        pitch, roll, dz = self._sway(phase, stepping)
        q = np.zeros(4)
        mujoco.mju_mat2Quat(q, _rot_zyx(yaw, pitch, roll).reshape(9))
        j = self._joint0
        data.qpos[j:j + 3] = (x, y, self.base_z + dz)
        data.qpos[j + 3:j + 7] = q

    def set_pose(self, x: float, y: float, yaw: float, stepping: float = 0.0) -> None:
        """Teleport the base to (x, y, yaw). `stepping` in [0, 1] scales the leg animation and the sway."""
        yaw = wrap_angle(yaw)
        self.pose = Pose2D(x, y, yaw)
        self._stepping = stepping
        self._write_base(self.data, x, y, yaw, self._phase, stepping)
        pitch, roll, _ = self._sway(self._phase, stepping)
        self._attitude = (pitch, roll)
        legs = scene.STAND_POSE.copy()
        if stepping > 0:
            for k in range(4):                       # diagonal pairs in phase: a trot
                ph = self._phase + (0.0 if k in (0, 3) else math.pi)
                legs[3 * k + 1] += 0.18 * stepping * math.sin(ph)
                legs[3 * k + 2] -= 0.30 * stepping * max(0.0, math.sin(ph + math.pi / 2))
        for a, v in zip(self._leg_qadr, legs):
            self.data.qpos[a] = v
        self.data.qvel[:] = 0
        mujoco.mj_forward(self.model, self.data)

    def move_to(self, x: float, y: float, yaw: float, dt: float = 0.1, check: bool = True) -> bool:
        """Move to a pose if it is free; `dt` seconds pass. Returns False (and stays) if it would collide.
        A refused move counts as a collision (see `drive`); with check=False nothing is checked or counted."""
        p, t = self.pose, self.time
        hits = self._hits(x, y) if check else set()
        moved = self._move_to(x, y, yaw, dt, check)
        c, s = math.cos(p.yaw), math.sin(p.yaw)
        dx, dy = (x - p.x) / dt, (y - p.y) / dt
        self._end_step(t, dt, p, hits if not moved else set(),
                       (c * dx + s * dy, -s * dx + c * dy, wrap_angle(yaw - p.yaw) / dt), None)
        return moved

    def _move_to(self, x: float, y: float, yaw: float, dt: float, check: bool) -> bool:
        self.time += dt
        if check and self._blocked(x, y):
            self.yaw_rate = self.pitch_rate = 0.0
            return False
        step = math.hypot(x - self.pose.x, y - self.pose.y)
        turn = wrap_angle(yaw - self.pose.yaw)
        moving = step > 1e-4 or abs(turn) > 1e-4
        pitch_before = self._attitude[0]
        self._phase += step * 9.0 + abs(turn) * 2.0
        self.set_pose(x, y, yaw, stepping=1.0 if moving else 0.0)
        self.yaw_rate = turn / dt
        self.pitch_rate = (self._attitude[0] - pitch_before) / dt
        return True

    def drive(self, v: float, w: float, dt: float = 0.1, lateral: float = 0.0,
              command: Optional[tuple[float, float, float]] = None) -> bool:
        """Velocity command in the body frame: forward `v`, sideways `lateral` (m/s), turn `w` (rad/s).
        Slides along obstacles instead of stopping dead. `command`: what the stack commanded, if
        that differs from what the base executes (SimBase with disturbances); only for the record.

        Collisions. The robot is a circle of ROBOT_RADIUS (legs included), a person a circle of
        people.PERSON_RADIUS. The robot hits something in a step when the full move it was told to
        make (v, lateral over dt) would end
          - overlapping a wall, box, ladder footprint, fixture footprint or the site boundary
            (kind OBSTACLE; the same test as `collides`), or
          - overlapping a person and closer to that person than before (kind PERSON): the robot
            drove into a person. People never walk into the robot (sim/people.py).
        Such a move is refused, and the robot slides or stays exactly as without the count. A
        collision is counted once per contact: an entry in `collisions` is made in the first step
        in which the robot hits that thing (same kind and name) after a step in which it did not.
        Pushing along a wall for 3 s is one collision; backing off and driving in again is two.
        `contact_steps` counts every step with any contact. Turning on the spot never collides
        (the circle does not change), and a robot that teleported into something and drives out
        is not counted. move_to(check=True) counts the same way; move_to(check=False) and
        set_pose never do.

        The circle is larger than the B2's body outline, so near a wall this counts contacts a
        real B2 might just miss: it is the conservative side for a "must be 0" figure."""
        p = self.pose
        yaw = p.yaw + w * dt
        c, s = math.cos(p.yaw), math.sin(p.yaw)
        dx, dy = (v * c - lateral * s) * dt, (v * s + lateral * c) * dt
        t = self.time
        if self.collides(p.x, p.y):                      # already inside something (teleported there): let it get out
            self._move_to(p.x + dx, p.y + dy, yaw, dt, check=False)
            self._end_step(t, dt, p, set(), (v, lateral, w), command)
            return True
        hits = self._hits(p.x + dx, p.y + dy)
        moved = False
        for tx, ty in ((p.x + dx, p.y + dy), (p.x + dx, p.y), (p.x, p.y + dy), (p.x, p.y)):
            self.time = t
            if self._move_to(tx, ty, yaw, dt, check=True):
                moved = (tx, ty) != (p.x, p.y) or w != 0.0
                break
        self._end_step(t, dt, p, hits, (v, lateral, w), command)
        return moved

    # ------------------------------------------------------------------ cameras
    def _renderer(self, width: int, height: int) -> mujoco.Renderer:
        key = (width, height)
        if key not in self._renderers:
            self._renderers[key] = mujoco.Renderer(self.model, height, width)
        return self._renderers[key]

    def _render(self, camera: str, width: int, height: int, mode: str = "rgb") -> np.ndarray:
        r = self._renderer(width, height)
        if mode == "depth":
            r.enable_depth_rendering()
        elif mode == "segmentation":
            r.enable_segmentation_rendering()
        r.update_scene(self.data, camera=scene.ROBOT_PREFIX + camera)
        out = r.render().copy()
        if mode == "depth":
            r.disable_depth_rendering()
            out[out > scene_far(self.model) * 0.98] = 0.0          # nothing there: no depth
        elif mode == "segmentation":
            r.disable_segmentation_rendering()
        return out

    def _colour_size(self) -> tuple[int, int]:
        c = self.sensors.colour
        return c.width + 2 * self._pad, c.height + 2 * self._pad

    def _to_colour_image(self, padded: np.ndarray, nearest: bool = False) -> np.ndarray:
        """Padded ideal render -> the image the real lens gives (or a plain crop without distortion)."""
        if self._maps is None:
            p = self._pad
            return padded[p:padded.shape[0] - p, p:padded.shape[1] - p] if p else padded
        return cv2.remap(padded, self._maps[0], self._maps[1], cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR)

    def optical_T_world(self, cam_id: int) -> np.ndarray:
        """Pose of a camera in the world, optical convention (x right, y down, z forward)."""
        R = self.data.cam_xmat[cam_id].reshape(3, 3)           # MuJoCo camera: x right, y up, -z forward
        T = np.eye(4)
        T[:3, :3] = R @ np.diag([1.0, -1.0, -1.0])
        T[:3, 3] = self.data.cam_xpos[cam_id]
        return T

    def camera_T_world(self) -> np.ndarray:
        return self.optical_T_world(self.cam_id)

    def intrinsics(self) -> tuple[float, float, float, float]:
        return self.sensors.colour.k

    def capture(self) -> Frame:
        s = self.sensors
        rgb = self._to_colour_image(self._render("d457_colour", *self._colour_size()))
        rgb = S.finish_colour(rgb, s, self.rng, self.yaw_rate, self.pitch_rate)
        if s.depth_aligned_to_colour:
            ideal = self._to_colour_image(self._render("d457_colour", *self._colour_size(), mode="depth"), nearest=True)
            right = None
        else:
            ideal = self._render("d457_depth", s.depth.width, s.depth.height, mode="depth")
            right = self._render("d457_right", s.depth.width, s.depth.height, mode="depth") if s.stereo_shadow else None
        depth = S.finish_depth(ideal, right, s, self.rng)
        depth_cam = self.cam_id if s.depth_aligned_to_colour else self.depth_cam_id
        return Frame(self.time, Pose2D(**vars(self.pose)), rgb, depth, self.optical_T_world(self.cam_id),
                     self.optical_T_world(depth_cam), self.yaw_rate)

    def true_depth_in_colour(self) -> np.ndarray:
        """Noise-free z-depth seen from the colour camera, in the colour image's pixel grid.
        Ground truth for tests of the depth-to-colour registration."""
        return self._to_colour_image(self._render("d457_colour", *self._colour_size(), mode="depth"), nearest=True)

    def segmentation(self) -> np.ndarray:
        """Geom id of every pixel of the colour image (int32, -1 = nothing). Ground truth only."""
        seg = self._render("d457_colour", *self._colour_size(), mode="segmentation")
        geom = np.where(seg[..., 1] == int(mujoco.mjtObj.mjOBJ_GEOM), seg[..., 0], -1).astype(np.float32)
        return self._to_colour_image(geom, nearest=True).astype(np.int32)

    def ladder_labels(self) -> np.ndarray:
        """Ground truth for the colour image: int32 (H, W), 0 = no ladder, k = 1 + index of the
        ladder in site.ladders (rails, rungs, feet, straps and stickers all count)."""
        seg = self._render("d457_colour", *self._colour_size(), mode="segmentation")
        geom = np.where(seg[..., 1] == int(mujoco.mjtObj.mjOBJ_GEOM), seg[..., 0], -1)
        labels = np.where(geom >= 0, self._ladder_of_geom[np.clip(geom, 0, None)], 0).astype(np.float32)
        return self._to_colour_image(labels, nearest=True).astype(np.int32)

    # ------------------------------------------------------------------ lidar
    def lidar_scan(self, start: Pose2D | None = None, end: Pose2D | None = None, slices: int = 8) -> dict:
        """One revolution. Without arguments: taken at the current pose, standing still. With
        `start` and `end`: the body moves linearly from one to the other during the revolution
        (in `slices` steps), so the cloud is skewed exactly like a real one; `t` lets odometry
        undo that.

        Points are in the LiDAR frame at the moment each one was measured (x forward, z up).
        Returns xyz, intensity, ring, t (seconds from the first point) and, as truth, the LiDAR
        pose in the world at the start of the revolution."""
        m, s = self.model, self.sensors
        rays = self._rays
        n = len(rays["t"])
        dist = np.full(n, -1.0)
        geomid = np.full(n, -1, np.int32)
        moving = start is not None and end is not None

        def at(fraction: float) -> mujoco.MjData:
            """Kinematics of the model with the body `fraction` of the way from start to end."""
            d = self._scratch
            d.qpos[:] = self.data.qpos
            d.mocap_pos[:], d.mocap_quat[:] = self.data.mocap_pos, self.data.mocap_quat      # the people
            self._write_base(d, start.x + fraction * (end.x - start.x), start.y + fraction * (end.y - start.y),
                             start.yaw + fraction * wrap_angle(end.yaw - start.yaw), self._phase, self._stepping)
            mujoco.mj_forward(m, d)
            return d

        if moving:
            d0 = at(0.0)
            origin0, R0 = d0.site_xpos[self.lidar_site].copy(), d0.site_xmat[self.lidar_site].reshape(3, 3).copy()
            edges = np.searchsorted(rays["t"], np.linspace(0.0, 1.0 / s.lidar_hz, slices + 1)[1:-1])
            bounds = list(zip([0, *edges], [*edges, n]))
        else:
            origin0 = self.data.site_xpos[self.lidar_site].copy()
            R0 = self.data.site_xmat[self.lidar_site].reshape(3, 3).copy()
            bounds = [(0, n)]
        for k, (a, b) in enumerate(bounds):
            if b <= a:
                continue
            data = at((k + 0.5) / len(bounds)) if moving else self.data
            origin = data.site_xpos[self.lidar_site].copy()
            R = data.site_xmat[self.lidar_site].reshape(3, 3)
            vec = np.ascontiguousarray(rays["direction"][a:b] @ R.T)
            d_k, g_k = np.zeros(b - a), np.zeros(b - a, np.int32)
            mujoco.mj_multiRay(m, data, origin, vec.reshape(-1), self._geomgroup, 1, -1, g_k, d_k, None, b - a,
                               s.lidar_max_range_m)
            dist[a:b], geomid[a:b] = d_k, g_k
        ok = (dist > s.lidar_min_range_m) & (geomid >= 0)
        if s.lidar_dropout > 0:
            ok &= self.rng.random(n) >= s.lidar_dropout
        count = int(ok.sum())
        noise = self.rng.normal(0.0, s.lidar_range_sigma_m, count) if s.lidar_range_sigma_m > 0 else 0.0
        return {"xyz": (rays["direction"][ok] * (dist[ok] + noise)[:, None]).astype(np.float32),
                "intensity": np.full(count, 30.0, np.float32),
                "ring": rays["ring"][ok], "t": rays["t"][ok],
                "origin_world": origin0, "R_world_lidar": R0}

    # ------------------------------------------------------------------ imu
    def _imu_state(self) -> tuple[float, float, float, float, np.ndarray]:
        height = self.base_z + self._sway(self._phase, self._stepping)[2]
        return self.time, self.pose.yaw, self._attitude[0], self._attitude[1], np.array([self.pose.x, self.pose.y, height])

    def imu_since_last_call(self) -> list[tuple]:
        """IMU samples at `imu_hz` covering the time since the previous call, in the layout of
        the organisers' imu.csv: (stamp, qx, qy, qz, qw, wx, wy, wz, ax, ay, az).

            orientation       world from IMU, as the Xsens' filter reports it (exact here)
            angular velocity  rad/s in the IMU frame: the rotation between two samples divided
                              by their spacing, which is what a gyroscope measures, plus the
                              sensor's constant error and noise
            acceleration      m/s^2 in the IMU frame, what an accelerometer measures: +g upwards
                              at rest, plus the body's own acceleration (its change of velocity
                              since the last call, spread over the interval), plus noise at the
                              level seen in the bag at rest or while walking

        The IMU is mounted as `sensors.imu_mount_rpy_deg` says and sits at the body's centre
        (no lever arm: where the real Xsens sits is not known). Nothing outside the simulator
        is told the mounting."""
        s = self.sensors
        t0, yaw0, pitch0, roll0, p0 = self._imu_prev
        t1, yaw1, pitch1, roll1, p1 = self._imu_state()
        self._imu_prev = (t1, yaw1, pitch1, roll1, p1)
        n = int(round((t1 - t0) * s.imu_hz))
        if n <= 0:
            self._imu_velocity = np.zeros(3)                         # no time has passed: the robot was put somewhere
            return []
        roll_m, pitch_m, yaw_m = (math.radians(v) for v in s.imu_mount_rpy_deg)
        mount = _rot_zyx(yaw_m, pitch_m, roll_m)                     # IMU axes in the body frame
        dyaw = wrap_angle(yaw1 - yaw0)
        velocity = (p1 - p0) / (t1 - t0)
        accel_world = (velocity - self._imu_velocity) / (t1 - t0) + np.array([0.0, 0.0, G])
        self._imu_velocity = velocity
        sigma_acc = s.imu_accel_sigma_walking if self._stepping > 0 else s.imu_accel_sigma_resting
        bias, sigma_gyro = np.radians(s.imu_gyro_bias_dps), np.radians(s.imu_gyro_sigma_dps)
        dt = (t1 - t0) / n
        before = _rot_zyx(yaw0, pitch0, roll0) @ mount
        rows = []
        for k in range(n):
            f = (k + 1) / n
            R = _rot_zyx(yaw0 + f * dyaw, pitch0 + f * (pitch1 - pitch0), roll0 + f * (roll1 - roll0)) @ mount
            q = np.zeros(4)
            mujoco.mju_mat2Quat(q, R.reshape(9))                         # w x y z
            rate = rotation_vector(before.T @ R) / dt + bias + self.rng.normal(0.0, 1.0, 3) * sigma_gyro
            acc = R.T @ accel_world + self.rng.normal(0.0, 1.0, 3) * np.asarray(sigma_acc)
            rows.append((t0 + f * (t1 - t0), q[1], q[2], q[3], q[0], *rate, *acc))
            before = R
        return rows

    # ------------------------------------------------------------------ misc
    def overview(self, width: int = 1280, height: int = 800) -> np.ndarray:
        r = self._renderer(width, height)
        r.update_scene(self.data, camera="overview")
        return r.render().copy()

    def close(self) -> None:
        for r in self._renderers.values():
            r.close()
        self._renderers.clear()


def scene_far(model: mujoco.MjModel) -> float:
    return float(model.vis.map.zfar * model.stat.extent)
