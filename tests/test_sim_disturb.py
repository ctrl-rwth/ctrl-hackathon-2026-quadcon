"""Disturbances of the simulated base, people walking through the site, and the collision count.

The first half needs no MuJoCo: the disturbances act on a synthetic command stream and the
people move on their own. The second half builds the simulated robot."""
import math
import os

import numpy as np
import pytest

from sim import disturb as D
from sim import layout as L
from sim import nav
from sim import people as P

ROBOT_R = 0.42        # sim.robot.ROBOT_RADIUS, without importing MuJoCo


def _stream(response, commands, dt):
    """Feed commands at a fixed step with the simulator's clock (a sum of floats)."""
    t, out = 0.0, []
    for c in commands:
        out.append(response(t, dt, *c))
        t += dt
    return out


# ------------------------------------------------------------------ the presets
def test_presets_cover_the_owners_cases_and_a_comma_list_combines_them():
    assert D.parse("delay").command_delay_s == 0.2
    assert D.parse("slow").speed_scale == 0.8 and D.parse("fast").speed_scale == 1.2
    assert D.parse("dead_band").dead_band_mps == 0.05
    assert D.parse("slip").slip_sigma > 0 and D.parse("people").people == 2
    both = D.parse("delay, slip", seed=4)
    assert (both.command_delay_s, both.slip_sigma, both.speed_scale, both.seed) == (0.2, D.SLIP_SIGMA, 1.0, 4)
    everything = D.parse("all")
    assert everything == D.parse("delay,slow,dead_band,slip,people")
    assert D.parse("all_fast") == D.parse("delay,fast,dead_band,slip,people")
    assert not D.parse("").active and not D.parse(None).active and not D.parse("none", seed=9).active
    assert set(D.CASES) <= set(D.PRESETS) and everything.describe().startswith("delay 0.2 s, speed x0.8")


def test_two_values_for_one_setting_or_an_unknown_name_are_errors():
    with pytest.raises(ValueError, match="speed_scale"):
        D.parse("slow,fast")
    with pytest.raises(ValueError, match="unknown"):
        D.parse("delay,wind")


# ------------------------------------------------------------------ each disturbance alone
COMMANDS = [(0.1 * k, -0.05 * k, 0.2 * (-1) ** k) for k in range(1, 21)]


def test_without_disturbances_every_command_passes_unchanged():
    assert _stream(D.BaseResponse(D.Disturbances()), COMMANDS, 0.1) == COMMANDS


@pytest.mark.parametrize("dt", [0.1, 0.05, 0.02])
def test_a_command_acts_exactly_0_2_s_after_it_was_given_and_nothing_acts_before(dt):
    lag = round(0.2 / dt)
    out = _stream(D.BaseResponse(D.parse("delay")), COMMANDS, dt)
    assert out[:lag] == [(0.0, 0.0, 0.0)] * lag
    assert out[lag:] == COMMANDS[:-lag]


def test_with_a_step_that_does_not_divide_the_delay_the_newest_command_at_least_0_2_s_old_acts():
    dt = 0.03
    out = _stream(D.BaseResponse(D.parse("delay")), COMMANDS, dt)
    for k, c in enumerate(out):
        old = [j for j in range(len(COMMANDS)) if j * dt <= k * dt - 0.2 + 1e-9]
        assert c == (COMMANDS[old[-1]] if old else (0.0, 0.0, 0.0))
    assert out[7] == COMMANDS[0] and out[6] == (0.0, 0.0, 0.0)          # 0.21 s and 0.18 s after the first


@pytest.mark.parametrize("name, k", [("slow", 0.8), ("fast", 1.2)])
def test_the_speed_scale_applies_to_all_three_axes(name, k):
    out = _stream(D.BaseResponse(D.parse(name)), COMMANDS, 0.1)
    assert np.allclose(out, k * np.array(COMMANDS), rtol=0, atol=1e-15)


def test_commands_inside_the_dead_band_give_no_motion_and_larger_ones_pass_unchanged():
    r = D.BaseResponse(D.parse("dead_band"))
    assert r(0.0, 0.1, 0.04, 0.0, 0.0) == (0.0, 0.0, 0.0)
    assert r(0.0, 0.1, 0.03, 0.03, 0.0) == (0.0, 0.0, 0.0)              # 0.042 m/s together: still inside
    assert r(0.0, 0.1, 0.04, 0.04, 0.0) == (0.04, 0.04, 0.0)            # 0.057 m/s: passed unchanged, not shifted
    assert r(0.0, 0.1, 0.0, 0.0, 0.10) == (0.0, 0.0, 0.0)               # small yaw rates are ignored too ...
    assert r(0.0, 0.1, 0.0, 0.0, -0.2) == (0.0, 0.0, -0.2)              # ... larger ones are not
    assert r(0.0, 0.1, 0.02, 0.0, 0.5) == (0.0, 0.0, 0.5)               # each axis group on its own


def test_the_dead_band_acts_on_the_command_before_the_speed_scale():
    r = D.BaseResponse(D.parse("dead_band,fast"))
    assert r(0.0, 0.1, 0.045, 0.0, 0.0) == (0.0, 0.0, 0.0)              # 1.2 x 0.045 = 0.054 would have passed
    assert r(0.0, 0.1, 0.06, 0.0, 0.0) == pytest.approx((0.072, 0.0, 0.0))


def _slip_run(seed, n=20000, dt=0.1, v=0.5):
    return np.array(_stream(D.BaseResponse(D.parse("slip", seed=seed)), [(v, 0.0, 0.3)] * n, dt))


def test_slip_is_sideways_to_the_travel_with_the_stated_size_and_correlation_time():
    v, dt = 0.5, 0.1
    out = _slip_run(seed=1, v=v, dt=dt)
    assert np.all(out[:, 0] == v) and np.all(out[:, 2] == 0.3)          # forward speed and turn untouched
    side = out[:, 1] / v                                                # slip per m/s of speed
    assert abs(side.mean()) < 0.01
    assert side.std() == pytest.approx(D.SLIP_SIGMA, rel=0.15)
    lag = round(D.SLIP_TAU_S / dt)
    rho = np.corrcoef(side[:-lag], side[lag:])[0, 1]
    assert rho == pytest.approx(math.exp(-1.0), abs=0.08)               # correlation e^-1 after one tau
    # Driving sideways, the slip is along the body's x axis: perpendicular to the travel again.
    r = D.BaseResponse(D.parse("slip", seed=1))
    sideways = np.array([r(0.1 * k, dt, 0.0, 0.4, 0.0) for k in range(2000)])
    assert np.all(sideways[:, 1] == 0.4) and sideways[:, 0].std() == pytest.approx(0.4 * D.SLIP_SIGMA, rel=0.3)


def test_slip_repeats_for_a_seed_and_differs_for_another():
    assert np.array_equal(_slip_run(seed=3, n=500), _slip_run(seed=3, n=500))
    assert not np.array_equal(_slip_run(seed=3, n=500), _slip_run(seed=4, n=500))


def test_no_translation_no_slip():
    out = _stream(D.BaseResponse(D.parse("slip")), [(0.0, 0.0, 0.5)] * 200, 0.1)
    assert all(c == (0.0, 0.0, 0.5) for c in out)


# ------------------------------------------------------------------ people, without MuJoCo
def test_people_walk_routes_on_free_floor_across_the_site_the_same_for_a_seed():
    site = L.default_site()
    walkers = P.walkers(site, 2, seed=0)
    assert walkers == P.walkers(site, 2, seed=0) and walkers != P.walkers(site, 2, seed=1)
    clear = nav.Grid(site, P.PERSON_RADIUS)                             # the person's circle touches nothing
    x0, y0, x1, y1 = site.bounds
    for k, w in enumerate(walkers):
        assert all(clear.line_free(a, b) for a, b in zip(w.route, w.route[1:])), w.name
        axis, span = k % 2, (x1 - x0, y1 - y0)[k % 2]
        assert abs(w.route[-1][axis] - w.route[0][axis]) > 0.5 * span                 # across the site
        assert 1.0 <= w.speed <= 1.3 and math.dist(w.point_at(w.start_m)[:2], site.start_pose[:2]) >= 1.5
    assert walkers[0].vest_rgba != walkers[1].vest_rgba


def test_a_person_waits_for_the_robot_and_walks_on_when_it_has_gone():
    w = P.Walker("p", ((5.0, 6.0), (5.0, 0.0)), speed=1.0)
    crowd, robot = P.Crowd([w]), (5.0, 3.0)
    keep = ROBOT_R + P.PERSON_RADIUS + P.YIELD_GAP_M
    for _ in range(60):
        crowd.step(0.1, robot, ROBOT_R)
        assert math.dist(crowd.poses[0][:2], robot) >= keep - 1e-9
    y = crowd.poses[0][1]
    assert crowd.waiting == [True] and y == pytest.approx(3.0 + keep, abs=0.1)
    touch = ROBOT_R + P.PERSON_RADIUS
    assert crowd.blocking(5.0, y - touch - 0.05, robot, ROBOT_R) is None         # the robot may come close ...
    assert crowd.blocking(5.0, y - touch + 0.05, robot, ROBOT_R) == "p"          # ... but not into the person
    assert crowd.blocking(5.0, y - touch + 0.05, (5.0, y - 0.1), ROBOT_R) is None   # moving away from it is allowed
    for _ in range(40):
        crowd.step(0.1, (8.0, 3.0), ROBOT_R)                                      # the robot has moved away
    assert crowd.poses[0][1] < 1.0 and crowd.waiting == [False]


def test_a_person_stands_at_the_end_of_its_route_then_walks_back():
    w = P.Walker("p", ((0.0, 0.0), (2.0, 0.0)), speed=1.0, dwell_s=1.0)
    crowd, far = P.Crowd([w]), (50.0, 50.0)
    xs = []
    for _ in range(50):
        crowd.step(0.1, far, ROBOT_R)
        xs.append(crowd.poses[0][0])
    assert xs[19] == pytest.approx(2.0) and xs[25] == pytest.approx(2.0)          # arrived after 2 s, stands 1 s
    assert xs[40] == pytest.approx(2.0 - 1.0 * (41 - 30) * 0.1, abs=0.11)        # and walks back
    assert crowd.poses[0][2] == pytest.approx(math.pi)                            # facing the way it walks


# ------------------------------------------------------------------ the simulated robot
os.environ.setdefault("MUJOCO_GL", "egl")
mujoco = pytest.importorskip("mujoco")

from sim import sensors as S  # noqa: E402
from sim.adapters import SimBase, sim_with  # noqa: E402
from sim.robot import OBSTACLE, PERSON, ROBOT_RADIUS, SimRobot  # noqa: E402
from ssp.interfaces import Watchdog  # noqa: E402

START = L.default_site().start_pose                     # (2.2, 1.6), facing +x
STANDING = P.Walker("standing", ((4.2, 1.6),))         # 2 m in front of the start, on open floor
CROSSING = P.Walker("crossing", ((2.2, 4.4), (2.2, 0.5)), speed=1.0,
                    vest_rgba=P.OUTFITS[1][0], helmet_rgba=P.OUTFITS[1][1])   # straight through the start


def test_robot_radius_in_these_tests_is_the_simulators():
    assert ROBOT_R == ROBOT_RADIUS


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    r = SimRobot(build_dir=tmp_path_factory.mktemp("sim_plain"), sensors=S.ideal(S.BAG))
    yield r
    r.close()


def _reset(robot):
    robot.set_pose(*START)
    robot.time = 0.0


SCRIPT = [(0.5, 0.0, 0.0)] * 8 + [None] * 7 + [(0.3, 0.2, 0.6)] * 10 + [(-0.6, 0.0, 0.0)] * 40 + [(0.0, -0.3, 0.0)] * 30


def test_without_disturbances_the_base_does_exactly_what_it_did_before(plain):
    """The old SimBase.step: watchdog command, then drive(vx, wz, dt, lateral=vy), or stand still."""
    def run(step):
        _reset(plain)
        out = []
        for c in SCRIPT:
            out.append((step(c), plain.pose.x, plain.pose.y, plain.pose.yaw, plain.time))
        return out

    def old(c, watchdog=Watchdog(clock=lambda: plain.time)):
        if c is not None:
            watchdog.set(*c)
        vx, vy, wz = watchdog.command()
        if vx == vy == wz == 0.0:
            plain.move_to(plain.pose.x, plain.pose.y, plain.pose.yaw, 0.1, check=False)
            return True
        return plain.drive(vx, wz, 0.1, lateral=vy)

    def new(base):
        return lambda c: (base.move(*c) if c is not None else None, base.step(0.1))[1]

    plain.collisions.clear()
    before = run(old)
    assert plain.collisions                                              # the script does run into something
    assert run(new(SimBase(plain))) == before
    assert run(new(SimBase(plain, disturb="none"))) == before


def test_the_base_moves_with_the_disturbed_command(plain):
    _reset(plain)
    base = SimBase(plain, disturb="delay")
    xs = []
    for _ in range(5):
        base.move(0.5, 0.0, 0.0)
        base.step(0.1)
        xs.append(plain.pose.x)
    assert xs[:2] == [START[0]] * 2 and xs[2] == pytest.approx(START[0] + 0.05)  # the first command acts at 0.2 s
    _reset(plain)
    base = SimBase(plain, disturb=D.parse("slow"))
    for _ in range(10):
        base.move(0.5, 0.0, 0.0)
        base.step(0.1)
    assert plain.pose.x == pytest.approx(START[0] + 0.4)                          # 0.8 x 0.5 m/s for 1 s


def test_people_are_hit_by_lidar_rays_and_seen_by_the_camera_where_the_layout_has_nothing(plain, tmp_path):
    r = SimRobot(build_dir=tmp_path, sensors=S.ideal(S.BAG), people=[STANDING])
    site = r.site
    floor_plan = nav.Grid(site, 0.0)
    assert not floor_plan.blocked[floor_plan.cell(4.2, 1.6)] and r.obstacle_at(4.2, 1.6) is None

    def on_person(robot):
        robot.set_pose(*START)
        scan = robot.lidar_scan()
        world = scan["xyz"].astype(float) @ scan["R_world_lidar"].T + scan["origin_world"]
        near = np.hypot(world[:, 0] - 4.2, world[:, 1] - 1.6) < P.PERSON_RADIUS + 0.03
        return int((near & (world[:, 2] > 0.05) & (world[:, 2] < P.PERSON_HEIGHT + 0.02)).sum())

    assert on_person(r) > 300 and on_person(plain) == 0
    m = r.model
    person_geoms = [g for g in range(m.ngeom) if m.geom(g).name.startswith("people/standing/")]
    seen = np.isin(r.segmentation(), person_geoms)
    assert seen.mean() > 0.02                                                     # the colour camera sees the person
    assert not (r.ladder_labels()[seen]).any()                                    # and does not take it for a ladder
    r.close()


def test_a_robot_driven_into_a_person_is_a_collision_counted_once_per_contact(tmp_path):
    r = SimRobot(build_dir=tmp_path, sensors=S.ideal(S.BAG), people=[STANDING])
    base = SimBase(r)
    for _ in range(40):                                                           # 4 s at 0.5 m/s: 2 m, the person is 2 m ahead
        base.move(0.5, 0.0, 0.0)
        base.step(0.1)
        assert math.dist((r.pose.x, r.pose.y), (4.2, 1.6)) >= ROBOT_RADIUS + P.PERSON_RADIUS - 1e-9
    assert r.collision_count == 1 and r.contact_steps > 10
    hit = r.collisions[0]
    assert (hit.kind, hit.what, hit.velocity, hit.command) == (PERSON, "standing", (0.5, 0.0, 0.0), None)
    for _ in range(5):
        base.move(-0.5, 0.0, 0.0)
        base.step(0.1)
    for _ in range(10):
        base.move(0.5, 0.0, 0.0)
        base.step(0.1)
    assert r.collision_count == 2 and r.collision_summary()["person"] == 2
    r.close()


def test_a_person_does_not_walk_through_a_standing_robot_and_that_is_no_collision(tmp_path):
    r = SimRobot(build_dir=tmp_path, sensors=S.ideal(S.BAG), people=[CROSSING])
    base = SimBase(r)
    keep = ROBOT_RADIUS + P.PERSON_RADIUS + P.YIELD_GAP_M
    for _ in range(80):                                                           # the robot stands for 8 s
        base.stop()
        base.step(0.1)
        _, x, y, _ = r.people_poses()[0]
        assert math.dist((x, y), START[:2]) >= keep - 1e-9
    assert r.crowd.waiting == [True] and r.collision_count == 0 and r.contact_steps == 0
    r.set_pose(5.5, 4.2, 0.0)                                                     # the robot goes elsewhere ...
    for _ in range(30):
        base.step(0.1)
    assert r.people_poses()[0][2] < START[1]                                      # ... and the person walks on, past the start
    assert r.collision_count == 0
    r.close()


def _drive(base, v, steps):
    for _ in range(steps):
        base.move(v, 0.0, 0.0)
        base.step(0.1)


def test_a_move_refused_by_a_wall_is_one_collision_until_the_robot_backs_off(plain):
    plain.set_pose(2.2, 4.2, 0.0)                                                 # nothing between here and the west wall
    plain.time = 0.0
    plain.collisions.clear()
    base = SimBase(plain)
    _drive(base, -0.5, 60)                                                        # backwards into the wall, and on pushing
    assert [(c.kind, c.what, c.command) for c in plain.collisions] == [(OBSTACLE, "hall_west", None)]
    assert plain.pose.x == pytest.approx(ROBOT_RADIUS, abs=0.05)
    _drive(base, 0.5, 3)                                                          # back off ...
    _drive(base, -0.5, 5)                                                         # ... and in again
    assert len(plain.collisions) == 2
    disturbed = SimBase(plain, disturb="fast")
    _drive(disturbed, -0.5, 1)                                                    # still in contact: no new collision
    assert len(plain.collisions) == 2
    _drive(disturbed, 0.5, 3)
    _drive(disturbed, -0.5, 5)
    last = plain.collisions[-1]
    assert len(plain.collisions) == 3 and last.velocity == pytest.approx((-0.6, 0.0, 0.0))
    assert last.command == (-0.5, 0.0, 0.0)                                       # what the stack asked for, beside what happened


def test_a_site_without_people_is_unchanged(tmp_path):
    """No people: no extra bodies, and the people never draw from the robot's random numbers, so
    scans (with noise and dropout) come out the same once the people are out of sight."""
    r0 = SimRobot(build_dir=tmp_path / "none", sensors=S.BAG, seed=5)
    r2, base = sim_with("people", disturb_seed=1, build_dir=tmp_path / "two", sensors=S.BAG, seed=5)
    assert r0.model.nmocap == 0 and len(r0.crowd) == 0 and r2.model.nmocap == 2 and base.disturb.people == 2
    assert r2.model.ngeom - r0.model.ngeom == 2 * len(P.model_parts(STANDING))
    assert r0.rng.bit_generator.state == r2.rng.bit_generator.state
    r2.data.mocap_pos[:, 2] = -50.0                                               # below the floor
    for r in (r0, r2):
        r.set_pose(*START)
    s0, s2 = r0.lidar_scan(), r2.lidar_scan()
    assert np.array_equal(s0["xyz"], s2["xyz"]) and r0.rng.bit_generator.state == r2.rng.bit_generator.state
    r0.close()
    r2.close()
