# What the robot sees in 3D: `scene3d/` for the web page

`tools/sim_patrol_live.py` (and so `tools/sim_patrol_docker.sh`) writes two files into
`<out>/scene3d/` **while the patrol runs**, rewritten every 10 s of patrol, atomically (a reader never
sees half a file). A web page can poll them to show the patrol live, and read the same files after
the patrol for the final picture. `tools/patrol_view.py <out>` is a small example reader: it draws
the patrol live in a terminal from these two files only.

## `map_points.ply`: everything the LiDAR has seen so far

Binary little-endian PLY, one vertex per 5 cm cube that the LiDAR has hit at least once, `x y z`
as float32, in the map frame (below). Floor included: filter `z > 0.05` to show only obstacles.
Loads directly with three.js `PLYLoader`.

## `scene.json`

```jsonc
{
  "schema": "quadcon-scene3d/1",
  "updated": "2026-11-28T12:41:07",       // wall clock of the last rewrite
  "done": false,                           // true once the patrol and the report are finished
  "site": "Mock site (hall + annex)",
  "frame": "map: x, y on the floor, z up, metres; yaw in rad, counter-clockwise from +x",
  "map_points": {"file": "map_points.ply", "voxel_m": 0.05, "count": 183412},
  "robot": {
    "t": 312.4,                            // patrol time, s
    "pose": [6.21, 2.58, 1.57],            // x, y, yaw
    "size_m": [1.10, 0.45, 0.65],          // B2 body: length, width, height
    "guard_level": "SLOW",                 // motion guard: OK | SLOW | STOP | IDLE
    "phase": "Ladder 3: looking at it from all sides, then the label close up",
    "goal": [7.40, 2.60]                   // where the robot is walking to, or null
  },
  "trajectory": [[0.0, 2.2, 1.6, 0.0], ...],   // [t, x, y, yaw], about one per second
  "ladders": [
    // during the patrol: what the detector and tracker have confirmed so far
    {"id": "track-1", "position": [5.0, 1.7], "status": "found" | "inspected", "verdict": null, "views": []},
    // when done: one per ladder record, with the Java protocol's verdict
    {"id": "LE734255", "position": [5.0, 1.7], "status": "decided",
     "verdict": "OK" | "PLEASE_CHECK" | "NOT_OK", "record": "../ladder_LE734255.json",
     "views": [ ... ]}                     // every picture of this ladder, see views/ below
  ],
  "guard": {"stops": {"OBSTACLE_FRONT": 3}, "min_front_m": 0.41, "contacts": 0, ...},
  "report": {"csv": "../protocol.csv", "pdf_folder": "../pdf/", "results": "../results.json"}  // when done
}
```

## `views/`: every picture taken at a ladder, with where the camera was

At each ladder the robot looks from up to 8 directions all around it (where there is room), then
goes close to the label. Every one of those pictures is kept for the perception team:

- `views/view_NNNN.jpg`: colour image, 1280 x 720 (the bag's camera);
- `views/view_NNNN.png`: depth on the same pixel grid, uint16 millimetres, 0 = no depth;
- in `scene.json`, under the ladder's `views`:

```jsonc
{"image": "views/view_0007.jpg", "depth": "views/view_0007.png", "t": 431.2,
 "kind": "around" | "label_close_up",          // label_close_up: camera within 1 m of the ladder
 "ladder_at": [5.0, 1.7],
 "camera": {
   "T_world_camera": [[...4x4...]],            // pose of the colour optical frame in the map frame
   "K": [643.64, 642.90, 643.50, 361.96],      // fx, fy, cx, cy in pixels
   "size": [1280, 720],
   "optical_frame": "x right, y down, z ahead"}}
```

A pixel `(u, v)` with depth `d` metres is the map point
`T_world_camera @ [(u - cx) d / fx, (v - cy) d / fy, d, 1]`: enough to put every picture into the 3D
map, measure the ladder, or show "what the robot saw from here" on the web page.

Paths in `record` and `report` are relative to `scene3d/`. `ladder_<id>.json` is the patrol record
with the verdict and the photo names (in `../photos/`); the PDFs are nesseler's form, filled.

## On the real robot

Same files, same schema. The map frame is then the robot's odometry (or SLAM) frame instead of the
simulator's, and the points come from `/scan_cloud`. Nothing on the web side should depend on the
simulator.
