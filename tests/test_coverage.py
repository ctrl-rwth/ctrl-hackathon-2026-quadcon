"""ssp/coverage.py: few stops that see every wall, turned through in one sweep."""
import math

import numpy as np

from ssp import coverage, gridmap
from ssp.planner import Planner, PlannerConfig


def room_grid(w=9.0, d=9.0, cell=0.1):
    """A walled room, free inside, as a built map would have it."""
    nx, ny = int(w / cell) + 2, int(d / cell) + 2
    cells = np.full((nx, ny), gridmap.FREE, np.uint8)
    cells[0, :] = cells[-1, :] = cells[:, 0] = cells[:, -1] = gridmap.OCCUPIED
    return gridmap.GridMap((-cell, -cell), cells, cell)


def test_a_ray_stops_at_the_first_wall_it_hits():
    g = room_grid()
    seen = coverage.visible(g, (4.5, 4.5), view_m=5.0)
    ny = g.cells.shape[1]
    xs = [g.centre(int(c // ny), int(c % ny)) for c in seen]
    assert len(seen) > 100 and all(g.cells[g.index(*p)] == gridmap.OCCUPIED for p in xs)
    assert not any(math.dist(p, (4.5, 4.5)) > 5.0 + 0.1 for p in xs)          # nothing beyond the view


def test_a_square_room_needs_few_stops_and_the_route_ends_at_the_last():
    g = room_grid()
    planner = Planner(g, PlannerConfig())
    path = np.array([(1.0 + 0.1 * k, 1.0) for k in range(70)] + [(7.9, 1.0 + 0.1 * k) for k in range(70)])
    stops = coverage.plan_stops(g, planner, path, (1.0, 1.0))
    assert 1 <= len(stops) <= 3
    route = coverage.route(planner, (1.0, 1.0, 0.0), stops)
    assert route[0] == (1.0, 1.0, 0.0) and route[-1][:2] == (stops[-1].x, stops[-1].y)
    assert all(planner.free(x, y) for x, y, _ in route[1:])


def test_headings_are_one_sweep_with_goals_less_than_half_a_turn_apart():
    g = room_grid()
    seen = coverage.visible(g, (4.5, 4.5), view_m=6.5)                       # walls all round
    hs = coverage.headings_for(g, (4.5, 4.5), seen, arrive_yaw=0.0)
    steps = [math.atan2(math.sin(b - a), math.cos(b - a)) for a, b in zip(hs, hs[1:])]
    assert steps and all(abs(s) <= math.radians(coverage.SWEEP_GOAL_DEG) + 1e-6 for s in steps)
    assert all(s > 0 for s in steps) or all(s < 0 for s in steps)            # one direction, no back and forth
    assert sum(abs(s) for s in steps) >= math.radians(360 - 2 * coverage.HALF_FOV_DEG - coverage.HEADING_STEP_DEG)
    one_side = coverage.visible(g, (8.0, 4.5), view_m=1.2)                   # only the east wall, within +-34 deg
    assert len(coverage.headings_for(g, (8.0, 4.5), one_side, arrive_yaw=0.0)) == 1


def test_no_stop_is_so_near_a_wall_that_the_turning_body_touches_it():
    g = room_grid()
    planner = Planner(g, PlannerConfig())
    path = np.array([(0.6 + 0.1 * k, 0.6) for k in range(78)])            # an operator who drove along the wall
    assert coverage.SPIN_CLEARANCE_M > 0.69
    assert coverage.plan_stops(g, planner, path, (0.6, 0.6)) == []          # every candidate is too near the wall
    stops = coverage.plan_stops(g, planner, np.vstack([path, [(4.5, 4.5)]]), (0.6, 0.6))
    assert stops and all(coverage.clearance(g, [(s.x, s.y)])[0] >= coverage.SPIN_CLEARANCE_M for s in stops)


def test_two_opt_never_makes_the_walk_longer_and_removes_a_crossing():
    pts = {k: xy for k, xy in enumerate([(1, 0), (1, 3), (2, 0), (2, 3)])}     # a zigzag: 10.2 m, 6 m without it
    seq = list(pts)
    walk = lambda order: sum(math.dist(a, b) for a, b in zip([(0, 0)] + [pts[k] for k in order], [pts[k] for k in order]))
    better = coverage.two_opt(seq, lambda k: pts[k], (0, 0))
    assert sorted(better) == seq and walk(better) <= walk(seq) - 2.0
