"""Paths on a hand-made occupancy grid. No simulator, no LiDAR."""
import math

import numpy as np
import pytest

from ssp import gridmap
from ssp.planner import Planner, PlannerConfig

CELL = 0.1


def room(width_m=8.0, height_m=6.0, walls=(), unknown=()):
    """A free room with occupied border cells. walls / unknown: (x0, y0, x1, y1) rectangles in metres."""
    nx, ny = int(round(width_m / CELL)), int(round(height_m / CELL))
    cells = np.full((nx, ny), gridmap.FREE, np.uint8)
    cells[0, :] = cells[-1, :] = cells[:, 0] = cells[:, -1] = gridmap.OCCUPIED
    for value, boxes in ((gridmap.OCCUPIED, walls), (gridmap.UNKNOWN, unknown)):
        for x0, y0, x1, y1 in boxes:
            cells[int(round(x0 / CELL)):int(round(x1 / CELL)), int(round(y0 / CELL)):int(round(y1 / CELL))] = value
    return gridmap.GridMap((0.0, 0.0), cells, CELL)


def samples(path, step=0.02):
    for a, b in zip(path, path[1:]):
        n = max(1, int(math.dist(a, b) / step))
        for k in range(n + 1):
            yield a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n


def test_an_open_room_needs_two_waypoints():
    plan = Planner(room()).plan((1.0, 1.0), (6.5, 4.5))
    assert plan.ok and plan.waypoints == [(1.0, 1.0), (6.5, 4.5)]
    assert plan.goal == (6.5, 4.5) and plan.goal_moved_m == 0.0 and plan.start_moved_m == 0.0
    assert plan.length_m == pytest.approx(math.dist((1.0, 1.0), (6.5, 4.5)))


def test_obstacles_are_grown_by_half_the_width_plus_the_margin():
    cfg = PlannerConfig(robot_half_width_m=0.25, margin_m=0.15)
    assert cfg.inflate_m == pytest.approx(0.40) and PlannerConfig().inflate_m == pytest.approx(0.43)
    planner = Planner(room(walls=[(4.0, 3.0, 4.1, 3.1)]), cfg)                  # one occupied cell, centre (4.05, 3.05)
    assert not planner.free(4.05, 3.05) and not planner.free(4.05 + 0.3, 3.05) and not planner.free(4.05, 3.05 - 0.35)
    assert planner.free(4.05 + 0.6, 3.05) and planner.free(4.05, 3.05 + 0.6)
    assert planner.clearance_m(4.05 + 0.6, 3.05) == pytest.approx(0.6, abs=0.01)


def test_the_path_goes_round_a_wall_keeps_its_distance_and_has_few_waypoints():
    planner = Planner(room(walls=[(4.0, 0.0, 4.1, 4.0)]))                       # a wall with a gap of 2 m at the top
    plan = planner.plan((1.0, 1.0), (7.0, 1.0))
    assert plan.ok and plan.waypoints[0] == (1.0, 1.0) and plan.waypoints[-1] == (7.0, 1.0)
    cells = gridmap.plan(planner.grid, planner.blocked, (1.0, 1.0), (7.0, 1.0))
    assert len(cells) > 60 and 3 <= len(plan.waypoints) <= len(cells) // 10        # the round end of the grown wall costs a few
    assert plan.length_m > 2 * 3.0                                              # up to the gap and down again
    grown = planner.config.inflate_m
    assert min(planner.clearance_m(x, y) for x, y in samples(plan.waypoints)) >= grown - 1.5 * CELL
    assert all(planner.line_free(a, b) for a, b in zip(plan.waypoints, plan.waypoints[1:]))


def test_a_goal_in_a_blocked_cell_is_moved_to_the_nearest_free_one_and_the_plan_says_so():
    planner = Planner(room())
    asked = (7.75, 3.0)                                                         # 0.15 m from the right wall: inside the grown wall
    assert not planner.free(*asked)
    plan = planner.plan((1.0, 1.0), asked)
    assert plan.ok and planner.free(*plan.goal) and plan.waypoints[-1] == plan.goal
    assert 0.0 < plan.goal_moved_m <= 0.5 and plan.goal_moved_m == pytest.approx(math.dist(plan.goal, asked))
    assert plan.goal[1] == pytest.approx(3.0, abs=CELL)                         # moved straight away from the wall


def test_a_goal_deep_inside_an_obstacle_gives_no_plan_and_the_reason():
    planner = Planner(room(walls=[(3.0, 2.0, 5.0, 4.0)]))
    plan = planner.plan((1.0, 1.0), (4.0, 3.0))                                 # the middle of a 2 m block
    assert not plan.ok and plan.waypoints == [] and "no free cell lies within 0.5 m" in plan.why
    assert planner.nearest_free(4.0, 3.0) is None and planner.nearest_free(4.0, 3.0, within_m=2.0) is not None


def test_a_start_inside_a_grown_obstacle_still_leads_out():
    planner = Planner(room())
    start = (0.3, 3.0)                                                          # the robot stands close to the left wall
    plan = planner.plan(start, (6.0, 3.0))
    assert plan.ok and plan.waypoints[0] == start and 0.0 < plan.start_moved_m <= 0.5
    assert planner.free(*plan.waypoints[1]) and plan.waypoints[-1] == (6.0, 3.0)


def test_places_the_mapping_drive_never_saw_are_not_planned_through():
    grid = room(walls=[(4.0, 0.0, 4.1, 4.0)], unknown=[(4.0, 4.0, 4.1, 6.0)])   # the gap in the wall was never seen
    blocked = Planner(grid).plan((1.0, 1.0), (7.0, 1.0))
    assert not blocked.ok and "no free connection" in blocked.why
    assert Planner(grid, PlannerConfig(unknown_blocks=False)).plan((1.0, 1.0), (7.0, 1.0)).ok


def test_a_passage_narrower_than_the_grown_robot_is_closed():
    grid = room(walls=[(4.0, 0.0, 4.1, 2.8), (4.0, 3.4, 4.1, 6.0)])             # a 0.6 m gap
    assert not Planner(grid).plan((1.0, 3.0), (7.0, 3.0)).ok
    assert Planner(grid, PlannerConfig(robot_half_width_m=0.1, margin_m=0.05)).plan((1.0, 3.0), (7.0, 3.0)).ok


def test_start_or_goal_outside_the_map_is_said():
    planner = Planner(room())
    assert "start is outside" in planner.plan((-1.0, 1.0), (2.0, 2.0)).why
    assert "goal is outside" in planner.plan((1.0, 1.0), (20.0, 2.0)).why
    assert not planner.free(20.0, 2.0)


def test_start_equal_to_goal_is_a_plan_of_no_length():
    plan = Planner(room()).plan((2.0, 2.0), (2.0, 2.0))
    assert plan.ok and plan.length_m == 0.0 and plan.waypoints[-1] == (2.0, 2.0)


def test_a_path_past_a_post_keeps_room_to_turn_where_there_is_room():
    import numpy as np
    from ssp import gridmap
    from ssp.planner import Planner, PlannerConfig
    cells = np.full((60, 40), gridmap.FREE, np.uint8)
    cells[29:31, 19:21] = gridmap.OCCUPIED                           # a post in the middle of a 6 x 4 m room
    g = gridmap.GridMap((0.0, 0.0), cells, 0.1)
    near = Planner(g, PlannerConfig(robot_half_width_m=0.23, margin_m=0.2, prefer_clearance_m=0.0))
    wide = Planner(g, PlannerConfig(robot_half_width_m=0.23, margin_m=0.2))
    a, b = (1.0, 1.7), (5.0, 2.3)                                    # the straight line passes 0.3 m beside the post

    def clear(plan):                                                 # least distance from the path to the post
        return min(wide.clearance_m(x, y) for p, q in zip(plan.waypoints, plan.waypoints[1:]) for x, y in np.linspace(p, q, 40))

    assert clear(near.plan(a, b)) < 0.5 <= clear(wide.plan(a, b)) - 0.1
    assert wide.plan(a, b).length_m < near.plan(a, b).length_m * 1.3   # a detour, not a tour
