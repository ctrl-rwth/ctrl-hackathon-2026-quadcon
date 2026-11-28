# Context folder — index

Everything collected for the hackathon up to Saturday 28 Nov 2026, 01:15. Start with
`../CLAUDE.md` (summary), then `02-plan/working-plan.md` (current plan).

When two documents disagree, the order of authority is:
`01-official/` > `02-plan/working-plan.md` > `03-robot/` > the older plan pages.

## 01-official — what the organisers and nesseler gave us

| Path | What it is |
|---|---|
| `challenge-brief.md` | Facts from the organisers' challenge README, plus what they said on site (labels lower, repo and bags coming, supervisor runs our files) |
| `robot-setup.md` | Organisers' robot sheet (B2, Jetson Orin, Helios-32, D457) and simulation sheet |
| `organisers-repo/README.md` | Top README of `ctrl-rwth/ctrl-hackathon-2026` |
| `organisers-repo/site-safety-patrol/` | Our challenge folder from that repo |
| `organisers-repo/site-safety-patrol/nesseler-data/kontrollblatt_checkliste_leitern_tritte.pdf` | **The ladder checklist. This is the protocol structure.** |
| `organisers-repo/site-safety-patrol/nesseler-data/photos/` | 14 phone photos of ladders and inspection labels. Test data for the label reader; too few to train on |
| `organisers-repo/site-safety-patrol/nesseler-data/checklists/` | nesseler's other checklists (scaffold, dust, first aid ...). Not our task |
| `organisers-repo/_Kick-Off-Slides/` | Kick-off slides: judging weights (p. 18), hand-in (p. 17), robot rules (p. 22, 29) |
| `extra-hardware-sheet-ifm.jpg` | Photo of the organisers' sheet of ifm sensors that teams can borrow on request (O3R 3D cameras, distance sensors, IO-Link) |

The organisers' repo has no licence file. Keep these files out of any public repository unless
the organisers say otherwise.

## 02-plan — our plans, newest first

| Path | What it is |
|---|---|
| `working-plan.md` | **Current plan** (27 Nov, 22:45): judging facts, protocol mapping, who does what, timeline, open questions |
| `team-handwritten-goals-steps-roles.png` | The team's own sheet: goals, steps 0–10, role split (Oguz + Sita: mapping, localisation, moving; Judy, Paul, Mara: ladder detection -> protocol) |
| `pipeline-plan-en/index.html` | Full pipeline plan with rendered maths, English. Sensors corrected to D457 / Helios-32 on 28 Nov; the priority order in it is the old one. Use it for the method explanations and formulas |
| `pipeline-plan-tr/index.html` | Same page in Turkish |
| `pipeline-plan-*/source-with-tex.html` | Source of those pages with raw TeX (needs the build step; open `index.html` to read) |
| `methods-by-sensor-and-task.md` | Methods per sensor and per task (26 Nov). Old task numbering |
| `hackathon-prep-brief.md` | First research brief (25 Nov), before anything official was known |

## 03-robot — the actual robot

| Path | What it is |
|---|---|
| `robot-measurements.md` | Sensor heights, camera-to-LiDAR offset, payload box contents, extrinsic starting guess |
| `measurement-photos/` | The 16 photos those numbers were read from (tape measure next to the sensor tower, inside of the box) |
| `robot-overview.jpg`, `robot-sensor-head-closeup.jpg` | First two photos of the robot |

## 04-simulation

| Path | What it is |
|---|---|
| `b2_stand_native.py` | Standalone MuJoCo script: B2 stands with a joint PD controller (Kp 1000, Kd 10), no Docker. Set aside; the sim cannot walk or sense |
| `docker-build-error-screenshot.png` | Screenshot of the "pull access denied" error when first building the kit |

## LINKS.md

All repositories, documentation and standards used, with a note on which ones were actually read.

## Not in this folder

- **The organisers' bring-up repo and the bags**: not received yet.
- **Code of the cloned third-party repos** (unitree, SMAROBIX kit, juno-wego): links only. Clone them
  yourself; juno-wego has no licence, so read only.
- **The chat itself**: explanations of concepts given along the way are not exported. The ones
  with formulas are in the pipeline plan pages.
