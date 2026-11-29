#!/usr/bin/env python3
"""Save the colour camera's frames of the next few seconds as picture files. rclpy and numpy only.

    python3 ros/snap.py [--seconds 2] [--out snap_<time>] [--topic /camera_depth/head/color/image_raw]

Runs on the robot PC, in the SENSOR shell (the camera is on ROS_DOMAIN_ID 1: source ros/env_sensors.sh).
It subscribes, writes every frame it gets as <out>/frame_<n>.ppm (binary PPM, readable by any picture
tool; no OpenCV needed here) and <out>/frames.json (time stamp, size and encoding per frame), and ends.
It publishes nothing. tools/snap_and_report.sh runs it over ssh and turns the sharpest frame into a form.

Exit code 0 if at least one frame was written, 1 if none arrived (wrong domain? camera not running?),
2 if the frames have an encoding this script cannot turn into a picture (they are then saved as .raw).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image

# encoding -> (channels, order of the channels to get R, G, B)
KNOWN = {"rgb8": (3, (0, 1, 2)), "bgr8": (3, (2, 1, 0)), "rgba8": (4, (0, 1, 2)), "bgra8": (4, (2, 1, 0)), "mono8": (1, (0, 0, 0))}


def to_rgb(msg: Image) -> np.ndarray | None:
    """H x W x 3 uint8, or None for an encoding that is not in KNOWN."""
    if msg.encoding not in KNOWN:
        return None
    channels, order = KNOWN[msg.encoding]
    rows = np.frombuffer(bytes(msg.data), np.uint8).reshape(msg.height, msg.step)[:, : msg.width * channels]
    return np.ascontiguousarray(rows.reshape(msg.height, msg.width, channels)[:, :, list(order)])


def write_ppm(path: Path, rgb: np.ndarray) -> None:
    with open(path, "wb") as f:
        f.write(f"P6\n{rgb.shape[1]} {rgb.shape[0]}\n255\n".encode("ascii"))
        f.write(rgb.tobytes())


class Snap(Node):
    def __init__(self, topic: str, out: Path, limit: int):
        super().__init__("ssp_snap")
        self.out, self.limit, self.frames, self.unknown = out, limit, [], 0
        self.create_subscription(Image, topic, self.on_image, qos_profile_sensor_data)

    def on_image(self, msg: Image):
        if len(self.frames) >= self.limit:
            return
        n = len(self.frames)
        rgb = to_rgb(msg)
        if rgb is None:
            name, self.unknown = f"frame_{n:03d}.raw", self.unknown + 1
            (self.out / name).write_bytes(bytes(msg.data))
        else:
            name = f"frame_{n:03d}.ppm"
            write_ppm(self.out / name, rgb)
        self.frames.append({"file": name, "stamp": msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9, "width": msg.width,
                            "height": msg.height, "encoding": msg.encoding, "frame_id": msg.header.frame_id})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--topic", default="/camera_depth/head/color/image_raw")
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--out", default=time.strftime("snap_%Y%m%d_%H%M%S"))
    ap.add_argument("--max-frames", type=int, default=90)
    a, _ = ap.parse_known_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = Snap(a.topic, out, a.max_frames)
    end = time.monotonic() + a.seconds
    try:
        while time.monotonic() < end and len(node.frames) < a.max_frames:
            rclpy.spin_once(node, timeout_sec=0.1)
    except KeyboardInterrupt:
        pass
    (out / "frames.json").write_text(json.dumps({"topic": a.topic, "seconds": a.seconds, "frames": node.frames}, indent=1), encoding="utf-8")
    n, unknown = len(node.frames), node.unknown
    node.destroy_node()
    rclpy.try_shutdown()
    if n == 0:
        print(f"snap: NO frame on {a.topic} in {a.seconds} s. Is this the sensor shell (ROS_DOMAIN_ID 1, source ros/env_sensors.sh)? "
              f"Is the camera running (ros2 topic hz {a.topic})?", file=sys.stderr)
        return 1
    print(f"snap: {n} frame(s) of {a.topic} in {out}" + (f"; {unknown} in an encoding without a picture format here, saved as .raw" if unknown else ""))
    return 2 if unknown == n else 0


if __name__ == "__main__":
    raise SystemExit(main())
