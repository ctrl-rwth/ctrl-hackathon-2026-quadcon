# Site Safety Patrol — Team QuadCon

CTRL Construction Robotics Hackathon 2026, challenge **Site Safety Patrol** (partner nesseler, robot Unitree B2).

**Team QuadCon:** Judy, Mara, Oguzhan, Paul, Sita

**A Unitree B2 walks the construction site, finds every ladder, reads its inspection sticker, checks it
against nesseler's checklist and sends the site manager nesseler's own filled-in inspection form, with
photo evidence, straight to their phone.**

> **Short movie (2 min, real robot):** [final version](https://drive.google.com/file/d/1rytaZYH50U-LzzlfD3MtdkHuw8Y6uwgR/view?usp=drive_link)
>
> **Demo of the full system:** [final demo version](https://drive.google.com/file/d/1LOkDjGY8oP6yY-hnrNE8D8Dd1vZSKMnb/view?usp=sharing)

## Highlights

| | |
|---|---|
| **Safety first** | **0 unsafe ladders marked OK**, on the robot's camera, on photos and in the simulated patrol. A ladder is OK only when every applicable checklist item was seen and passed |
| **Runs on the real B2** | Camera frame → ladder detector → nesseler's filled German form → Telegram, on the robot |
| **Robot control** | Our bridge drives the B2 through its sport interface: answers in **98 ms**, stops cleanly on command, guarded by our own motion-safety layer |
| **Correct verdicts** | Empty inspection grid → NOT OK **3 of 3** from the robot's camera; overdue inspection → NOT OK; "DO NOT USE" tag → NOT OK |
| **Label reading** | From the robot's camera: maker **3/3**, number of steps **3/3**, empty grid **3/3**. From photos: **every label field right** on complete forms |
| **"DO NOT USE" tag** | **98 % precision, 96 % recall**, by colour and shape: free, no API call |
| **Label finding** | **0 wrong crops**: the orange label is found, cut out and turned upright |
| **Localisation** | **95.6 %** of scans localised on the robot's recordings, **100 %** on two of three drives, median error **1.1–1.6 cm** |
| **Autonomous patrol** | Full autonomous patrol in our MuJoCo construction site: position accurate to **2 cm**, never lost |
| **Review on the phone** | Telegram bot with buttons: the site manager sees every ladder with photo, verdict and reasons, can override the verdict (recorded, form regenerated) and send the robot to a ladder (in simulation) |
| **Site manager dashboard** | Web Leitstand with 3D site map, ladder status and PDF downloads: **https://ladder-guardian.vercel.app** |
| **Engineering** | **819 automated tests** (257 Java, 562 Python), all passing; one rule set decides every verdict |

## How it works

```
 LiDAR + IMU ──► map and own position ───────┐          ssp/mapping.py, ssp/localize.py
                                             ▼
 camera ──► ladder detector ──► one track per ladder, on the map              ssp/detector.py, ssp/tracker.py
                                             │
                          best images: full view + label close-up             ssp/walkby.py
                 ┌───────────────────────────┴───────────────┐
                 ▼                                           ▼
      label reader                                  checklist inspector
      OpenAI vision + barcodes + ladder catalog     Grounding DINO + GPT-4.1, "DO NOT USE" tag, people pixelated
      protocol/ (Java)                              ssp/visual_model.py, ssp/tag_check.py, ssp/privacy.py
                 └───────────────────────────┬───────────────┘
                                             ▼
             decision rules ──► nesseler's German form (PDF) + CSV ──► Telegram     protocol/ (Java)
```

1. **Map:** one teleoperated drive builds a map from LiDAR and IMU; after that the robot knows where it is.
2. **Find:** the detector finds ladders (and ignores staircases); every ladder becomes a track with its
   position on the map and its sharpest photos.
3. **Read:** the orange inspection label is cut out and read: maker, ID, next inspection date.
4. **Inspect:** a vision model goes through nesseler's checklist (rails, rungs, spreader, fittings, feet);
   a "DO NOT USE" tag is found by colour and shape.
5. **Decide:** one Java rule set, following nesseler's BGI 694 checklist, gives **OK**, **PLEASE CHECK**
   or **NOT OK**. Anything unclear goes to a person, never to OK.
6. **Report:** nesseler's own form is filled in per ladder with photo evidence and sent by Telegram.
7. **Review:** on the phone, the site manager can confirm or override each verdict; the robot's own verdict
   is always kept next to it.
8. **Move safely:** the motion guard (ROS 2) limits speed, stops for obstacles and people, watches tilt,
   battery and e-stop, and is the only path to the robot.

## Quick start

```bash
gradle -p protocol jar                                  # Java protocol: rules, PDF, Telegram
python3 -m venv .venv && .venv/bin/pip install -r requirements-sim.txt -r requirements-vision.txt
tools/walk_by_bag.sh <bag folder>                       # recorded robot tour -> one filled form (PDF) per ladder
python tools/sim.py patrol --watch                      # autonomous patrol in the simulated construction site
./leitstand/start-demo.sh                               # site manager dashboard on http://127.0.0.1:8090 (Docker)
python tools/telegram_review.py --records out/walkby/<run>   # site manager review on the phone (Telegram)
```

Add `--paid` for the label reader and the visual inspector (`OPENAI_API_KEY`) and `--send` for Telegram
(`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`; never in code or git). The demo, step by step: [`DEMO.md`](DEMO.md).

## Tests

```bash
gradle -p protocol test                                        # Java: rules, label reader, catalog, PDF, Telegram
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q # Python: perception, navigation, simulation, motion guard
```

## Repository

| Part | Folder | Read more |
|---|---|---|
| Ladder protocol: label reader, ladder catalog, decision rules, nesseler's form (PDF), CSV, Telegram | `protocol/` | [protocol/README.md](protocol/README.md) |
| Patrol: detection, tracking, mapping, localisation, planning, leaning angle, pallet check | `ssp/`, `tools/` | [docs/RECORD_SCHEMA.md](docs/RECORD_SCHEMA.md) |
| Visual inspection: Grounding DINO + GPT-4.1, trained ladder and tag model | `DinoVLM/`, `ssp/visual_model.py` | [docs/VISUAL_MODEL.md](docs/VISUAL_MODEL.md) |
| Motion safety: speed limits, obstacle stop, tilt, battery, e-stop | `ros2_ws/src/motion_guard/` | [motion_guard/README.md](ros2_ws/src/motion_guard/README.md) |
| ROS 2 nodes for the robot, recording, hand-over to the supervisor | `ros/` | [HANDOVER.md](HANDOVER.md) |
| Leitstand: site manager dashboard (Spring Boot + React, 3D map) | `leitstand/` | [leitstand/docs/DEMO.md](leitstand/docs/DEMO.md) |
| MuJoCo construction site: 18 ladders in every state, distractors, walking workers | `sim/` | [docs/SCENE3D.md](docs/SCENE3D.md) |
| Interfaces between the parts | `docs/` | [docs/INTERFACES.md](docs/INTERFACES.md) |
| Example forms and maps | `out/examples/` | [out/examples/README.md](out/examples/README.md) |
