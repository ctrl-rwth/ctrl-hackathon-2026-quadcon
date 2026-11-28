"""ADAPTER STUB, NOT IMPLEMENTED ON PURPOSE: velocity commands -> the Unitree B2.

Nothing in this repository calls unitree_sdk2. The follower publishes geometry_msgs/Twist
(body frame: linear.x forward, linear.y to the left in m/s, angular.z in rad/s) on the topic
named in `ros.command_topic`. If the robot already takes a Twist topic, that name is all that
is needed and this file stays unused. If it only takes the SDK's sport call, the person who
is allowed to connect to the robot has to write the few lines below; we are not.

What the adapter needs, to be filled in by the supervisor (every item is unknown to us):

    1. Which interface moves this B2: the sport client of unitree_sdk2 (C++) or
       unitree_sdk2_python with a call of the form Move(vx, vy, vyaw), or the ROS 2 request topic
       of unitree_ros2 (a request message carrying an API id and the three numbers as JSON).
       The names, the API id and the units are documented by Unitree for the Go2; for the B2
       they must be read from the SDK version that is on the robot. CONFIRM, do not guess.
    2. The network interface and DDS domain the SDK has to be initialised with
       (config/robot.example.yaml: network.interface, network.dds_domain_id).
    3. What state the robot must be in before it accepts a move (standing, which mode), and
       who puts it there. This adapter must never stand the robot up by itself.
    4. The speed the supervisor allows (config: ros.max_vx, max_vy, max_wz; the follower
       already uses only half of it).
    5. How often the call has to be repeated and what the robot does when the calls stop.
       The adapter must forward a zero command when no Twist has arrived for 0.5 s
       (ssp.interfaces.Watchdog does exactly that) and must not rely on the robot's own timeout.
"""
from __future__ import annotations

from ssp.interfaces import SpeedLimits, Watchdog


class UnitreeMoveAdapter:
    """Twist in, one SDK move call out. See the module docstring for what is missing."""

    def __init__(self, limits: SpeedLimits):
        self.watchdog = Watchdog(limits)               # clips to the limits; zero if not renewed within 0.5 s

    def on_twist(self, vx: float, vy: float, wz: float) -> None:
        self.watchdog.set(vx, vy, wz)

    def send(self) -> None:
        """Call at the rate the robot expects, with Watchdog.command() as the three numbers."""
        vx, vy, wz = self.watchdog.command()
        raise NotImplementedError("the Unitree move call is not implemented: see the list at the top of ros/unitree_adapter.py "
                                  f"(would have sent vx={vx:.2f}, vy={vy:.2f}, wz={wz:.2f})")
