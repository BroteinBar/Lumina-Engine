# SPDX-License-Identifier: MPL-2.0
"""What a phone may leave out of hair, coats and ink lines (docs/sdk/HOST_INTEGRATION_GUIDE.md, runtime profiles): the profiles that were there
before look as they did, the cheaper ones stay close to them, and nothing flies off when a fighter is moved or the setting is changed."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from scripts.engine import REDOT as _REDOT

ROOT = Path(__file__).resolve().parents[1]

REDOT = Path(_REDOT)
SAMPLES = ROOT / "project/samples/compiled/characters"
pytestmark = pytest.mark.skipif(not REDOT.is_file() or not SAMPLES.is_dir(), reason="needs the Redot binary and the compiled samples")

GO = '''extends SceneTree
var where := ""
func _initialize() -> void:
	where = OS.get_cmdline_user_args()[0]
	_go.call_deferred()
func _stage(profile: String, who := where) -> LuminaStage:
	var s: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	s.auto_step = false
	root.add_child(s)
	if profile != "":
		assert(s.set_quality_profile(profile))
	s.spawn_actor(&"left_0", who)
	s.spawn_actor(&"right_0", who)
	return s
## Where every strand ends, seen from the fighter.
func _ends(a: LuminaActor) -> Array:
	var out := []
	var here := a.global_transform.affine_inverse() * a.skeleton.global_transform
	for k in a.springs._child.size():
		out.append(here * a.skeleton.get_bone_global_pose(a.springs._child[k]).origin)
	return out
func _names(a: LuminaActor) -> Array:
	return Array(a.springs._bone).map(func(b): return a.skeleton.get_bone_name(b))
## A fight's worth of moving about: a gust, a blow, a freeze.
func _tick(s: LuminaStage, t: int) -> void:
	if t == 20: s.add_wind_impulse(Vector3(3, 0, 1))
	if t == 50: s.trigger_target_reaction(&"left_0", &"hit_heavy", Vector3(-1, 0, 0))
	if t == 60: s.trigger_hitstop(6)
	s.step_tick(1)
func _far(x: Array, y: Array, only: Array) -> Array:
	var out := []
	for k in only: out.append(x[k].distance_to(y[k]))
	return out
func _run(s: LuminaStage, ticks: int, during := Callable()) -> Array:
	var out := []
	for t in ticks:
		if during.is_valid(): during.call(s, t)
		_tick(s, t)
		out.append(_ends(s.actors["left_0"]))
	s.queue_free()
	return out
func _lines(a: LuminaActor) -> Dictionary:
	var out := {}
	for m in a.get_lumina_materials():
		for p in LuminaMaterialFactory.chain(m):
			if str(p.get_meta("lumina_pass", "")) == "outline":
				out[str(m.resource_name)] = [m.next_pass == p, p.shader == load(LuminaMaterialFactory.OUTLINE_SHADER), p.render_priority]
	return out
func _go() -> void:
	var r := {}
	await process_frame
	var plain := _stage("")
	var a: LuminaActor = plain.actors["left_0"]
	r.names = _names(a)
	r.lines = {"none": _lines(a)}
	var all := range(r.names.size())
	var full := _run(plain, 150)
	r.golden = full[74].map(func(v): return [v.x, v.y, v.z])
	r.moved = _far(full[74], full[0], all).max()
	r.same = {}
	for p in ["performance", "balanced", "quality"]:
		var s := _stage("phone_low")
		s.set_quality_profile(p)                              # changed before the first tick: nothing of the cheap setting is left
		r.lines[p] = _lines(s.actors["left_0"])
		r.same[p] = _run(s, 150) == full
	r.near = {}
	r.swing = {}
	for p in ["phone_medium", "phone_low"]:
		var s := _stage(p)
		var b: LuminaActor = s.actors["left_0"]
		var on := Array(b.springs._swinging)
		r.swing[p] = on.map(func(k): return r.names[k])
		r.lines[p] = _lines(b)
		var cheap := _run(s, 150)
		r.near[p + " again"] = _run(_stage(p), 150) == cheap
		var gaps := []
		for t in 150: gaps.append_array(_far(cheap[t], full[t], on))
		gaps.sort()
		r.near[p] = [gaps[gaps.size() / 2], gaps[int(gaps.size() * 0.95)], gaps[-1]]
		var travel := 0.0
		for t in range(1, 150): travel = maxf(travel, _far(cheap[t], cheap[t - 1], on).max())
		r.near[p + " swings"] = travel
		# thrown across the world in the middle of it: seen from the fighter nothing happened
		var there := _run(_stage(p), 150, func(st, t):
			if t == 70:
				st._actor_root.global_transform = Transform3D(Basis.IDENTITY, Vector3(40, 9, -25)))
		var gust_over := 0.0
		for t in range(70, 150): gust_over = maxf(gust_over, _far(there[t], cheap[t], all).max())
		r.near[p + " thrown"] = gust_over
	# from one to the other and back while it runs
	var order := ["low", "high", "medium", "low", "medium", "high"]
	var hop := 0.0
	var switched := _run(_stage(""), 150, func(st, t):
		if t % 11 == 5 and t / 11 < order.size(): st.set_spring_detail(order[t / 11]))
	for t in range(1, 150): hop = maxf(hop, _far(switched[t], switched[t - 1], all).max())
	var usual := 0.0
	for t in range(1, 150): usual = maxf(usual, _far(full[t], full[t - 1], all).max())
	r.switched = {"hop": hop, "usual": usual, "end": _far(switched[-1], full[-1], all).max()}
	var s := _stage("")
	r.refused = [s.set_spring_detail("medium"), s.set_outline_detail("low"), s.set_spring_detail("none"), s.set_outline_detail(""), s.actors["left_0"].spring_detail, s.actors["left_0"].outline_detail]
	var mat: ShaderMaterial = null
	for m in s.actors["left_0"].get_lumina_materials():
		if m.has_meta("lumina_undrawn"): mat = m
	r.undrawn = mat != null
	s.actors["left_0"].set_impact_mode(1)                     # a line that is not drawn hears of it all the same
	s.set_outline_detail("high")
	r.back = [_lines(s.actors["left_0"]) == r.lines.none, mat.next_pass.get_shader_parameter("impact_mode")]
	s.remove_actor(&"right_0")
	s.set_quality_profile("phone_low")
	r.later = [s.spawn_actor(&"right_0", where).spring_detail, s.spawn_actor(&"right_1", where).outline_detail]
	# a body with a long head of hair, little things beside it, and chains that carry nothing any more
	r.body = {}
	for p in ["", "phone_medium", "phone_low"]:
		var st := _stage(p, where.get_base_dir().path_join("vroid_female"))
		var b: LuminaActor = st.actors["left_0"]
		for t in 60: _tick(st, t)
		var still := Array(b.springs._resting)
		r.body[p] = [Array(b.springs._swinging).map(func(k): return b.skeleton.get_bone_name(b.springs._bone[k])), still.all(func(k): return b.skeleton.get_bone_pose_rotation(b.springs._bone[k]).is_equal_approx(b.springs._rest_q[k]))]
		b.set_spring_detail("low")                               # stops in the middle of a swing
		for t in 20: st.step_tick(1)
		still = Array(b.springs._resting)
		r.body[p].append(still.all(func(k): return b.skeleton.get_bone_pose_rotation(b.springs._bone[k]).is_equal_approx(b.springs._rest_q[k])))
		st.queue_free()
	# the hair taken off, its bones left behind
	var bare := _stage("", where.get_base_dir().path_join("vroid_female"))
	var c: LuminaActor = bare.actors["left_0"]
	for mi in c.meshes:
		for part in LuminaTypes.surface_facts(mi.mesh):
			for bind in part.bones:
				if c.skeleton.get_bone_name(mi.skin.get_bind_bone(bind) if mi.skin.get_bind_bone(bind) >= 0 else c.skeleton.find_bone(mi.skin.get_bind_name(bind))).begins_with("HairJoint"):
					mi.visible = false
	for mi in c.meshes:
		if not mi.visible: mi.mesh = null
	bare.set_spring_detail("medium")
	r.body.bald = Array(c.springs._swinging).map(func(k): return c.skeleton.get_bone_name(c.springs._bone[k]))
	print("RESULT ", JSON.stringify(r))
	quit()
'''

# Where some strands of the sample character ended at tick 75 of this fight before there was any setting (commit 2ed4f67).
GOLDEN = {
    "hair_tail_1": [-0.00326, 1.27753, -0.06917],
    "hair_tail_3": [-0.07998, 1.17532, -0.14062],
    "hair_tail_5": [-0.09631, 1.14649, -0.26329],
    "robo_wire": [-0.07907, 0.83606, -0.24166],
    "robo_wire_004": [-0.05709, 0.49207, -0.23055],
}


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    host = tmp_path_factory.mktemp("cheap") / "host"
    shutil.copytree(ROOT / "project/addons/lumina", host / "addons/lumina")
    (host / "project.godot").write_text('config_version=5\n[application]\nconfig/name="host"\n')
    (host / "go.gd").write_text(GO)
    env = {**os.environ, "HOME": str(host.parent)}
    subprocess.run([str(REDOT), "--headless", "--path", str(host), "--import"], env=env, capture_output=True, timeout=180)
    out = subprocess.run([str(REDOT), "--headless", "--path", str(host), "--script", "res://go.gd", "--", str(SAMPLES / "seed_san")], env=env, capture_output=True, text=True, timeout=180)
    lines = [x for x in out.stdout.splitlines() if x.startswith("RESULT ")]
    assert lines and "SCRIPT ERROR" not in out.stderr, (out.stdout + out.stderr)[-3000:]
    return json.loads(lines[0][7:])


def test_the_profiles_of_before_are_as_before(ran):
    assert ran["same"] == {"performance": True, "balanced": True, "quality": True}
    assert ran["moved"] > 0.03                                # the fight does move the strands
    now = dict(zip(ran["names"], ran["golden"]))
    for name, at in GOLDEN.items():
        assert now[name] == pytest.approx(at, abs=2e-4), name


def test_the_line_of_before_is_as_before(ran):
    for p in ("none", "performance", "balanced", "quality"):
        assert ran["lines"][p] and all(v == [True, True, 0] for v in ran["lines"][p].values()), p


def test_half_the_work_stays_close(ran):
    middle, most, worst = ran["near"]["phone_medium"]
    assert middle < 0.006 and most < 0.04 and worst < 0.12
    assert ran["near"]["phone_medium swings"] > 0.01
    assert set(ran["swing"]["phone_medium"]) == set(ran["names"])


@pytest.mark.parametrize("profile", ["phone_medium", "phone_low"])
def test_the_same_fight_twice_is_the_same(ran, profile):
    assert ran["near"][profile + " again"] is True


@pytest.mark.parametrize("profile", ["phone_medium", "phone_low"])
def test_a_throw_across_the_world_does_not_pull_the_strands(ran, profile):
    assert ran["near"][profile + " thrown"] < 0.002           # what is left is rounding far from the origin


def test_low_keeps_the_long_pieces_swinging(ran):
    assert "hair_tail_1" in ran["swing"]["phone_low"] and ran["near"]["phone_low swings"] > 0.01
    every, medium, low = (set(ran["body"][p][0]) for p in ("", "phone_medium", "phone_low"))
    assert medium == every and low < medium
    assert any(n.startswith("HairJoint") for n in low) and "J_Sec_L_Bust1" in medium - low
    assert ran["body"]["phone_low"][1] is True                # and the others lie at rest
    assert ran["body"]["phone_medium"][2] is True             # also when they are told in the middle of a swing


def test_what_carries_nothing_is_not_computed(ran):
    assert ran["body"]["bald"] and not any(n.startswith("HairJoint") for n in ran["body"]["bald"])


def test_it_can_be_changed_while_it_runs(ran):
    s = ran["switched"]
    assert s["hop"] < 1.5 * s["usual"] and s["end"] < 0.005
    assert ran["refused"] == [True, True, False, False, "medium", "low"]
    assert ran["undrawn"] and ran["back"] == [True, 1]
    assert ran["later"] == ["low", "low"]


def test_low_draws_the_line_of_the_silhouette(ran):
    low, medium = ran["lines"]["phone_low"], ran["lines"]["phone_medium"]
    drawn = {n for n, v in low.items() if v[0]}
    assert {"hair", "huku_bake"} <= drawn < {n for n, v in medium.items() if v[0]}
    assert all(not v[1] and v[2] == 1 for v in low.values())
