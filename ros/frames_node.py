#!/usr/bin/env python3
"""Publishes the fixed part of the TF tree, the robot's outline and the ladder markers for RViz.

    python3 ros/frames_node.py [--config config/nav.b2.yaml] [--records out/walkby/<run>/ladder_*/records.json ...]
                               [--tf-static-topic /tf_static] [--driver-tf-static /tf_static]

    /tf_static            base_link -> lidar_link -> head_link, base_link -> imu_link   (ros/frames.py)
    /ssp/footprint        geometry_msgs/PolygonStamped in base_link: the body's outline
    /ssp/ladders          visualization_msgs/MarkerArray in map: one post and one line of text
                          ("L4  NOT_OK") per ladder record given with --records, coloured by verdict

It sends nothing to the robot and reads no sensor. rclpy only.

--tf-static-topic other than /tf_static (for example /ssp/tf_static) keeps our tree on topics of
its own; the camera's inner frames, which the camera driver publishes on --driver-tf-static, are
then copied over, so that the tree is still whole. See HANDOVER.md, "One TF tree".
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import rclpy  # noqa: E402
from rclpy.executors import ExternalShutdownException  # noqa: E402
from geometry_msgs.msg import Point32, PolygonStamped, TransformStamped  # noqa: E402
from rclpy.node import Node  # noqa: E402
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile  # noqa: E402
from tf2_msgs.msg import TFMessage  # noqa: E402
from visualization_msgs.msg import Marker, MarkerArray  # noqa: E402

from ros import frames  # noqa: E402
from ssp import navconfig  # noqa: E402

LATCHED = QoSProfile(depth=10, history=HistoryPolicy.KEEP_LAST, durability=DurabilityPolicy.TRANSIENT_LOCAL)


class Frames(Node):
    def __init__(self, cfg: frames.FramesConfig, records: list[dict], tf_static_topic: str, driver_tf_static: str, map_frame: str):
        super().__init__("ssp_frames")
        self.cfg, self.ours, self.copied = cfg, [], {}
        self.tf_pub = self.create_publisher(TFMessage, tf_static_topic, LATCHED)
        now = self.get_clock().now().to_msg()
        for parent, child, (x, y, z) in frames.static_transforms(cfg):
            t = TransformStamped()
            t.header.stamp, t.header.frame_id, t.child_frame_id = now, parent, child
            t.transform.translation.x, t.transform.translation.y, t.transform.translation.z = x, y, z
            t.transform.rotation.w = 1.0
            self.ours.append(t)
        if tf_static_topic != driver_tf_static:          # a tree on topics of its own: bring the camera's inner frames along
            self.create_subscription(TFMessage, driver_tf_static, self.copy, LATCHED)
        self.publish_tree()

        outline = PolygonStamped()
        outline.header.stamp, outline.header.frame_id = now, cfg.base_frame
        outline.polygon.points = [Point32(x=float(x), y=float(y), z=0.0) for x, y in frames.footprint(cfg)]
        self.outline, self.outline_pub = outline, self.create_publisher(PolygonStamped, "/ssp/footprint", LATCHED)
        self.outline_pub.publish(outline)
        self.create_timer(1.0, self.again)               # the outline moves with base_link: RViz wants a fresh stamp

        markers = MarkerArray()
        for k, m in enumerate(frames.ladder_markers(records)):
            post, text = Marker(), Marker()
            for mk, kind, ident in ((post, Marker.CYLINDER, 2 * k), (text, Marker.TEXT_VIEW_FACING, 2 * k + 1)):
                mk.header.stamp, mk.header.frame_id, mk.ns, mk.id, mk.type, mk.action = now, map_frame, "ladders", ident, kind, Marker.ADD
                mk.pose.position.x, mk.pose.position.y, mk.pose.orientation.w = m["x"], m["y"], 1.0
                mk.color.r, mk.color.g, mk.color.b, mk.color.a = (*m["rgb"], 0.9)
            post.pose.position.z, post.scale.x, post.scale.y, post.scale.z = 0.75, 0.12, 0.12, 1.5
            text.pose.position.z, text.scale.z, text.text = 1.8, 0.28, m["text"]
            text.color.r, text.color.g, text.color.b, text.color.a = 0.05, 0.05, 0.05, 1.0
            markers.markers += [post, text]
        self.ladder_pub = self.create_publisher(MarkerArray, "/ssp/ladders", LATCHED)
        self.ladder_pub.publish(markers)
        self.get_logger().info(f"static frames on {tf_static_topic}: " + ", ".join(f"{t.header.frame_id} -> {t.child_frame_id}" for t in self.ours)
                               + f"; {len(markers.markers) // 2} ladder marker(s); IMU mounting is identity (not known, CONFIRM)")

    def publish_tree(self):
        self.tf_pub.publish(TFMessage(transforms=self.ours + list(self.copied.values())))

    def copy(self, msg: TFMessage):
        """The driver's static frames, without anything that would give one of our frames a second parent."""
        mine = {t.child_frame_id for t in self.ours}
        new = {t.child_frame_id: t for t in msg.transforms if t.child_frame_id not in mine and t.header.frame_id != "world"}
        if set(new) - set(self.copied):
            self.copied.update(new)
            self.publish_tree()

    def again(self):
        self.outline.header.stamp = self.get_clock().now().to_msg()
        self.outline_pub.publish(self.outline)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(ROOT / "config" / "nav.b2.yaml"))
    ap.add_argument("--records", nargs="*", default=[], help="records.json files of a walk-by or patrol: their ladders are drawn")
    ap.add_argument("--tf-static-topic", default="/tf_static")
    ap.add_argument("--driver-tf-static", default="/tf_static")
    a, _ = ap.parse_known_args()
    settings = navconfig.load(a.config)
    cfg = navconfig.section(settings, "frames", frames.FramesConfig)
    records = []
    for path in (p for p in a.records if p):            # the launch file passes an empty string when none is given
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        records += data.get("records", []) if isinstance(data, dict) else data
    rclpy.init()
    node = Frames(cfg, records, a.tf_static_topic, a.driver_tf_static, str((settings.get("ros") or {}).get("map_frame", "map")))
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        try:                      # ros2 launch sends Ctrl-C to every process; a second one may arrive right here
            node.destroy_node()
            rclpy.try_shutdown()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
