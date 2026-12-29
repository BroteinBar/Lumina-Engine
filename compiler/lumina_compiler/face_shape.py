# SPDX-License-Identifier: MPL-2.0
"""Offline facial geometry and expression edits for VRoid faces with shared vertex streams."""

import numpy as np

from .schemas import ManifestError


def face_layout(g):
    matches = []
    for mesh in g.doc.get("meshes", []):
        parts = mesh["primitives"]
        if not parts:
            continue
        names = mesh.get("extras", {}).get("targetNames") or parts[0].get("extras", {}).get("targetNames", [])
        slots = {
            key: i
            for i, name in enumerate(names)
            for key in ("EYE_Close", "EYE_Close_L", "EYE_Close_R")
            if name.endswith(key)
        }
        if len(slots) == 3:
            matches.append((parts, slots))
    if len(matches) != 1:
        raise ManifestError("face_shape requires one VRoid face with named full and unilateral blinks")
    parts, slots = matches[0]
    first = parts[0]
    if max(slots.values()) >= len(first.get("targets", [])) or any(
        "POSITION" not in target for target in first["targets"]
    ):
        raise ManifestError("face_shape requires position deltas for named expression targets")
    roles = {}
    for p in parts:
        if p.get("extras", {}).get("lumina_facial_hair"):
            continue
        if (
            any(
                key not in p["attributes"] or p["attributes"][key] != first["attributes"].get(key)
                for key in ("POSITION", "NORMAL", "TEXCOORD_0")
            )
            or "material" not in p
            or p.get("targets") != first.get("targets")
            or "indices" not in p
        ):
            raise ManifestError("face_shape requires shared VRoid face streams and indexed surfaces")
        name = g.doc["materials"][p["material"]].get("name", "")
        for key in (
            "FaceBrow",
            "EyeWhite",
            "FaceEyelash",
            "FaceEyeline",
            "Face_00_SKIN",
            "EyeIris",
            "FaceMouth",
        ):
            if key in name:
                roles.setdefault(key, []).extend(g.read_accessor(p["indices"]))
    if len(roles) != 7:
        raise ManifestError(
            "face_shape requires VRoid brows, whites, lashes, liner, face skin, mouth and irises"
        )
    for p in parts:
        for key in ("EyeHighlight", "EyeExtra"):
            if key in g.doc["materials"][p["material"]].get("name", ""):
                roles.setdefault(key, []).extend(g.read_accessor(p["indices"]))
    return parts, slots, {k: np.unique(v) for k, v in roles.items()}


def rest_shape(g, controls):
    parts, slots, roles = face_layout(g)
    first = parts[0]
    base = g.read_accessor(first["attributes"]["POSITION"])
    targets = first["targets"]
    blink = g.read_accessor(targets[slots["EYE_Close"]]["POSITION"])
    white = base[roles["EyeWhite"]]
    mid = (white[:, 0].max() + white[:, 0].min()) / 2
    x = np.abs(base[:, 0] - mid)
    inner, outer = x[roles["EyeWhite"]].min(), x[roles["EyeWhite"]].max()
    width = outer - inner
    if width <= 0 or blink[:, 1].min() >= 0:
        raise ManifestError("face_shape requires upright, Y-up eye geometry")
    t = (x - inner) / width
    y = (base[:, 1] - white[:, 1].mean()) / width
    # Feather the corner lift into adjacent skin, leaving the iris and brow fixed.
    band = np.clip(2 - np.abs(t - 0.5) * 2, 0, 1) * np.clip(2 - abs(y) * 2, 0, 1)
    front = np.clip(1 + (white[:, 2].max() - base[:, 2]) / width * 3, 0, 1)
    rim = np.concatenate([roles[k] for k in ("EyeWhite", "FaceEyelash", "FaceEyeline", "Face_00_SKIN")])
    shift = np.zeros_like(base)
    shift[rim] = -controls.get("lid_opening", 0) * blink[rim]
    lift = width * controls.get("outer_corner", 0) * np.clip(t, 0, 1) * band * front
    arc = np.clip(4 * t * (1 - t), 0, 1)
    upper = np.clip(-blink[:, 1] / (0.35 * width), 0, 1)
    lift += (
        width
        * band
        * front
        * (
            controls.get("inner_corner", 0) * np.clip(1 - t, 0, 1)
            + arc
            * (
                controls.get("upper_lid_curve", 0) * upper
                + controls.get("lower_lid_curve", 0) * (1 - upper) * np.clip(0.5 - y * 3, 0, 1)
            )
        )
    )
    shift[rim, 1] += lift[rim]
    brow = roles["FaceBrow"]
    brow_y = width * controls.get("inner_brow", 0) * np.clip(1 - t[brow], 0, 1)
    # Both eyes return to their authored seal. The brow retains its new rest offset.
    warp = _field(g, parts, roles, base, mid, width, inner, controls)
    shaped = warp(base + shift)
    shaped[brow, 1] += brow_y
    return shaped, warp, shift, brow_y, mid, width


def apply_face_shape(app, controls):
    g = app.gltf()
    parts, slots, roles = face_layout(g)
    first = parts[0]
    base = g.read_accessor(first["attributes"]["POSITION"])
    targets = first["targets"]
    brow = roles["FaceBrow"]
    shaped, warp, shift, brow_y, mid, width = rest_shape(g, controls)
    _move_pivots(app, g, mid, width * controls.get("eye_spacing", 0), width * controls.get("eye_height", 0))
    pos = app.accessor(shaped, bounds=True)
    triangles = np.concatenate([g.read_accessor(p["indices"]) for p in parts]).reshape(-1, 3)
    normals = g.read_accessor(first["attributes"]["NORMAL"])

    def geometric(v):
        a, b, c = v[triangles].transpose(1, 0, 2)
        area = np.cross(b - a, c - a)
        total = np.zeros_like(v)
        for column in triangles.T:
            np.add.at(total, column, area)
        return unit(total)

    def unit(n):
        return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)

    def transfer(v, w, original):
        return unit(original + (geometric(w) - geometric(v)))

    new_normals = transfer(base, shaped, normals)
    normal_id = app.accessor(new_normals)
    corrected = []
    wink_shifts = {}
    wink_slots = [slots["EYE_Close_L"], slots["EYE_Close_R"]]
    # Nonlinear warps of two overlapping winks need not sum to the warped
    # closed pose. Assign the small residual to the active side at each vertex.
    for slot in wink_slots:
        d = g.read_accessor(targets[slot]["POSITION"])
        side = base[np.argmax(np.abs(d[:, 1])), 0] > mid
        offset = shift.copy()
        offset[(base[:, 0] > mid) == side] = 0
        wink_shifts[slot] = warp(base + d + offset) - warp(base + shift)
    full = g.read_accessor(targets[slots["EYE_Close"]]["POSITION"])
    residual = warp(base + full) - warp(base + shift) - sum(wink_shifts.values())
    residual[np.abs(residual) < 5e-7] = 0
    for slot, target in enumerate(targets):
        d = g.read_accessor(target["POSITION"])
        offset = shift.copy()
        if slot == slots["EYE_Close"]:
            offset.fill(0)
        elif slot in slots.values():
            side = base[np.argmax(np.abs(d[:, 1])), 0] > mid
            offset[(base[:, 0] > mid) == side] = 0
        endpoint = warp(base + d + offset)
        endpoint[brow, 1] += brow_y
        new = dict(target)
        delta = endpoint - shaped
        unchanged = np.all(np.abs(endpoint - (shaped + d)) <= 1.3e-7, axis=1)
        delta[unchanged] = d[unchanged]
        delta[np.all(d == 0, axis=1) & np.all(shift == offset, axis=1)] = 0
        if slot in wink_slots:
            delta[(base[:, 0] > mid) == side] += residual[(base[:, 0] > mid) == side]
        new["POSITION"] = app.accessor(delta, bounds=True)
        if "NORMAL" in target:
            n = normals + g.read_accessor(target["NORMAL"])
            new["NORMAL"] = app.accessor(transfer(base + d, endpoint, n) - new_normals)
        corrected.append(new)
    for p in parts:
        p["attributes"].update(POSITION=pos, NORMAL=normal_id)
        p["targets"] = corrected
    return dict(controls)


def _move_pivots(app, g, mid, dx, dy):
    from .vrm_parser import parse_vrm

    if not dx and not dy:
        return
    world, parents = g.node_world_matrices(), g.node_parents()
    bones = parse_vrm(g)["humanoid"]
    offsets = {}
    for role in ("leftEye", "rightEye"):
        if role not in bones:
            raise ManifestError("eye placement needs both eye pivots")
        j = int(bones[role])
        node = app.doc["nodes"][j]
        if "matrix" in node or node.get("children"):
            raise ManifestError("eye placement requires leaf TRS eye joints")
        offset = np.array([np.sign(world[j][0, 3] - mid) * dx, dy, 0])
        local = np.linalg.solve(world[parents[j]][:3, :3], offset)
        node["translation"] = (local + node.get("translation", [0, 0, 0])).tolist()
        offsets[j] = offset
    for skin in app.doc.get("skins", []):
        if not offsets.keys() & set(skin["joints"]):
            continue
        if "inverseBindMatrices" not in skin:
            raise ManifestError("eye placement requires explicit inverse bind matrices")
        ib = g.read_accessor(skin["inverseBindMatrices"]).copy().reshape(-1, 4, 4)
        for i, j in enumerate(skin["joints"]):
            if j in offsets:
                ib[i, 3, :3] -= offsets[j] @ ib[i, :3, :3]
        skin["inverseBindMatrices"] = app.accessor(ib.reshape(-1, 16), target=None, type_override="MAT4")


def _field(g, parts, roles, base, mid, width, inner, controls):
    """Smooth local displacements in an eye-width coordinate frame, Y up, forward -Z."""

    def k(name):
        return controls.get(name, 0.0)

    white = base[roles["EyeWhite"]]
    eye_y = (white[:, 1].min() + white[:, 1].max()) / 2
    eye_x = inner / width + 0.5
    chin = (base[roles["Face_00_SKIN"], 1].min() - eye_y) / width
    lips = base[roles["FaceMouth"]]
    mouth_y = (lips[:, 1].mean() - eye_y) / width
    tip = (base[:, 2].min() - white[:, 2].max()) / width
    eye = np.zeros(len(base), bool)
    for p in parts:
        if "Eye" in g.doc["materials"][p["material"]]["name"]:
            eye[g.read_accessor(p["indices"])] = True
    brow = roles["FaceBrow"]
    # Face and scalp live in different meshes. Preserve shared bind positions.
    points = set()
    for mesh in g.doc["meshes"]:
        for prim in mesh["primitives"]:
            if "material" not in prim or "_Body_00_SKIN" not in g.doc["materials"][prim["material"]].get("name", ""):
                continue
            body = g.read_accessor(prim["attributes"]["POSITION"])
            if "indices" in prim:
                body = body[g.read_accessor(prim["indices"])]
            points.update(map(tuple, np.round(body[body[:, 1] > eye_y], 5)))
    skin = roles["Face_00_SKIN"]
    scalp_join = [i for i, row in zip(skin, np.round(base[skin], 5)) if tuple(row) in points]
    ear = np.zeros(len(base), bool)
    for p in parts:
        i = g.read_accessor(p["indices"])
        if (
            "Face_00_SKIN" in g.doc["materials"][p["material"]]["name"]
            and base[i, 2].mean() > white[:, 2].max() + width
        ):
            ear[i] = True
    if not ear.any() and any(k(key) for key in ("ear_size", "ear_height", "ear_angle")):
        raise ManifestError("ear controls require separate ear shells")
    # Disconnected ear shells have their own root. Preserve the join.
    ear_x = np.abs(base[ear, 0] - mid).min() / width if ear.any() else 2.0
    ear_y = (base[ear, 1].mean() - eye_y) / width if ear.any() else 0.0

    def bell(t, radius):
        return np.maximum(0, 1 - (t / radius) ** 2) ** 2

    def warp(v):
        sx, y, z = ((v - [mid, eye_y, white[:, 2].max()]) / width).T
        x = abs(sx)
        front = np.clip(0.95 - z * 1.4, 0, 1)
        side = np.clip(x - 0.6, 0, 1)
        temple = bell(y - 0.55, 0.96)
        cheek = bell(y + 0.56, 0.75)
        jaw = bell(y - chin * 0.61, 0.8)
        point = bell(y - chin, 0.72)
        forehead = bell(y - 1.27, 1.05)
        dx = x * (
            k("face_width")
            + temple * k("temple_width")
            + forehead * k("forehead_width")
            + cheek * k("cheek_width")
            + jaw * k("jaw_width")
            + point * k("chin_width")
        )
        dx += side * (
            k("jaw_angle") * (jaw - point)
            + k("cheek_fullness") * cheek
            - k("cheek_taper") * bell(y + 0.94, 0.67)
        )
        dy = y * k("face_length") + forehead * k("forehead_height") - point * k("chin_length")
        dy += side * (jaw * k("jaw_height") + cheek * k("cheek_height"))
        dy += k("chin_roundness") * point * np.clip(x, 0, 1)
        dz = forehead * k("forehead_slope") - point * k("chin_projection") * bell(x, 1.1)
        dz -= cheek * bell(x - 1, 0.9) * (k("cheek_projection") + k("cheek_fullness") * 0.5)
        nose = bell(x, 0.43) * bell(y + 0.75, 0.49) * np.clip(1 + tip - z + 0.35, 0, 1)
        dx += nose * x * k("nose_width")
        dy -= nose * k("nose_length")
        dz -= nose * k("nose_projection") + bell(x, 0.35) * bell(y + 0.37, 0.6) * k("nose_bridge")
        line = y - mouth_y
        oral = bell(line, 0.52) * np.clip((1.05 - x) * 2.5, 0, 1)
        corners = np.clip(x / 0.43, 0, 1)
        dx += oral * x * k("mouth_width")
        dy += oral * (
            k("mouth_height")
            - k("philtrum")
            + (k("mouth_corner") + np.sign(sx) * k("mouth_asymmetry")) * corners**3
            + k("mouth_curve") * (1 - corners**2)
            + line * np.where(line > 0, k("lip_upper"), k("lip_lower"))
        )
        dz -= oral * k("lip_projection")
        # Fade outline edits before ear roots and keep eye clusters rigid.
        weight = front * np.clip((np.abs(x - eye_x) - 0.48) * 3 + (abs(y) - 0.42) * 2, 0, 1)
        weight = np.maximum(weight, front * (1 - bell(y, 0.84)))
        weight[eye] = weight[brow] = 0
        weight[scalp_join] = 0
        # Widen the flank between the jaw corner and chin without stretching
        # the mouth cavity or pulling the lips sideways.
        flank = np.clip((x - 0.59) / 0.42, 0, 1)
        flank = flank * flank * (3 - 2 * flank)
        # Spread the rise across the cheek so the jaw does not flare at the corner.
        lower = bell(y / chin - 0.75, 0.72)
        flank[roles["FaceMouth"]] = 0
        dx += k("jaw_fullness") * flank * lower
        dx *= weight
        dy *= weight
        dz *= weight
        socket = np.clip((1.02 - abs(x - eye_x)) * 3, 0, 1) * np.clip((1.02 - abs(y)) * 2, 0, 1) * front
        socket[eye] = 1
        socket[brow] = 0
        dx += socket * k("eye_spacing")
        dy += socket * k("eye_height")
        rim = socket.copy()
        rim[roles["EyeIris"]] = 0
        for role in ("EyeHighlight", "EyeExtra"):
            rim[roles.get(role, [])] = 0
        dx += rim * (x - eye_x) * k("eye_width")
        u = x[brow] - eye_x
        dx[brow] += k("eye_spacing") + k("brow_spacing") + u * k("brow_length")
        dy[brow] += k("eye_height") + k("brow_height") + u * k("brow_angle") + bell(u, 0.6) * k("brow_arch")
        root = np.clip((x[ear] - ear_x) * 3, 0, 1)
        dx[ear] = root * (x[ear] - ear_x) * k("ear_size")
        dy[ear] = root * ((y[ear] - ear_y) * k("ear_size") + k("ear_height"))
        dz[ear] = root * k("ear_angle")
        return v + (np.column_stack((np.sign(sx) * dx, dy, dz)) * width).astype(np.float32)

    return warp
