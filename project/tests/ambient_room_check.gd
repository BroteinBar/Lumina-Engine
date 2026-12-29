# SPDX-License-Identifier: MPL-2.0
extends SceneTree
var checks := 0
var errors := []
var frames := ""


func _initialize() -> void:
	run.call_deferred()


func check(ok: bool, label: String) -> void:
	checks += 1
	if not ok:
		errors.append(label)


func capture(label: String) -> void:
	if frames.is_empty():
		return
	await RenderingServer.frame_post_draw
	check(root.get_texture().get_image().save_png(frames.path_join(label+".png")) == OK,label)


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if not args.is_empty():
		frames = args[0]
	var room = load("res://samples/ambient/room.gd").new()
	root.add_child(room)
	await process_frame
	if not room.setup("res://samples/compiled/characters/vroid_male","res://samples/compiled/characters/vroid_female"):
		quit(2)
		return
	var d: LuminaAmbientDirector = room.director
	var a: LuminaActor = room.stage.get_actor(&"left_0")
	var b: LuminaActor = room.stage.get_actor(&"right_0")
	check(not d.place_at("left_0","east","sit",room.seats) and d.occupant("west")=="left_0","occupied seat")
	for i in 360:
		room.step()
	check(room.starts.size()>=2,"independent specials")
	check(d.gesture("left_0","present_palm","right_0","nod"),"pair")
	check(room.starts[-1][2]==room.starts[-2][2] and d.partner_of("right_0")=="left_0","paired timing")
	for i in 110:
		room.step()
	check(room.stage._look_target(a).is_equal_approx(b.get_anchor("head")),"gaze")
	await capture("lobby")
	check(d.interrupt("right_0") and d.partner_of("left_0")=="","interrupt both")
	for screen in ["inspect","reveal","offer"]:
		check(room.show_screen(screen),screen)
		for i in 105:
			room.step()
		await capture(screen)
		if screen == "reveal":
			check(d.interrupt("right_0"),"skip reveal")
	check(d.occupant("east").is_empty(),"seat vacated")
	check(d.hold_prop(room.prop,a,"left"),"transfer")
	room.step()
	check(room.prop.global_position.is_equal_approx(a.get_bone_world("leftHand").origin),"bound")
	check(d.release_prop(room.prop),"release")
	var rest: Transform3D = room.prop.global_transform
	room.show_screen("lobby")
	room.step()
	check(room.prop.global_transform == rest,"released")
	room.stage.remove_actor(&"left_0")
	check(d.occupant("west").is_empty(),"despawn")
	print("ROOM ",checks," failures=",errors)
	room.queue_free()
	await process_frame
	LuminaBundleLoader.clear_cache()
	quit(0 if errors.is_empty() else 1)
