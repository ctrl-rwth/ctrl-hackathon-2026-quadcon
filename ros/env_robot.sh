# Source this in the shell that talks to the B2 (Unitree topics):   source ros/env_robot.sh
#
# Measured on the robot PC (Jetson, ROS 2 Humble, user icom) on 28 Nov 2026: the Unitree topics are on
# ROS_DOMAIN_ID 0 and are only visible with CycloneDDS bound to the network interface eno1;
# ros/preflight.py then reports /sportmodestate at 501 Hz.
# The interface name can be changed without editing this file:   SSP_ROBOT_IFACE=eth0 source ros/env_robot.sh
# CONFIRM with the challenge lead: the exact CYCLONEDDS_URI used on the robot. The line below is the form
# of Unitree's unitree_ros2 setup script with the interface name put in; the string that was typed on
# the robot on 28 Nov was not saved.
export ROS_DOMAIN_ID=0
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export CYCLONEDDS_URI="<CycloneDDS><Domain><General><Interfaces><NetworkInterface name=\"${SSP_ROBOT_IFACE:-eno1}\" priority=\"default\" multicast=\"default\"/></Interfaces></General></Domain></CycloneDDS>"
echo "ssp: robot shell   ROS_DOMAIN_ID=$ROS_DOMAIN_ID  RMW=$RMW_IMPLEMENTATION  interface=${SSP_ROBOT_IFACE:-eno1}   (Unitree topics; the sensors are NOT visible here)"
