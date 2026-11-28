"""Sensor settings of the simulated robot, and the image-space effects that make its data look
less perfect than a renderer's.

Two presets:

  BAG    what the organisers' bag shows (context/bag-inspection.md): colour 1280 x 720 with its
         real intrinsics and lens distortion, depth 848 x 480 from its own sensor 59 mm to the
         side (NOT aligned to colour), Helios 5515 ring angles, rear 90 deg of the LiDAR empty,
         10 Hz LiDAR, 100 Hz IMU, body sway while walking. This is the default.
  SHEET  what we assumed from the organisers' sheet before the bag existed: 1280 x 800,
         65 deg vertical field of view, depth aligned to colour, evenly spaced rings.

One switch selects the preset: the environment variable SSP_SIM_SENSORS (`bag` or `sheet`), or
`SimRobot(sensors=SHEET)`. To drop the old values for good, delete the SHEET block and the
switch below; nothing else refers to it.

Every number here is either measured (the comment says where) or a guess marked CONFIRM.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, replace

import cv2
import numpy as np


@dataclass(frozen=True)
class Camera:
    """Pinhole camera, OpenCV / ROS convention: a point (X, Y, Z) in the optical frame (x right,
    y down, z forward) lands on pixel index u = fx X / Z + cx, v = fy Y / Z + cy."""
    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float
    distortion: tuple[float, ...] = ()        # plumb_bob: k1 k2 p1 p2 k3

    @property
    def k(self) -> tuple[float, float, float, float]:
        return self.fx, self.fy, self.cx, self.cy

    def info(self, frame: str) -> dict:
        """Same keys as ssp.bagio.camera_info, so simulated and real meta.json read alike."""
        return {"width": self.width, "height": self.height, "fx": self.fx, "fy": self.fy, "cx": self.cx,
                "cy": self.cy, "distortion_model": "plumb_bob", "d": list(self.distortion) or [0.0] * 5, "frame": frame}


def _fov_camera(width: int, height: int, fovy_deg: float) -> Camera:
    f = (height / 2) / math.tan(math.radians(fovy_deg) / 2)
    return Camera(width, height, f, f, (width - 1) / 2, (height - 1) / 2)


_IDENTITY = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))


@dataclass(frozen=True)
class Sensors:
    name: str
    colour: Camera
    depth: Camera
    # p_colour = T @ p_depth, optical frames. Identity = depth is rendered from the colour camera.
    T_colour_depth: tuple = _IDENTITY
    depth_aligned_to_colour: bool = False
    depth_scale_m: float = 0.001
    depth_min_m: float = 0.52            # D457 sheet value for full resolution. CONFIRM for 848 x 480
    depth_max_m: float = 10.0            # beyond this the simulator reports nothing. CONFIRM
    stereo_baseline_m: float = 0.095     # D457 data sheet
    # Depth noise: sigma_z = z^2 * sigma_d / (fx * baseline), the stereo error law. sigma_d is
    # the disparity noise in pixels.
    depth_disparity_sigma_px: float = 0.3
    depth_noise_blur_px: float = 2.5     # the noise is smooth over a few pixels, not white. CONFIRM
    depth_fattening_px: int = 2          # foreground grows by this many pixels (matching window). CONFIRM
    depth_speckle_share: float = 0.01    # share of pixels lost in random blobs. CONFIRM
    stereo_shadow: bool = True           # no depth where the second imager cannot see the surface
    exposure_s: float = 0.015            # for motion blur. Judged by eye from blurred bag frames. CONFIRM
    gain_spread: float = 0.12            # frame-to-frame brightness variation (+-). CONFIRM
    pixel_noise: float = 2.0             # grey levels. CONFIRM
    camera_hz: float = 30.0
    lidar_hz: float = 10.0
    imu_hz: float = 100.0
    lidar_elevations_deg: tuple[float, ...] = ()
    lidar_azimuth_step_deg: float = 0.2
    lidar_blind_rear_deg: float = 0.0    # rays further than (180 - this) deg from straight ahead are dropped
    lidar_start_azimuth_deg: float = 0.0
    lidar_clockwise: bool = True
    lidar_range_sigma_m: float = 0.01
    lidar_dropout: float = 0.02          # CONFIRM
    lidar_min_range_m: float = 0.2
    lidar_max_range_m: float = 40.0
    # Mounting, metres.
    camera_height_m: float = 0.77
    lidar_height_m: float = 0.72
    camera_ahead_of_lidar_m: float = 0.08      # tape measure, context/03-robot. CONFIRM
    colour_lateral_m: float = 0.0              # + = left of the LiDAR axis
    camera_pitch_down_deg: float = 0.0
    # Body motion while walking: amplitudes of a sine at the step frequency.
    sway_pitch_deg: float = 0.0
    sway_roll_deg: float = 0.0
    sway_height_m: float = 0.0
    # IMU. Rows have the layout of the bag's imu.csv; see SimRobot.imu_since_last_call.
    imu_gyro_bias_dps: tuple = (0.0, 0.0, 0.0)          # constant error of the angular velocity, deg/s per axis
    imu_gyro_sigma_dps: tuple = (0.0, 0.0, 0.0)         # noise of each sample
    imu_accel_sigma_resting: tuple = (0.0, 0.0, 0.0)    # m/s^2 per sample, robot at rest
    imu_accel_sigma_walking: tuple = (0.0, 0.0, 0.0)    # m/s^2 per sample while walking
    imu_mount_rpy_deg: tuple = (0.0, 0.0, 0.0)          # how the IMU sits in the body: roll, pitch, yaw

    def depth_sigma_m(self, z):
        return z * z * self.depth_disparity_sigma_px / (self.depth.fx * self.stereo_baseline_m)


# ---------------------------------------------------------------------------------------------
# BAG: measured on rosbag2_2026_11_28-00_48_42 (tools/inspect_bag.py, tools/bag_look.py).
BAG = Sensors(
    name="bag",
    colour=Camera(1280, 720, 643.64, 642.90, 643.50, 361.96, (-0.05437, 0.06552, -0.00077, 0.00008, -0.02152)),
    depth=Camera(848, 480, 431.05, 431.05, 425.93, 241.04),
    # depth_to_color extrinsic of the bag (same values in /tf_static and in the Extrinsics message).
    T_colour_depth=((0.999996, 0.000658, 0.002630, -0.059129),
                    (-0.000665, 0.999996, 0.002681, 0.000085),
                    (-0.002628, -0.002683, 0.999993, 0.000461),
                    (0.0, 0.0, 0.0, 1.0)),
    depth_aligned_to_colour=False,
    # Floor residuals in the bag: 9.2 mm at 2 m and 18.9 mm at 3 m perpendicular to the floor,
    # i.e. 24 mm and 74 mm along the optical axis, i.e. 0.24 and 0.34 px of disparity.
    depth_disparity_sigma_px=0.3,
    lidar_elevations_deg=(-52.75, -50.99, -48.19, -45.26, -42.40, -39.11, -36.29, -33.23, -30.41, -27.36, -24.66,
                          -21.62, -18.78, -15.75, -12.75, -9.80, -7.85, -6.49, -5.10, -3.93, -2.65, -1.32, 0.0,
                          1.32, 2.65, 3.95, 5.43, 6.92, 8.84, 10.86, 12.96, 14.86),
    lidar_azimuth_step_deg=0.2,
    lidar_blind_rear_deg=45.0,           # no points beyond +-135 deg from straight ahead
    lidar_start_azimuth_deg=-3.6,        # the sweep starts just right of straight ahead ...
    lidar_clockwise=True,                # ... and turns clockwise seen from above
    lidar_range_sigma_m=0.01,            # floor plane residual of the lowest rings: 8-10 mm rms
    camera_height_m=0.77,                # floor plane fit in 342 depth images: median 0.771 m
    lidar_height_m=0.72,                 # floor plane fit in the clouds: median 0.721 m
    colour_lateral_m=-0.012,             # housing centred on the LiDAR (photo), colour sensor 11.6 mm right of centre. CONFIRM
    camera_pitch_down_deg=0.4,           # same plane fit: median +0.38 deg
    sway_pitch_deg=0.9, sway_roll_deg=0.8, sway_height_m=0.018,   # half the 5-95 % spread of that fit
    # The first 0.9 s of the bag, the robot at rest (acceleration noise 0.01 m/s^2): mean and
    # standard deviation of the angular velocity and of the acceleration. One second of one
    # recording, and the mean may be the robot settling rather than a bias. CONFIRM
    imu_gyro_bias_dps=(0.90, 0.15, 0.26), imu_gyro_sigma_dps=(0.26, 0.04, 0.06),
    imu_accel_sigma_resting=(0.005, 0.004, 0.012),
    imu_accel_sigma_walking=(0.95, 1.29, 2.33),         # whole bag, walking: the motion and the step impacts together
    # The real mounting is not known: nothing in the bag links imu_link to anything (at rest the
    # real IMU's z axis is 1.8 deg off the vertical). This mounting is made up on purpose and is
    # told to nobody: the navigation must work without it.
    imu_mount_rpy_deg=(2.0, -3.0, 35.0),
)

# ---------------------------------------------------------------------------------------------
# SHEET: the values assumed before the bag arrived. Kept for comparison; see the module docstring.
_sheet_colour = _fov_camera(1280, 800, 65.0)
SHEET = Sensors(
    name="sheet",
    colour=_sheet_colour,
    depth=_sheet_colour,
    depth_aligned_to_colour=True,
    depth_max_m=6.0,
    depth_fattening_px=0, depth_speckle_share=0.0, stereo_shadow=False, depth_noise_blur_px=0.0,
    exposure_s=0.0, gain_spread=0.0, pixel_noise=0.0,
    lidar_elevations_deg=tuple(float(v) for v in np.linspace(-16.0, 15.0, 32)),
    lidar_azimuth_step_deg=0.4, lidar_range_sigma_m=0.015, lidar_dropout=0.0, lidar_min_range_m=0.3,
    lidar_max_range_m=30.0,
    camera_height_m=0.78, lidar_height_m=0.715,
)

PRESETS = {"bag": BAG, "sheet": SHEET}


def active() -> Sensors:
    """The preset selected by SSP_SIM_SENSORS (default: bag)."""
    name = os.environ.get("SSP_SIM_SENSORS", "bag").lower()
    if name not in PRESETS:
        raise ValueError(f"SSP_SIM_SENSORS must be one of {sorted(PRESETS)}, got {name!r}")
    return PRESETS[name]


def ideal(sensors: Sensors) -> Sensors:
    """The same geometry without noise, blur, holes or sway: for tests that check geometry."""
    return replace(sensors, depth_disparity_sigma_px=0.0, depth_fattening_px=0, depth_speckle_share=0.0,
                   stereo_shadow=False, exposure_s=0.0, gain_spread=0.0, pixel_noise=0.0,
                   lidar_range_sigma_m=0.0, lidar_dropout=0.0, sway_pitch_deg=0.0, sway_roll_deg=0.0,
                   sway_height_m=0.0, imu_gyro_bias_dps=(0.0, 0.0, 0.0), imu_gyro_sigma_dps=(0.0, 0.0, 0.0),
                   imu_accel_sigma_resting=(0.0, 0.0, 0.0), imu_accel_sigma_walking=(0.0, 0.0, 0.0))


# ---------------------------------------------------------------------------------------------
# Effects. All of them work on plain arrays, so they are tested without MuJoCo.

def fatten_foreground(depth: np.ndarray, radius_px: int) -> np.ndarray:
    """Stereo matching compares windows, so a near object claims the pixels around it: thin
    parts look wider and narrow gaps close. Modelled as a minimum filter over valid depths."""
    if radius_px <= 0:
        return depth
    d = np.where(depth > 0, depth, np.inf).astype(np.float32)
    k = 2 * radius_px + 1
    out = cv2.erode(d, np.ones((k, k), np.uint8), borderType=cv2.BORDER_REPLICATE)
    return np.where(np.isfinite(out), out, 0.0).astype(np.float32)


def stereo_shadow(depth_left: np.ndarray, depth_right: np.ndarray, fx: float, baseline_m: float,
                  tolerance: float = 0.04) -> np.ndarray:
    """Depth exists only where both imagers see the surface. A pixel of the left image at depth z
    is seen by the right imager at column u - fx * baseline / z; if the right imager sees
    something clearly nearer there, or that column is outside its image, the left pixel gets no
    depth. This gives the band without depth on the left side of every foreground object and at
    the left image border, as in the real images. Returns the left depth with those pixels zeroed."""
    h, w = depth_left.shape
    out = depth_left.copy()
    v, u = np.nonzero(depth_left > 0)
    z = depth_left[v, u]
    ur = np.rint(u - fx * baseline_m / z).astype(np.int64)
    outside = ur < 0
    zr = depth_right[v, np.clip(ur, 0, w - 1)]
    hidden = outside | ((zr > 0) & (zr < z * (1.0 - tolerance) - 0.02))
    out[v[hidden], u[hidden]] = 0.0
    return out


def depth_noise(depth: np.ndarray, sensors: Sensors, rng: np.random.Generator) -> np.ndarray:
    """Add range noise that grows with the square of the range (stereo: a fixed error in disparity
    is an error in z of z^2 / (f b)). The noise field is smoothed over a few pixels because real
    depth errors are, which makes them harder to average away than white noise."""
    if sensors.depth_disparity_sigma_px <= 0:
        return depth
    field_ = rng.normal(0.0, 1.0, depth.shape).astype(np.float32)
    if sensors.depth_noise_blur_px > 0:
        field_ = cv2.GaussianBlur(field_, (0, 0), sensors.depth_noise_blur_px)
        field_ /= max(float(field_.std()), 1e-6)
    out = depth + field_ * sensors.depth_sigma_m(depth)
    return np.where(depth > 0, out, 0.0).astype(np.float32)


def speckle_holes(depth: np.ndarray, share: float, rng: np.random.Generator) -> np.ndarray:
    """Random small blobs without depth (failed matches on plain or shiny surfaces)."""
    if share <= 0:
        return depth
    h, w = depth.shape
    seeds = rng.random((h // 6 + 1, w // 6 + 1)) < share * 1.6
    mask = cv2.resize(seeds.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
    mask &= rng.random((h, w)) < 0.75
    out = depth.copy()
    out[mask] = 0.0
    return out


def finish_depth(depth_left: np.ndarray, depth_right: np.ndarray | None, sensors: Sensors,
                 rng: np.random.Generator) -> np.ndarray:
    """Ideal z-depth image(s) from the renderer -> what the sensor would report (metres, 0 = none)."""
    cam = sensors.depth
    d = fatten_foreground(depth_left, sensors.depth_fattening_px)
    if sensors.stereo_shadow and depth_right is not None:
        d = stereo_shadow(d, fatten_foreground(depth_right, sensors.depth_fattening_px), cam.fx, sensors.stereo_baseline_m)
    d = depth_noise(d, sensors, rng)
    d = speckle_holes(d, sensors.depth_speckle_share, rng)
    d[(d < sensors.depth_min_m) | (d > sensors.depth_max_m)] = 0.0
    return d.astype(np.float32)


def distortion_maps(camera: Camera, pad: int) -> tuple[np.ndarray, np.ndarray] | None:
    """Lookup maps that turn an ideal pinhole render into the distorted image a real lens gives.
    The render must be `pad` pixels larger on every side (the lens pulls in a little of what lies
    outside the ideal frame). None if the camera has no distortion."""
    if not any(camera.distortion):
        return None
    K = np.array([[camera.fx, 0, camera.cx], [0, camera.fy, camera.cy], [0, 0, 1.0]])
    P = K.copy()
    P[0, 2] += pad
    P[1, 2] += pad
    u, v = np.meshgrid(np.arange(camera.width, dtype=np.float32), np.arange(camera.height, dtype=np.float32))
    pts = np.stack([u.ravel(), v.ravel()], 1).reshape(-1, 1, 2)
    # For each pixel of the distorted image: where does that ray sit in the ideal (padded) render?
    und = cv2.undistortPoints(pts, K, np.array(camera.distortion, np.float64), P=P).reshape(camera.height, camera.width, 2)
    return und[..., 0].astype(np.float32), und[..., 1].astype(np.float32)


def motion_blur(rgb: np.ndarray, shift_u_px: float, shift_v_px: float) -> np.ndarray:
    """Smear the image along the direction it moved during the exposure."""
    length = int(round(math.hypot(shift_u_px, shift_v_px)))
    if length < 2:
        return rgb
    k = np.zeros((length * 2 + 1, length * 2 + 1), np.float32)
    c = length
    cv2.line(k, (int(round(c - shift_u_px / 2)), int(round(c - shift_v_px / 2))),
             (int(round(c + shift_u_px / 2)), int(round(c + shift_v_px / 2))), 1.0, 1)
    k /= max(float(k.sum()), 1e-6)
    return cv2.filter2D(rgb, -1, k, borderType=cv2.BORDER_REPLICATE)


def finish_colour(rgb: np.ndarray, sensors: Sensors, rng: np.random.Generator, yaw_rate: float = 0.0,
                  pitch_rate: float = 0.0) -> np.ndarray:
    """Blur by rotation during the exposure, then exposure variation and pixel noise."""
    cam = sensors.colour
    out = motion_blur(rgb, cam.fx * yaw_rate * sensors.exposure_s, cam.fy * pitch_rate * sensors.exposure_s)
    if sensors.gain_spread > 0 or sensors.pixel_noise > 0:
        gain = 1.0 + rng.uniform(-sensors.gain_spread, sensors.gain_spread) if sensors.gain_spread > 0 else 1.0
        f = out.astype(np.float32) * gain
        if sensors.pixel_noise > 0:
            f += rng.normal(0.0, sensors.pixel_noise, f.shape).astype(np.float32)
        out = np.clip(f, 0, 255).astype(np.uint8)
    return out


def lidar_rays(sensors: Sensors) -> dict:
    """Directions of one revolution in the LiDAR frame (x forward, y left, z up), in firing order.

    Returns dict(direction (N, 3), ring (N,), t (N,) seconds from the start of the revolution).
    Azimuths in the blind rear sector are left out."""
    period = 1.0 / sensors.lidar_hz
    n_az = int(round(360.0 / sensors.lidar_azimuth_step_deg))
    k = np.arange(n_az)
    sign = -1.0 if sensors.lidar_clockwise else 1.0
    az = np.radians(sensors.lidar_start_azimuth_deg + sign * k * sensors.lidar_azimuth_step_deg)
    t_az = k * period / n_az
    wrapped = np.degrees(np.arctan2(np.sin(az), np.cos(az)))
    keep = np.abs(wrapped) <= 180.0 - sensors.lidar_blind_rear_deg + 1e-9
    az, t_az = az[keep], t_az[keep]
    el = np.radians(np.array(sensors.lidar_elevations_deg))
    A, E = np.meshgrid(az, el, indexing="ij")                        # (n_az, rings): firing order
    direction = np.stack([np.cos(E) * np.cos(A), np.cos(E) * np.sin(A), np.sin(E)], -1).reshape(-1, 3)
    ring = np.tile(np.arange(len(el)), len(az))
    t = np.repeat(t_az, len(el))
    return {"direction": direction, "ring": ring.astype(np.uint16), "t": t.astype(np.float32)}
