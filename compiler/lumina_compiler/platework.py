# SPDX-License-Identifier: MPL-2.0
"""Build rigid bone-mounted or standalone solids from elliptical cross sections."""
from pathlib import Path
import argparse
import numpy as np
import yaml
from . import drawn_garment as dg
from .gltf_io import GlbBuilder, ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER


def solid(rows, axis="y", power=1., count=24):
    """Rows are [station, radius A, radius B, optional A shift, optional B shift]."""
    if len(rows) < 2 or power <= 0 or count < 4:
        raise ValueError("Need at least two rings, positive power and four sides")
    u = np.arange(count) * (2 * np.pi / count)
    def curve(x):
        return np.sign(x) * np.abs(x) ** power
    rings = []
    for row in rows:
        if not 3 <= len(row) <= 5 or not np.isfinite(row).all() or min(row[1:3]) <= 0:
            raise ValueError(f"Invalid ring {row}")
        y, a, b, x, z = (list(row) + [0, 0])[:5]
        if rings and y <= rings[-1][0, 1]:
            raise ValueError("Ring stations must increase")
        rings.append(np.column_stack((x + a * curve(np.cos(u)), np.full(count, y), z + b * curve(np.sin(u)))))
    v = np.vstack(rings)
    f = []
    for k in range(len(rows)-1):
        for i in range(count):
            a, b = k*count+i, k*count+(i+1)%count
            f.extend([[a, a+count, b], [b, a+count, b+count]])
    last = len(v)-count
    for i in range(1, count-1):
        f.extend([[0, i, i+1], [last, last+i+1, last+i]])
    if axis == "x":
        v = v[:, [1, 0, 2]] * [1, -1, 1]
    elif axis == "z":
        v = v[:, [0, 2, 1]] * [1, -1, 1]
    elif axis != "y":
        raise ValueError(axis)
    return v, np.asarray(f, np.uint32)


def brushed(v, tri, sides, colour, studs=False):
    """Bake a continuous brushed highlight, dark rolled edges and optional rivets."""
    y, x = np.mgrid[0:128, 0:256]
    t = y / 127
    a = x * (2 * np.pi / 255)
    sheen = np.abs(np.cos(a * 2 + .7 * t)) ** 12
    band = .65 + .30 * t + .57 * sheen + .18 * np.cos(a * 4)
    band += .68 * np.exp(-((t - .87) / .03) ** 2)
    band += .055 * np.sin(y * 2.52 + np.sin(a * 5))
    rgb = np.clip(np.asarray(colour) * band[..., None], 0, 255)
    if studs:
        r = np.hypot((x + 16) % 32 - 16, (y - 65) * .18)
        rgb[r < 2.3] = [23, 32, 32]
        rgb[r < 1.6] = [202, 184, 125]
    src = tri.flatten()
    u = (src % sides).reshape(-1, 3) / sides
    seam = np.ptp(u, axis=1) > .5
    u[seam] = np.where(u[seam] < .5, u[seam] + 1, u[seam])
    uv = np.column_stack((u.flatten(), (src // sides) / (len(v) // sides - 1)))
    return dict(src=src, uv=uv, atlas=rgb.astype(np.uint8),
                tri=np.arange(src.size, dtype=np.uint32).reshape(-1, 3))


def build(recipe, out, bundle=None):
    spec = yaml.safe_load(Path(recipe).read_text())
    body = dg.Body(str(bundle), arm=0) if bundle else None
    palette = spec["palette"]
    pieces = []
    for name, item in spec["parts"].items():
        v, f = solid(item["rings"], item.get("axis", "y"), item.get("power", 1), item.get("sides", 24))
        v += item.get("offset", [0, 0, 0])
        for side in (["left", "right"] if item.get("pair") else [""]):
            bone = side + item.get("bone", "")
            pos = v.copy()
            tri = f
            if side == "right":
                pos[:, 0] *= -1
                tri = f[:, ::-1].copy()
            q = dict(name=name+side, V=pos, F=tri, colour=palette[item["finish"]],
                     profile=item.get("profile", "metal"), soft_light=0.001)
            if body:
                if q["profile"] == "metal":
                    q["baked"] = brushed(pos, tri, item.get("sides", 24), q["colour"], item.get("studs", False))
                pos += body.at(bone)
                q["W"] = dg.rigid(len(pos), body.joints, bone)
            pieces.append(q)
    if body:
        covers = spec.get("covers", [])
        if "underlayer" in spec:
            for q in body.skin():
                if "Body" not in q["mat"]:
                    continue
                covered = q["W"][:, [body.joints.index(k) for k in covers]].sum(1)
                tri = q["tri"][covered[q["tri"]].max(1) > .1]
                ids, inv = np.unique(tri, return_inverse=True)
                pieces.append(dict(name="padding", V=q["pos"][ids], F=inv.reshape(-1,3),
                                   W=q["W"][ids], colour=palette[spec["underlayer"]]))
        return dg.write(Path(out), pieces, body, covers, hands=palette.get(spec.get("gloves")), whole_gloves=True)
    b = GlbBuilder()
    prim, mats = [], []
    for q in pieces:
        v, f = q["V"], q["F"]
        n = dg.light_normals(v, f, .001)
        attrs = {"POSITION": b.add_accessor(v.astype("f4"), ARRAY_BUFFER, with_bounds=True),
                 "NORMAL": b.add_accessor(n.astype("f4"), ARRAY_BUFFER)}
        prim.append(dict(attributes=attrs, indices=b.add_accessor(f.flatten(), ELEMENT_ARRAY_BUFFER), material=len(mats)))
        mats.append(dict(name="steel_"+q["name"], pbrMetallicRoughness=dict(
            baseColorFactor=[*((np.array(q["colour"])/255)**2.2).tolist(), 1], metallicFactor=.6, roughnessFactor=.4)))
    Path(out).write_bytes(b.finish(dict(asset={"version":"2.0"}, scene=0, scenes=[dict(nodes=[0])],
        nodes=[dict(name=spec["id"], mesh=0)], meshes=[dict(primitives=prim)], materials=mats)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe")
    parser.add_argument("--body")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    build(args.recipe, args.out, args.body)
