# SPDX-License-Identifier: MPL-2.0
"""Curve-authored scalp locks in eye-relative VRoid coordinates."""
import numpy as np

from .face_shape import face_layout
from .schemas import ManifestError
from .scalp_sections import SECTIONS


def validate(locks, style):
    if not isinstance(style, dict) or not {"color", "highlight"} <= style.keys():
        raise ManifestError("hair_locks requires scalp_style color and highlight")
    if not isinstance(locks, list) or not 1 <= len(locks) <= 64:
        raise ManifestError("hair_locks expects 1 to 64 curves")
    limits = dict(stiffness=(0, 10), drag=(0, 1), hit_radius=(0, .05), radius=(.01, .8), depth=(.01, .5), twist=(-180, 180),
                  tilt=(-180, 180), taper=(.1, 1))
    for lock in locks:
        if (not isinstance(lock, dict) or lock.get("section") not in SECTIONS
                or set(lock) - {"section", "points", "mirror", "motion", "collision"} - limits.keys()
                or lock.get("motion", "inherit") not in ("fixed", "inherit", "spring")
                or not isinstance(lock.get("collision", True), bool)
                or (lock.get("motion") != "spring" and
                    any(k in lock for k in ("collision", "drag", "stiffness", "hit_radius")))
                or not isinstance(lock.get("mirror", False), bool)):
            raise ManifestError("invalid hair_locks section or fields")
        for key, (low, high) in limits.items():
            if key in lock and (type(lock[key]) not in (float, int)
                                or not low <= lock[key] <= high):
                raise ManifestError(f"hair_locks {key} outside [{low}, {high}]")
        pts = lock.get("points")
        if (not isinstance(pts, list) or not 3 <= len(pts) <= 16
                or any(not isinstance(p, list) or len(p) != 3 or any(
                    type(x) not in (int, float) or not -15 <= x <= 15 for x in p)
                       for p in pts)
                or np.any(np.linalg.norm(np.diff(np.asarray(pts, float), axis=0), axis=1) < .01)):
            raise ManifestError("hair_locks requires 3–16 distinct consecutive XYZ points")


def unit(v):
    size = np.linalg.norm(v, axis=-1, keepdims=True)
    if np.any(size < 1e-8):
        raise ManifestError("hair_locks degenerate curve or tilt")
    return v / size


def sweep(lock, tile, sign):
    """Open elliptical rings along a Catmull-Rom spline with a rear UV seam."""
    points = np.asarray(lock["points"], float) * [sign, 1, 1]
    n = len(points) - 1
    padded = np.pad(points, ((1, 1), (0, 0)), mode="edge")
    s = np.linspace(0, n, 5*n+1)
    i = np.minimum(s.astype(int), n-1)
    u = (s-i)[:, None]
    a, b, c, d = (padded[i+j] for j in range(4))
    path = b + .5*u*((c-a) + u*((2*a-5*b+4*c-d) + u*(3*(b-c)+d-a)))
    tangent = unit(np.gradient(path, axis=0))
    t = s/n
    # Transport the cross section along bends before applying authored roll.
    angle = np.radians(sign*lock.get("tilt", 0))
    frame = [unit(np.cross(tangent[0], [np.sin(angle), 0, -np.cos(angle)]))]
    for axis in tangent[1:]:
        frame.append(unit(frame[-1] - axis*np.dot(axis, frame[-1])))
    roll = np.radians(sign*t[:, None]*lock.get("twist", 0))
    across = np.cos(roll)*frame + np.sin(roll)*np.cross(tangent, frame)
    inward = np.cross(tangent, across)
    r, h = lock.get("radius", .23), lock.get("depth", .09)
    scale = (.65+.35*np.minimum(t*4, 1)) * (1-.98*np.maximum(
        0, 1-(1-t)/lock.get("taper", .4))**1.5)
    v = np.linspace(0, 1, 9)
    theta = 2*np.pi*v + np.pi/2
    x = across[:, None] * np.cos(theta)[:, None]
    z = inward[:, None] * np.sin(theta)[:, None]
    pos = path[:, None] + scale[:, None, None]*(r*x+h*z)
    normal = unit(x/r+z/h)
    # Offset the sheen along neighboring locks without changing atlas tiles.
    paint_t = t + .045*np.sin(tile*2.4)*np.sin(np.pi*t)
    uv = (.03+.94*np.stack(np.meshgrid(v, paint_t), -1)+[tile%8, tile//8%8])/8
    ids = (9*np.arange(len(t)-1)[:, None]+np.arange(8)).reshape(-1, 1)
    return path, pos, normal, uv, ids+[0, 1, 9, 1, 10, 9]


def bind(path, pos, joints, weights):
    # Stay on a single donor chain. Smooth over height so a curl crossing
    # another strand never switches rigs midway down its length.
    delta = (path[:, None, 1]-pos[:, 1]) ** 2
    kernel = np.exp((delta.min(1, keepdims=True)-delta)/.065)
    influence = weights[None] * kernel[..., None]
    sums = np.zeros((len(path), int(joints.max())+1))
    np.add.at(sums, (np.arange(len(path))[:, None, None], joints[None]), influence)
    top = np.argsort(-sums)[:, :4]
    w = np.take_along_axis(sums, top, axis=1)
    if np.any(w.sum(1) <= 0):
        raise ManifestError("hair_locks requires weighted donor vertices")
    pad = ((0, 0), (0, 4-top.shape[1]))
    return np.pad(top, pad).astype(np.uint16), np.pad(w/w.sum(1, keepdims=True), pad)


def rig_lock(app, skin, head, path, lock, tile, matrices):
    """Add head-local VRM 0 joints. Keep the upper part fixed to the skull."""
    doc = app.doc
    slot = skin["joints"].index(head)
    j = np.zeros((len(path), 4), np.uint16)
    w = np.zeros_like(j, dtype=float)
    j[:, 0], w[:, 0] = slot, 1
    if lock["motion"] == "fixed":
        return j, w
    if "VRM" not in doc.get("extensions", {}):
        raise ManifestError("hair_locks spring requires VRM 0")
    from .part_swap import _head_collider_groups
    sa = doc["extensions"]["VRM"].setdefault("secondaryAnimation", {})
    groups = _head_collider_groups(doc, 0, {head}) if lock.get("collision", True) else []
    root = len(doc["nodes"])
    parent = head
    previous = np.zeros(3)
    inverse = matrices[slot].reshape(4, 4).T
    stations = np.linspace(round((len(path)-1)*.38), len(path)-1, 4).astype(int)
    slots = [slot]
    for row in stations:
        local = (inverse @ np.r_[path[row], 1])[:3]
        node = len(doc["nodes"])
        doc["nodes"][parent].setdefault("children", []).append(node)
        doc["nodes"].append(dict(name=f"Lock_{tile}_{row}", translation=(local-previous).tolist()))
        slots.append(len(skin["joints"]))
        skin["joints"].append(node)
        bind_matrix = inverse.copy()
        bind_matrix[:3, 3] -= local
        matrices.append(bind_matrix.T.flatten())
        parent, previous = node, local
    sa.setdefault("boneGroups", []).append(dict(
        comment=f"Lock_{tile}", bones=[root], stiffiness=lock.get("stiffness", 2.5),
        gravityPower=0, gravityDir=dict(x=0, y=-1, z=0), center=-1,
        dragForce=lock.get("drag", .65), hitRadius=lock.get("hit_radius", .006),
        colliderGroups=groups))
    for k, (start, end) in enumerate(zip(stations, stations[1:])):
        t = np.linspace(0, 1, end-start+1)
        j[start:end+1, :2] = slots[k:k+2]
        w[start:end+1, :2] = np.stack([1-t, t], axis=1)
    return j, w


def graft(app, locks, style):
    validate(locks, style)
    g = app.gltf()
    parts, _, roles = face_layout(g)
    eye = g.read_accessor(parts[0]["attributes"]["POSITION"])[roles["EyeWhite"]]
    mid, half = (eye.min(0)+eye.max(0))/2, np.ptp(eye[:, 0])/2
    mats = g.doc["materials"]
    for mesh in g.doc["meshes"]:
        donors = [p for p in mesh["primitives"] if "material" in p and
                  mats[p["material"]].get("name", "").endswith("_locks")
                  and "JOINTS_0" in p["attributes"] and not p.get("targets")]
        if donors:
            break
    else:
        raise ManifestError("hair_locks requires retained painted skinned scalp strands")

    guides = []
    for p in donors:
        attrs = p["attributes"]
        ids = np.unique(g.read_accessor(p["indices"])) if "indices" in p else slice(None)
        pos, joints, weights = (g.read_accessor(attrs[k])[ids]
                               for k in ("POSITION", "JOINTS_0", "WEIGHTS_0"))
        base = (pos-mid)/half
        tip = base[base[:, 1] <= np.percentile(base[:, 1], 10)].mean(0)
        guides.append((tip, base, joints, weights))
    matrices = None
    if any(lock.get("motion", "inherit") != "inherit" for lock in locks):
        from .vrm_parser import parse_vrm
        head = parse_vrm(g)["humanoid"]["head"]
        index = next(i for i, item in enumerate(g.doc["meshes"]) if item is mesh)
        skins = {n["skin"] for n in g.doc["nodes"] if n.get("mesh") == index and "skin" in n}
        if len(skins) != 1:
            raise ManifestError("hair_locks requires one scalp skin")
        skin = g.doc["skins"][skins.pop()]
        if head not in skin["joints"] or "inverseBindMatrices" not in skin:
            raise ManifestError("hair_locks requires head bind matrix")
        matrices = list(g.read_accessor(skin["inverseBindMatrices"]))
        original_count = len(matrices)
    report = {}
    tile = 17
    for lock in locks:
        section = lock["section"]
        for sign in ([1, -1] if lock.get("mirror") else [1]):
            path, pos, normals, uv, indices = sweep(lock, tile, sign)
            _, base, joints, weights = min(guides, key=lambda g: np.linalg.norm(g[0]-path[-1]))
            if lock.get("motion", "inherit") == "inherit":
                j, w = bind(path, base, joints, weights)
            else:
                j, w = rig_lock(app, skin, head, mid+half*path, lock, tile, matrices)
            attrs = {"POSITION": app.accessor(mid+half*pos.reshape(-1, 3), bounds=True),
                     "NORMAL": app.accessor(normals.reshape(-1, 3)),
                     "TEXCOORD_0": app.accessor(uv.reshape(-1, 2)),
                     "JOINTS_0": app.accessor(j.repeat(9, axis=0)),
                     "WEIGHTS_0": app.accessor(w.repeat(9, axis=0))}
            mesh["primitives"].append(dict(attributes=attrs, material=donors[0]["material"],
                indices=app.accessor(indices.ravel().astype(np.uint16), target=34963),
                extras={"lumina_lock": section}))
            report[section] = report.get(section, 0)+1
            tile += 1
    if matrices is not None and len(matrices) > original_count:
        skin["inverseBindMatrices"] = app.accessor(np.array(matrices), None, type_override="MAT4")
    return report
