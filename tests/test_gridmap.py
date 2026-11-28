"""Occupancy grid from scans with known poses, and planning on it."""
import math

import numpy as np

from ssp import gridmap as M


def room_scan(pose, size=6.0, door=(2.0, 3.0), h=0.72):
    """Points a LiDAR at `pose` would return from the walls of a square room (0..size) with a
    gap in the wall y = size between x = door[0] and door[1]. In the LiDAR's own frame."""
    x, y, yaw = pose
    pts = []
    for a in np.radians(np.arange(0, 360, 0.5)):
        dx, dy = math.cos(a), math.sin(a)
        ts = []
        if dx > 1e-9: ts.append((size - x) / dx)
        if dx < -1e-9: ts.append((0 - x) / dx)
        if dy > 1e-9: ts.append((size - y) / dy)
        if dy < -1e-9: ts.append((0 - y) / dy)
        t = min(t for t in ts if t > 0)
        wx, wy = x + t * dx, y + t * dy
        if abs(wy - size) < 1e-6 and door[0] < wx < door[1]:
            continue                                         # through the door: no return
        for z in (0.3, 0.8, 1.3):                            # three heights on the wall
            pts.append((wx - x, wy - y, z - h))
    p = np.array(pts)
    c, s = math.cos(-yaw), math.sin(-yaw)
    return np.column_stack([c * p[:, 0] - s * p[:, 1], s * p[:, 0] + c * p[:, 1], p[:, 2]])


def build_room():
    poses = [(1.5, 1.5, 0.0), (4.5, 1.5, 1.0), (4.5, 4.5, 2.0), (1.5, 4.5, -1.0), (3.0, 3.0, 0.5)]
    return M.build([room_scan(p) for p in poses], poses, lidar_height_m=0.72), poses


def test_walls_are_occupied_inside_is_free_outside_is_unknown():
    grid, _ = build_room()
    assert grid.cells[grid.index(3.0, 3.0)] == M.FREE
    assert grid.cells[grid.index(0.0, 3.0)] == M.OCCUPIED or grid.cells[grid.index(-0.05, 3.0)] == M.OCCUPIED
    assert grid.cells[grid.index(-0.8, 3.0)] == M.UNKNOWN
    assert grid.cells[grid.index(2.5, 6.0)] != M.OCCUPIED                 # the door is open


def test_floor_and_ceiling_points_are_not_obstacles():
    poses = [(0.0, 0.0, 0.0), (0.0, 0.0, 0.0)]                             # two scans from the same place
    floor = np.array([[1.0, 0.0, -0.72], [1.5, 0.0, -0.70]] * 20)          # on the floor
    ceiling = np.array([[1.0, 0.0, 2.5]] * 20)
    wall = np.array([[3.0, 0.0, 0.2]] * 20)
    grid = M.build([np.vstack([floor, ceiling, wall])] * 2, poses, lidar_height_m=0.72)
    assert grid.cells[grid.index(1.0, 0.0)] != M.OCCUPIED and grid.cells[grid.index(3.0, 0.0)] == M.OCCUPIED


def test_one_scan_alone_does_not_make_a_wall():
    blob = np.array([[2.0, 0.0, 0.2]] * 30)
    grid = M.build([blob, np.array([[5.0, 0.0, 0.2]] * 30)], [(0.0, 0.0, 0.0), (0.0, 0.0, 0.0)], lidar_height_m=0.72)
    assert grid.cells[grid.index(2.0, 0.0)] != M.OCCUPIED                 # seen in one scan only (someone walking by)


def test_plan_stays_inside_and_keeps_its_distance():
    grid, _ = build_room()
    blocked = grid.blocked(0.5)
    path = M.plan(grid, blocked, (1.0, 1.0), (5.0, 5.0))
    assert path and math.dist(path[-1], (5.0, 5.0)) < 0.1
    assert all(0.4 < x < 5.6 and 0.4 < y < 5.6 for x, y in path)
    short = M.shorten(grid, blocked, path)
    assert len(short) <= len(path) and short[0] == path[0] and short[-1] == path[-1]
    assert all(M.line_free(grid, blocked, a, b) for a, b in zip(short, short[1:]))


def test_no_plan_into_walls_or_unseen_space():
    grid, _ = build_room()
    blocked = grid.blocked(0.5)
    assert M.plan(grid, blocked, (1.0, 1.0), (0.1, 3.0)) is None           # too close to a wall
    assert M.plan(grid, blocked, (1.0, 1.0), (9.0, 9.0)) is None           # outside the map
    assert M.plan(grid, blocked, (1.0, 1.0), (2.5, 7.3)) is None           # beyond the door: never seen


def test_inflation_grows_obstacles_by_the_robot_radius():
    cells = np.full((40, 40), M.FREE, np.uint8)
    cells[20, 20] = M.OCCUPIED
    grid = M.GridMap((0.0, 0.0), cells)
    b = grid.blocked(0.5)
    assert b[20, 25] and b[20, 15] and b[24, 23] and not b[20, 26] and not b[25, 25]
    assert grid.image().shape == (40, 40)


def test_a_cell_seen_through_far_more_often_than_hit_is_not_a_wall():
    """Poses that are a little wrong draw a wall twice. The copy is hit by a few scans and
    looked through by the rest; it must not close a passage."""
    near = np.array([[2.0, 0.0, 0.2]] * 30)
    far = np.array([[4.0, 0.0, 0.2]] * 30)
    here = (0.0, 0.0, 0.0)
    grid = M.build([near] * 2 + [far] * 12, [here] * 14, lidar_height_m=0.72)
    assert grid.cells[grid.index(2.0, 0.0)] == M.FREE and grid.cells[grid.index(4.0, 0.0)] == M.OCCUPIED
    solid = M.build([near] * 6 + [far] * 6, [here] * 12, lidar_height_m=0.72)       # hit as often as seen through
    assert solid.cells[solid.index(2.0, 0.0)] == M.OCCUPIED


def test_far_floor_seen_by_a_tilted_body_is_not_an_obstacle():
    tilt = math.radians(1.7)
    floor = np.array([[r, 0.0, -0.72 + r * math.tan(tilt)] for r in np.arange(3.0, 6.0, 0.05)] * 6)
    grid = M.build([floor] * 3, [(0.0, 0.0, 0.0)] * 3, lidar_height_m=0.72)
    assert (grid.cells != M.OCCUPIED).all()
