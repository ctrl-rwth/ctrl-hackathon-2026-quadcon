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

## Checked against the organisers' bag (28 Nov 2026, 02:50)

The tape readings above were taken with the robot on its stand. The bag
(`context/bag-inspection.md`) gives the same quantities while the robot walks:

| Quantity | Tape (on the stand) | From the bag (walking) | How |
|---|---|---|---|
| LiDAR optical centre above the floor | 0.71–0.72 m | **0.721 m** (0.711–0.734) | plane fit to the lowest nine LiDAR rings, 9 scans |
| D457 above the floor | 0.78 m | **0.770 m** (0.748–0.789) | RANSAC plane fit to the lower third of 19 depth images |
| Camera pitch | not measured | **+0.3 deg** (−0.9 … +1.8; + = looking down) | same plane fit |
| Camera roll | not measured | −0.4 deg (−1.2 … +1.3) | same plane fit |
| Camera above LiDAR | 6–7 cm | 4.9 cm (0.770 − 0.721) | difference of the two rows above |

So the standing height on the stand equals the walking height within the tape error, and
**the camera is mounted level**. The spread (about ±2 cm in height, ±1.5 deg in pitch) is the
body motion while walking.

Lateral offsets, from the front photo (`...12.00.54 AM (4).jpeg`) together with `/tf_static`:
the D457 housing is centred on the LiDAR cylinder within about 1 cm. Its two outer lenses are
95 mm apart; the depth frame is the left one, the colour sensor is 59.1 mm to its right
(`/tf_static`). With the housing centred that puts, in the LiDAR frame (x forward, y left):

- depth origin at y ≈ +0.048 m,
- colour origin at y ≈ −0.012 m.

Updated extrinsic starting guess, colour camera in the LiDAR frame: rotation identity,
translation about **(+0.08, −0.012, +0.05) m**. The forward value is still the tape reading
(the bag cannot check it). All of it stays `CONFIRM` until LiDAR points are overlaid on an image.

Label reading band with the real intrinsics (vertical half-angle 29.3 deg, camera at 0.77 m,
level): at 0.5 m distance the camera sees heights 0.49–1.05 m, at 0.8 m 0.32–1.22 m, at 1.0 m
0.21–1.33 m. A label at 0.40 m is in view only from about 0.66 m or further
((0.77 − 0.40) / tan 29.3°).
