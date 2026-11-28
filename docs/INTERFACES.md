# Team interfaces: who publishes what

Each part of the project is its own package and only talks to the others through these topics.
If everybody sticks to this table, merging is just "launch everything together".
**Change this file in a pull request before changing a topic name or type.**

## Topics

| Topic | Type | Published by | Read by | Meaning |
|---|---|---|---|---|
| `/cmd_vel_nav` | `geometry_msgs/Twist` | navigation | motion_guard | wanted body speed: `linear.x` forward m/s, `linear.y` left m/s, `angular.z` turn left rad/s. Publish at ≥ 10 Hz while moving; silence = stop |
| `/cmd_vel_safe` | `geometry_msgs/Twist` | motion_guard | sport_bridge | the same, after the safety checks |
| `/api/sport/request` | `unitree_api/Request` | **sport_bridge only** | B2 | walking commands. Nobody else publishes here, or the safety layer is bypassed |
| `/safety/status` | `std_msgs/String` (JSON) | motion_guard | navigation, protocol, dashboard | `level` = `OK` / `SLOW` / `STOP` / `IDLE`, `reasons`, `distances_m`, ... |
| `/safety/estop` | `std_msgs/Bool` | anyone (dashboard, operator) | motion_guard | `true` = stop now. Latched until `/safety/reset` |
| `/safety/reset` | `std_srvs/Trigger` (service) | operator | motion_guard | releases the e-stop |
| `/safety/person_detected` | `std_msgs/Bool` | ladder detection (camera) | motion_guard | `true` while a person is visible (e.g. YOLO's `person` class). Robot slows to 30 % |
| `/scan_cloud` | `sensor_msgs/PointCloud2` | lidar driver | motion_guard | obstacles |
| `/lowstate` | `unitree_go/LowState` | B2 | motion_guard | IMU, battery, motor temperatures |

## Rules for navigation

- Never publish on `/api/sport/request` or call `SportClient.Move` directly: publish `/cmd_vel_nav`.
- Read `/safety/status`. When `level` is `STOP`, do not count on the robot moving; for example,
  pick another way around the obstacle or wait.
- Standing still: stop publishing, or publish zeros.

## Rules for detection

- Publish `/safety/person_detected` at camera rate (a `true` older than 1 s is ignored).
- Ladder results go to the protocol as JSON files (see [protocol/README.md](../protocol/README.md)).

## Starting the whole robot stack

```bash
ros2 launch motion_guard guard.launch.py drive:=true   # safety layer + bridge
# + each teammate's launch file (navigation, detection), all on the same machine / network
```
