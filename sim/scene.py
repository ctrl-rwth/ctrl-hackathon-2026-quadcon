"""`Site` -> MuJoCo model with the robot in it.

The site is written as MJCF text (so it can be saved and opened in any MuJoCo viewer); the
robot is attached with `MjSpec`. If Unitree's B2 model has been fetched into
`sim/assets/b2/` (see `tools/fetch_b2_model.sh`) it is used; otherwise a box stand-in
with the same sensor head is used, so everything runs without the download.
"""
from __future__ import annotations

import math
from pathlib import Path

import mujoco
import numpy as np

from . import distractors, fixtures, ladders, people, textures
from . import layout as L
from . import sensors as S

ROOT = Path(__file__).resolve().parent
B2_XML = ROOT / "assets" / "b2" / "b2.xml"
DEFAULT_BUILD_DIR = ROOT.parent / "out" / "sim"
ROBOT_PREFIX = "b2/"
PEOPLE_PREFIX = "people/"

# Where the sensor head sits on the body: the B2 model has its front sensor here. CONFIRM
HEAD_X = 0.342              # m ahead of the body centre
COLOUR_PAD = 24             # px rendered around the colour image so that lens distortion has data to pull in

# Unitree's stand pose (b2_stand_example.py): hip, thigh, calf for FR, FL, RR, RL.
STAND_POSE = np.array([0.0, 0.67, -1.3] * 4)

_KIND_MATERIAL = {"window": "window", "wall": "wall", "column": "wall", "partition": "plasterboard", "bigbag": "bigbag",
                  "pallet": "wood", "timber": "wood", "barrier": "barrier", "board": "wood"}

_PROXY_ROBOT = """
<mujoco model="b2_proxy">
  <worldbody>
    <body name="base_link" pos="0 0 0.6">
      <freejoint name="floating_base_joint"/>
      <geom type="box" size="0.42 0.16 0.09" rgba="0.72 0.72 0.72 1" mass="40" group="1"/>
      <geom type="box" size="0.05 0.03 0.25" pos="0.33 0.19 -0.27" rgba="0.6 0.6 0.6 1" group="1"/>
      <geom type="box" size="0.05 0.03 0.25" pos="0.33 -0.19 -0.27" rgba="0.6 0.6 0.6 1" group="1"/>
      <geom type="box" size="0.05 0.03 0.25" pos="-0.33 0.19 -0.27" rgba="0.6 0.6 0.6 1" group="1"/>
      <geom type="box" size="0.05 0.03 0.25" pos="-0.33 -0.19 -0.27" rgba="0.6 0.6 0.6 1" group="1"/>
      <geom type="sphere" size="0.032" pos="0.33 0.19 -0.52" rgba="0.15 0.15 0.15 1" group="1"/>
      <geom type="sphere" size="0.032" pos="0.33 -0.19 -0.52" rgba="0.15 0.15 0.15 1" group="1"/>
      <geom type="sphere" size="0.032" pos="-0.33 0.19 -0.52" rgba="0.15 0.15 0.15 1" group="1"/>
      <geom type="sphere" size="0.032" pos="-0.33 -0.19 -0.52" rgba="0.15 0.15 0.15 1" group="1"/>
    </body>
  </worldbody>
</mujoco>
"""


def _f(values) -> str:
    return " ".join(f"{v:.9g}" for v in values)


def _quat(rot: np.ndarray) -> str:
    q = np.zeros(4)
    mujoco.mju_mat2Quat(q, np.asarray(rot, float).reshape(9))
    return _f(q)


PANEL_M = 3.0          # construction style: walls drawn as panels of about this length, so the texture keeps its scale


def _panels_xml(b: L.Box) -> str:
    """A long wall as panels side by side (same outline, same collision): the cube texture is put
    once on each face, so on one 16 m box the formwork joints were 8 m apart."""
    sx, sy, sz = b.size
    along_x = sx >= sy
    length = sx if along_x else sy
    n = max(1, round(length / PANEL_M))
    rows = [f'<body name="{b.name}" pos="{_f((*b.center, b.z0))}" euler="0 0 {b.yaw_deg:.5g}">']
    for k in range(n):
        c = -length / 2 + (k + 0.5) * length / n
        half = (length / (2 * n), sy / 2, sz / 2) if along_x else (sx / 2, length / (2 * n), sz / 2)
        pos = (c, 0.0, sz / 2) if along_x else (0.0, c, sz / 2)
        rows.append(f'<geom name="{b.name}/panel{k}" type="box" size="{_f(half)}" pos="{_f(pos)}" material="wall"/>')
    rows.append("</body>")
    return "\n".join(rows)


def _box_xml(b: L.Box, style: str = "") -> str:
    sx, sy, sz = b.size
    if style == "construction" and b.kind == "wall" and max(sx, sy) > 1.5 * PANEL_M:
        return _panels_xml(b)
    if b.kind != "pallet":
        return (f'<geom name="{b.name}" type="box" size="{_f((sx / 2, sy / 2, sz / 2))}" '
                f'pos="{_f((*b.center, b.z0 + sz / 2))}" euler="0 0 {b.yaw_deg:.5g}" '
                f'material="{_KIND_MATERIAL[b.kind]}"/>')
    # Pallets: deck, three runners and three bottom boards per layer, so the gaps are real.
    n = max(1, round(sz / L.PALLET_H))
    rows = [f'<body name="{b.name}" pos="{_f((*b.center, b.z0))}" euler="0 0 {b.yaw_deg:.5g}">']
    for k in range(n):
        z = k * L.PALLET_H
        rows.append(f'<geom name="{b.name}/deck{k}" type="box" size="{_f((sx / 2, sy / 2, 0.011))}" '
                    f'pos="0 0 {z + L.PALLET_H - 0.011:.5g}" material="wood"/>')
        for j, y in enumerate((-sy / 2 + 0.05, 0.0, sy / 2 - 0.05)):
            rows.append(f'<geom name="{b.name}/runner{k}_{j}" type="box" size="{_f((sx / 2, 0.05, 0.05))}" '
                        f'pos="0 {y:.5g} {z + 0.072:.5g}" material="wood"/>')
            rows.append(f'<geom name="{b.name}/bottom{k}_{j}" type="box" size="{_f((sx / 2, 0.05, 0.011))}" '
                        f'pos="0 {y:.5g} {z + 0.011:.5g}" material="wood"/>')
    rows.append("</body>")
    return "\n".join(rows)


def _distractor_xml(d: L.Box) -> str:
    """Things with rails and cross bars that are not ladders: a shelf, a scaffold frame, a railing.
    The other kinds are built in sim/distractors.py."""
    if d.kind in distractors.BUILDERS:
        return distractors.distractor_xml(d)
    sx, sy, sz = d.size
    rows = [f'<body name="{d.name}" pos="{_f((*d.center, d.z0))}" euler="0 0 {d.yaw_deg:.5g}">']

    def bar(name, p0, p1, r=0.02):
        c = [(a + b) / 2 for a, b in zip(p0, p1)]
        half = [max(abs(b - a) / 2, r) for a, b in zip(p0, p1)]
        rows.append(f'<geom name="{d.name}/{name}" type="box" size="{_f(half)}" pos="{_f(c)}" material="shelf"/>')

    for i, x in enumerate((-sx / 2, sx / 2)):
        for j, y in enumerate((-sy / 2, sy / 2)):
            bar(f"post{i}{j}", (x, y, 0), (x, y, sz))
    levels = {"shelf": 4, "scaffold": 2, "railing": 2}[d.kind]
    for k in range(levels):
        z = sz * (k + 1) / levels
        for j, y in enumerate((-sy / 2, sy / 2)):
            bar(f"bar{k}{j}", (-sx / 2, y, z), (sx / 2, y, z))
        if d.kind == "shelf":
            rows.append(f'<geom name="{d.name}/board{k}" type="box" size="{_f((sx / 2, sy / 2, 0.012))}" '
                        f'pos="0 0 {z - 0.03:.4g}" material="wood"/>')
    rows.append("</body>")
    return "\n".join(rows)


def _ladder_xml(lad: L.Ladder) -> str:
    i = lad.ladder_id
    rows = [f'<body name="ladder_{i}" pos="{_f((*lad.xy, lad.base_height_m))}" euler="0 0 {lad.aisle_yaw_deg:.5g}">']
    if lad.lying and lad.lying_side:                     # on one rail: the ladder frame turned 90 deg about its length
        rows = [f'<body name="ladder_{i}_frame" pos="{_f((*lad.xy, lad.base_height_m))}" euler="0 0 {lad.aisle_yaw_deg:.5g}">',
                f'<body name="ladder_{i}" pos="0 0 {lad.width_m / 2:.4g}" euler="90 0 0">']
    for p in ladders.ladder_parts(lad):
        collide = "" if p.collide else ' contype="0" conaffinity="0"'
        size = p.half_size if p.shape == "box" else (p.half_size[0], p.half_size[2])
        rows.append(f'<geom name="{i}/{p.name}" type="{p.shape}" size="{_f(size)}" pos="{_f(p.pos)}" '
                    f'quat="{_quat(p.rot)}" material="{p.material}"{collide}/>')
    for name, (w, h), pos, rot in ladders.stickers(lad):
        material = "pictogram" if name == "pictogram" else f"{name}_{i}"
        rows.append(f'<geom name="{i}/{name}" type="box" size="{_f((w / 2, h / 2, 0.001))}" pos="{_f(pos)}" '
                    f'quat="{_quat(rot)}" material="{material}" contype="0" conaffinity="0"/>')
    rows.append("</body>")
    if lad.lying and lad.lying_side:
        rows.append("</body>")
    return "\n".join(rows)


def _base_xml(lad: L.Ladder) -> str:
    """What an unsuitably based ladder stands on: a brick under each foot, or one crate under both."""
    h = L.BASE_HEIGHTS[lad.base_object]
    rows = [f'<body name="base_{lad.ladder_id}" pos="{_f((*lad.xy, 0))}" euler="0 0 {lad.aisle_yaw_deg:.5g}">']
    if lad.base_object == "bricks":
        y = lad.width_m / 2 - lad.rail_size[1] / 2
        for side, tag in ((1, "l"), (-1, "r")):
            rows.append(f'<geom name="base_{lad.ladder_id}/brick_{tag}" type="box" size="0.12 0.0575 {h / 2:.4g}" '
                        f'pos="0 {side * y:.4g} {h / 2:.4g}" material="brick"/>')
    else:
        rows.append(f'<geom name="base_{lad.ladder_id}/crate" type="box" size="0.15 {max(0.2, lad.width_m / 2 + 0.02):.4g} {h / 2:.4g}" '
                    f'pos="0 0 {h / 2:.4g}" material="crate"/>')
    rows.append("</body>")
    return "\n".join(rows)


# Lighting presets. MuJoCo's renderer uses at most 8 active lights, the headlight included; the
# new presets have one shadow-casting light. "normal" is the lighting every site had before.
LIGHTING = ("normal", "backlight", "low_light", "site")
MAX_LIGHTS = 8


def _lamp_grid(site: L.Site, n: int) -> list[tuple[float, float]]:
    x0, y0, x1, y1 = site.bounds
    cols = 3 if n >= 3 else n
    rows = max(1, n // cols)
    return [(x0 + (x1 - x0) * (i + 0.5) / cols, y0 + (y1 - y0) * (j + 0.5) / rows) for j in range(rows) for i in range(cols)][:n]


def _lighting(site: L.Site) -> tuple[str, str, str]:
    """(lights, headlight, window material) of the site's lighting preset."""
    lamp = lambda k, x, y, diffuse, shadow: (
        f'<light name="lamp_{k}" pos="{_f((x, y, L.WALL_H + 0.6))}" dir="0 0 -1" diffuse="{diffuse} {diffuse} {diffuse * 0.96:.3g}" '
        f'specular="0.1 0.1 0.1" castshadow="{"true" if shadow else "false"}" cutoff="80" attenuation="1 0 0.012"/>')
    glass = '<material name="window" rgba="0.78 0.82 0.86 1" specular="0.3"/>'
    if site.lighting == "normal":
        lights = [lamp(k, x, y, 0.5, k < 3) for k, (x, y) in
                  enumerate(((5, 5), (11.2, 5), (14.4, 2.5), (14.4, 7.5), (2.5, 2.5), (7.5, 7.5)))]
        head = '<headlight ambient="0.42 0.42 0.42" diffuse="0.25 0.25 0.25" specular="0 0 0"/>'
    elif site.lighting == "backlight":
        # A bright window behind the ladders and daylight through it towards the camera. CONFIRM
        lights = [lamp(k, x, y, 0.3, False) for k, (x, y) in enumerate(_lamp_grid(site, 6))]
        windows = [b for b in site.boxes if b.kind == "window"]
        if windows:
            w = windows[0]
            a = math.radians(w.yaw_deg)
            into = (-math.sin(a), math.cos(a)) if w.size[0] >= w.size[1] else (math.cos(a), math.sin(a))
            cx, cy = (site.bounds[0] + site.bounds[2]) / 2, (site.bounds[1] + site.bounds[3]) / 2
            if (cx - w.center[0]) * into[0] + (cy - w.center[1]) * into[1] < 0:
                into = (-into[0], -into[1])
            lights.append(f'<light name="daylight" directional="true" pos="{_f((*w.center, 2.5))}" dir="{_f((into[0], into[1], -0.35))}" '
                          'diffuse="0.95 0.95 0.9" specular="0.3 0.3 0.3" castshadow="true"/>')
        head = '<headlight ambient="0.3 0.3 0.3" diffuse="0.15 0.15 0.15" specular="0 0 0"/>'
        glass = '<material name="window" rgba="1 1 0.98 1" emission="1"/>'
    elif site.lighting == "low_light":
        # One weak lamp left on at each end of the room. CONFIRM (not measured on the course)
        lights = [lamp(k, x, y, 0.16, k == 0) for k, (x, y) in enumerate(_lamp_grid(site, 2))]
        head = '<headlight ambient="0.12 0.12 0.12" diffuse="0.08 0.08 0.08" specular="0 0 0"/>'
    elif site.lighting == "site":
        # A shell building: daylight through the window openings (one shadow-casting sun) and four
        # work lights on stands round the hall. CONFIRM (not the course's lighting)
        lights = [lamp(k, x, y, 0.38, False) for k, (x, y) in enumerate(_lamp_grid(site, 6))]
        lights.append('<light name="sun" directional="true" pos="0 0 8" dir="0.35 -0.45 -0.82" diffuse="0.55 0.53 0.48" '
                      'specular="0.2 0.2 0.2" castshadow="true"/>')
        head = '<headlight ambient="0.36 0.36 0.36" diffuse="0.2 0.2 0.2" specular="0 0 0"/>'
        glass = '<material name="window" rgba="0.92 0.96 1 1" emission="0.8"/>'
    else:
        raise ValueError(f"unknown lighting {site.lighting!r}; one of {LIGHTING}")
    assert len(lights) + 1 <= MAX_LIGHTS, "MuJoCo renders at most 8 lights, the headlight included"
    return "\n".join(lights), head, glass


def _wall_material(site: L.Site) -> str:
    """Walls and columns: plain grey, or on a construction site fair-faced concrete with formwork
    joints and tie holes (a cube texture: MuJoCo puts it once on every face of a box)."""
    if site.style == "construction":
        return '<material name="wall" texture="concrete" rgba="1 1 1 1"/>'
    return '<material name="wall" rgba="0.66 0.67 0.67 1"/>'


def _style_materials(site: L.Site) -> str:
    if site.style == "construction":
        signs = "".join(f'\n    <material name="{k}" texture="{k}" rgba="1 1 1 1"/>' for k in ("sign_warning", "sign_helmet", "sign_entry", "sign_exit"))
        return ('<material name="bigbag" texture="weave" rgba="1 1 1 1"/>\n'
                '    <material name="wood" texture="plywood" rgba="1 1 1 1"/>\n'
                '    <material name="dirt" rgba="0.32 0.31 0.29 1"/>\n'
                '    <material name="puddle" rgba="0.44 0.46 0.48 0.75" specular="0.9" shininess="0.95" reflectance="0.2"/>\n'
                '    <material name="cable_orange" rgba="0.95 0.35 0.05 1"/>\n'
                '    <material name="rebar" rgba="0.36 0.22 0.14 1" specular="0.2"/>\n'
                '    <material name="lamp" rgba="1 0.97 0.85 1" emission="1"/>' + signs)
    return '<material name="bigbag" rgba="0.92 0.93 0.91 1"/>\n    <material name="wood" rgba="0.80 0.66 0.45 1"/>'


def site_xml(site: L.Site, texture_files: dict[str, Path]) -> str:
    """The site without a robot, as MJCF."""
    x0, y0, x1, y1 = site.bounds
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    cube = ("concrete", "weave", "plywood", "sign_warning", "sign_helmet", "sign_entry", "sign_exit")   # put on every face of a box
    tex = "\n".join(f'<texture name="{k}" type="{"cube" if k in cube else "2d"}" file="{v}"/>' for k, v in texture_files.items())
    sticker_mats = "\n".join(
        f'<material name="{kind}_{l.ladder_id}" texture="{kind}_{l.ladder_id}" specular="0.05" shininess="0.1"/>'
        for l in site.ladders for kind in ("tag", "label") if f"{kind}_{l.ladder_id}" in texture_files)
    sticker_mats += '\n<material name="pictogram" texture="pictogram" specular="0.05" shininess="0.1"/>'
    # A leaning ladder stands across the pallet's long side; a standing ladder needs the long side for its depth.
    pallets = [L.Box(f"pallet_{l.ladder_id}", "pallet", l.xy, (*L.PALLET_SIZE, L.PALLET_H),
                     l.aisle_yaw_deg + (90 if l.ladder_type == L.LEANING else 0)) for l in site.ladders if l.on_pallet]
    lamps, headlight, window = _lighting(site)
    return f"""
<mujoco model="site_safety_patrol_mock_site">
  <compiler angle="degree"/>
  <option timestep="0.005"/>
  <statistic center="{cx:.3g} {cy:.3g} 1" extent="12"/>
  <visual>
    <global offwidth="1920" offheight="1200" azimuth="-110" elevation="-50"/>
    <quality shadowsize="{8192 if site.style == 'construction' else 4096}" offsamples="{8 if site.style == 'construction' else 4}"/>
    {headlight}
    <map znear="0.004" zfar="8"/>
    <rgba haze="0.75 0.8 0.85 1"/>
  </visual>
  <asset>
    <texture type="skybox" builtin="gradient" rgb1="0.78 0.83 0.88" rgb2="0.55 0.6 0.65" width="256" height="1536"/>
    {tex}
    <material name="floor" texture="{'site_floor' if site.style == 'construction' else 'floor'}" texuniform="true" texrepeat="0.25 0.25" reflectance="0.03"/>
    {_wall_material(site)}
    <material name="plasterboard" rgba="0.86 0.85 0.8 1"/>
    {_style_materials(site)}
    <material name="barrier" rgba="0.85 0.2 0.12 1"/>
    <material name="alu" rgba="0.78 0.79 0.80 1" specular="0.6" shininess="0.6"/>
    <material name="steel" rgba="0.42 0.44 0.47 1" specular="0.4" shininess="0.4"/>
    <material name="wood_rail" rgba="0.72 0.55 0.33 1"/>
    <material name="gfk" rgba="0.93 0.72 0.12 1"/>
    <material name="rust" rgba="0.55 0.27 0.12 1"/>
    <material name="shelf" rgba="0.55 0.57 0.6 1"/>
    <material name="red" rgba="0.8 0.12 0.1 1"/>
    <material name="strap" rgba="0.85 0.1 0.08 1"/>
    <material name="brick" rgba="0.68 0.3 0.2 1"/>
    <material name="crate" rgba="0.15 0.35 0.7 1"/>
    <material name="cement" rgba="0.74 0.71 0.62 1"/>
    <material name="tank" rgba="0.93 0.93 0.9 1" specular="0.3"/>
    <material name="black" rgba="0.08 0.08 0.08 1"/>
    <material name="white" rgba="0.95 0.95 0.93 1"/>
    <material name="orange" rgba="0.98 0.42 0.06 1"/>
    <material name="yellow" rgba="0.97 0.80 0.08 1"/>
    <material name="green" rgba="0.12 0.45 0.2 1"/>
    <material name="toolred" rgba="0.78 0.1 0.08 1" specular="0.4"/>
    <material name="formwork" rgba="0.95 0.72 0.12 1"/>
    <material name="marking" rgba="0.98 0.82 0.05 1"/>
    {window}
    {sticker_mats}
  </asset>
  <worldbody>
    <geom name="floor" type="plane" pos="{cx:.4g} {cy:.4g} 0" size="{(x1 - x0) / 2 + 2:.4g} {(y1 - y0) / 2 + 2:.4g} 0.1" material="floor"/>
    {lamps}
    <camera name="overview" pos="{cx:.4g} {cy - 1.5:.4g} 19" xyaxes="1 0 0 0 1 0" fovy="50"/>
    {chr(10).join(_box_xml(b, site.style) for b in (*site.boxes, *pallets))}
    {site.decor}
    {chr(10).join(_distractor_xml(d) for d in site.distractors)}
    {chr(10).join(fixtures.fixture_xml(f) for f in site.fixtures)}
    {chr(10).join(_base_xml(l) for l in site.ladders if l.base_object)}
    {chr(10).join(_ladder_xml(l) for l in site.ladders)}
  </worldbody>
</mujoco>
"""


def camera_poses(sensors: S.Sensors) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """name -> (position, rotation) of each camera in the head frame (x forward, y left, z up,
    origin at the LiDAR's optical centre). Rotation columns are the camera's OPTICAL axes
    (x right, y down, z forward) expressed in the head frame.

    The colour camera is placed from the measurements. The depth camera follows from the
    depth-to-colour extrinsic: with p_colour = R p_depth + t the colour frame's origin lies at
    -R^T t in depth coordinates. The second imager is one baseline to the right of the depth camera."""
    pitch = math.radians(sensors.camera_pitch_down_deg)
    right = np.array([0.0, -1.0, 0.0])
    forward = np.array([math.cos(pitch), 0.0, -math.sin(pitch)])
    R_depth = np.column_stack([right, np.cross(forward, right), forward])
    T = np.array(sensors.T_colour_depth, float)
    R_cd, t_cd = T[:3, :3], T[:3, 3]
    colour_in_depth = -R_cd.T @ t_cd                           # origin of the colour frame, depth coordinates
    R_colour = R_depth @ R_cd.T
    p_colour = np.array([sensors.camera_ahead_of_lidar_m, sensors.colour_lateral_m,
                         sensors.camera_height_m - sensors.lidar_height_m])
    p_depth = p_colour - R_depth @ colour_in_depth
    p_right = p_depth + R_depth @ np.array([sensors.stereo_baseline_m, 0.0, 0.0])
    return {"colour": (p_colour, R_colour), "depth": (p_depth, R_depth), "right": (p_right, R_depth)}


def _add_camera(body, name: str, cam: S.Camera, pos: np.ndarray, R_optical: np.ndarray, pad: int = 0) -> None:
    """A MuJoCo camera with the given OpenCV intrinsics, rendered `pad` pixels larger on each side.

    MuJoCo's camera frame is x right, y up, z backward, and its principal point is given as the
    offset of the optical axis from the image centre with the opposite sign to OpenCV's cx, cy
    (found by projecting a known point: see tests/test_sim.py). The half pixel converts from
    pixel indices (OpenCV) to pixel edges (OpenGL)."""
    w, h = cam.width + 2 * pad, cam.height + 2 * pad
    q = np.zeros(4)
    mujoco.mju_mat2Quat(q, np.ascontiguousarray(R_optical @ np.diag([1.0, -1.0, -1.0])).reshape(9))
    c = body.add_camera(name=name, pos=list(pos), quat=q)
    c.resolution = [w, h]
    c.focal_pixel = [cam.fx, cam.fy]
    c.principal_pixel = [-(cam.cx + pad + 0.5 - w / 2), -(cam.cy + pad + 0.5 - h / 2)]
    c.sensor_size = [w * 1e-5, h * 1e-5]


def colour_pad(sensors: S.Sensors) -> int:
    return COLOUR_PAD if any(sensors.colour.distortion) else 0


def _robot_spec(sensors: S.Sensors) -> tuple[mujoco.MjSpec, bool]:
    """The robot with its sensor head. Returns (spec, True if it is the real B2 model)."""
    is_b2 = B2_XML.exists()
    spec = mujoco.MjSpec.from_file(str(B2_XML)) if is_b2 else mujoco.MjSpec.from_string(_PROXY_ROBOT)
    base = spec.body("base_link")
    # Height of the head above the body centre is set in SimRobot once the standing height is known.
    head = base.add_body(name="sensor_head", pos=[HEAD_X, 0, 0.2])
    box, cyl = mujoco.mjtGeom.mjGEOM_BOX, mujoco.mjtGeom.mjGEOM_CYLINDER
    visual = dict(contype=0, conaffinity=0, group=1, density=0)
    head.add_geom(name="lidar_body", type=cyl, size=[0.05, 0.05, 0], pos=[0, 0, 0],
                  rgba=[0.1, 0.1, 0.1, 1], **visual)
    head.add_geom(name="lidar_base", type=cyl, size=[0.052, 0.035, 0], pos=[0, 0, -0.085],
                  rgba=[0.75, 0.75, 0.75, 1], **visual)
    dz = sensors.camera_height_m - sensors.lidar_height_m
    ahead = sensors.camera_ahead_of_lidar_m
    head.add_geom(name="camera_body", type=box, size=[0.013, 0.062, 0.015], pos=[ahead - 0.016, 0, dz],
                  rgba=[0.05, 0.05, 0.05, 1], **visual)
    head.add_geom(name="camera_mount", type=box, size=[0.04, 0.045, 0.012], pos=[0.02, 0, dz - 0.028],
                  rgba=[0.05, 0.05, 0.05, 1], **visual)
    base.add_geom(name="payload_box", type=box, size=[0.21, 0.15, 0.07], pos=[0.0, 0, 0.2],
                  rgba=[0.9, 0.9, 0.88, 1], **visual)
    head.add_site(name="lidar", pos=[0, 0, 0], size=[0.005, 0.005, 0.005])
    poses = camera_poses(sensors)
    _add_camera(head, "d457_colour", sensors.colour, *poses["colour"], pad=colour_pad(sensors))
    _add_camera(head, "d457_depth", sensors.depth, *poses["depth"])
    _add_camera(head, "d457_right", sensors.depth, *poses["right"])
    return spec, is_b2


def _add_people(spec: mujoco.MjSpec, walkers) -> None:
    """One mocap body per person (sim/people.py), after the robot so that no other geom id
    changes. Geom group 0 like the site, so the LiDAR hits them; no contacts (the base is
    kinematic, collisions with people are checked in SimRobot)."""
    kinds = {"capsule": mujoco.mjtGeom.mjGEOM_CAPSULE, "sphere": mujoco.mjtGeom.mjGEOM_SPHERE}
    for w in walkers:
        body = spec.worldbody.add_body(name=f"{PEOPLE_PREFIX}{w.name}", mocap=True, pos=[*w.route[0], 0.0])
        for part in people.model_parts(w):
            where = {"fromto": list(part["fromto"])} if "fromto" in part else {"pos": list(part["pos"])}
            body.add_geom(name=f"{PEOPLE_PREFIX}{w.name}/{part['name']}", type=kinds[part["kind"]],
                          size=[part["size"], 0, 0], rgba=list(part["rgba"]), contype=0, conaffinity=0,
                          group=0, density=0, **where)


def build(site: L.Site | None = None, build_dir: Path = DEFAULT_BUILD_DIR,
          sensors: S.Sensors | None = None, walkers=()) -> tuple[mujoco.MjModel, dict]:
    """Compile the site with the robot. Returns (model, info); also writes `site.xml` to `build_dir`.

    `walkers` (sim/people.py) are added as moving bodies; they are not part of the site and not
    in `site.xml`. Without them the model is exactly the one without people."""
    site = site or L.default_site()
    sensors = sensors or S.active()
    build_dir = Path(build_dir).resolve()
    files = textures.write_all(site, build_dir / "textures")
    xml = site_xml(site, files)
    (build_dir / "site.xml").write_text(xml, encoding="utf-8")       # the site alone, for any viewer
    spec = mujoco.MjSpec.from_string(xml)
    robot, is_b2 = _robot_spec(sensors)
    x, y, _ = site.start_pose
    frame = spec.worldbody.add_frame(pos=[x, y, 0])
    spec.attach(robot, prefix=ROBOT_PREFIX, frame=frame)
    _add_people(spec, walkers)
    model = spec.compile()
    return model, {"site": site, "is_b2_model": is_b2, "build_dir": build_dir, "sensors": sensors,
                   "walkers": tuple(walkers)}
