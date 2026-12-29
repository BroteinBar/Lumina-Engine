# SPDX-License-Identifier: MPL-2.0
"""Hair cut close to the head, grown from the skull."""
import numpy as np

from lumina_compiler import cropped_hair as ch


def ball(r=0.1, n=24):
    t, u = np.meshgrid(np.linspace(0, np.pi, n), np.linspace(0, 2 * np.pi, 2 * n), indexing="ij")
    P = np.stack([r * np.sin(t) * np.cos(u), r * np.cos(t), r * np.sin(t) * np.sin(u)], -1)
    a, b, c, d = P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]
    return np.concatenate([np.stack([a, b, c], 2).reshape(-1, 3, 3), np.stack([a, c, d], 2).reshape(-1, 3, 3)])


def test_the_skull_is_measured_on_its_faces_not_at_its_corners():
    D = np.random.default_rng(1).normal(size=(400, 3))
    D /= np.linalg.norm(D, axis=1)[:, None]
    r = ch.skull_along(D, np.zeros(3), ball())
    assert (r > 0.098).all() and (r < 0.1001).all()


def test_an_outline_is_measured_in_every_direction():
    m = np.zeros((200, 200), bool)
    m[60:140, 80:160] = True
    r = ch.reach(m, np.array([100.0, 100.0]))
    assert abs(r[0] - 60) < 2 and abs(r[ch.BINS // 2] - 20) < 2 and abs(r[ch.BINS // 4] - 40) < 2


def test_locks_lie_on_the_cap_with_their_tips_off_it_and_never_below_the_hairline():
    D = np.random.default_rng(2).normal(size=(6000, 3))
    D /= np.linalg.norm(D, axis=1)[:, None]
    line = D[:, 1] * 0.05
    V, F = ch.locks(D * 0.1, D, line, 200)
    assert len(V) == 13 * (len(F) // 14) and len(F) // 14 > 60
    out = np.linalg.norm(V, axis=1)
    assert out.min() > 0.09 and 0.104 < out.max() < 0.125
    assert V.reshape(-1, 13, 3)[:, 0, 1].min() > 0


def test_a_shaved_head_has_a_thin_even_cap_and_no_locks(monkeypatch):
    T = ball()
    V = T.reshape(-1, 3) * [1, 1.2, 1] + [0, 1.6, 0]
    head = {"mat": "M00_000_00_Face_00_SKIN", "pos": V, "tri": np.arange(len(V)).reshape(-1, 3), "uv": np.zeros((len(V), 2))}
    b = type("B", (), {"prims": [head]})()
    monkeypatch.setattr(ch.dh, "bust", lambda b: [head])
    cam = {"size": 0.5, "cy": 1.6, "cz": 0.0, "chin": 1.48}
    picked = {}
    for view, yaw in ch.dh.VIEWS.items():
        _, pid, _ = ch.fp.raster([dict(head, pos=ch.dh.toward(V, cam, yaw))], (-0.25, 1.35, 0.5), ch.dh.RES)
        on = pid >= 0
        top = np.zeros_like(on)
        top[: ch.dh.RES // 2] = True
        picked[view] = {"hair": on & top, "skin": on & ~top}
    centre = np.array([0, 1.6, 0])
    deep = lambda m: np.linalg.norm((m["V"] - centre) / [1, 1.2, 1], axis=1) - 0.1
    shaved, cropped = ch.grow(picked, cam, b, shaved=True), ch.grow(picked, cam, b)
    assert deep(shaved).max() < 0.004 < 0.010 < deep(cropped).max()
    assert shaved["V"][:, 1].min() > 1.56 and shaved["V"][:, 1].max() > 1.71
