# Example outputs

Filled nesseler inspection forms (German PDF) and pictures, made by the pipeline.

## Forms from the robot's own camera

| Folder | What |
|---|---|
| `robot_bag_tour4_L3/` | `form_L3.pdf`: the Layher two-sided ladder, from the B2's camera. Read from the label: course id **L3**, Layher, 8 steps, inspection grid empty. Verdict **NOT_OK**, "Prüfraster leer": right for this ladder |
| `robot_bag_sensors_28nov_night/` | `form.pdf`: the same ladder, through the whole walk-by of a recorded tour. Read: Layher, Stehleiter, 8 steps, 2 m, grid empty |

## Forms from photos

| Folder | Read from the label | Verdict |
|---|---|---|
| `L4_read/` | id L4, next inspection 08/2024, Tritt, Aluminium | **NOT_OK**: "Prüfung überfällig seit 08/2024" |
| `L3_read/` | id L3, Layher, 1062.008, 8 steps, 2 m, grid empty, Stehleiter | **NOT_OK**: "Prüfraster leer, keine gültige Prüfung eingetragen" |
| `DO_NOT_USE/` | "DO NOT USE" block found by colour and shape, no API needed | **NOT_OK** on its own row, Z4 |
| `L3/`, `L4/` | the same ladders, label fields entered by hand, to check the form path | NOT_OK |

## Navigation pictures

| Folder | What |
|---|---|
| `maps/` | Maps built from three recorded drives, with the path; the map of one tour with its ladder records |
| `tf/` | The TF tree of our nodes on a bag replay (one tree under `map`) and RViz with map, scan, path, ladder markers with verdict and camera image |
| `click_to_go/` | RViz after a clicked goal was reached in simulation |

Commands: `tools/photos_to_pdf.py`, `tools/walk_by.py`, `tools/tf_tree_check.sh`, `tools/click_to_go_sim.sh`.
