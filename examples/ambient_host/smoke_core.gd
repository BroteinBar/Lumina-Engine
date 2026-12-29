# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Standalone non-battle acceptance host. Supply --bundle and --report after --.

func _initialize() -> void:
	run.call_deferred()


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if not args.has("--bundle") or not args.has("--report"):
		quit(2)
		return
	var bundle := args[args.find("--bundle")+1]
	var path := args[args.find("--report")+1]
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var report := {"ambient":{}, "samples_dir_present":DirAccess.dir_exists_absolute("res://samples")}
	var ok: bool = preload("res://ambient_check.gd").run(stage,bundle,report.ambient)
	stage.queue_free()
	await process_frame
	await process_frame
	report.teardown_clean = not is_instance_valid(stage)
	LuminaBundleLoader.clear_cache()
	report.ok = ok and report.teardown_clean
	var file := FileAccess.open(path,FileAccess.WRITE)
	if file == null:
		quit(2)
		return
	file.store_string(JSON.stringify(report))
	file.close()
	print("LUMINA_SDK_SMOKE=" + JSON.stringify(report))
	quit(0 if report.ok else 1)
