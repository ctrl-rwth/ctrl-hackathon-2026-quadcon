# Scan route and "never touch anything": report (29 Nov 2026)

**Simulation results are not evidence for the real robot.** Branch `sim/hardset`.

## What changed

| Where | Change | Why |
|---|---|---|
| `ssp/coverage.py` (new), `run_patrol --route scan` (default) | The patrol stands at a few stops from which the camera sees every occupied cell of the map within 5 m once (greedy cover of 80 %, at least 4 m of new wall per stop, 2-opt order), turning only as far as needed in one sweep. `--route taught` walks the whole mapping drive as before. | Walking the mapping drive again took 24 min of robot time on site `default`, 61 % of the scan is turning. |
| `ssp/coverage.py` | A stop needs 0.69 m of free radius: half the B2's diagonal (1.098 x 0.450 m) + 0.10 m. | Its corners sweep 0.59 m when it turns there. |
| `ssp/follow.py` | Turn guard: a turn is withheld if the B2's outline (+5 cm) would pass over a LiDAR point. Back-off: straight back at 0.1 m/s, never further than the robot just walked forward. | Every contact left was the body turning on the spot next to a ladder, a column or the extinguisher. |
| `ssp/mission.py` | Label reading keeps the nose 0.10 m off the ladder's feet; a turn on the spot is 4 waypoints, not 18; waypoints next to one given up are only turned to. | A stepladder's feet stand 0.29 m in front of a label at 0.8 m; the LiDAR cannot see that low and near. |
| `config/nav.sim.yaml` | Follower nose 0.08 -> 0.31 m (the B2's 0.21 + 0.10). | 0.08 was for the old taught waypoints at walls, which are gone. |
| `ssp/planner.py`, `ssp/gridmap.py` | Paths keep 0.75 m from obstacles where there is room (a cost, not a rule: narrow gaps stay open); a shortcut may not come nearer than the path it replaces. | On the construction site the robot hung 60 s between a column, a trestle and cement bags: the planner (0.50 m) laid corners the turn guard (0.64 m) would not turn. |
| `sim/mission.py`, `tools/sim_teach.py` | The mapping drive keeps 0.75 m off walls (0.5 m through narrow doors). | Its full turns put the B2's nose at the wall; the patrol then could not reach those poses. |
| `tools/scan_bench.py`, `tools/sim.py` | Benchmark over sites; one command for view / drive / patrol / bench / test. | Measure every change the same way; one entry point. |

## Measured (YOLOv8m-OIV7, estimated pose, built map; contacts = the B2's 1.1 x 0.45 m outline)

| Site | Version | Scan s | Total s | Found | Dup. | FALSE OK | Contacts | Least clearance | NOT_OK called NOT_OK |
|---|---|---|---|---|---|---|---|---|---|
| default (8 ladders) | before (taught route) | 1441 | 2233 | 8/8 | 1 | 0 | 19 | 0.000 m | 4/5 |
| default | scan route (v2) | 252 | 790 | 8/8 | 0 | 0 | 13 | 0.000 m | 1/5 |
| default | + turn guard, back-off, feet clearance (v6) | **252** | **337** | **8/8** | **0** | **0** | **0** | 0.026 m | **0/5** |
| H05 (1 ladder, 9.5 x 9 m) | before | 718 | 830 | 1/1 | 0 | 0 | 6 | 0.000 m | - |
| H05 | v6 | **55** | 146 | 1/1 | 0 | 0 | 0 | 0.083 m | - |
| construction (18 ladders, 16 x 12 m) | v6 | 338 | 1319 | 12/18 | 3 | 0 | 9 | 0.000 m | 0/8 (3 not found) |
| construction | + room-to-turn planner | 359 | 1128 | **16/18** | 3 | **0** | 5 | 0.000 m | 0/8 (all found, all PLEASE_CHECK) |

On the construction site the route was walked to the end (80/80 waypoints, before 55/67). Still
missed: C14 (2-step stool beside the door) and C15 (lying ladder), the detector's known gaps
(YOLO-OIV7; the rendered training set of `tools/render_dataset.py` targets them). The 5 contacts
left are all in inspections: at the label (2) and backing off blind (3).

**The price of "never touch anything": no label is read any more** in these runs. The camera has to
stay so far from a stepladder's label (feet 0.29 m in front of it + 0.10 m + the nose's 0.13 m lead)
that the label stand-in (1.2 px/mm needed, `sim/standins.py`, a guess) cannot read it at 1280 x 720.
Unsafe ladders are still found and end as PLEASE_CHECK, never OK. To get NOT_OK back on the robot:
the D457's 1920 x 1080 mode (about 1.75 px/mm at 0.55 m), or labels stuck lower (the organisers
said they would). Both have to be measured in the robot slot.

## Not done, worth doing next (in this order)

1. Look only where a ladder can be: the LiDAR map shows a leaning ladder as a bump off a straight
   wall and a stepladder as a small A (`ssp/maptype.py`); plan camera views at those, not at every
   wall. Turning is 61 % of the scan time.
2. Inspect a ladder as soon as it is found, in the same round, instead of a second round.
3. Faster on long clear legs (`motion_guard` allows 0.6 m/s with a slow-down from 1.2 m): needs
   the supervisor's go.

## Remaining unrealism

Kinematic base (no gait, slip only with `--disturb`); built-in renderer, primitives with generated
textures; the label reader and item inspector read ground truth with injected errors; contacts are
scored against the floor rectangles of the site's objects. `tests/test_mission.py` needs `kiss-icp`
and is skipped without it (`requirements-sim.txt` now lists it).
