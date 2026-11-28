# Links

Every link here was either given by Ogi or used while preparing the plans. "Read" means the
content was actually opened; anything else is marked.

## Event and organisers

- Event page: https://ctrl-rwth.de/events/ctrl-hackathon-2026
- Organisers' repo (cloned and read; the Site Safety Patrol part is copied into `01-official/organisers-repo/`): https://github.com/ctrl-rwth/ctrl-hackathon-2026
- Hugging Face dataset `ctrl-rwth/hackathon-2026`. GATED: only the card was readable. `robots.md`, `simulation.md` and the challenge README were pasted by Ogi and are summarised in `01-official/`. URL built from the dataset id, not opened: https://huggingface.co/datasets/ctrl-rwth/hackathon-2026
- Simulation kit by SMAROBIX (cloned and read; we use `unitree-mujoco/`, B2 stands only): https://github.com/smarobix/ctrl-hackathon-2026-kit

## Our repo

- https://github.com/oguzissik/site-safety-patrol (private)

## Robot: Unitree B2

- Product page: https://www.unitree.com/b2
- unitree_sdk2 (C++; named in the organisers' robot sheet): https://github.com/unitreerobotics/unitree_sdk2
- unitree_sdk2_python (cloned and read): https://github.com/unitreerobotics/unitree_sdk2_python
- unitree_ros2 (cloned and read): https://github.com/unitreerobotics/unitree_ros2
- unitree_mujoco (cloned and read): https://github.com/unitreerobotics/unitree_mujoco
- MuJoCo: https://github.com/google-deepmind/mujoco
- juno-wego/b2_driver (cloned and read; ROS 2 Jazzy, C++, NO LICENCE FILE, read only). `/cmd_vel` -> `SportClient::Move`: https://github.com/juno-wego/b2_driver
- juno-wego/b2_simulation (cloned and read, not run; MuJoCo, B2 walks through an RL policy, 32-beam LiDAR on `/b2/points`, Korean README, NO LICENCE FILE): https://github.com/juno-wego/b2_simulation
- MYBOTSHOP B2 docs (a third-party stack; NOT what is on our robot): https://www.docs.mybotshop.de/b2.html

## Sensors

- RoboSense driver: https://github.com/RoboSense-LiDAR/rslidar_sdk
- rslidar_sdk on ROS index: https://index.ros.org/p/rslidar_sdk/
- RoboSense RS-Helios manual (PDF; covers 5515 / 1615 / 16P): https://cdn.robosense.cn/20220629182658_75342.pdf
- RealSense D4xx tuning guide (PDF): https://www.realsenseai.com/wp-content/uploads/2019/11/BKMs_Tuning_RealSense_D4xx_Cam.pdf
- RealSense D457 page (the camera on the robot): https://www.intelrealsense.com/depth-camera-d457
- RealSense D457 datasheet (PDF): https://realsenseai.com/wp-content/uploads/2025/08/RealSense-D457-Datasheet-Aug_2025.pdf

## Odometry and mapping

- KISS-ICP (LiDAR-only, first choice): https://github.com/PRBonn/kiss-icp
- FAST-LIO: https://github.com/hku-mars/fast_lio
- FAST_LIO ROS 2 ports: https://github.com/Taeyoung96/FAST_LIO_ROS2 and https://github.com/JunJie1213855/Fast-LIO2_ROS2
- FAST-LIO2 paper: https://arxiv.org/pdf/2107.06829

## Navigation

- Nav2 MPPI controller: https://github.com/ros-navigation/navigation2/tree/main/nav2_mppi_controller
- Nav2 tuning guide: https://docs.nav2.org/tuning/index.html

## Detection and label reading

- yolo_ros: https://github.com/mgonzs13/yolo_ros
- Ultralytics YOLOE docs: https://docs.ultralytics.com/models/yoloe
- Ultralytics licence (AGPL-3.0 unless a commercial licence is bought; matters for "market-ready"): https://www.ultralytics.com/license
- Roboflow Universe ladder datasets (not downloaded, not checked for quality):
  - https://universe.roboflow.com/ai-sense-ltd/ladder-safety-v4xbj
  - https://universe.roboflow.com/asd-0clcl/ladder_detection
  - https://universe.roboflow.com/maddi-w3masterio-tech-gmail-com/ladder-3
  - https://universe.roboflow.com/new-workspace-wfilj/ladder-mxjbs
  - https://universe.roboflow.com/saim-noj6a/ladder-xncsm

## Similar projects

- go2-ros2-inspection: https://github.com/Adyansh04/go2-ros2-inspection
- Aalto: on-site object inspection with a quadruped robot and BIM: https://research.aalto.fi/en/publications/automating-on-site-object-inspection-with-a-quadruped-robot-and-b/
- RoboTUNN (RWTH ICoM project, robot-assisted survey of metro tunnels): https://blog.rwth-aachen.de/robotunn/

## Ladder safety rules (the source to check the 65–75° angle assumption against)

- TRBS 2121 Part 2 (German technical rule on ladders): https://www.baua.de/DE/Angebote/Regelwerk/TRBS/pdf/TRBS-2121-Teil-2.pdf?__blob=publicationFile
- DGUV Information 208-016 (ladders and steps): https://www.bgbau.de/fileadmin/Medien-Objekte/Medien/DGUV-Informationen/208_016/208_016.pdf
- BG BAU Baustein B 131 (leaning ladders): https://www.bgbau.de/fileadmin/Medien-Objekte/Medien/Bausteine/b_131/b_131.pdf
- DGUV note on step-type leaning ladders: https://publikationen.dguv.de/widgets/pdf/download/article/3633

## Published plan pages (Claude artifacts, private to Ogi)

The published pages predate the official brief. The offline copies in this folder name the right
sensors (D457, Helios-32) but still use the old priority order. `02-plan/working-plan.md` is the
current plan.

- Turkish: "Site Safety Patrol Pipeline Planı", artifact id `b91323bb-1d0f-415a-8b01-9a19c980e28a`
- English: "Site Safety Patrol Pipeline Plan", artifact id `415d750b-a2e6-4a8b-bd38-2922343be1fe`

Offline copies are in `02-plan/pipeline-plan-tr/` and `02-plan/pipeline-plan-en/`.
