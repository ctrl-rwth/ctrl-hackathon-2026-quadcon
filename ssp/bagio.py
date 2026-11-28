"""Reading rosbag2 files without ROS, through the `rosbags` library.

Nothing here knows a topic name: names come from a config file (config/bag.yaml).
`rosbags` is imported inside the functions so that the rest of `ssp` works without it.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import numpy as np

# sensor_msgs/PointField datatype -> numpy
_POINT_DTYPES = {1: "i1", 2: "u1", 3: "<i2", 4: "<u2", 5: "<i4", 6: "<u4", 7: "<f4", 8: "<f8"}
_IMAGE_DTYPES = {"rgb8": (np.uint8, 3), "bgr8": (np.uint8, 3), "mono8": (np.uint8, 1), "8UC1": (np.uint8, 1),
                 "16UC1": (np.dtype("<u2"), 1), "mono16": (np.dtype("<u2"), 1)}


def load_config(path: str | Path) -> dict:
    import yaml
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


@contextmanager
def open_bag(bag: str | Path, custom_types: dict[str, str] | None = None):
    """Open a bag for reading. `custom_types` maps a message type name to its .msg text; those
    types are registered on top of the Humble set so their messages can be decoded."""
    from rosbags.highlevel import AnyReader
    from rosbags.typesys import Stores, get_types_from_msg, get_typestore

    store = get_typestore(Stores.ROS2_HUMBLE)
    for name, text in (custom_types or {}).items():
        store.register(get_types_from_msg(text, name))
    with AnyReader([Path(bag)], default_typestore=store) as reader:
        yield reader


def messages(reader, topic: str) -> Iterator[tuple[float, object]]:
    """(time, message) for one topic. Time is the header stamp when the message has one,
    otherwise the time the recorder received it. Seconds."""
    conns = [c for c in reader.connections if c.topic == topic]
    if not conns:
        raise KeyError(f"topic {topic!r} is not in the bag; it has: {sorted({c.topic for c in reader.connections})}")
    for conn, received_ns, raw in reader.messages(connections=conns):
        msg = reader.deserialize(raw, conn.msgtype)
        yield stamp(msg, received_ns), msg


def stamp(msg, received_ns: int = 0) -> float:
    header = getattr(msg, "header", None)
    if header is not None and (header.stamp.sec or header.stamp.nanosec):
        return header.stamp.sec + header.stamp.nanosec * 1e-9
    return received_ns * 1e-9


def count(reader, topic: str) -> int:
    return sum(c.msgcount for c in reader.connections if c.topic == topic)


def image_array(msg) -> np.ndarray:
    """sensor_msgs/Image -> array. Colour comes back as RGB (H, W, 3), depth as uint16 (H, W)."""
    if msg.encoding not in _IMAGE_DTYPES:
        raise ValueError(f"image encoding {msg.encoding!r} is not supported")
    dtype, channels = _IMAGE_DTYPES[msg.encoding]
    rows = np.frombuffer(bytes(msg.data), dtype=np.uint8).reshape(msg.height, msg.step)
    width_bytes = msg.width * channels * np.dtype(dtype).itemsize
    a = np.ascontiguousarray(rows[:, :width_bytes]).view(dtype).reshape(msg.height, msg.width, channels)
    if msg.encoding == "bgr8":
        a = a[:, :, ::-1]
    return a[:, :, 0] if channels == 1 else a


def cloud_array(msg) -> np.ndarray:
    """sensor_msgs/PointCloud2 -> structured array with the cloud's own field names."""
    dtype = np.dtype({"names": [f.name for f in msg.fields],
                      "formats": [_POINT_DTYPES[f.datatype] for f in msg.fields],
                      "offsets": [f.offset for f in msg.fields], "itemsize": msg.point_step})
    return np.frombuffer(bytes(msg.data), dtype=dtype, count=msg.width * msg.height)


def camera_info(msg) -> dict:
    return {"width": int(msg.width), "height": int(msg.height), "fx": float(msg.k[0]), "fy": float(msg.k[4]),
            "cx": float(msg.k[2]), "cy": float(msg.k[5]), "distortion_model": msg.distortion_model,
            "d": [float(v) for v in msg.d], "frame": msg.header.frame_id}


def quat_to_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    n = x * x + y * y + z * z + w * w
    s = 2.0 / n if n > 0 else 0.0
    return np.array([[1 - s * (y * y + z * z), s * (x * y - z * w), s * (x * z + y * w)],
                     [s * (x * y + z * w), 1 - s * (x * x + z * z), s * (y * z - x * w)],
                     [s * (x * z - y * w), s * (y * z + x * w), 1 - s * (x * x + y * y)]])


def static_transforms(reader, topic: str) -> dict[tuple[str, str], np.ndarray]:
    """(parent, child) -> 4x4 pose of the child frame in the parent frame, from a tf_static topic."""
    out = {}
    for _, msg in messages(reader, topic):
        for tr in msg.transforms:
            q, t = tr.transform.rotation, tr.transform.translation
            T = np.eye(4)
            T[:3, :3] = quat_to_matrix(q.x, q.y, q.z, q.w)
            T[:3, 3] = (t.x, t.y, t.z)
            out[(tr.header.frame_id, tr.child_frame_id)] = T
    return out


def chain(transforms: dict[tuple[str, str], np.ndarray], source: str, target: str) -> np.ndarray | None:
    """4x4 that maps a point given in `source` into `target`, by walking the transform tree.
    None if the two frames are not connected."""
    edges: dict[str, list[tuple[str, np.ndarray]]] = {}
    for (parent, child), T in transforms.items():
        edges.setdefault(child, []).append((parent, T))                    # child coords -> parent coords
        edges.setdefault(parent, []).append((child, np.linalg.inv(T)))
    todo, seen = [(source, np.eye(4))], {source}
    while todo:
        frame, T_acc = todo.pop()
        if frame == target:
            return T_acc
        for nxt, T in edges.get(frame, []):
            if nxt not in seen:
                seen.add(nxt)
                todo.append((nxt, T @ T_acc))
    return None
