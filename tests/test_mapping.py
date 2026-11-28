"""The map of a synthetic drive: floor, frame, trajectory, grid, files."""
import math

import numpy as np
import pytest

pytest.importorskip("kiss_icp")

from ssp import gridmap, mapping  # noqa: E402
from ssp import motion as M  # noqa: E402

from .synthetic import LIDAR_Z, patch, room, turning_drive, write_run  # noqa: E402


def test_the_floor_is_found_under_a_tilted_lidar():
    rng = np.random.default_rng(1)
    floor = patch([-3, -3, 0], [6, 0, 0], [0, 6, 0]) + rng.normal(0, 0.008, (14400, 3))
    wall = patch([2.5, -3, 0], [0, 6, 0], [0, 0, 2.0])
    tilt = M.rotation_from_vector([math.radians(3.0), math.radians(-2.0), 0.0])       # the LiDAR pitched and rolled
    in_lidar = (np.vstack([floor, wall]) - [0, 0, 0.72]) @ tilt                       # world -> LiDAR frame
    normal, height = mapping.floor_plane(in_lidar, rng)
    assert height == pytest.approx(0.72, abs=0.01)
    assert normal == pytest.approx(tilt.T @ [0, 0, 1], abs=0.01)                      # "up", seen from the LiDAR
    assert mapping.floor_plane(wall - [0, 0, 0.72], rng) is None                      # a wall is not a floor
    assert mapping.floor_plane(np.zeros((10, 3)), rng) is None


def test_the_map_frame_stands_on_the_floor_below_the_first_lidar_pose():
    tilt = M.rotation_from_vector([math.radians(3.0), math.radians(-2.0), 0.0])
    start = mapping.level_frame(tilt.T @ [0, 0, 1], 0.72)
    assert start[:3, 3] == pytest.approx([0, 0, 0.72])
    assert start[:3, :3] @ (tilt.T @ [0, 0, 1]) == pytest.approx([0, 0, 1])           # the floor's normal is the map's z
    assert M.pose_to_2d(start)[2] == pytest.approx(0.0, abs=1e-9)                     # the drive starts facing along x
    assert np.allclose(start[:3, :3] @ start[:3, :3].T, np.eye(3))


@pytest.fixture(scope="module")
def drive(tmp_path_factory):
    path = turning_drive()
    folder = write_run(tmp_path_factory.mktemp("run"), room(), path, np.random.default_rng(3))
    return folder, path


def in_map(path):
    """The true path of the LiDAR in the map's frame: origin and heading of the first pose."""
    x0, y0, a0 = path[0]
    c, s = math.cos(a0), math.sin(a0)
    return np.array([(c * (x - x0) + s * (y - y0), -s * (x - x0) + c * (y - y0), a - a0) for x, y, a in path])


def test_the_drive_is_followed_and_the_walls_are_where_they_are(drive, tmp_path):
    folder, path = drive
    run = mapping.Run.load(folder)
    assert len(run) == len(path) - 1 and run.imu is not None
    built = mapping.build(run)
    truth = in_map(path)[1:]                                                          # pose k belongs to the end of scan k
    err = np.linalg.norm(built.path[:, :2] - truth[:, :2], axis=1)
    yaw_err = np.degrees(np.abs(built.path[:, 2] - truth[:, 2]))
    assert err.max() < 0.03 and yaw_err.max() < 0.5
    assert built.lidar_height_m == pytest.approx(LIDAR_Z, abs=0.01) and M.pose_to_2d(built.start_pose) == pytest.approx((0, 0, 0), abs=1e-6)
    assert built.meta["rotation_from"] == {"imu": len(run)} and built.meta["end_to_start_m"] == pytest.approx(np.linalg.norm(truth[-1, :2]), abs=0.03)
    # The room is 8 x 6 m and the drive starts at (2, 2): its walls are at x = -2 and 6, y = -2 and 4 in the map.
    g = built.grid
    assert g.cells[g.index(-2.0, 1.0)] == gridmap.OCCUPIED or g.cells[g.index(-2.05, 1.0)] == gridmap.OCCUPIED
    assert g.cells[g.index(1.0, 3.98)] == gridmap.OCCUPIED or g.cells[g.index(1.0, 4.05)] == gridmap.OCCUPIED
    assert g.cells[g.index(1.0, 0.0)] == gridmap.FREE and g.cells[g.index(3.0, -1.0)] == gridmap.FREE
    # the box's side at x = 2 in the room (x = 0 in the map); its inside has no points and is seen through
    assert g.cells[g.index(0.02, 2.5)] == gridmap.OCCUPIED or g.cells[g.index(-0.02, 2.5)] == gridmap.OCCUPIED
    assert (g.cells == gridmap.OCCUPIED).sum() < 700                                  # the floor is not an obstacle
    # files
    out = built.save(tmp_path / "map")
    assert {p.name for p in out.iterdir()} == {"points.npy", "grid.npz", "meta.json", "trajectory.csv", "top_view.png"}
    again = mapping.Map.load(out)
    assert np.array_equal(again.grid.cells, g.cells) and again.grid.origin == pytest.approx(g.origin)
    assert np.allclose(again.poses, built.poses, atol=1e-5) and np.allclose(again.stamps, built.stamps, atol=1e-5)
    assert np.array_equal(again.points, built.points) and np.allclose(again.start_pose, built.start_pose)
    assert again.lidar_height_m == pytest.approx(built.lidar_height_m)


def test_without_the_imu_turns_that_change_are_followed_worse(drive):
    folder, path = drive
    truth = in_map(path)[1:]
    with_imu = mapping.build(mapping.Run.load(folder))
    run = mapping.Run.load(folder)
    run.imu = None
    without = mapping.build(run)
    assert without.meta["rotation_from"] == {"last motion": len(run)}
    worst = lambda b: np.degrees(np.abs(b.path[:, 2] - truth[:, 2])).max()
    assert worst(without) > 2 * worst(with_imu)


def test_a_part_of_a_run_and_a_run_without_a_floor(drive, tmp_path):
    folder, _ = drive
    assert len(mapping.Run.load(folder, start_s=0.5, end_s=1.5)) == 10
    from .synthetic import write_run as write
    no_floor = patch([3, -2, 0.5], [0, 4, 0], [0, 0, 2.0])                            # only a wall
    run = mapping.Run.load(write(tmp_path / "wall", no_floor, [(0.0, 0.0, 0.0)] * 3, np.random.default_rng(0)))
    with pytest.raises(ValueError, match="lidar_height_m"):
        mapping.build(run)


def test_a_pallet_is_on_the_grid(tmp_path):
    """0.144 m high: an obstacle for a walking robot, and under the old limit of 0.15 m not on the map."""
    gx, gy = np.meshgrid(np.arange(5.0, 6.2, 0.04), np.arange(3.0, 3.8, 0.04))
    pallet = np.column_stack([gx.ravel(), gy.ravel(), np.full(gx.size, 0.144)])            # its top, 1.2 x 0.8 m
    path = [(2.0, 2.0, 0.0)] * 3 + [(2.0 + 0.05 * k, 2.0 + 0.02 * k, 0.0) for k in range(1, 12)]
    built = mapping.build(mapping.Run.load(write_run(tmp_path / "run", room(extra=[pallet]), path, np.random.default_rng(4))))
    g = built.grid
    inside = [g.cells[g.index(x - 2.0, y - 2.0)] for x in np.arange(5.1, 6.15, 0.1) for y in np.arange(3.1, 3.75, 0.1)]
    assert sum(c == gridmap.OCCUPIED for c in inside) >= 0.8 * len(inside)
    assert g.cells[g.index(2.5, 0.2)] == gridmap.FREE                                     # the floor beside it is still floor
