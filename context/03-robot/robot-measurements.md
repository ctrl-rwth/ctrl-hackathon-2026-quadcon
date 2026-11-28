# Robot measurements from Ogi's photos (28 Nov 2026, 00:00; updated 00:20)

Read by Claude from 16 photos uploaded to the Project (tape measure next to the sensor tower, and the inside of the payload box). Tape readings carry about ±1 cm from parallax. In the photos the robot rests on a white support stand on the rubber mat; whether this equals its normal standing height has to be confirmed.

The 16 photos are in `measurement-photos/`.

## Heights above the floor (tape from the ground, front view)

| Point | Reading |
|---|---|
| B2 built-in front camera (lens centre) | about 50–51 cm |
| LiDAR silver base ring ("robosense" lettering) | about 66–68 cm |
| LiDAR black optical window | about 68–75 cm, so optical centre roughly 71–72 cm (assumed mid-window) |
| 3D-printed camera mount (black block) | about 75.5–80.5 cm |
| **RealSense D457 lens row (optical centre)** | **about 78 cm** |
| LED panel | above about 82 cm |

Derived: camera sits about 6–7 cm above the LiDAR optical centre.

## Forward offset (measured by Ogi)

- The camera front is **3 cm ahead of the front glass of the LiDAR**.
- LiDAR axis to its front glass = the body radius. For a Helios body of diameter 100 mm (manufacturer dimension, to be confirmed on the unit) that is 5 cm, so the camera front is about **8 cm ahead of the LiDAR axis**.
- The camera's optical origin lies slightly behind its front glass, so the usable value is roughly 7–8 cm.

## Inside the payload box

- Fanless computer with ribbed heatsink (the Jetson Orin carrier, per the organisers' sheet).
- Teltonika cellular/Wi-Fi router (label partly hidden, reads "…TX50"). Per Ogi: it has its own SIM card, so the robot can share data over the mobile network.
- **Xsens USB converter (label "XSENS CA-USB-CONV")**: an Xsens IMU is connected over USB. Mounting position of the IMU itself not visible.

## Consequences

- Label reading band for a level camera at h_c = 0.78 m with RGB vertical half-angle about 32.5° (to be checked in camera_info): 0.3 m → 0.59–0.97 m; 0.5 m → 0.46–1.10 m. Ask the organisers to put label centres at about 78 ± 10 cm.
- LiDAR at about 0.71 m: ground first visible at about 0.5 m if the unit is a Helios 5515 (−55°), at about 2.5 m if it is a 1615 (−16°).
- The Xsens IMU is a second source for the gravity vector and makes LiDAR-inertial odometry possible, provided its topic is published and its pose relative to the LiDAR is known.
- **Extrinsic starting guess, camera in the LiDAR frame (x forward, z up): rotation identity (same heading), translation about (+0.08, 0, +0.065) m.** Lateral offset assumed zero (camera centred on the LiDAR); refine with an overlay of LiDAR points on the image.

## Product ideas raised by Ogi (28 Nov, 00:16), not yet decided

Send each ladder result with photo and protocol data to the site manager by WhatsApp/Telegram; live camera view; site manager commands the robot to a room on the map for video surveillance; alert when a person is detected after working hours. Claude's assessment: Telegram notification is cheap and fits "live data"; the others are stretch goals after the core protocol works.
