# SPDX-License-Identifier: MPL-2.0
"""Rest-pose measurements and continuous shaping for upright T-pose humanoids (metres)."""
from __future__ import annotations

import numpy as np

from .material_classifier import classify
from .schemas import CONTOUR_SCALES, ManifestError
from .vrm_parser import parse_vrm


def landmarks(positions, humanoid):
    def joint(side, name):
        key = side + name
        if key not in humanoid:
            raise ManifestError("Body measurements need humanoid bone " + key)
        return positions[int(humanoid[key])]

    points = {name: np.stack([joint(side, name) for side in ("left", "right")])
              for name in ("UpperLeg", "LowerLeg", "Foot", "UpperArm", "LowerArm", "Hand")}
    hip = points["UpperLeg"].mean(axis=0)
    shoulder = points["UpperArm"].mean(axis=0)
    ankle = points["Foot"][:, 1].mean()
    if not ankle < hip[1] < shoulder[1]:
        raise ManifestError("Expected an upright humanoid with ankles below hips below shoulders")
    return points, hip, shoulder, ankle


# Fraction of the vertical distance from the thigh pivots to the upper-arm pivots.
LEVELS = {"hip": 0.10, "waist": 0.39, "chest": 0.73}


def cross_section(triangles, y):
    """Intersect the actual triangle edges, independent of local vertex density."""
    a = triangles.reshape(-1, 3)
    b = np.roll(triangles, 1, axis=1).reshape(-1, 3)
    mask = (a[:, 1] > y) != (b[:, 1] > y)
    if not mask.any():
        return None
    a, b = a[mask], b[mask]
    p = a + (b - a) * ((y - a[:, 1]) / (b[:, 1] - a[:, 1]))[:, None]
    width, depth = np.ptp(p[:, [0, 2]], axis=0)
    return {"width_m": round(float(width), 6), "depth_m": round(float(depth), 6)}


def measure_body(g, rules=()):
    from .part_swap import read_prims_world

    world = g.node_world_matrices()
    humanoid = parse_vrm(g)["humanoid"]
    positions = np.array([m[:3, 3] for m in world])
    joints, hip, shoulder, _ = landmarks(positions, humanoid)
    skin, materials, heights = [], set(), []
    for i, node in enumerate(g.doc["nodes"]):
        if "mesh" not in node:
            continue
        for p in read_prims_world(g, i, world):
            tri = p["pos"][p["tris"]]
            if not len(tri):
                continue
            heights.extend([tri[:, :, 1].min(), tri[:, :, 1].max()])
            if p["material"] is None:
                continue
            mat = g.doc["materials"][p["material"]]
            name = mat.get("name", "")
            if classify(name, rules, mat) == "skin":
                skin.append(tri)
                materials.add(name)
    if not heights:
        raise ManifestError("No triangle geometry to measure")
    triangles = np.concatenate(skin) if skin else np.empty((0, 3, 3))
    sections = {}
    for name, fraction in LEVELS.items():
        y = hip[1] + fraction * (shoulder[1] - hip[1])
        sections[name] = {"y_m": round(float(y), 6), "skin": cross_section(triangles, y)}
    spans = {}
    for label, key in (("shoulder", "UpperArm"), ("hip", "UpperLeg")):
        spans[label] = round(float(np.linalg.norm(joints[key][0] - joints[key][1])), 6)
    segments = {}
    for first, second in (("UpperArm", "LowerArm"), ("LowerArm", "Hand"),
                          ("UpperLeg", "LowerLeg"), ("LowerLeg", "Foot")):
        values = np.linalg.norm(joints[first] - joints[second], axis=1)
        segments[first] = dict(zip(("left", "right"), [round(float(v), 6) for v in values]))
    def distance(first, second):
        if first not in humanoid or second not in humanoid:
            return None
        delta = positions[int(humanoid[first])] - positions[int(humanoid[second])]
        return round(float(np.linalg.norm(delta)), 6)

    lengths = {"torso_vertical": round(float(shoulder[1] - hip[1]), 6),
               "neck_to_head": distance("neck", "head")}
    for side in ("left", "right"):
        lengths[side + "_wrist_to_middle_distal"] = distance(side + "Hand", side + "MiddleDistal")
        lengths[side + "_ankle_to_toes"] = distance(side + "Foot", side + "Toes")
    return {"landmark_lengths_m": lengths, "geometry_height_m": round(float(max(heights) - min(heights)), 6),
            "floor_y_m": round(float(min(heights)), 6), "joint_spans_m": spans,
            "segments_m": segments, "sections": sections, "skin_materials": sorted(materials)}


class BodyShape:
    """Apply the same spatial map to joints, skin and layered geometry before binding."""

    def __init__(self, positions, humanoid, scales, floor=None, top=None):
        joints, self.hip, self.shoulder, self.ankle = landmarks(positions, humanoid)
        self.span = self.shoulder[1] - self.hip[1]
        self.contours = {k: scales[k] - 1. for k in CONTOUR_SCALES if scales.get(k, 1.) != 1.}
        # VRM 0.x may face -Z. The left arm identifies the sign in source space.
        self.front = np.sign(joints["UpperArm"][0, 0] - joints["UpperArm"][1, 0])
        if self.contours and abs(joints["UpperArm"][0, 0] - joints["UpperArm"][1, 0]) < 1e-6:
            raise ManifestError("Contour controls require a front-facing T-pose")
        self.neck = positions[int(humanoid["neck"])] if "neck" in humanoid else self.shoulder
        self.taper = scales.get("torso_taper_scale", 1.) - 1
        self.girth = scales.get("neck_thickness_scale", 1.) - 1
        if self.girth and not {"neck", "head"} <= set(humanoid):
            raise ManifestError("neck_thickness_scale requires neck and head bones")
        self.nape = positions[int(humanoid["head"])] if "head" in humanoid else self.neck
        self.hand = scales.get("hand_scale", 1.) - 1
        self.foot = scales.get("foot_scale", 1.) - 1
        self.joints = joints

        def length(part, limb):
            # Segment-specific settings override the whole-limb default.
            name = limb + "_length_scale"
            return scales.get(part + "_" + name, scales.get(name, 1.)) - 1

        self.arm_gains = (length("upper", "arm"), length("lower", "arm"))
        knee = joints["LowerLeg"][:, 1].mean()
        if any(length(k, "leg") for k in ("lower", "upper")) and not self.ankle < knee < self.hip[1]:
            raise ManifestError("Leg lengths require knees between ankles and hips")
        # Integrate each vertical segment once. Everything above it translates
        # with its top, including the arms and head. Ground at the actual mesh floor.
        self.vertical = []
        if self.foot:
            self.vertical.append((-np.inf, self.ankle, self.foot))
        self.vertical.extend([(self.ankle, knee, length("lower", "leg")),
                              (knee, self.hip[1], length("upper", "leg")),
                              (self.hip[1], self.shoulder[1], scales.get("torso_length_scale", 1.) - 1)])
        if scales.get("neck_length_scale", 1.) != 1.:
            if "neck" not in humanoid or "head" not in humanoid:
                raise ManifestError("neck_length_scale requires neck and head bones")
            head_y = positions[int(humanoid["head"]), 1]
            if head_y <= self.neck[1]:
                raise ManifestError("neck_length_scale requires the head above the neck")
            self.vertical.append((self.neck[1], head_y, scales["neck_length_scale"] - 1))
        if scales.get("crown_scale", 1.) != 1.:               # the skull above the brows; the face itself keeps its shape
            eyes = [positions[int(humanoid[k]), 1] for k in ("leftEye", "rightEye") if k in humanoid]
            if not eyes or top is None or top <= max(eyes):
                raise ManifestError("crown_scale requires eye bones below the top of the head")
            self.vertical.append((max(eyes) + 0.35 * (top - max(eyes)), top, scales["crown_scale"] - 1))
        floor = self.ankle if floor is None else floor
        self.vertical = [(lo, hi, gain, np.clip(floor, lo, hi))
                         for lo, hi, gain in self.vertical if gain]
        self.extra_height = sum(gain * (hi - start) for _, hi, gain, start in self.vertical)
        self.knots = np.array([-0.42, *LEVELS.values(), 1.])
        self.values = np.array([1., *(scales.get(k + "_scale", 1.) for k in LEVELS), 1.])
        self.arms = list(zip(joints["UpperArm"], joints["Hand"]))
        self.limbs = []
        for kind, chain, axis in (("arm", ("UpperArm", "LowerArm", "Hand"), 0),
                                  ("leg", ("UpperLeg", "LowerLeg", "Foot"), 1)):
            gain = scales.get(kind + "_thickness_scale", 1.) - 1
            parts = None
            if any(part + kind + "_thickness_scale" in scales for part in ("upper_", "lower_")):
                # Each half on its own; a half left out follows the whole limb.
                parts = tuple(scales.get(part + kind + "_thickness_scale", 1. + gain) - 1 for part in ("upper_", "lower_"))
            if gain if parts is None else any(parts):
                for side in range(2):
                    line = np.array([joints[k][side] for k in chain])
                    if line[0, axis] > line[-1, axis]:
                        line = line[::-1]
                    if np.any(np.diff(line[:, axis]) <= 1e-6):
                        raise ManifestError("Limb thickness requires an upright T-pose")
                    self.limbs.append((axis, line, gain, parts))
        if (any(self.arm_gains) or self.hand or any(axis == 0 for axis, *_ in self.limbs)) and any(
                abs(h[0] - a[0]) < 0.9 * np.linalg.norm(h - a) or
                (h[0] - e[0]) * (e[0] - a[0]) <= 1e-10
                for (a, h), e in zip(self.arms, joints["LowerArm"])):
            raise ManifestError("Arm controls require a horizontal T-pose")

    def map(self, p, *, skeleton=False):
        out = p.copy()
        t = (p[:, 1] - self.hip[1]) / self.span
        i = np.clip(np.searchsorted(self.knots, t) - 1, 0, len(self.knots) - 2)
        u = np.clip((t - self.knots[i]) / (self.knots[i + 1] - self.knots[i]), 0, 1)
        gain = self.values[i] + (self.values[i + 1] - self.values[i]) * u**2 * (3 - 2*u)
        # Fade the torso adjustment away from the trunk, especially at the wrists.
        x = np.abs(p[:, 0] - self.hip[0]) / self.span
        gain = (gain - 1) * np.clip((1.0 - x) / 0.5, 0, 1)
        for axis in (0, 2):
            centre = self.hip[axis] + t * (self.shoulder[axis] - self.hip[axis])
            out[:, axis] += gain * (p[:, axis] - centre)
        if self.taper:
            # Broaden the upper rib cage and narrow the pelvis in front view.
            # Keep waist, shoulder joints, depth and distal limbs independent.
            levels = [-.65, -.18, LEVELS["hip"], LEVELS["waist"], .55, LEVELS["chest"], .84, 1.]
            weights = [0., -.62, -.60, 0., .56, 1., .83, 0.]
            taper = np.interp(t, levels, weights)
            centre = self.hip[0] + t * (self.shoulder[0] - self.hip[0])
            out[:, 0] += self.taper * taper * (p[:, 0] - centre) * np.clip((1.0 - x) / .5, 0, 1)
        for lo, hi, factor, start in self.vertical:
            level = np.clip(p[:, 1], lo, hi)
            if lo == self.hip[1] and hi == self.shoulder[1]:
                # Carry outstretched arms with the shoulders. Stretching the
                # whole horizontal slice would also stretch hands and sleeves.
                reach = np.clip((x - .32) / .24, 0., 1.)
                arm_band = np.clip((t - .50) / .25, 0., 1.)
                level += reach * arm_band * (hi - level)
            out[:, 1] += factor * (level - start)
        if any(self.arm_gains) or self.hand:
            self._arms_and_hands(out, p)
        if self.foot:
            self._feet(out, p)
        if self.girth:
            self._neck(out, p)
        for axis, line, gain, parts in self.limbs:
            self._thicken(out, p, axis, line, gain, parts)
        if self.contours and not skeleton:
            self._contour(out, p, t)
        return out

    def _arms_and_hands(self, out, p):
        for (arm, hand), elbow in zip(self.arms, self.joints["LowerArm"]):
            band = np.clip(2 - abs(p[:, 1] - arm[1]) / (.35 * self.span), 0, 1)
            for start, end, gain in zip((arm, elbow), (elbow, hand), self.arm_gains):
                dx = end[0] - start[0]
                progress = np.clip((p[:, 0] - start[0]) / dx, 0, 1)
                out[:, 0] += gain * dx * progress * band
            if self.hand:
                # Blend into the last part of the forearm. Digits keep their
                # orientation relative to the wrist, including on mirrored VRM 0.x.
                delta = p - hand
                u = np.clip(1 + (p[:, 0] - hand[0]) / (.2 * (hand[0] - elbow[0])), 0, 1)
                fade = np.clip(2 - np.hypot(delta[:, 1], delta[:, 2]) / (.24 * self.span), 0, 1)
                out += self.hand * (fade * u**2 * (3 - 2*u))[:, None] * delta

    def _neck(self, out, p):
        # Full between the two joints, gone at the shoulders and inside the skull; the jaw stands too far out to be taken along.
        high = max(self.nape[1] - self.neck[1], 1e-6)
        v = (p[:, 1] - self.neck[1]) / high
        axis = self.neck + np.clip(v, 0, 1)[:, None] * (self.nape - self.neck)
        d = p[:, [0, 2]] - axis[:, [0, 2]]
        w = np.clip((v + 0.5) / 0.5, 0, 1) * np.clip((1.0 - v) / 0.45, 0, 1) * np.clip((0.30 - np.hypot(*d.T) / self.span) / 0.10, 0, 1)
        out[:, [0, 2]] += self.girth * (w * w * (3 - 2 * w))[:, None] * d

    def _feet(self, out, p):
        # Y scaling is already included in the grounded vertical map. Fade
        # horizontal scaling above the ankle and avoid splitting the centre seam.
        u = np.clip(1 - (p[:, 1] - self.ankle) / (.22 * self.span), 0, 1)
        weight = self.foot * u**2 * (3 - 2*u)
        for ankle in self.joints["Foot"]:
            side = np.sign(ankle[0] - self.hip[0])
            distance = side * (p[:, 0] - self.hip[0])
            blend = np.clip(distance / (.05 * self.span), 0, 1)
            for axis in (0, 2):
                out[:, axis] += weight * blend * (p[:, axis] - ankle[axis])

    def _contour(self, out, p, t):
        """Surface adjustments in units of hip-to-shoulder height. No joint offsets."""
        def fade(value, inner, outer):
            u = np.clip((outer - np.abs(value)) / (outer - inner), 0, 1)
            return u * u * (3 - 2 * u)

        # Separate anterior and posterior surfaces without changing torso width.
        x = (p[:, 0] - self.hip[0]) / self.span
        z = (p[:, 2] - self.hip[2]) * self.front / self.span
        for key, side, level, radius in (("bust_scale", 1, .73, .24), ("seat_scale", -1, .035, .31)):
            if key in self.contours:
                depth = np.maximum(side * z - .055, 0.)
                weight = fade(t - level, .04, radius) * fade(x, .18, .38) * fade(z, .37, .62)
                out[:, 2] += side * self.front * self.span * self.contours[key] * depth * weight

        if "bust_volume_scale" in self.contours:
            # Grow each side in every direction about a point on the ribs: a round shape stays round. Pulling it
            # forward alone (`bust_scale`) draws it out into a cone.
            for side in (-1, 1):
                d = np.stack([x - side * .145, t - .715, z - .13], axis=1)
                far = np.linalg.norm(d, axis=1)
                u = np.clip((.50 - far) / .40, 0, 1)
                front = np.clip((z - .02) / .10, 0, 1)
                middle = np.clip(.5 + side * x / .06, 0, 1)   # the two sides share the midline
                weight = self.contours["bust_volume_scale"] * self.span * u * u * (3 - 2 * u) * front * middle
                out[:, 0] += weight * d[:, 0]
                out[:, 1] += weight * d[:, 1]
                out[:, 2] += weight * d[:, 2] * self.front

        if "neck_scale" in self.contours:
            dx, dz = (p[:, [0, 2]] - self.neck[[0, 2]]).T
            weight = fade(t - 1.17, .035, .12) * fade(np.hypot(dx, dz) / self.span, .125, .21)
            out[:, 0] += self.contours["neck_scale"] * dx * weight
            out[:, 2] += self.contours["neck_scale"] * dz * weight

        for arm, _ in self.arms:
            if "trapezius_scale" in self.contours:
                # Lift the slope between the base of the neck and the shoulder cap.
                distance = (arm[0] - self.shoulder[0]) / self.span
                across = (p[:, 0] - self.shoulder[0]) / (distance * self.span)
                weight = fade(across - .52, .06, .48) * fade(z, .10, .24)
                rise = np.maximum(t - 1., 0.) * fade(t - 1.10, .045, .16)
                out[:, 1] += self.span * self.contours["trapezius_scale"] * weight * rise
            if "deltoid_scale" in self.contours:
                # The upper arm rotates down from horizontal, so its top becomes the outer cap.
                dx, dy, dz = ((p - arm) / self.span).T
                outward = dx * np.sign(arm[0] - self.shoulder[0])
                weight = fade(outward - .06, .055, .225) * fade(np.hypot(dy, dz), .15, .26)
                weight *= self.contours["deltoid_scale"] * self.span
                out[:, 1] += weight * dy
                out[:, 2] += weight * dz

    def _thicken(self, out, p, axis, line, gain, parts=None):
        # Scale cross sections around the bone centreline. Feather at the
        # shoulder/hip and wrist/ankle so the hands, feet and trunk stay fixed.
        along = p[:, axis]
        knots = line[:, axis]
        mask = (along > knots[0]) & (along < knots[-1])
        if axis == 1:
            mask &= (p[:, 0] - self.hip[0]) * (line[1, 0] - self.hip[0]) > 0
        coords = along[mask]
        u = (coords - knots[0]) / (knots[-1] - knots[0])
        fade = np.clip(np.minimum(u, 1-u) / .14, 0, 1)
        transverse = (1, 2) if axis == 0 else (0, 2)
        delta = [p[mask, k] - np.interp(coords, knots, line[:, k]) for k in transverse]
        # Leave distant surfaces alone, including coat tails and long hair.
        radius = np.hypot(*delta) / self.span
        # A larger gain needs a longer way out, or the surfaces in between would fold over.
        fade *= np.clip((.45 - radius) / .18, 0, 1) if parts is None else np.clip((.75 - radius) / .48, 0, 1)
        # A loose sleeve moves out with the arm inside it and keeps its clearance; it does not grow in proportion.
        loose = 1. if parts is None else np.minimum(1., (.09 if axis == 0 else .20) / np.maximum(radius, 1e-6))
        fade = (gain if parts is None else 1.) * fade**2 * (3 - 2*fade)
        # Bias added volume toward the upper arm and thigh. Keep the
        # narrower elbow and knee landmarks readable in silhouette.
        joint = knots[1]
        proximal = 0 if axis == 0 and abs(knots[0] - self.hip[0]) < abs(knots[-1] - self.hip[0]) else -1
        if parts is not None:
            # Each half reaches its own gain a quarter of the way from the joint, and the joint sits a little under both.
            upper = np.sign(knots[proximal] - joint) * (coords - joint)
            length = np.where(upper > 0, abs(knots[proximal] - joint), abs(knots[0 if proximal else -1] - joint))
            u = np.clip(abs(upper) / length / .25, 0, 1)
            middle = .75 * (parts[0] + parts[1]) / 2
            fade *= loose * (middle + (np.where(upper > 0, *parts) - middle) * u**2 * (3 - 2*u))
        elif gain > 0:
            upper = (coords - joint) / (knots[proximal] - joint)
            falloff = np.clip(abs(upper) / .35, 0, 1)
            fade *= .38 + falloff**2 * (3 - 2*falloff) * np.where(upper > 0, .62, .28)
        for k, d in zip(transverse, delta):
            factor = fade
            if axis == 1 and k == 0:
                # Keep the inner legs apart and preserve the centre seam.
                factor = fade * np.clip(abs(p[mask, 0] - self.hip[0]) / (.10 * self.span), 0, 1)
            out[mask, k] += d * factor

    def jacobian(self, p):
        # Central differences handle transitions and clamped regions with one implementation.
        eps = 1e-5
        return np.stack([(self.map(p + d) - self.map(p - d)) / (2 * eps)
                         for d in np.eye(3) * eps], axis=2)


def comparison_sheet(path, views):
    """Front silhouettes at one physical scale, including the surrounding costume."""
    from PIL import Image, ImageDraw, ImageFont
    from .part_swap import read_prims_world

    frames = []
    for label, g, report in views:
        world = g.node_world_matrices()
        parsed = parse_vrm(g)
        origin = world[int(parsed["humanoid"]["hips"])][0, 3]
        facing = -1 if parsed["version"] == 0 else 1
        meshes = []
        for i, node in enumerate(g.doc["nodes"]):
            if "mesh" not in node:
                continue
            for p in read_prims_world(g, i, world):
                points = p["pos"][p["tris"], :2].copy()
                points[:, :, 0] = facing * (points[:, :, 0] - origin)
                points[:, :, 1] -= report["floor_y_m"]
                meshes.append(points)
        frames.append((label, report, np.concatenate(meshes)))
    scale = min(560 / max(r["geometry_height_m"] for _, r, _ in frames),
                290 / max(abs(p[:, :, 0]).max() for _, _, p in frames))
    image = Image.new("RGB", (640 * len(frames), 736), "#101b29")
    draw = ImageDraw.Draw(image)
    try:
        title, text = ImageFont.load_default(size=21), ImageFont.load_default(size=15)
    except TypeError:  # Pillow before 10.1
        title = text = ImageFont.load_default()
    for i, (label, report, points) in enumerate(frames):
        centre = 640 * i + 320
        draw.text((centre - 290, 18), label, font=title, fill="#f0f5fa")
        draw.text((centre - 290, 51), "Geometry height %.3f m" % report["geometry_height_m"],
                  font=text, fill="#a5c3da")
        draw.line((centre - 295, 644, centre + 295, 644), fill="#587082")
        pixels = np.rint(points * [scale, -scale] + [centre, 644]).astype(int)
        for triangle in pixels.reshape(-1, 6).tolist():
            draw.polygon(triangle, fill="#77c9c3")
        for name, section in report["sections"].items():
            if section["skin"] is None:
                continue
            y = round(644 - (section["y_m"] - report["floor_y_m"]) * scale)
            width = section["skin"]["width_m"]
            half = round(width * scale / 2)
            draw.line((centre - half, y, centre + half, y), fill="#ffbf63", width=3)
            draw.text((centre + 162, y - 8), "%s  %.0f mm" % (name, width * 1000), font=text, fill="#ffcf84")
    draw.text((30, 683), "Teal shows all geometry. Gold shows skin widths centred on the hips.",
              font=text, fill="#dceaf4")
    image.save(path)
