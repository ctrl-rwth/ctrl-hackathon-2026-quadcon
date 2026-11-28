#!/usr/bin/env python3
"""Export Oguz's MuJoCo site and run its local browser teleoperation bridge."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
import threading
import time
from contextlib import ExitStack
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import mujoco  # noqa: E402
import numpy as np  # noqa: E402

from sim import scene  # noqa: E402
from sim.generate import get_site  # noqa: E402
from sim.robot import SimRobot  # noqa: E402
from sim.tour import patrol  # noqa: E402

PUBLIC = ROOT / "leitstand/frontend/public/mujoco"
MAPS = {"default": "Halle und Nebenräume", "s1": "Halle mit Leiterschäden"}
TICK = .05
LEASE = .35


def site_key(site):
    return hashlib.sha256(json.dumps(asdict(site), default=str, sort_keys=True).encode()).hexdigest()[:16]


def vec(values):
    return [round(float(value), 6) for value in values]


def quat(matrix):
    result = np.zeros(4)
    mujoco.mju_mat2Quat(result, np.ascontiguousarray(matrix).reshape(9))
    return vec(result[[1, 2, 3, 0]])


class Workshop:
    def __init__(self, robot):
        self.robot = robot
        self.key = site_key(robot.site)
        self.joints = {robot.model.joint(i).name.removeprefix(scene.ROBOT_PREFIX)
                       .removesuffix("_joint"): int(robot.model.jnt_qposadr[i])
                       for i in range(robot.model.njnt)
                       if robot.model.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE}

    def pose(self):
        robot = self.robot
        return {
            "t": round(robot.time, 3),
            "position": vec(robot.data.xpos[robot.base_id]),
            "rotation": vec(robot.data.xquat[robot.base_id][[1, 2, 3, 0]]),
            "yaw": round(robot.pose.yaw, 6),
            "joints": {name: round(float(robot.data.qpos[index]), 5) for name, index in self.joints.items()},
        }


def geometry(robot, index, position, matrix):
    m = robot.model
    name = m.geom(index).name
    mid = int(m.geom_matid[index])
    material = m.material(mid).name if mid >= 0 else "robot"
    texture = next((m.texture(int(t)).name for t in np.atleast_1d(m.mat_texid[mid]) if t >= 0), None) if mid >= 0 else None
    return {
        "name": name, "kind": mujoco.mjtGeom(int(m.geom_type[index])).name.removeprefix("mjGEOM_").lower(),
        "size": vec(m.geom_size[index]), "position": vec(position), "rotation": quat(matrix),
        "color": vec(m.mat_rgba[mid] if mid >= 0 else m.geom_rgba[index]), "material": material, "texture": texture,
    }


def export(workshop, directory):
    robot = workshop.robot
    model, data = robot.model, robot.data
    box_kinds = {b.name: b.kind for b in robot.site.boxes}
    site_geoms, accessories = [], []
    tops = {}
    base_pos = data.xpos[robot.base_id].copy()
    base_rotation = data.xmat[robot.base_id].reshape(3, 3)
    for i in range(model.ngeom):
        pos, rot = data.geom_xpos[i], data.geom_xmat[i].reshape(3, 3)
        name = model.geom(i).name
        if model.geom_group[i] == 0:
            record = geometry(robot, i, pos, rot)
            record["wall"] = box_kinds.get(name) in ("wall", "partition")
            site_geoms.append(record)
            tops[name] = pos[2] + np.abs(rot[2]) @ model.geom_size[i]
        elif model.geom_group[i] == 1 and (model.geom_bodyid[i] == robot.head_id or name.endswith("payload_box")):
            accessories.append(geometry(robot, i, base_rotation.T @ (pos - base_pos), base_rotation.T @ rot))

    textures = directory / "textures"
    textures.mkdir(parents=True, exist_ok=True)
    texture_files = {}
    xml = ElementTree.parse(robot.info["build_dir"] / "site.xml")
    for element in xml.findall("./asset/texture"):
        if "file" in element.attrib:
            name, path = element.attrib["name"], Path(element.attrib["file"])
            shutil.copyfile(path, textures / path.name)
            texture_files[name] = "/" + (textures / path.name).relative_to(PUBLIC.parent).as_posix()

    ladders = robot.site.ground_truth()
    for ladder in ladders:
        prefix = ladder["ladder_id"] + "/"
        # The highest geometric extent locates the locator above this exact ladder.
        ladder["label_point"] = [
            *ladder["position_map"], round(max(top for name, top in tops.items() if name.startswith(prefix)) + .12, 3),
        ]
    manifest = {
        "siteKey": workshop.key, "bounds": list(robot.site.bounds), "geoms": site_geoms, "ladders": ladders,
        "footprints": robot.site.footprints(), "accessories": accessories, "start": workshop.pose(), "textures": texture_files,
    }
    (directory / "site.json").write_text(json.dumps(manifest, separators=(",", ":")) + "\n")
    trace = [workshop.pose()]
    def sample(note):
        if note or robot.time - trace[-1]["t"] >= .19:
            trace.append(workshop.pose())
    visits = patrol(robot, sample)
    trace.append(workshop.pose())
    (directory / "tour.json").write_text(json.dumps(trace, separators=(",", ":")) + "\n")
    reached = sum(v["reached"] for v in visits)
    print(f"{len(site_geoms)} geoms, {len(ladders)} ladders, {reached} visits, {len(trace)} replay samples")
    return reached


class LocalDriver:
    def __init__(self, workshop):
        self.workshop = workshop
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.ready.set()
        self.motion = (0.0, 0.0, 0.0)
        self.client = ""
        self.until = 0.0
        self.state = workshop.pose()

    def update(self, client, motion):
        with self.lock:
            now = time.monotonic()
            if self.client and self.client != client and now < self.until:
                return False
            self.client = client if any(motion) else ""
            self.motion = motion
            self.until = now + LEASE if self.client else now
            return True

    def run(self):
        while self.ready.is_set():
            begin = time.monotonic()
            with self.lock:
                motion = self.motion if begin < self.until else (0, 0, 0)
            v, turn, lateral = motion
            self.workshop.robot.drive(v, turn, TICK, lateral)
            snapshot = self.workshop.pose()
            with self.lock:
                self.state = snapshot
            time.sleep(max(0, TICK - (time.monotonic() - begin)))


def serve(workshops, port, requested_origins):
    config = json.loads((ROOT / "config" / "mujoco_web.json").read_text(encoding="utf-8"))
    bind_host = config["bind_host"]
    hosts = [bind_host, *config["host_aliases"]]
    origins = set(requested_origins) or {f"http://{host}:{frontend_port}"
                                         for host in hosts for frontend_port in config["frontend_ports"]}
    drivers = {name: LocalDriver(workshop) for name, workshop in workshops.items()}
    accepted_hosts = {f"{host}:{port}" for host in hosts}

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, value=None):
            data = b"" if value is None else json.dumps(value, separators=(",", ":")).encode()
            self.send_response(status)
            origin = self.headers.get("Origin")
            if origin in origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if data:
                self.wfile.write(data)

        def allowed(self, require_origin=False):
            origin = self.headers.get("Origin")
            if self.headers.get("Host") not in accepted_hosts or (
                    (require_origin or origin is not None) and origin not in origins):
                self.reply(403, {"error": "Lokaler Simulator"})
                return False
            return True

        def do_OPTIONS(self):
            if not self.allowed(require_origin=True):
                return
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
            self.end_headers()

        def do_GET(self):
            if self.allowed():
                url = urlsplit(self.path)
                name = parse_qs(url.query).get("site", ["default"])[0]
                driver = drivers.get(name)
                if url.path != "/state" or driver is None:
                    self.reply(404)
                    return
                with driver.lock:
                    snapshot = driver.state
                self.reply(200, {"siteKey": driver.workshop.key, "pose": snapshot, "simulated": True})

        def do_POST(self):
            if not self.allowed(require_origin=True):
                return
            if self.path != "/drive":
                self.reply(404)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 1 <= size <= 512 or self.headers.get_content_type() != "application/json":
                    raise ValueError("invalid request")
                self.connection.settimeout(1.0)
                body = json.loads(self.rfile.read(size))
                name = body.get("site", "default")
                if not isinstance(name, str) or name not in drivers:
                    self.reply(404)
                    return
                client = body["client"]
                if not isinstance(client, str) or not 8 <= len(client) <= 64:
                    raise ValueError("invalid client")
                values = [body[key] for key in ("v", "turn", "lateral")]
                if not all(type(value) in (int, float) and math.isfinite(value) for value in values):
                    raise ValueError("invalid velocity")
            except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError):
                self.reply(400, {"error": "Ungültiger Steuerbefehl"})
                return
            motion = tuple(max(-limit, min(limit, value)) for value, limit in zip(values, (1, 1.2, .5)))
            if not drivers[name].update(client, motion):
                self.reply(409, {"error": "B2 wird bereits in einem anderen Tab gesteuert"})
            else:
                self.reply(204)

        def log_message(self, _format, *_args):
            return

    server = ThreadingHTTPServer((bind_host, port), Handler)
    workers = [threading.Thread(target=driver.run, daemon=True) for driver in drivers.values()]
    for worker in workers:
        worker.start()
    print(f"MuJoCo ({', '.join(drivers)}) · http://{bind_host}:{port} · {', '.join(sorted(origins))}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for driver in drivers.values():
            driver.ready.clear()
        for worker in workers:
            worker.join()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("export", "serve"))
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--origin", action="append", default=[])
    args = parser.parse_args()
    with TemporaryDirectory(prefix="mujoco-leitstand-") as directory, ExitStack() as cleanup:
        if not scene.B2_XML.is_file():
            parser.error("Unitree-B2-Modell fehlt. Zuerst tools/fetch_b2_model.sh ausführen.")
        cards, workshops = [], {}
        for name, label in MAPS.items():
            site = None if name == "default" else get_site(name)
            robot = SimRobot(site=site, build_dir=Path(directory) / name)
            cleanup.callback(robot.close)
            workshop = Workshop(robot)
            if args.mode == "serve":
                workshops[name] = workshop
                continue
            target = PUBLIC if name == "default" else PUBLIC / name
            reached = export(workshop, target)
            base = "/" + target.relative_to(PUBLIC.parent).as_posix()
            cards.append({"id": name, "name": label, "sceneUrl": f"{base}/site.json", "replayUrl": f"{base}/tour.json",
                          "replayVisits": reached})
        if args.mode == "export":
            (PUBLIC / "maps.json").write_text(json.dumps(cards, ensure_ascii=False, indent=2) + "\n")
        else:
            serve(workshops, args.port, args.origin)


if __name__ == "__main__":
    main()
