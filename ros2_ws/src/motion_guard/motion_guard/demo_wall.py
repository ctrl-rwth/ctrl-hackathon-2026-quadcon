"""Demo for the pitch video: the robot walks towards a wall and stops by itself.

    ros2 launch motion_guard guard.launch.py demo:=true     # guard + bridge (dry run) + this demo
    ros2 run motion_guard guard_view                        # the screen to film

This one node plays "navigation", "camera team" and "operator", and simulates the wall: the
simulated B2 cannot walk, so the wall comes closer at the speed the guard lets through
(/cmd_vel_safe), like the real robot walking towards it. Captions go to /demo/caption, and
guard_view shows them on top of the screen.
"""
from geometry_msgs.msg import Twist
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from sensor_msgs.msg import PointCloud2
from std_msgs.msg import Bool, String
from std_srvs.srv import Trigger

from motion_guard.fake_obstacle import wall_cloud

RATE = 20.0          # Hz, like a navigation stack
START_DISTANCE = 2.5  # m between the body edge and the wall
HALF_LENGTH = 0.60    # same as the guard's body_half_length

# One row per scene: seconds, caption, forward speed "navigation" asks for (None = nothing),
# worker visible, and something to do when the scene starts.
SCENES = [
    (4.0, "Robot standing 2.5 m in front of a wall. Nobody asks it to move.", None, False, "wall"),
    (8.0, "1/4  Navigation asks 0.5 m/s towards the wall. Watch the guard brake.",
     0.5, False, None),
    (4.0, "     Navigation still asks 0.5 m/s. The guard says no.", 0.5, False, None),
    (5.0, "2/4  Navigation backs away from the wall: always allowed.", -0.3, False, None),
    (8.0, "3/4  A worker is visible (camera team): 30 % speed.", 0.5, True, "wall"),
    (5.0, "4/4  Operator presses the e-stop: immediate stop.", 0.5, False, "estop"),
    (9.0, "     E-stop reset: the robot continues and stops again at the wall.",
     0.5, False, "reset"),
    (3.0, "End of demo.", None, False, None),
]


class DemoWall(Node):

    def __init__(self):
        super().__init__("demo_wall")
        self.cmd_pub = self.create_publisher(Twist, "/cmd_vel_nav", 10)
        self.person_pub = self.create_publisher(Bool, "/safety/person_detected", 10)
        self.estop_pub = self.create_publisher(Bool, "/safety/estop", 10)
        self.caption_pub = self.create_publisher(String, "/demo/caption", 10)
        self.cloud_pub = self.create_publisher(PointCloud2, "/scan_cloud", 10)
        self.reset_client = self.create_client(Trigger, "/safety/reset")
        self.create_subscription(Twist, "/cmd_vel_safe", self.on_safe_cmd, 10)

        self.wall = START_DISTANCE
        self.robot_speed = 0.0
        self.scene = -1
        self.scene_time_left = 0.0
        self.ticks = 0
        self.timer = self.create_timer(1.0 / RATE, self.on_timer)

    def on_safe_cmd(self, msg: Twist):
        self.robot_speed = msg.linear.x  # what the guard really lets the robot do

    def on_timer(self):
        dt = 1.0 / RATE
        self.scene_time_left -= dt
        if self.scene_time_left <= 0.0:
            if self.scene + 1 >= len(SCENES):
                self.timer.cancel()
                raise SystemExit  # demo over
            self.start_scene(self.scene + 1)
        seconds, caption, speed, person, action = SCENES[self.scene]

        # "Navigation" and "camera team".
        if speed is not None:
            msg = Twist()
            msg.linear.x = speed
            self.cmd_pub.publish(msg)
        if person:
            self.person_pub.publish(Bool(data=True))
        self.caption_pub.publish(String(data=caption))

        # The robot walks at the guarded speed, so the wall comes closer. Lidar at 10 Hz.
        self.wall = max(0.0, self.wall - self.robot_speed * dt)
        self.ticks += 1
        if self.ticks % 2 == 0:
            self.cloud_pub.publish(wall_cloud(self.wall, HALF_LENGTH,
                                              self.get_clock().now().to_msg(), "base_link"))

    def start_scene(self, index):
        self.scene = index
        seconds, caption, speed, person, action = SCENES[index]
        self.scene_time_left = seconds
        print(f">>> {caption}", flush=True)
        if action == "wall":
            self.wall = START_DISTANCE
        elif action == "estop":
            self.estop_pub.publish(Bool(data=True))
        elif action == "reset":
            self.reset_client.call_async(Trigger.Request())


def main():
    rclpy.init()
    try:
        rclpy.spin(DemoWall())
    except (KeyboardInterrupt, ExternalShutdownException, SystemExit):
        pass
    finally:
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
