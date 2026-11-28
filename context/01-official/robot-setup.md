# Confirmed robot setup (organiser sheets, 27 Nov 2026)

Sources: the organisers' `robots.md` (B2 entry) and `simulation.md` from the gated Hugging Face dataset `ctrl-rwth/hackathon-2026`, both pasted by Ogi. The plan pages were corrected to match on 28 Nov.

## Unitree B2 — quadruped for Site Safety Patrol (`robots.md`)

- **Extra hardware:** NVIDIA Jetson Orin, RoboSense Helios-32 lidar, Intel RealSense D457 depth camera.
- **Walking:** Unitree's built-in walking controller. Walking commands (forward, sideways, turn) are sent through the SDK (`unitree_sdk2`, https://github.com/unitreerobotics/unitree_sdk2) or ROS 2 (`unitree_ros2`, https://github.com/unitreerobotics/unitree_ros2).
- **Everything above walking is built by the team:** mapping, navigation, finding and checking the ladders.
- **Not in the sheet:** network/IP, how to connect, which ROS distro and drivers run on the Jetson, sensor topics. These must be asked from the challenge lead.

## Simulation (`simulation.md`)

- Built by software partner SMAROBIX: https://github.com/smarobix/ctrl-hackathon-2026-kit. Each simulation runs in Docker and is reached from ROS 2 Humble.
- For Site Safety Patrol: `unitree-mujoco/` (B2, low-level joint interface, MuJoCo, Linux + Docker, no GPU needed).
  - **Covers:** standing, joint states.
  - **Does not cover:** walking, lidar, camera, ladders.
- The simulations keep their traffic on the laptop, so they never mix with the real robots or other teams on the event network.
- First build takes 10–60 minutes.
- Questions about the kit: open an issue in the SMAROBIX repository.

## What this changes in the plan

- **No ready SLAM/Nav2 stack.** The "existing stack" branch of the decision tree is closed. T2 = KISS-ICP (LiDAR-only), T3 = own waypoint follower or teleop.
- **Robot interface (T0):** own `/cmd_vel` → `/api/sport/request` bridge (or SDK `SportClient.Move`) + watchdog. Not a MYBOTSHOP stack.
- **Camera: Intel RealSense D457.** Manufacturer data: 95 mm baseline, GMSL/FAKRA interface, IP65 housing, built-in IMU, depth FOV 87° × 58°, RGB FOV 90° × 65° with global shutter up to 1280 × 800, depth error below 2% at 4 m, minimum depth distance about 52 cm at full depth resolution. Consequence: no valid depth closer than about half a metre at full resolution, so label close-ups rely on RGB only. To verify on the robot: how it is connected (GMSL to the Jetson or USB), which driver runs, whether depth-aligned-to-color and the IMU streams are published.
- **LiDAR "Helios-32":** 32 beams. Two 32-beam Helios variants exist (5515 with about −55°…+15° vertical FOV, 1615 with about −16°…+15°); check the label or the vertical angle span of the point cloud. No built-in IMU expected, so LiDAR-only odometry stays the main path.
- **Jetson Orin on board:** candidate place to run drivers, KISS-ICP and the detector so that raw point clouds and images do not have to cross Wi-Fi. Ask for SSH access.
- **Simulation is officially useless for this challenge's perception and navigation.** Development happens on recorded bags; the sim is only a DDS smoke test.
- **Humble is the organisers' reference distro** (the kit is reached from ROS 2 Humble; the HF card recommends Ubuntu 22.04). Work in the Humble container, not native Jazzy.
