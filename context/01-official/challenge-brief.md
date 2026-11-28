# Official challenge brief — Site Safety Patrol (organisers' README, pasted 27 Nov 2026, 20:42)

Source: `ctrl-rwth/hackathon-2026` dataset on Hugging Face, `challenges/site-safety-patrol/README.md`. Summarised; where this conflicts with `pipeline-plan.html`, this document wins.

## Facts from the README

- Partner nesseler; robot Unitree B2; 3 teams of up to 5.
- Context: nesseler inspects ladders manually at intervals and documents digitally.
- **Mission:** find and assess every ladder on a mock site and fill in nesseler's protocol automatically. Suggested route: pretrained ladder detector + a vision-language model that reads the inspection label.
- **Deliverables:** every ladder on the test course found and assessed; a digital safety protocol, generated automatically, with evidence; a live demo on the test course.
- **Jury may look at:** no unsafe ladder marked as safe; every ladder found; a protocol the site manager can use; degree of autonomy. When in doubt report "please check", not "OK". Marking an unsafe ladder safe is the worst mistake.
- **Lab:** B2 with Jetson Orin, RoboSense Helios-32, RealSense D457. Test course about 10 × 10 m with obstacles (columns, big bags, walls).
- **Ladders:** 6–8 stepladders and leaning ladders from nesseler in different states: checked this month, overdue, empty inspection grid, dirty label, loose spreader, leaning too steep or too flat, standing on a pallet.
- **Labels:** on the side facing the aisle, at about 80 cm height.
- **Control:** Unitree built-in walking via unitree_sdk2 / unitree_ros2; mapping, navigation, finding and checking are built by the team.
- **Data:** no partner dataset; record on site. nesseler provides the ladder checklist (basis for the protocol) and photos of ladders and inspection labels.
- **Detection starting points:** Open Images V7 has a "Ladder" class with pretrained Ultralytics models; Roboflow Universe ladder datasets; open-vocabulary detectors (Grounding DINO, OWLv2, YOLO-World).
- **Simulation:** kit B2 stands, does not walk, no lidar or camera.
- **Special prize:** pitch again to nesseler and continue together.

## Consequences for the plan

1. **The inspection label is the core check**, not the angle. Four of the seven listed states are label states (checked this month, overdue, empty grid, dirty). Label reading with a VLM/OCR moves from L3 to L0/L1.
2. **Decision logic is asymmetric.** Three outputs: OK / please check / not OK. "OK" only when every check passed with high confidence; anything unread, occluded or borderline becomes "please check". Optimise for zero false "OK", not for accuracy.
3. **The protocol format is nesseler's checklist.** Get it first; the JSON schema in the plan is replaced by its fields.
4. **Defect list defines the checks:** label date (this month / overdue / empty / unreadable), spreader on stepladders (VLM), leaning angle on leaning ladders (geometry; steep and flat both occur), ladder standing on a pallet (base height above floor from depth/LiDAR, plus VLM).
5. **Top overhang check is dropped** unless the checklist asks for it: nothing in the brief mentions an upper level.
6. **Course is small (10 × 10 m).** Odometry drift is minor; a taught waypoint loop or teleop covers it. "Every ladder found" is argued by a loop that passes every aisle.
7. **Detector start:** Ultralytics model pretrained on Open Images V7 (has "Ladder"), no training needed; fine-tune with on-site frames later.
8. **Label at 80 cm = roughly camera height.** Approach pose: facing the aisle side of the ladder, close enough that label text is readable; test the required distance with the real camera on the first session.
9. **Autonomy is a jury item but ranked after correctness.** Order of work: correct protocol under teleop first, autonomy second.

## Update, 28 Nov 2026 (from Ogi, said by the organisers on site)

- The labels will be stuck lower than first planned so that the robot camera can see and read them when it stands next to the ladder.
- The organisers will hand out a repo (bridge/bring-up and sensors) and recorded bags. Not received yet when this folder was packed.
- The team does not connect to the robot. Files are handed to the supervisor, who runs them on the robot.
- The supervisor recommends teleoperation for mapping.
