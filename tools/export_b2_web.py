#!/usr/bin/env python3
"""Convert the official Unitree B2 MuJoCo visual meshes to a browser-sized GLB.

Run tools/fetch_b2_model.sh first. Requires mujoco, numpy and fast-simplification.
"""
import json
import struct
from pathlib import Path

import fast_simplification
import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "sim/assets/b2/b2.xml"
DESTINATION = ROOT / "leitstand/frontend/public/models/unitree-b2.glb"


def quaternion(wxyz):
    return [float(value) for value in wxyz[[1, 2, 3, 0]]]


def export():
    model = mujoco.MjModel.from_xml_path(str(SOURCE))
    data = mujoco.MjData(model)
    data.qpos[:7] = [0, 0, 0, 1, 0, 0, 0]
    for i in range(1, model.njnt):
        name = model.joint(i).name
        data.qpos[model.jnt_qposadr[i]] = -1.3 if "_calf_" in name else .67 if "_thigh_" in name else 0
    mujoco.mj_kinematics(model, data)
    floor = min(data.geom_xpos[i, 2] - model.geom_size[i, 0] for i in range(model.ngeom)
                if model.geom_type[i] == mujoco.mjtGeom.mjGEOM_SPHERE
                and model.body(model.geom_bodyid[i]).name.endswith("_calf"))

    binary = bytearray()
    gltf = {
        "asset": {"version": "2.0", "copyright": "Unitree Robotics (BSD-3-Clause)"},
        "scene": 0, "scenes": [{"nodes": [0]}], "buffers": [{}],
        "nodes": [{"name": "Unitree B2", "rotation": [-.7071067811865476, 0, 0, .7071067811865476], "children": [1]}],
        "meshes": [], "materials": [], "bufferViews": [], "accessors": [],
    }

    def accessor(values, component, shape, target, bounds=False):
        view = len(gltf["bufferViews"])
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binary), "byteLength": values.nbytes, "target": target})
        binary.extend(values.tobytes())
        record = {"bufferView": view, "componentType": component, "count": len(values), "type": shape}
        if bounds:
            record.update(min=values.min(axis=0).tolist(), max=values.max(axis=0).tolist())
        gltf["accessors"].append(record)
        return len(gltf["accessors"]) - 1

    for i in range(1, model.nbody):
        pos = [0, 0, float(-floor)] if i == 1 else model.body_pos[i].tolist()
        gltf["nodes"].append({"name": model.body(i).name, "translation": pos, "rotation": quaternion(model.body_quat[i]), "children": []})
        if model.body_parentid[i] > 0:
            gltf["nodes"][model.body_parentid[i]]["children"].append(i)

    materials = {}
    for i in range(model.ngeom):
        if model.geom_group[i] != 1 or model.geom_type[i] != mujoco.mjtGeom.mjGEOM_MESH:
            continue
        mesh_id = model.geom_dataid[i]
        name = model.mesh(mesh_id).name
        start = model.mesh_vertadr[mesh_id]
        vertices = model.mesh_vert[start:start + model.mesh_vertnum[mesh_id]]
        start = model.mesh_faceadr[mesh_id]
        faces = model.mesh_face[start:start + model.mesh_facenum[mesh_id]]
        budget = 36000 if name == "base_link" else (4500 if "logo" in name else 2400)
        if len(faces) > budget:
            vertices, faces = fast_simplification.simplify(
                np.ascontiguousarray(vertices, dtype=np.float64), np.ascontiguousarray(faces), target_count=budget,
            )
        normals = np.zeros_like(vertices)
        a, b, c = vertices[faces].transpose(1, 0, 2)
        face_normals = np.cross(b - a, c - a)
        for corner in faces.T:
            np.add.at(normals, corner, face_normals)
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-8)

        color = tuple(round(float(value), 3) for value in model.geom_rgba[i])
        if color not in materials:
            materials[color] = len(gltf["materials"])
            gltf["materials"].append({"pbrMetallicRoughness": {"baseColorFactor": color, "metallicFactor": .22, "roughnessFactor": .46}})
        gltf["meshes"].append({"name": name, "primitives": [{
            "attributes": {
                "POSITION": accessor(np.asarray(vertices, dtype="<f4"), 5126, "VEC3", 34962, bounds=True),
                "NORMAL": accessor(np.asarray(normals, dtype="<f4"), 5126, "VEC3", 34962),
            },
            "indices": accessor(np.asarray(faces, dtype="<u4").ravel(), 5125, "SCALAR", 34963),
            "material": materials[color],
        }]})
        gltf["nodes"][model.geom_bodyid[i]]["children"].append(len(gltf["nodes"]))
        gltf["nodes"].append({
            "name": name + "_surface", "mesh": len(gltf["meshes"]) - 1,
            "translation": model.geom_pos[i].tolist(), "rotation": quaternion(model.geom_quat[i]),
        })

    gltf["buffers"][0]["byteLength"] = len(binary)
    encoded = json.dumps(gltf, separators=(",", ":")).encode()
    encoded += b" " * (-len(encoded) % 4)
    with DESTINATION.open("wb") as handle:
        handle.write(struct.pack("<4sII", b"glTF", 2, 28 + len(encoded) + len(binary)))
        handle.write(struct.pack("<I4s", len(encoded), b"JSON") + encoded)
        handle.write(struct.pack("<I4s", len(binary), b"BIN\x00") + binary)
    DESTINATION.with_name("UNITREE-LICENSE.txt").write_bytes(SOURCE.with_name("LICENSE").read_bytes())


if __name__ == "__main__":
    export()
