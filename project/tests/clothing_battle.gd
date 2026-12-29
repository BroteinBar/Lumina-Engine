# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## OUT CHOREOGRAPHY HEAD_ATTACHMENT BUNDLE... (eight slots, second left fighter masked)
## Use "-" for no head attachment. Evaluate every simulation tick, draw selected frames.
func _initialize() -> void:
	run.call_deferred()

func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() not in [11,13]:
		quit(2)
		return
	root.size = Vector2i(1152,648)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.set_formation_preset("diamond_4v4")
	for i in 8:
		var slot := ("left_" if i < 4 else "right_") + str(i%4)
		var actor := stage.spawn_actor(slot,args[3+i])
		if actor == null:
			quit(1)
			return
		if i == 1 and args[2] != "-" and not actor.equip_attachment(&"head",args[2]):
			quit(1)
			return
	DirAccess.make_dir_recursive_absolute(args[0])
	var opts := {}
	var frames := [0,12,28,48,64,82,95,110,132,160,190,209]
	if args.size() == 13:
		opts = {"weapon_bundle_dir":args[11],"styles":{"left_1":args[12]},"strict_clip_bounds":true}
		frames = [0,18,30,32,45,57,78,88,91,103,130,200] if args[12] == "light_quick" else [0,18,36,44,68,90,122,138,143,159,180,200]
	if not stage.play_choreography(args[1],opts):
		quit(1)
		return
	for tick in 210:
		stage.step_tick(1)
		if tick in frames:
			await RenderingServer.frame_post_draw
			var path := args[0].path_join("battle_%03d.png" % tick)
			if root.get_texture().get_image().save_png(path) != OK:
				quit(1)
				return
	print("Clothing battle complete. Actors ",stage.actors.size())
	stage.queue_free()
	await process_frame
	quit(0)
