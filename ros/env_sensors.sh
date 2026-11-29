# Source this in the shell that reads the sensors:   source ros/env_sensors.sh
#
# Measured on the robot PC on 28 Nov 2026: LiDAR (/scan_cloud), camera and IMU (/imu/data) run on
# ROS_DOMAIN_ID 1 with the default RMW. The Unitree topics are NOT visible here (they are on domain 0
# with CycloneDDS, see ros/env_robot.sh). A node lives in one domain: see HANDOVER.md, "Two ROS domains".
export ROS_DOMAIN_ID=1
unset RMW_IMPLEMENTATION
unset CYCLONEDDS_URI
echo "ssp: sensor shell  ROS_DOMAIN_ID=$ROS_DOMAIN_ID  RMW=default   (/scan_cloud, /imu/data, camera; the Unitree topics are NOT visible here)"
