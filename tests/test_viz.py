"""The viewer (ssp/viz.py) and the replay tool (tools/view.py), on synthetic data. No viewer
window is ever opened: every Viewer here writes a file only (spawn=False)."""
import math
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from ssp import viz
from ssp.gridmap import FREE, OCCUPIED, GridMap

from .synthetic import room, turning_drive, write_run

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ("off", "at", "static_map", "scan", "robot", "trajectory", "quality", "image", "tracks", "plan", "stop_zone", "stop",
            "command", "imu", "close")


def frozen(a):
    """A read-only copy: any method that writes into it raises."""
    a = np.array(a)
    a.setflags(write=False)
    return a


def inputs(rng):
    cells = np.full((60, 40), FREE, np.uint8)
    cells[10:12, :] = OCCUPIED
    pose = np.eye(4)
    pose[:3, 3] = (1.0, 2.0, 0.72)
    return dict(
        points=frozen(rng.random((2000, 3)) * 5), grid=GridMap((-1.0, -2.0), frozen(cells), 0.1),
        raw=frozen(rng.normal(size=(3000, 3))), rings=frozen(rng.integers(0, 32, 3000).astype(np.uint16)),
        deskewed=frozen(rng.normal(size=(2500, 3))), pose=frozen(pose), camera=frozen(viz.camera_in_lidar()),
        imu=frozen(np.eye(4)), colour=frozen(rng.integers(0, 255, (48, 64, 3)).astype(np.uint8)),
        depth=frozen(rng.random((30, 42)).astype(np.float32) * 4), registered=frozen(rng.random((48, 64)).astype(np.float32) * 4),
        k=frozen([50.0, 50.0, 32.0, 24.0]), camera_pose=frozen(pose @ viz.camera_in_lidar()),
        boxes=[frozen([5.0, 5.0, 20.0, 30.0, 0.6])], path=frozen([[0.0, 0.0], [1.0, 1.0], [2.0, 1.0]]),
        waypoints=frozen([[1.0, 1.0]]), goal=frozen([2.0, 1.0]), zone=frozen([[0, 0], [1, 0], [1, 1], [0, 1]]),
        true_xy=frozen([1.0, 2.01]))


def session(v, d, scans=5):
    """Every method of the contract once or more, as a run would call them."""
    fix = lambda k: SimpleNamespace(stamp=100.0 + k, inlier_share=0.9, valid=k % 3 != 1, why="only 40 % of the scan matches the map",
                                    mean_residual_m=0.03, runtime_ms=20.0, pose=d["pose"])
    v.static_map(d["points"], d["grid"])
    v.static_map(d["points"], d["grid"])                      # a second call is ignored
    for k in range(scans):
        v.at(100.0 + 0.1 * k)
        v.scan(d["raw"], d["rings"], d["deskewed"], d["pose"])
        v.scan(d["raw"], None, None, None)
        v.robot(d["pose"], camera_in_lidar=d["camera"], imu_in_lidar=d["imu"])
        moved = d["pose"] @ np.array([[1, 0, 0, 0.1 * k], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1.0]])
        v.trajectory(d["pose"] if k == 0 else moved, np.array(d["true_xy"]) + (0.1 * k, 0.0))
        v.trajectory(estimated_pose=moved)
        v.quality(fix(k))
        v.command(0.3, 0.0, 0.2)
        v.imu(0.2)
    v.imu_samples(frozen(np.arange(100.0, 100.5, 0.01)), frozen(np.zeros(50)))
    v.runtime("planner", 3.0)
    v.image(d["colour"], d["boxes"], d["depth"], d["registered"], d["k"], d["camera_pose"])
    v.image(d["colour"])
    v.tracks([{"id": "L1", "position": d["goal"], "verdict": "OK"}, {"id": "L2", "position": (3.0, 1.0), "verdict": None},
              {"id": "L3", "position": (4.0, 1.0), "verdict": "NOT_OK"}])
    v.plan(d["path"], d["waypoints"], d["goal"])
    v.plan()
    v.stop_zone(d["zone"], True)
    v.stop_zone(d["zone"], False)
    v.stop(d["goal"], "person in the stop zone")
    v.close()
    v.close()                                                 # twice is fine


def test_an_off_viewer_does_nothing_and_never_imports_rerun():
    code = ("import sys\nimport numpy as np\nfrom ssp import viz\nfrom tests.test_viz import inputs, session\n"
            "for v in (viz.Viewer.off(), viz.Viewer(), viz.Viewer(None, False)):\n"
            "    assert not v.enabled\n"
            "    session(v, inputs(np.random.default_rng(0)))\n"
            "assert 'rerun' not in sys.modules, 'rerun was imported'\n"
            "print('ok')\n")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr


def test_every_method_of_the_contract_exists():
    for name in CONTRACT:
        assert callable(getattr(viz.Viewer, name)), name


def test_no_method_changes_the_arrays_it_is_given(tmp_path):
    pytest.importorskip("rerun")
    d = inputs(np.random.default_rng(1))
    before = {k: (np.array(v.cells) if isinstance(v, GridMap) else np.array(v, dtype=object if k == "boxes" else None)) for k, v in d.items()}
    session(viz.Viewer(tmp_path / "s.rrd"), d)               # read-only inputs: a write would have raised
    for k, v in d.items():
        now = np.array(v.cells) if isinstance(v, GridMap) else np.array(v, dtype=object if k == "boxes" else None)
        assert np.array_equal(now, before[k]), k


def rerun_cli(*args):
    exe = Path(sys.executable).with_name("rerun")
    cmd = [str(exe)] if exe.is_file() else [sys.executable, "-m", "rerun"]
    return subprocess.run(cmd + list(args), capture_output=True, text=True, timeout=300)


def test_a_short_session_writes_an_rrd_that_rerun_loads_and_the_map_is_in_it_once(tmp_path):
    pytest.importorskip("rerun")
    rrd = tmp_path / "session.rrd"
    session(viz.Viewer(rrd), inputs(np.random.default_rng(2)), scans=8)
    assert rrd.is_file() and rrd.stat().st_size > 10_000
    verify = rerun_cli("rrd", "verify", str(rrd))
    assert verify.returncode == 0, verify.stderr
    stats = rerun_cli("rrd", "stats", str(rrd)).stdout
    assert "/world/map/points: 1\n" in stats                  # logged once, static
    assert "/world/lidar/scan/raw:" in stats and "/world/trajectory/true/00000:" in stats and "/world/stops/000:" in stats


def test_a_long_path_is_logged_in_pieces_that_join():
    v = viz.Viewer.off()
    v.enabled, logged = True, []
    v._log = lambda path, *entity, static=False: logged.append(path)
    v._rr = SimpleNamespace(LineStrips3D=lambda strips, **kw: strips)
    for k in range(2 * viz.TRAJECTORY_CHUNK + 5):
        v._append("estimated", 0.1 * k, 0.0, viz.ORANGE)
    assert sorted(set(logged)) == [f"world/trajectory/estimated/{i:05d}" for i in range(3)]
    assert v._traj["estimated"][0][0] == pytest.approx(0.1 * 2 * (viz.TRAJECTORY_CHUNK - 1))   # each piece starts where the last ended


def test_truth_is_put_into_the_map_frame_by_the_true_pose_at_the_map_start():
    M = viz.map_from_world((2.0, 1.0, math.radians(90)))
    assert M @ np.array([2.0, 1.0, 1.0]) == pytest.approx([0.0, 0.0, 1.0])
    assert M @ np.array([2.0, 2.0, 1.0]) == pytest.approx([1.0, 0.0, 1.0])      # one metre ahead of the start heading
    truth = np.array([[0.0, 0.0, 0.0, 0.0], [1.0, 1.0, 0.0, 0.2]])
    assert viz.true_at(truth, 0.5) == pytest.approx((0.5, 0.0, 0.1))
    assert viz.true_at(truth, 5.0) is None


def test_ring_colours_are_distinct_and_bright_with_no_navy():
    c = viz.RING_COLOURS.astype(int)
    assert len({tuple(x) for x in c}) == len(c) == viz.RINGS
    assert (c.max(axis=1) >= 200).all()                                       # bright: no dark colour at all
    assert not ((c[:, 2] > c[:, 0] + 60) & (c[:, 2] > c[:, 1] + 60)).any()    # no colour that is mainly blue


def test_the_view_tool_writes_its_rrd_and_nothing_else(tmp_path):
    pytest.importorskip("rerun")
    pytest.importorskip("kiss_icp")
    folder = write_run(tmp_path / "run", room(), turning_drive(), np.random.default_rng(3))
    before = sorted(p.relative_to(folder) for p in folder.rglob("*"))
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "view.py"), str(folder), "--no-spawn"], cwd=tmp_path,
                         capture_output=True, text=True, timeout=600)
    assert out.returncode == 0, out.stderr[-2000:]
    after = sorted(p.relative_to(folder) for p in folder.rglob("*"))
    assert sorted(set(after) - set(before)) == [Path("view.rrd")] and set(before) <= set(after)
    assert (folder / "view.rrd").stat().st_size > 10_000
    assert '"valid": ' in out.stdout
    assert sorted(p.name for p in tmp_path.iterdir()) == ["run"]               # nothing written in the working directory either


def test_lidar_markers_in_the_mujoco_window_are_capped_and_leave_the_points_alone():
    mujoco = pytest.importorskip("mujoco")
    from sim import markers
    model = mujoco.MjModel.from_xml_string('<mujoco><worldbody><geom type="plane" size="1 1 0.1"/></worldbody></mujoco>')
    scn = mujoco.MjvScene(model, 500)
    pts = frozen(np.random.default_rng(4).normal(size=(5000, 3)))
    colours = frozen(viz.RING_COLOURS[np.arange(5000) % viz.RINGS])
    assert markers.draw_points(scn, pts, colours, max_markers=1000) == 500 == scn.ngeom          # the scene holds 500
    assert np.allclose(scn.geoms[0].pos, pts[0]) and np.allclose(scn.geoms[499].pos, pts[-1])
    assert markers.draw_points(scn, pts[:10], None) == 10 == scn.ngeom
    markers.clear(scn)
    assert scn.ngeom == 0


def twin_patrols(folder) -> str | None:
    """The same patrol twice (a point robot in a synthetic room, the real localiser, planner,
    follower and mission), the second time with every tick and every picture logged to
    <folder>/view.rrd. Returns what differs between the two, or None."""
    from ssp import follow, mapping
    from ssp import localize as Z
    from ssp import mission as MI
    from ssp.imu import ImuTrack
    from ssp.planner import Planner

    from . import test_mission as TM
    folder = Path(folder)
    start = TM.taught_drive()[0]
    built = mapping.build(mapping.Run.load(write_run(folder / "teach", room(), TM.taught_drive(), np.random.default_rng(1), t0=TM.T0)),
                          threads=1)
    ladder = TM.Ladder((4.0 - start[0], 0.3 - start[1]), math.radians(90))

    def patrol(rrd):
        io = TM.PointRobot(room(), start, 0)
        imu = ImuTrack(keep_s=60.0)
        localizer = Z.Localizer(Z.ScanMatcher(built.points, threads=1), Z.start_pose("map-start", built), imu)
        pipeline, inspector = TM.Pipeline([ladder]), TM.Inspector()
        pipeline.tracker = SimpleNamespace(tracks=[])                    # the view lists the tracker's tracks
        mission = MI.Mission(io, localizer, imu, Planner(built.grid), follow.Follower(lidar_height_m=built.lidar_height_m),
                             pipeline, TM.Reader(), inspector, log=lambda text: None)
        route = MI.teach_waypoints(MI.centre_path(built.path, mission.geometry))
        view = None
        if rrd is not None:
            view = viz.PatrolView(viz.Viewer(rrd, spawn=False), truth=lambda: tuple(io.lidar()[:2]))
            view.start(built, route)
            mission.on_tick, mission.on_frame = view.tick, view.frame
        stats = mission.run(route)
        if view is not None:
            view.viewer.close()
        return {"stats": {k: v for k, v in stats.items() if k != "site_batches"}, "poses": mission.track_log, "events": mission.events,
                "true path": io.truth, "pictures": [(o.name, o.stamp, o.pose) for o in pipeline.seen],
                "inspections": [len(v) for v in inspector.views], "items": [(t, i) for t, i, _ in pipeline.items]}

    plain, viewed = patrol(None), patrol(folder / "view.rrd")
    if plain["stats"]["waypoints_reached"] != plain["stats"]["waypoints"] or not plain["inspections"]:
        return f"the patrol did not do its work: {plain['stats']}"
    return next((f"differs: {key}" for key in plain if plain[key] != viewed[key]), None)


def test_a_patrol_with_the_view_does_exactly_what_it_does_without(tmp_path):
    """The view only reads: with it the same poses, the same true path (so the same commands),
    the same stops, pictures and inspection calls, to the last bit.

    In a process of its own, because the comparison is exact and KISS-ICP fixes the number of
    threads of the registration for the whole process when the first one is created: after a
    test that built a map on all cores, `threads=1` here would be ignored, the sums of the
    registration would be added in an order that depends on what else the machine is doing, and
    the two patrols differed in the 14th digit (metres_driven 6.776904425469764 against
    6.77690442546975)."""
    pytest.importorskip("rerun")
    pytest.importorskip("kiss_icp")
    code = "import sys; from tests.test_viz import twin_patrols; sys.exit(twin_patrols(sys.argv[1]))"
    done = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, (done.stdout + done.stderr)[-2000:]
    assert (tmp_path / "view.rrd").stat().st_size > 50_000
