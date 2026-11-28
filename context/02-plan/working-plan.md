# Working plan — Site Safety Patrol (27 Nov 2026, 22:45)

Supersedes the priority order in `pipeline-plan.html`. Based on the organisers' repo `ctrl-rwth/ctrl-hackathon-2026` (cloned and read), the kickoff slides in it, nesseler's checklist and photos, `juno-wego/b2_driver`, `juno-wego/b2_simulation`, the SMAROBIX kit. The Hugging Face dataset is gated: only its card was readable; `robots.md` and `simulation.md` inside it were NOT read.

## Facts that drive the plan

**Judging (kickoff slides, p. 18), each scored 1–5:** it works on real hardware 30% · reliability 25% · technical quality (specs, code, data) 20% · creativity 15% · pitch 10%.

**Hand-in, Sunday 12:00 (p. 17):** code repo with README (required); demo video, max 2 min, on the real hardware (required); pitch slides (optional). Live demo in the pitch is optional. The HF card additionally lists a one-pager and our own recorded data as an open dataset: confirm with the challenge lead.

**Robot access (p. 22, 29):** only in supervised slots, challenge lead Timur Kuzu present; robot areas closed at night. Never climb the ladders. So the demo video must be shot in a Saturday slot.

**Special prizes:** cleanest code, best use of AI, most creative solution (API credits); most market-ready (accelerator).

**nesseler checklist (3 pages, German, BGI 694 template) = protocol structure:**
- Page 1, ladder data: inventory number, location, type (Anlegeleiter, Stehleiter, Mehrzweck, Schiebe, Podest, Seilzug, Steck, Tritt, other), material (aluminium, steel, plastic, stainless, wood), number of rungs/steps, length, manufacturer, article/type number, inspector, next inspection: see sticker.
- Criteria: 1 rails (bent, damaged, sharp edges, worn) · 2 rungs/steps/platform (bent, damaged, sharp edges, joint to rail, worn) · 3 spreader (complete/fixed, works, damaged) · 4 fittings (damaged/rusty, complete, works, worn, greased) · 5 feet/rollers (complete, worn/damaged, works) · 6 accessories (complete/fixed) · 7 marking (instructions/pictograms present).
- 8 result: OK to use · repair needed · take out of use now; remarks; next inspection (month/year); date.
- nesseler asks for a photo as evidence for each point.

**nesseler photos (14, phone, 1500×2000, unlabelled):** labels sit on the rail and are as narrow as the rail. Layher: orange label with a round inspection sticker (numbers 1–12 around the ring, barcode in the centre) and a printed grid of years × months for the next inspection. euroline: pictogram strip with a small round sticker; one has a handwritten "Nr. 1". Stepladder spreaders are red straps between the two halves. Use these photos to test the VLM only; they are too few to train on.

**Repos:**
- `juno-wego/b2_driver`: ROS 2 Jazzy, C++, no licence file → read only. `/cmd_vel` → SDK2 `SportClient::Move`; publishes `/b2/odom`, `/b2/imu/data`, TF `odom→base_link`; services for motion mode and stop. Notes worth keeping: PC side IP 192.168.123.99/24 on the robot Ethernet; SDK2 owns its own CycloneDDS participant, which conflicts with `rmw_cyclonedds_cpp` in the same process (they run the ROS graph on Fast DDS).
- `juno-wego/b2_simulation`: MuJoCo sim in which the B2 walks from `/cmd_vel` through a trained RL policy and publishes a 32-beam LiDAR on `/b2/points`. Korean README, no licence file, built for their own workspace, no camera listed. Not run by us.
- `unitree_mujoco` / SMAROBIX kit: B2 stands only, no sensors. DDS smoke test only.

## Priorities (mapped to the judging weights)

1. **End-to-end under teleop on the real robot (30%).** Teleop tour → detect ladder → close-up of label → VLM reads sticker → protocol entry with photos. This alone meets the deliverables.
2. **Reliability (25%).** Default verdict "please check"; "OK" only when every observed criterion passed with confidence. Keep a ground-truth table for the 6–8 course ladders and report hits/misses per check.
3. **Technical quality (20%) and "cleanest code".** One repo, README with run instructions, small modules with fixed interfaces, recorded data kept in order.
4. **Creativity (15%).** Measured checks instead of only VLM opinions: leaning angle from depth + gravity; ladder on a pallet from base height above the floor; spreader strap taut vs slack from the straightness of the red strap.
5. **Autonomy.** Last: replay of a taught waypoint loop on the map built during the teleop tour. Supervisor recommends teleop for mapping.

## Protocol mapping (what the robot can fill)

| Checklist item | Source | Automatic? |
|---|---|---|
| Type (leaning / step) | detector + VLM | yes |
| Material, number of rungs | VLM on full-view photo | partly |
| Inventory number, manufacturer | VLM/OCR on label close-up | if readable |
| Next inspection (sticker, grid) | VLM on sticker close-up | core check |
| 3 Spreader | strap geometry + VLM | partly |
| 7 Marking present | VLM (pictogram strip) | yes |
| 1, 2, 5 visible damage | VLM, evidence photo | "please check" unless clearly fine |
| 4 fittings, greasing; "works" items | not observable by a camera | always "not assessed by robot" |
| Extra: leaning angle, on pallet | geometry | yes |
| 8 Result | rule table | OK / repair needed / take out of use + robot status "please check" |

## Who does what

**Robot pair (Oguz, Sita)**
1. Read `robots.md` on Hugging Face (network, how to connect). Get SSH to the Jetson; list topics and TF.
2. First slot: e-stop test, teleop, record a bag: closed loop of the course; per ladder a full view, a 45° view, a side view, and label close-ups at several distances. Write down each ladder's true state and inclinometer angle.
3. Find the distance at which the sticker and grid are readable with the robot's camera. If the D457 RGB cannot resolve it, test the B2 front camera. This decides the approach pose.
4. Offline: KISS-ICP on the bag for the map; ladder position, angle, base height from depth/LiDAR.
5. Then: taught waypoint loop.

**ML/protocol trio (Judy, Paul, Mara)**
1. VLM on the 14 nesseler photos: structured JSON for sticker (month, year, readable?), grid (empty?), label dirty, type, pictograms, inventory number. "uncertain" allowed everywhere.
2. Ladder detector: Ultralytics model pretrained on Open Images V7 (has "Ladder"); fine-tune later on frames from our bag.
3. Protocol generator: checklist structure above → HTML/PDF per ladder with evidence photos, fed from one JSON record per ladder. Start with hand-written fake records.
4. Decision table as tested Python: inputs → result; anything missing or uncertain → "please check".

## Timeline

- **Fri night:** interfaces agreed (one example JSON record); VLM and protocol on nesseler photos; robot pair connects and records if a slot exists.
- **Sat morning:** bag-based development; first end-to-end pass on recorded data.
- **Sat 13:30 check-in:** show the protocol to nesseler, ask what they would change.
- **Sat afternoon/evening slots:** end-to-end run on the robot under teleop; **shoot the 2-minute video**; then autonomy if time.
- **Sat night (robot closed):** fix, README, slides.
- **Sun 10:00–12:00:** final checks, submit by 12:00.

## Open questions for the challenge lead

- Slot schedule per team; is there a slot tonight?
- What software is on the Jetson (ROS distro, drivers running, camera topics)?
- May we put ArUco/AprilTags on the course (not on ladders)?
- Is the open dataset / one-pager from the HF card required?
- Does the D457 point level, and can we tilt or move it?
