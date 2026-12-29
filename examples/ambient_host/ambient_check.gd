# SPDX-License-Identifier: MPL-2.0
extends RefCounted

static func run(stage: LuminaStage, bundle: String, report: Dictionary) -> bool:
	var d := LuminaAmbientDirector.new()
	stage.ambient = d
	if not d.configure({"actors":{"left_0":["nod"],"right_0":["nod"]},"first_ticks":[900,900]}):
		return false
	var a := stage.spawn_actor(&"left_0",bundle)
	var b := stage.spawn_actor(&"right_0",bundle)
	if a == null or b == null:
		return false
	var origin := Transform3D.IDENTITY
	if not d.set_activity("right_0","stand",origin.translated(Vector3(-3,0,0))):
		return false
	for mode in ["inspect","offer","reveal"]:
		if not stage.present_actor(&"left_0",mode,origin):
			return false
		stage.step_tick(3)
		if not stage.character_camera or not stage.skip_presentation():
			return false
	var cues := [{"tick":0,"mix":{"happy":.6,"aa":.8}},{"tick":4,"mix":{"oh":.7}}]
	if not d.speak(a,cues,8,"right_0") or d.speak(a,[{"tick":0,"mix":{"bad":1}}],8):
		return false
	stage.step_tick(5)
	report.speech = [a.face.current_expression,d.partner_of("left_0")]
	stage.step_tick(4)
	report.restored = a.face.look_mode
	var cup := Node3D.new()
	stage.add_child(cup)
	var failures := []
	d.transfer_failed.connect(func(_prop,id): failures.append(id))
	if not d.hold_prop(cup,a) or not d.drink(cup,20):
		return false
	var before := cup.global_position.distance_to(a.get_anchor("head"))
	stage.step_tick(10)
	report.lift = before - cup.global_position.distance_to(a.get_anchor("head"))
	stage.step_tick(10)
	if not d.handoff(cup,b,"left",20):
		return false
	stage.step_tick(20)
	report.failures = failures
	# Present the grip just in front of the receiving shoulder.
	var shoulder := b.get_bone_world("leftUpperArm").origin
	var destination := cup.global_position - shoulder - Vector3(0,-.2,.18)
	if not d.set_activity("right_0","stand",b.transform.translated(destination)):
		return false
	stage.step_tick()
	if not d.handoff(cup,b,"left",20):
		return false
	stage.step_tick(10)
	report.grip_error = cup.global_position.distance_to(b.get_bone_world("leftHand").origin)
	stage.step_tick(10)
	report.contact_error = cup.global_position.distance_to(b.get_bone_world("leftHand").origin)
	if not d.release_prop(cup):
		return false
	cup.queue_free()
	var start := Time.get_ticks_usec()
	if not stage.prewarm_actor(&"left_0",bundle) or stage.get_actor(&"left_0") != a:
		return false
	report.prepare_us = Time.get_ticks_usec()-start
	if stage.prewarm_actor(&"left_0",bundle,&"default",-1):
		return false
	start = Time.get_ticks_usec()
	var replacement := stage.activate_prewarm(&"left_0")
	report.activate_us = Time.get_ticks_usec()-start
	if replacement == null or replacement == a or stage.character_camera or not a.is_queued_for_deletion():
		return false
	if not stage.prewarm_actor(&"left_0",bundle) or not stage.discard_prewarm(&"left_0"):
		return false
	if stage.activate_prewarm(&"left_0") != null:
		return false
	var seq := LuminaPresentation.new()
	var recipe := {"actor":"left_0","beats":[{"mode":"inspect","ticks":2},{"mode":"offer","ticks":0}]}
	if seq.start(stage,recipe,origin) or stage.character_camera:
		return false
	recipe.beats[1].ticks = 4
	if not seq.start(stage,recipe,origin):
		return false
	var first := d.tick
	while seq.running():
		if not seq.step():
			return false
	report.recipe_ticks = d.tick-first
	stage.end_presentation()
	return not seq.failed
