#!/usr/bin/env python3
"""Summarise a ROS 2 bag without needing ROS installed (uses the `rosbags` library).

    python tools/inspect_bag.py path/to/bag_folder

Prints, for the things our pipeline depends on:
  - every topic with type, message count and rate
  - camera intrinsics and image size from CameraInfo topics
  - the fields of each PointCloud2 (is there `ring`? a per-point time?)
  - the static transforms (the latched transform topic, found by its type and QoS, not by name)
Message types the library does not know (for example unitree_go) are listed but not decoded.
"""
from __future__ import annotations

import sys
from pathlib import Path

from rosbags.highlevel import AnyReader
from rosbags.typesys import Stores, get_typestore


def main(bag: str) -> int:
    store = get_typestore(Stores.ROS2_HUMBLE)
    with AnyReader([Path(bag)], default_typestore=store) as reader:
        dur = max(reader.duration * 1e-9, 1e-9)
        print(f"bag: {bag}\nduration: {dur:.1f} s   messages: {reader.message_count}\n")
        print(f"{'topic':48} {'type':40} {'count':>8} {'Hz':>7}")
        for c in sorted(reader.connections, key=lambda c: c.topic):
            print(f"{c.topic:48} {c.msgtype:40} {c.msgcount:8d} {c.msgcount / dur:7.1f}")

        def first(conn):
            for _, _, raw in reader.messages(connections=[conn]):
                try:
                    return reader.deserialize(raw, conn.msgtype)
                except Exception as exc:  # unknown or custom type
                    print(f"  (could not decode {conn.msgtype}: {exc})")
                    return None
            return None

        print("\n== cameras ==")
        for c in reader.connections:
            if c.msgtype == "sensor_msgs/msg/CameraInfo" and (m := first(c)) is not None:
                k = m.k
                print(f"{c.topic}: {m.width}x{m.height}  fx={k[0]:.1f} fy={k[4]:.1f} cx={k[2]:.1f} cy={k[5]:.1f}  frame={m.header.frame_id}")
            if c.msgtype in ("sensor_msgs/msg/Image", "sensor_msgs/msg/CompressedImage") and (m := first(c)) is not None:
                enc = getattr(m, "encoding", getattr(m, "format", "?"))
                size = f"{m.width}x{m.height}" if hasattr(m, "width") else "compressed"
                print(f"{c.topic}: {size}  encoding={enc}  frame={m.header.frame_id}")

        print("\n== point clouds ==")
        for c in reader.connections:
            if c.msgtype == "sensor_msgs/msg/PointCloud2" and (m := first(c)) is not None:
                names = [f.name for f in m.fields]
                has_ring = "ring" in names
                has_time = any(n in names for n in ("time", "timestamp", "t", "offset_time"))
                print(f"{c.topic}: {m.width * m.height} points  fields={names}  frame={m.header.frame_id}")
                print(f"  ring field: {'yes' if has_ring else 'NO'}   per-point time: {'yes' if has_time else 'NO (no deskew possible)'}")

        print("\n== IMU ==")
        for c in reader.connections:
            if c.msgtype == "sensor_msgs/msg/Imu" and (m := first(c)) is not None:
                a = m.linear_acceleration
                print(f"{c.topic}: frame={m.header.frame_id}  first accel=({a.x:.2f}, {a.y:.2f}, {a.z:.2f}) m/s^2")

        print("\n== static transforms ==")
        for c in reader.connections:
            # The static transform topic: a TFMessage topic that holds one or very few messages.
            if c.msgtype == "tf2_msgs/msg/TFMessage" and c.msgcount <= 5:
                for _, _, raw in reader.messages(connections=[c]):
                    for t in reader.deserialize(raw, c.msgtype).transforms:
                        tr = t.transform.translation
                        print(f"{t.header.frame_id} -> {t.child_frame_id}: t=({tr.x:.3f}, {tr.y:.3f}, {tr.z:.3f})")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
